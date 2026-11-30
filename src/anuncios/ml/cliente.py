"""Cliente da API do Mercado Livre."""
import time
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal, Protocol

import httpx

BASE_URL = "https://api.mercadolibre.com"
ESPERAS = (1, 2, 4)
MAX_CORPO = 500


class MLErro(Exception):
    def __init__(self, status: int, corpo: str) -> None:
        self.status = status
        self.corpo = corpo[:MAX_CORPO]
        super().__init__(f"ML {status}: {self.corpo}")


class _Tokens(Protocol):
    def access_token(self) -> str: ...
    def user_id(self) -> int: ...
    def renovar(self) -> None: ...


class MLClient:
    def __init__(
        self,
        tokens: _Tokens,
        http: httpx.Client,
        dormir: Callable[[float], None] = time.sleep,
    ) -> None:
        self._tokens = tokens
        self._http = http
        self._dormir = dormir

    def _request(self, metodo: str, caminho: str, **kwargs: Any) -> httpx.Response:
        url = BASE_URL + caminho
        renovou = False
        tentativa = 0
        while True:
            headers = {"Authorization": f"Bearer {self._tokens.access_token()}"}
            try:
                resp = self._http.request(metodo, url, headers=headers, **kwargs)
            except httpx.TransportError as e:
                if tentativa >= len(ESPERAS):
                    raise MLErro(0, str(e)) from e
                self._dormir(ESPERAS[tentativa])
                tentativa += 1
                continue
            if resp.status_code == 401 and not renovou:
                renovou = True
                self._tokens.renovar()
                continue
            if resp.status_code == 429 or resp.status_code >= 500:
                if tentativa < len(ESPERAS):
                    self._dormir(ESPERAS[tentativa])
                    tentativa += 1
                    continue
            if resp.status_code >= 400:
                raise MLErro(resp.status_code, resp.text)
            return resp

    def prever_categoria(self, texto: str) -> list[dict]:
        resp = self._request("GET", "/sites/MLB/domain_discovery/search",
                             params={"q": texto, "limit": 5})
        return resp.json()

    def atributos_categoria(self, category_id: str) -> list[dict]:
        return self._request("GET", f"/categories/{category_id}/attributes").json()

    def atributos_obrigatorios(self, category_id: str) -> list[str]:
        return [
            a["id"] for a in self.atributos_categoria(category_id)
            if (a.get("tags") or {}).get("required") or (a.get("tags") or {}).get("catalog_required")
        ]

    def buscar_concorrentes(self, texto: str, limite: int = 20) -> list[dict]:
        try:
            resp = self._request("GET", "/sites/MLB/search", params={"q": texto, "limit": limite})
        except MLErro as e:
            if e.status == 403:
                return []
            raise
        return resp.json().get("results", [])

    def tendencias(self, category_id: str) -> list[str]:
        try:
            resp = self._request("GET", f"/trends/MLB/{category_id}")
            return [t["keyword"] for t in resp.json()]
        except (MLErro, ValueError, KeyError, TypeError):
            return []

    def comissao(self, preco: Decimal, category_id: str, listing_type_id: str) -> Decimal:
        resp = self._request("GET", "/sites/MLB/listing_prices", params={
            "price": str(preco), "category_id": category_id, "listing_type_id": listing_type_id})
        return Decimal(str(resp.json()["sale_fee_amount"]))

    def custo_frete(
        self,
        preco: Decimal,
        peso_g: int,
        dimensoes_cm: tuple[int, int, int],
        listing_type_id: str,
    ) -> Decimal:
        a, l, c = dimensoes_cm
        resp = self._request("GET", f"/users/{self._tokens.user_id()}/shipping_options/free", params={
            "dimensions": f"{a}x{l}x{c},{peso_g}",
            "item_price": str(preco),
            "listing_type_id": listing_type_id,
            "condition": "new",
            "mode": "me2",
        })
        try:
            custo = resp.json()["coverage"]["all_country"]["list_cost"]
        except (KeyError, TypeError, ValueError):
            raise MLErro(200, "frete indisponível") from None
        return Decimal(str(custo))

    def subir_imagem(self, caminho: Path) -> str:
        # bytes (não o handle) para que novas tentativas reenviem o conteúdo inteiro
        conteudo = Path(caminho).read_bytes()
        resp = self._request("POST", "/pictures/items/upload",
                             files={"file": (Path(caminho).name, conteudo)})
        return resp.json()["id"]

    def criar_item(self, payload: dict) -> dict:
        return self._request("POST", "/items", json=payload).json()

    def definir_descricao(self, item_id: str, texto: str) -> None:
        self._request("POST", f"/items/{item_id}/description", json={"plain_text": texto})

    def mudar_status_item(self, item_id: str, status: Literal["paused", "active"]) -> None:
        self._request("PUT", f"/items/{item_id}", json={"status": status})

    def status_item(self, item_id: str) -> str:
        return self._request("GET", f"/items/{item_id}").json()["status"]
