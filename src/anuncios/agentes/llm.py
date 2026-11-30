"""Camada de acesso ao LLM (Claude) com saída estruturada e custo acumulado."""
import base64
from pathlib import Path
from typing import Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)

# USD por milhão de tokens (entrada, saída)
PRECOS_USD: dict[str, tuple[float, float]] = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
}
_FATOR_CACHE_LEITURA = 0.05

_MEDIA_TYPES = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
}


class LLMRecusou(Exception):
    """O modelo recusou a requisição."""

    def __init__(self, papel: str):
        super().__init__(f"LLM recusou a requisição (papel: {papel})")
        self.papel = papel


class LLMRespostaInvalida(Exception):
    """O modelo não devolveu uma saída estruturada válida."""

    def __init__(self, papel: str):
        super().__init__(f"LLM sem saída estruturada válida (papel: {papel})")
        self.papel = papel


class LLM(Protocol):
    def estruturado(self, papel: str, sistema: str, conteudo: list[dict], esquema: type[T]) -> T: ...


def _custo(modelo: str, usage) -> float:
    if modelo not in PRECOS_USD:
        return 0.0
    p_in, p_out = PRECOS_USD[modelo]
    entrada = getattr(usage, "input_tokens", 0) or 0
    saida = getattr(usage, "output_tokens", 0) or 0
    cache = getattr(usage, "cache_read_input_tokens", 0) or 0
    return (entrada * p_in + saida * p_out + cache * p_in * _FATOR_CACHE_LEITURA) / 1_000_000


class ClaudeLLM:
    def __init__(self, cliente, modelos: dict[str, str]):
        self.cliente = cliente
        self.modelos = modelos
        self.custo_usd = 0.0

    def estruturado(self, papel: str, sistema: str, conteudo: list[dict], esquema: type[T]) -> T:
        modelo = self.modelos[papel]
        resp = self.cliente.messages.parse(
            model=modelo,
            max_tokens=16000,
            system=sistema,
            messages=[{"role": "user", "content": conteudo}],
            output_format=esquema,
        )
        self.custo_usd += _custo(modelo, resp.usage)
        if resp.stop_reason == "refusal":
            raise LLMRecusou(papel)
        if resp.parsed_output is None:
            raise LLMRespostaInvalida(papel)
        return resp.parsed_output


class LLMFalso:
    """Dublê para testes: devolve (ou levanta) respostas prontas por papel."""

    def __init__(self, respostas: dict[str, BaseModel | Exception]):
        self.respostas = respostas
        self.chamadas: list[dict] = []

    def estruturado(self, papel: str, sistema: str, conteudo: list[dict], esquema: type[T]) -> T:
        self.chamadas.append(
            {"papel": papel, "sistema": sistema, "conteudo": conteudo, "esquema": esquema})
        r = self.respostas[papel]
        if isinstance(r, Exception):
            raise r
        return r  # type: ignore[return-value]


def imagem_para_conteudo(caminho_ou_url: str) -> dict:
    """Bloco `image` da API: URL direta ou arquivo local em base64."""
    if caminho_ou_url.startswith(("http://", "https://")):
        return {"type": "image", "source": {"type": "url", "url": caminho_ou_url}}
    p = Path(caminho_ou_url)
    media = _MEDIA_TYPES.get(p.suffix.lower())
    if media is None:
        raise ValueError(f"Formato de imagem não suportado: {p.suffix}")
    dados = base64.standard_b64encode(p.read_bytes()).decode("ascii")
    return {"type": "image", "source": {"type": "base64", "media_type": media, "data": dados}}
