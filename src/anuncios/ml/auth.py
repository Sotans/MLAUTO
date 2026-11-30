"""Autenticação OAuth do Mercado Livre (troca de código, renovação, persistência)."""
import json
import os
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

import httpx

URL_AUTORIZACAO = "https://auth.mercadolivre.com.br/authorization"
URL_TOKEN = "https://api.mercadolibre.com/oauth/token"
MARGEM_RENOVACAO = timedelta(minutes=5)
MSG_RELOGIN = "faça login de novo com python -m anuncios.ml.login"


class MLAuthError(Exception):
    """Falha de autenticação com o Mercado Livre."""


def _agora_utc() -> datetime:
    return datetime.now(timezone.utc)


class TokenStore:
    def __init__(
        self,
        caminho: Path,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        http: httpx.Client,
        relogio: Callable[[], datetime] = _agora_utc,
    ) -> None:
        self._caminho = Path(caminho)
        self._client_id = client_id
        self._client_secret = client_secret
        self._redirect_uri = redirect_uri
        self._http = http
        self._relogio = relogio

    def url_autorizacao(self) -> str:
        params = urlencode({
            "response_type": "code",
            "client_id": self._client_id,
            "redirect_uri": self._redirect_uri,
        })
        return f"{URL_AUTORIZACAO}?{params}"

    def trocar_codigo(self, code: str) -> None:
        self._solicitar({
            "grant_type": "authorization_code",
            "client_id": self._client_id,
            "client_secret": self._client_secret,
            "code": code,
            "redirect_uri": self._redirect_uri,
        }, "Troca do código de autorização falhou")

    def access_token(self) -> str:
        dados = self._ler()
        expira_em = datetime.fromisoformat(dados["expira_em"])
        if expira_em - self._relogio() < MARGEM_RENOVACAO:
            dados = self._renovar(dados)
        return dados["access_token"]

    def renovar(self) -> None:
        """Força a renovação via refresh_token, independente da expiração."""
        self._renovar(self._ler())

    def _renovar(self, dados: dict) -> dict:
        return self._solicitar({
            "grant_type": "refresh_token",
            "client_id": self._client_id,
            "client_secret": self._client_secret,
            "refresh_token": dados["refresh_token"],
        }, f"Renovação do token falhou: {MSG_RELOGIN}")

    def user_id(self) -> int:
        return int(self._ler()["user_id"])

    def _solicitar(self, corpo: dict[str, str], mensagem: str) -> dict:
        try:
            resp = self._http.post(URL_TOKEN, data=corpo)
            resp.raise_for_status()
            r = resp.json()
            dados = {
                "access_token": r["access_token"],
                "refresh_token": r["refresh_token"],
                "user_id": r["user_id"],
                "expira_em": (self._relogio() + timedelta(seconds=r["expires_in"])).isoformat(),
            }
        except (httpx.HTTPError, KeyError, ValueError) as e:
            # Não inclui a resposta/corpo na mensagem para não vazar segredos.
            raise MLAuthError(mensagem) from e
        self._gravar(dados)
        return dados

    def _ler(self) -> dict:
        try:
            dados = json.loads(self._caminho.read_text(encoding="utf-8"))
            for chave in ("access_token", "refresh_token", "user_id", "expira_em"):
                dados[chave]
            return dados
        except (OSError, ValueError, KeyError, TypeError) as e:
            raise MLAuthError(f"Tokens do Mercado Livre ausentes ou inválidos: {MSG_RELOGIN}") from e

    def _gravar(self, dados: dict) -> None:
        self._caminho.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._caminho.with_suffix(self._caminho.suffix + ".tmp")
        tmp.write_text(json.dumps(dados), encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, self._caminho)
