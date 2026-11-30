from decimal import Decimal
from pathlib import Path

import pytest

from anuncios.catalogo.importador import ler_planilha
from anuncios.catalogo.modelos import COLUNAS_ESPERADAS, PlanilhaInvalida
from tests.conftest import linha, montar_planilha

REAL = Path("tests/dados/catalogo-exemplo.xlsx")


def test_le_e_normaliza(planilha):
    ps = {p.sku: p for p in ler_planilha(planilha)}
    assert ps["0156-AZ"].sku_base == "0156"
    assert ps["0156-AZ"].ean == "0631911390524"
    assert ps["FRIG"].peso_kg == 0.6 and "peso_em_gramas" in ps["FRIG"].alertas
    assert ps["FRIG"].custo == Decimal("87.99")
    assert ps["LEVE"].peso_kg == 0.3 and ps["LEVE"].alertas == []
    assert ps["INDISP"].disponivel is False
    assert ps["CAIXA"].largura_cm is None and "dimensao_invalida" in ps["CAIXA"].alertas


def test_ean_duplicado_marca_todos(planilha_ean_dup):
    ps = {p.sku: p for p in ler_planilha(planilha_ean_dup)}
    assert "ean_duplicado" in ps["A1"].alertas and "ean_duplicado" in ps["B1"].alertas
    assert "ean_duplicado" not in ps["C1"].alertas


def test_coluna_faltando(tmp_path):
    cols = [c for c in COLUNAS_ESPERADAS if c not in ("Preço", "EAN")]
    arquivo = montar_planilha(tmp_path / "x.xlsx", [linha()], colunas=cols)
    with pytest.raises(PlanilhaInvalida, match="Preço.*EAN|EAN.*Preço"):
        ler_planilha(arquivo)


def test_sku_duplicado_mantem_primeira(construir_planilha):
    arq = construir_planilha([linha(SKU="D1", Marca="PRIMEIRA"), linha(SKU="D1", Marca="SEGUNDA")])
    ps = ler_planilha(arq)
    assert len(ps) == 1 and ps[0].marca == "PRIMEIRA" and "sku_duplicado" in ps[0].alertas


def test_ean_numerico_vazio_e_curto(construir_planilha):
    arq = construir_planilha([
        linha(SKU="N1", EAN="7891234567895.0"),
        linha(SKU="N2", EAN=""),
        linha(SKU="N3", **{"Imagem Principal": ""}),
    ])
    ps = {p.sku: p for p in ler_planilha(arq)}
    assert ps["N1"].ean == "7891234567895"
    assert ps["N2"].ean is None and "sem_ean" in ps["N2"].alertas
    assert ps["N3"].imagem_url is None and "sem_imagem" in ps["N3"].alertas


def test_peso_invalido(construir_planilha):
    arq = construir_planilha([
        linha(SKU="P0", **{"Peso (kg)": "0"}),
        linha(SKU="P1", **{"Peso (kg)": "45"}),
        linha(SKU="P2", **{"Peso (kg)": "50000"}),
    ])
    ps = {p.sku: p for p in ler_planilha(arq)}
    for sku in ("P0", "P1", "P2"):
        assert ps[sku].peso_kg is None and "peso_invalido" in ps[sku].alertas


def test_csv(tmp_path):
    arq = tmp_path / "c.csv"
    import pandas as pd
    pd.DataFrame([linha(SKU="CSV1", EAN="0631911390524")]).to_csv(arq, index=False)
    (p,) = ler_planilha(arq)
    assert p.sku == "CSV1" and p.ean == "0631911390524" and p.uf == "SP"


@pytest.mark.skipif(not REAL.exists(), reason="planilha real ausente")
def test_planilha_real_amostra():
    ps = ler_planilha(REAL)
    assert len(ps) == 5453 and sum(p.disponivel for p in ps) > 1000
    assert all(p.ean is None or p.ean.isdigit() for p in ps)


@pytest.mark.parametrize("bruto", ["", "abc", "-5", "0", "nan", "inf"])
def test_custo_invalido(construir_planilha, bruto):
    (p,) = ler_planilha(construir_planilha([linha(**{"Preço": bruto})]))
    assert p.custo == Decimal("0.00") and "custo_invalido" in p.alertas


@pytest.mark.parametrize("bruto,esperado", [
    ("1.234,56", "1234.56"), ("12,5", "12.50"), ("87.99", "87.99"), ("1.234.567,8", "1234567.80"),
])
def test_custo_formato_brasileiro(construir_planilha, bruto, esperado):
    (p,) = ler_planilha(construir_planilha([linha(**{"Preço": bruto})]))
    assert p.custo == Decimal(esperado) and "custo_invalido" not in p.alertas


def test_peso_e_dimensao_nao_finitos(construir_planilha):
    (p,) = ler_planilha(construir_planilha([linha(**{"Peso (kg)": "nan", "Largura (cm)": "inf"})]))
    assert p.peso_kg is None and "peso_invalido" in p.alertas
    assert p.largura_cm is None and "dimensao_invalida" in p.alertas
