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

    def _lucro(pr: Decimal) -> Decimal:
        return pr - custo - comissao(pr) - frete(pr) - pr * cfg.imposto_pct

    lucro = _lucro(preco)
    for _ in range(50):
        if lucro >= cfg.margem_minima_rs:
            break
        preco += 1
        lucro = _lucro(preco)
    return ResultadoPreco(
        preco=preco,
        custo=custo,
        comissao=_q(comissao(preco)),
        frete=_q(frete(preco)),
        imposto=_q(preco * cfg.imposto_pct),
        lucro=_q(lucro),
        abaixo_do_piso=lucro < cfg.margem_minima_rs,
    )
