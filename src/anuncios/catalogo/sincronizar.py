"""Sincroniza o catálogo do fornecedor com o banco e gera o relatório de importação."""
import json
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from anuncios.catalogo.importador import ler_planilha
from anuncios.db import Banco, Status, agora

_NO_ML = (Status.ativo, Status.mapeado, Status.aguardando_mapeamento, Status.publicado_pausado)


@dataclass
class RelatorioImportacao:
    novos: list[str] = field(default_factory=list)
    removidos: list[str] = field(default_factory=list)
    custo_alterado: list[tuple[str, Decimal, Decimal]] = field(default_factory=list)
    disponibilidade_alterada: list[tuple[str, bool]] = field(default_factory=list)
    ativos_afetados: list[str] = field(default_factory=list)  # ativos ou pausados já no ML
    total_alertas: int = 0


def sincronizar(banco: Banco, caminho: Path) -> RelatorioImportacao:
    produtos = ler_planilha(caminho)  # antes de tocar no banco: planilha inválida não altera nada
    rel = RelatorioImportacao(total_alertas=sum(len(p.alertas) for p in produtos))
    novos_skus = {p.sku for p in produtos}
    with banco.transacao():
        anteriores = {p.sku: p for p in banco.produtos()}
        for p in produtos:
            antigo = anteriores.get(p.sku)
            if antigo is None:
                rel.novos.append(p.sku)
            else:
                if antigo.custo != p.custo:
                    rel.custo_alterado.append((p.sku, antigo.custo, p.custo))
                if antigo.disponivel != p.disponivel:
                    rel.disponibilidade_alterada.append((p.sku, p.disponivel))
            banco.upsert_produto(p)
        for sku in sorted(set(anteriores) - novos_skus):
            banco.marcar_removido(sku)
            rel.removidos.append(sku)
        afetados = set(rel.removidos) | {s for s, _, _ in rel.custo_alterado} \
            | {s for s, disp in rel.disponibilidade_alterada if not disp}
        # tudo que já existe no ML: ativo ou ainda pausado a caminho da ativação
        ativos = {a.sku for s in _NO_ML for a in banco.anuncios(s)}
        rel.ativos_afetados = sorted(afetados & ativos)
        banco._con.execute(
            "INSERT INTO importacoes (arquivo, em, resumo_json) VALUES (?, ?, ?)",
            (str(caminho), agora(), json.dumps({
                "novos": len(rel.novos), "removidos": len(rel.removidos),
                "custo_alterado": len(rel.custo_alterado),
                "disponibilidade_alterada": len(rel.disponibilidade_alterada),
                "ativos_afetados": rel.ativos_afetados, "total_alertas": rel.total_alertas,
            })))
    return rel
