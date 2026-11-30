"""Carregamento e validação da configuração (config.toml)."""
import tomllib
from decimal import Decimal
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, Field


class ConfigPreco(BaseModel):
    margem_alvo_pct: Annotated[Decimal, Field(ge=0, le=1)] = Decimal("0.30")
    margem_minima_rs: Annotated[Decimal, Field(ge=0)] = Decimal("10.00")
    imposto_pct: Annotated[Decimal, Field(ge=0, le=1)] = Decimal("0.06")
    listing_type_id: str = "gold_special"


class ConfigCaminhos(BaseModel):
    banco: Path = Path("data/anuncios.db")
    tokens_ml: Path = Path("data/ml_tokens.json")
    entrada: Path = Path("entrada")
    imagens: Path = Path("entrada/imagens")


def _modelos_padrao() -> dict[str, str]:
    return {p: "claude-opus-5-5" for p in ("categoria", "copy", "ficha", "imagens", "revisor")}


class Config(BaseModel):
    preco: ConfigPreco = ConfigPreco()
    modelos: dict[str, str] = Field(default_factory=_modelos_padrao)
    termos_proibidos_titulo: list[str] = [
        "frete grátis", "frete gratis", "promoção", "promocao",
        "oferta", "desconto", "barato", "melhor preço",
    ]
    termos_licenciados: list[str] = [
        "minecraft", "disney", "marvel", "barbie", "pokemon",
        "hot wheels", "peppa", "patrulha canina", "frozen",
    ]
    caminhos: ConfigCaminhos = ConfigCaminhos()
    tamanho_lote: Annotated[int, Field(gt=0)] = 15


def carregar_config(caminho: Path = Path("config.toml")) -> Config:
    """Lê o TOML e valida; levanta ValueError (pydantic) se inválido."""
    with open(caminho, "rb") as f:
        dados = tomllib.load(f)
    return Config.model_validate(dados)
