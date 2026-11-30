import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
import respx

from anuncios.ml.auth import MLAuthError, TokenStore
from anuncios.ml.login import extrair_code

URL_TOKEN = "https://api.mercadolibre.com/oauth/token"
AGORA = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def _store(caminho: Path, http: httpx.Client) -> TokenStore:
    return TokenStore(caminho, "cid", "segredo", "https://x.com/cb", http, relogio=lambda: AGORA)


def _grava(caminho: Path, expira_em: datetime) -> None:
    caminho.write_text(json.dumps({
        "access_token": "velho", "refresh_token": "r1", "user_id": 42,
        "expira_em": expira_em.isoformat(),
    }))


def test_url_autorizacao(tmp_path):
    with httpx.Client() as http:
        url = _store(tmp_path / "t.json", http).url_autorizacao()
    assert url.startswith("https://auth.mercadolivre.com.br/authorization?response_type=code&client_id=cid")
    assert "redirect_uri=" in url


@respx.mock
def test_troca_codigo_salva_tokens(tmp_path):
    rota = respx.post(URL_TOKEN).respond(json={
        "access_token": "a1", "refresh_token": "r1", "expires_in": 21600, "user_id": 42})
    caminho = tmp_path / "sub" / "t.json"
    with httpx.Client() as http:
        s = _store(caminho, http)
        s.trocar_codigo("TG-1")
        assert s.access_token() == "a1"
        assert s.user_id() == 42
    corpo = rota.calls[0].request.content.decode()
    assert "grant_type=authorization_code" in corpo and "code=TG-1" in corpo
    dados = json.loads(caminho.read_text())
    assert dados["refresh_token"] == "r1"
    assert dados["expira_em"] == (AGORA + timedelta(seconds=21600)).isoformat()
    assert not caminho.with_suffix(".json.tmp").exists()


@respx.mock
def test_token_valido_nao_renova(tmp_path):
    rota = respx.post(URL_TOKEN)
    caminho = tmp_path / "t.json"
    _grava(caminho, AGORA + timedelta(hours=1))
    with httpx.Client() as http:
        assert _store(caminho, http).access_token() == "velho"
    assert rota.call_count == 0


@respx.mock
def test_token_expirando_renova_e_salva_novo_refresh(tmp_path):
    rota = respx.post(URL_TOKEN).respond(json={
        "access_token": "novo", "refresh_token": "r2", "expires_in": 21600, "user_id": 42})
    caminho = tmp_path / "t.json"
    _grava(caminho, AGORA + timedelta(minutes=2))
    with httpx.Client() as http:
        assert _store(caminho, http).access_token() == "novo"
    corpo = rota.calls[0].request.content.decode()
    assert "grant_type=refresh_token" in corpo and "refresh_token=r1" in corpo
    assert json.loads(caminho.read_text())["refresh_token"] == "r2"


@respx.mock
def test_renovacao_falha_levanta_mlautherror(tmp_path):
    respx.post(URL_TOKEN).respond(400, json={"error": "invalid_grant"})
    caminho = tmp_path / "t.json"
    _grava(caminho, AGORA - timedelta(hours=1))
    with httpx.Client() as http, pytest.raises(MLAuthError, match="Renovação do token falhou"):
        _store(caminho, http).access_token()


def test_arquivo_tokens_ausente_levanta_mlautherror(tmp_path):
    with httpx.Client() as http, pytest.raises(MLAuthError, match="python -m anuncios.ml.login"):
        _store(tmp_path / "nao_existe.json", http).access_token()


def test_extrair_code():
    assert extrair_code("https://x.com/cb?code=TG-abc-123&state=xyz") == "TG-abc-123"
    with pytest.raises(ValueError):
        extrair_code("https://x.com/cb?erro=1")


@respx.mock
def test_renovar_forca_refresh_mesmo_com_token_valido(tmp_path):
    rota = respx.post(URL_TOKEN).respond(json={
        "access_token": "novo", "refresh_token": "r2", "expires_in": 21600, "user_id": 42})
    caminho = tmp_path / "t.json"
    _grava(caminho, AGORA + timedelta(hours=5))
    with httpx.Client() as http:
        s = _store(caminho, http)
        s.renovar()
        assert s.access_token() == "novo"
    assert rota.call_count == 1
    assert "grant_type=refresh_token" in rota.calls[0].request.content.decode()
    assert json.loads(caminho.read_text())["refresh_token"] == "r2"


@respx.mock
def test_renovar_falha_levanta_mlautherror(tmp_path):
    respx.post(URL_TOKEN).respond(400, json={"error": "invalid_grant"})
    caminho = tmp_path / "t.json"
    _grava(caminho, AGORA + timedelta(hours=5))
    with httpx.Client() as http, pytest.raises(MLAuthError, match="Renovação do token falhou"):
        _store(caminho, http).renovar()
