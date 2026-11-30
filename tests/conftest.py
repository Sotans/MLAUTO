"""Fixtures compartilhadas: planilhas sintéticas do fornecedor."""
from pathlib import Path

import pandas as pd
import pytest

from anuncios.catalogo.modelos import COLUNAS_ESPERADAS


def linha(**campos) -> dict:
    """Linha válida da planilha; `campos` sobrescreve as colunas (EAN padrão derivado do SKU)."""
    base = {
        "SKU": "X1", "Nome do Produto": "Produto Teste", "Marca": "MARCA",
        "Categoria": "Brinquedos", "Fornecedor": "FORN", "Estado do Fornecedor": "SP",
        "Disponibilidade": "Disponível", "Preço": "10.50", "EAN": "7891234567895",  # sobrescreva em várias linhas para evitar ean_duplicado
        "NCM": "95030099", "CEST": "", "Peso (kg)": "0.5", "Largura (cm)": "10",
        "Altura (cm)": "10", "Comprimento (cm)": "10", "Peso da Caixa (kg)": "0",
        "Imagem Principal": "https://exemplo.com/img.jpg",
    }
    base.update(campos)
    return base


def montar_planilha(caminho: Path, linhas: list[dict], colunas=COLUNAS_ESPERADAS) -> Path:
    """Grava um xlsx (aba `Produtos`) com as linhas dadas."""
    df = pd.DataFrame(linhas, columns=list(colunas))
    df.to_excel(caminho, sheet_name="Produtos", index=False)
    return caminho


SKUS_FIXTURE = ["0156-AZ", "FRIG", "LEVE", "INDISP", "CAIXA"]


def linhas_fixture() -> list[dict]:
    return [
        linha(SKU="0156-AZ", EAN="0631911390524"),
        linha(SKU="FRIG", EAN="7890000000011", **{"Peso (kg)": "600", "Preço": "87.99"}),
        linha(SKU="LEVE", EAN="7890000000028", **{"Peso (kg)": "0.3"}),
        linha(SKU="INDISP", EAN="7890000000035", Disponibilidade="Indisponível"),
        linha(SKU="CAIXA", EAN="7890000000042", **{"Largura (cm)": "1899"}),
    ]


@pytest.fixture
def construir_planilha(tmp_path):
    def _construir(linhas, nome="planilha.xlsx", colunas=COLUNAS_ESPERADAS):
        return montar_planilha(tmp_path / nome, linhas, colunas)
    return _construir


@pytest.fixture
def planilha(construir_planilha):
    return construir_planilha(linhas_fixture())


@pytest.fixture
def planilha_ean_dup(construir_planilha):
    return construir_planilha([
        linha(SKU="A1", EAN="7891111111116"),
        linha(SKU="B1", EAN="7891111111116"),
        linha(SKU="C1", EAN="7892222222223"),
    ])


@pytest.fixture
def banco(tmp_path):
    from anuncios.db import Banco
    b = Banco(tmp_path / "anuncios.db")
    yield b
    b.fechar()


@pytest.fixture
def planilha_v2(construir_planilha):
    """Como `planilha`, mas sem LEVE e com FRIG a 99.90."""
    linhas = [l for l in linhas_fixture() if l["SKU"] != "LEVE"]
    for l in linhas:
        if l["SKU"] == "FRIG":
            l["Preço"] = "99.90"
    return construir_planilha(linhas, nome="planilha_v2.xlsx")


@pytest.fixture
def planilha_sem_coluna(construir_planilha):
    colunas = [c for c in COLUNAS_ESPERADAS if c != "EAN"]
    linhas = [{k: v for k, v in l.items() if k != "EAN"} for l in linhas_fixture()]
    return construir_planilha(linhas, nome="sem_coluna.xlsx", colunas=colunas)
