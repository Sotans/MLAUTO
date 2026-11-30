from decimal import Decimal

import pytest

from anuncios.config import ConfigPreco
from anuncios.preco import _terminar_em_90, calcular_preco

CFG = ConfigPreco(margem_alvo_pct=Decimal("0.30"), margem_minima_rs=Decimal("10"),
                  imposto_pct=Decimal("0.06"), listing_type_id="gold_special")
com = lambda p: (p * Decimal("0.12")).quantize(Decimal("0.01"))
fre = lambda p: Decimal("20") if p >= 79 else Decimal("0")


def test_preco_com_frete_gratis():
    r = calcular_preco(Decimal("50"), CFG, com, fre)
    assert r.preco == Decimal("103.90") and r.frete == Decimal("20")
    assert r.lucro >= Decimal("15") and not r.abaixo_do_piso


def test_produto_barato_usa_margem_minima():
    r = calcular_preco(Decimal("5"), CFG, com, fre)
    assert r.lucro >= Decimal("10") and str(r.preco).endswith(".90")


@pytest.mark.parametrize("custo", [Decimal(c) for c in ("1.5", "29.99", "60", "61.5", "389.99", "4449.99")])
def test_nunca_abaixo_do_piso(custo):
    r = calcular_preco(custo, CFG, com, fre)
    assert r.lucro >= CFG.margem_minima_rs and not r.abaixo_do_piso
    assert str(r.preco).endswith(".90")


@pytest.mark.parametrize("entrada,esperado", [
    ("103.66", "103.90"), ("104.95", "105.90"), ("103.90", "103.90"),
    ("103.91", "104.90"), ("100", "100.90"), ("0.50", "0.90"),
])
def test_arredondamento_90(entrada, esperado):
    assert _terminar_em_90(Decimal(entrada)) == Decimal(esperado)


@pytest.mark.parametrize("custo", [Decimal("0"), Decimal("-1")])
def test_custo_invalido(custo):
    with pytest.raises(ValueError, match="custo inválido"):
        calcular_preco(custo, CFG, com, fre)


def test_excecao_do_callable_propaga():
    def boom(p):
        raise RuntimeError("api fora")
    with pytest.raises(RuntimeError):
        calcular_preco(Decimal("50"), CFG, boom, fre)


def test_abaixo_do_piso_quando_inalcancavel():
    cfg = ConfigPreco(margem_alvo_pct=Decimal("0.30"), margem_minima_rs=Decimal("10"),
                      imposto_pct=Decimal("0.06"))
    r = calcular_preco(Decimal("50"), cfg, lambda p: p, fre)  # comissão 100%
    assert r.abaixo_do_piso and r.lucro < cfg.margem_minima_rs


@pytest.mark.parametrize("custo", [Decimal(c) for c in
                                   ("1.5", "7.77", "29.99", "33.33", "61.5", "123.45", "389.99", "999.99")])
def test_lucro_igual_soma_das_partes_exibidas(custo):
    cfg = ConfigPreco(margem_alvo_pct=Decimal("0.30"), margem_minima_rs=Decimal("10"),
                      imposto_pct=Decimal("0.065"))
    r = calcular_preco(custo, cfg, lambda p: p * Decimal("0.1175"), fre)
    assert r.lucro == r.preco - r.custo - r.comissao - r.frete - r.imposto
    assert r.lucro >= cfg.margem_minima_rs and not r.abaixo_do_piso


def test_abaixo_do_piso_frete_cresce_com_preco():
    # frete 85% do preço + comissão 12% + imposto 6%: margem por real vendido é negativa
    r = calcular_preco(Decimal("50"), CFG, com, lambda p: p * Decimal("0.85"))
    assert r.abaixo_do_piso and r.lucro < CFG.margem_minima_rs
    assert r.lucro == r.preco - r.custo - r.comissao - r.frete - r.imposto
