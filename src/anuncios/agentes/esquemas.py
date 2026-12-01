"""Esquemas pydantic trocados com os agentes de LLM."""
from typing import Literal

from pydantic import BaseModel

from anuncios.preco import ResultadoPreco


class EscolhaCategoria(BaseModel):
    category_id: str
    justificativa: str


class TermoDescartado(BaseModel):
    termo: str
    motivo: str


class Copy(BaseModel):
    titulo: str
    descricao: str
    palavras_chave: list[str] = []
    descartadas: list[TermoDescartado] = []


class AtributoValor(BaseModel):
    id: str
    value_name: str
    # de onde veio o valor; nunca é enviado ao ML (o payload usa só id e value_name)
    origem: Literal["planilha", "fornecedor", "foto", "mesmo_ean"] | None = None
    nome: str | None = None        # nome legível do atributo na categoria (preenchido pelo sistema)
    vendedores: int | None = None  # origem mesmo_ean: quantos vendedores informam esse valor


class FichaTecnica(BaseModel):
    atributos: list[AtributoValor]


class SelecaoImagens(BaseModel):
    ordem: list[str]
    principal_conforme: bool
    observacoes: str


class ProblemaRevisor(BaseModel):
    """Problema como o agente revisor o devolve (a origem é definida pelo sistema)."""
    campo: str
    mensagem: str
    severidade: Literal["bloqueia", "aviso"]


class Problema(ProblemaRevisor):
    # "regra": determinístico, sempre recalculado na aprovação; "revisor"/"gerador": vindos dos
    # agentes, guardados no rascunho e só liberados pelo operador
    origem: Literal["regra", "revisor", "gerador"] = "regra"
    destaque: bool = False  # aviso calculado pelo sistema que merece atenção especial no painel


class Revisao(BaseModel):
    problemas: list[ProblemaRevisor]


class Rascunho(BaseModel):
    sku: str
    category_id: str
    titulo: str
    descricao: str
    atributos: list[AtributoValor]
    preco: dict
    imagens: list[str]
    listing_type_id: str
    problemas: list[Problema]
    custo_llm_usd: float
    palavras_chave: list[str] = []
    palavras_descartadas: list[dict] = []


def preco_para_dict(r: ResultadoPreco) -> dict:
    """Serializa o resultado de preço (Decimal como string) para o rascunho."""
    return {
        "preco": str(r.preco), "custo": str(r.custo), "comissao": str(r.comissao),
        "frete": str(r.frete), "imposto": str(r.imposto), "lucro": str(r.lucro),
        "abaixo_do_piso": r.abaixo_do_piso,
    }
