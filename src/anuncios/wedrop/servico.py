"""Coleta em lote na WeDrop: baixa só o que falta (fotos e/ou texto) e guarda no banco."""
from typing import Callable

from anuncios.imagens import skus_sem_fotos
from anuncios.wedrop.coletor import LoginRecusado

Progresso = Callable[[int, int, str], None]


def _pendencias(deps, skus: list[str]) -> list[tuple[str, bool]]:
    """(sku, precisa_fotos) para cada SKU que ainda não tem fotos ou conteúdo."""
    sem_fotos = set(skus_sem_fotos(deps.cfg.caminhos.imagens, skus))
    saida = []
    for sku in skus:
        precisa_fotos = sku in sem_fotos
        if precisa_fotos or deps.banco.conteudo(sku) is None:
            saida.append((sku, precisa_fotos))
    return saida


def coletar_lote(skus: list[str], deps, progresso: Progresso | None = None) -> list[tuple[str, str | None]]:
    """Coleta cada SKU pendente; devolve (sku, erro ou None). Login recusado interrompe e propaga."""
    pendentes = _pendencias(deps, skus)
    resultado: list[tuple[str, str | None]] = []
    if not pendentes:
        return resultado
    with deps.coletor() as coletor:
        for i, (sku, precisa_fotos) in enumerate(pendentes, 1):
            if progresso:
                progresso(i, len(pendentes), sku)
            try:
                c = coletor.coletar(sku, baixar_fotos=precisa_fotos)
            except LoginRecusado:
                raise
            except Exception as e:  # noqa: BLE001 - um produto com problema não para o lote
                resultado.append((sku, str(e) or type(e).__name__))
                continue
            deps.banco.salvar_conteudo(c)
            resultado.append((sku, None))
    return resultado
