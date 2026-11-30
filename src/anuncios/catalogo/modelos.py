"""Modelos do catálogo do fornecedor."""
from dataclasses import dataclass, field
from decimal import Decimal

COLUNAS_ESPERADAS: tuple[str, ...] = (
    "SKU", "Nome do Produto", "Marca", "Categoria", "Fornecedor",
    "Estado do Fornecedor", "Disponibilidade", "Preço", "EAN", "NCM", "CEST",
    "Peso (kg)", "Largura (cm)", "Altura (cm)", "Comprimento (cm)",
    "Peso da Caixa (kg)", "Imagem Principal",
)


class PlanilhaInvalida(Exception):
    """A planilha não tem o formato esperado (ex.: colunas ausentes)."""


@dataclass
class ProdutoCatalogo:
    sku: str
    sku_base: str
    nome: str
    marca: str
    categoria_fornecedor: str
    fornecedor: str
    uf: str
    disponivel: bool
    custo: Decimal
    ean: str | None
    ncm: str | None
    peso_kg: float | None
    largura_cm: float | None
    altura_cm: float | None
    comprimento_cm: float | None
    imagem_url: str | None
    alertas: list[str] = field(default_factory=list)
