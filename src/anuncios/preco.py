"""Cálculo de preço de venda com piso de margem."""
from collections.abc import Callable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from anuncios.config import ConfigPreco

_CENT = Decimal("0.01")
_NOVENTA = Decimal("0.90")


@dataclass
class ResultadoPreco:
    preco: Decimal
    custo: Decimal
    comissao: Decimal
    frete: Decimal
    imposto: Decimal
    lucro: Decimal
    abaixo_do_piso: bool


def _q(v: Decimal) -> Decimal:
    return v.quantize(_CENT, rounding=ROUND_HALF_UP)


def _terminar_em_90(p: Decimal) -> Decimal:
    """Arredonda para cima até o próximo valor terminado em ,90 (X.90 fica)."""
    p = _q(p)
    base = p.to_integral_value(rounding="ROUND_FLOOR")
    alvo = base + _NOVENTA
    if p > alvo:
        alvo += 1
    return alvo


def _partes(pr: Decimal, custo: Decimal, cfg: ConfigPreco, comissao, frete):
    c, f, i = _q(comissao(pr)), _q(frete(pr)), _q(pr * cfg.imposto_pct)
    return c, f, i, pr - custo - c - f - i


def avaliar_preco(
    preco: Decimal,
    custo: Decimal,
    cfg: ConfigPreco,
    comissao: Callable[[Decimal], Decimal],
    frete: Callable[[Decimal], Decimal],
) -> ResultadoPreco:
    """Decompõe um preço já definido (sem ajustá-lo) e confere o piso de margem."""
    zero = Decimal("0")
    if custo <= 0 or preco <= 0:
        return ResultadoPreco(zero, zero, zero, zero, zero, zero, True)
    c, f, i, lucro = _partes(preco, custo, cfg, comissao, frete)
    return ResultadoPreco(preco, custo, c, f, i, lucro, lucro < cfg.margem_minima_rs)


def calcular_preco(
    custo: Decimal,
    cfg: ConfigPreco,
    comissao: Callable[[Decimal], Decimal],
    frete: Callable[[Decimal], Decimal],
) -> ResultadoPreco:
    if custo <= 0:
        raise ValueError("custo inválido")
    alvo = max(custo * cfg.margem_alvo_pct, cfg.margem_minima_rs)
    p = custo + alvo
    for _ in range(30):
        novo = (custo + alvo + comissao(p) + frete(p)) / (1 - cfg.imposto_pct)
        if abs(novo - p) < _CENT:
            p = novo
            break
        p = novo
    preco = _terminar_em_90(p)

    c, f, i, lucro = _partes(preco, custo, cfg, comissao, frete)
    for _ in range(50):
        if lucro >= cfg.margem_minima_rs:
            break
        preco += 1
        c, f, i, lucro = _partes(preco, custo, cfg, comissao, frete)
    return ResultadoPreco(
        preco=preco,
        custo=custo,
        comissao=c,
        frete=f,
        imposto=i,
        lucro=lucro,
        abaixo_do_piso=lucro < cfg.margem_minima_rs,
    )
