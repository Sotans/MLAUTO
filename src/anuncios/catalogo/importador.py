"""Leitura e normalização da planilha do fornecedor (.xlsx ou .csv).

Códigos de alerta: peso_em_gramas, peso_invalido, dimensao_invalida, sem_imagem,
sem_ean, sku_duplicado, ean_duplicado, custo_invalido.
"""
import math
import re
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

import pandas as pd

from anuncios.catalogo.modelos import COLUNAS_ESPERADAS, PlanilhaInvalida, ProdutoCatalogo

_SUFIXO_SKU = re.compile(r"-[A-Z0-9]+$")
PESO_LIMITE_GRAMAS = 50
PESO_MAX_KG = 30
DIMENSAO_MAX_CM = 200


def _texto(valor) -> str:
    if valor is None or pd.isna(valor):
        return ""
    return str(valor).strip()


def _normalizar_decimal(texto: str) -> str:
    """Aceita formato BR ("1.234,56") e ponto decimal ("87.99")."""
    if "," in texto:
        return texto.replace(".", "").replace(",", ".")
    return texto


def _numero(valor) -> float | None:
    try:
        n = float(_normalizar_decimal(_texto(valor)))
    except ValueError:
        return None
    return n if math.isfinite(n) else None


def _ean(valor) -> str | None:
    t = _texto(valor)
    if t.endswith(".0"):
        t = t[:-2]
    t = re.sub(r"\D", "", t)
    return t or None


def _ncm(valor) -> str | None:
    t = _texto(valor)
    if t.endswith(".0"):
        t = t[:-2]
    return t or None


def _custo(valor, alertas: list[str]) -> Decimal:
    """Custo com 2 casas; vazio/inválido/<=0 vira 0.00 e gera `custo_invalido`."""
    try:
        d = Decimal(_normalizar_decimal(_texto(valor)))
    except InvalidOperation:
        d = Decimal(0)
    if not d.is_finite() or d <= 0:
        alertas.append("custo_invalido")
        return Decimal("0.00")
    return d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _ler_tabela(caminho: Path) -> pd.DataFrame:
    if caminho.suffix.lower() == ".csv":
        return pd.read_csv(caminho, dtype=str, keep_default_na=False)
    return pd.read_excel(caminho, dtype=str, keep_default_na=False)


def _peso(valor, alertas: list[str]) -> float | None:
    peso = _numero(valor)
    if peso is None:
        alertas.append("peso_invalido")
        return None
    if peso >= PESO_LIMITE_GRAMAS:
        peso = peso / 1000
        alertas.append("peso_em_gramas")
    if peso <= 0 or peso > PESO_MAX_KG:
        alertas.append("peso_invalido")
        return None
    return round(peso, 6)


def _dimensao(valor, alertas: list[str]) -> float | None:
    dim = _numero(valor)
    if dim is None or dim <= 0 or dim > DIMENSAO_MAX_CM:
        if "dimensao_invalida" not in alertas:
            alertas.append("dimensao_invalida")
        return None
    return dim


def ler_planilha(caminho: Path) -> list[ProdutoCatalogo]:
    """Lê o catálogo e devolve produtos normalizados, com alertas por produto."""
    caminho = Path(caminho)
    df = _ler_tabela(caminho)
    df.columns = [str(c).strip() for c in df.columns]
    faltando = [c for c in COLUNAS_ESPERADAS if c not in df.columns]
    if faltando:
        raise PlanilhaInvalida("Colunas ausentes na planilha: " + ", ".join(faltando))

    produtos: dict[str, ProdutoCatalogo] = {}
    for _, r in df.iterrows():
        sku = _texto(r["SKU"])
        if not sku:
            continue
        if sku in produtos:
            if "sku_duplicado" not in produtos[sku].alertas:
                produtos[sku].alertas.append("sku_duplicado")
            continue
        alertas: list[str] = []
        peso = _peso(r["Peso (kg)"], alertas)
        largura = _dimensao(r["Largura (cm)"], alertas)
        altura = _dimensao(r["Altura (cm)"], alertas)
        comprimento = _dimensao(r["Comprimento (cm)"], alertas)
        custo = _custo(r["Preço"], alertas)
        ean = _ean(r["EAN"])
        if ean is None:
            alertas.append("sem_ean")
        imagem = _texto(r["Imagem Principal"]) or None
        if imagem is None:
            alertas.append("sem_imagem")
        produtos[sku] = ProdutoCatalogo(
            sku=sku,
            sku_base=_SUFIXO_SKU.sub("", sku),
            nome=_texto(r["Nome do Produto"]),
            marca=_texto(r["Marca"]),
            categoria_fornecedor=_texto(r["Categoria"]),
            fornecedor=_texto(r["Fornecedor"]),
            uf=_texto(r["Estado do Fornecedor"]),
            disponivel=_texto(r["Disponibilidade"]) == "Disponível",
            custo=custo,
            ean=ean,
            ncm=_ncm(r["NCM"]),
            peso_kg=peso,
            largura_cm=largura,
            altura_cm=altura,
            comprimento_cm=comprimento,
            imagem_url=imagem,
            alertas=alertas,
        )

    por_ean: dict[str, list[ProdutoCatalogo]] = defaultdict(list)
    for p in produtos.values():
        if p.ean:
            por_ean[p.ean].append(p)
    for grupo in por_ean.values():
        if len(grupo) > 1:
            for p in grupo:
                p.alertas.append("ean_duplicado")
    return list(produtos.values())
