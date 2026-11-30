from decimal import Decimal

import pytest

from anuncios.catalogo.modelos import PlanilhaInvalida
from anuncios.catalogo.sincronizar import sincronizar
from anuncios.db import Status
from tests.conftest import SKUS_FIXTURE


def test_primeira_importacao_tudo_novo(banco, planilha):
    r = sincronizar(banco, planilha)
    assert sorted(r.novos) == sorted(SKUS_FIXTURE) and r.removidos == []


def test_reimportar_mesmo_arquivo_nao_muda_nada(banco, planilha):
    sincronizar(banco, planilha)
    r = sincronizar(banco, planilha)
    assert (r.novos, r.removidos, r.custo_alterado, r.disponibilidade_alterada) == ([], [], [], [])
    assert len(banco.produtos()) == len(SKUS_FIXTURE)


def test_mudancas_detectadas(banco, planilha, planilha_v2):
    sincronizar(banco, planilha)
    r = sincronizar(banco, planilha_v2)
    assert r.removidos == ["LEVE"]
    assert r.custo_alterado == [("FRIG", Decimal("87.99"), Decimal("99.90"))]
    assert "LEVE" not in banco.skus_ativos()


def test_disponibilidade_alterada(banco, planilha, construir_planilha):
    from tests.conftest import linhas_fixture
    sincronizar(banco, planilha)
    linhas = linhas_fixture()
    for l in linhas:
        if l["SKU"] == "INDISP":
            l["Disponibilidade"] = "Disponível"
    r = sincronizar(banco, construir_planilha(linhas, nome="v3.xlsx"))
    assert r.disponibilidade_alterada == [("INDISP", True)]


def test_ativo_afetado(banco, planilha, planilha_v2):
    sincronizar(banco, planilha)
    aid = banco.criar_anuncio("FRIG")
    banco.mudar_status(aid, Status.ativo)
    assert sincronizar(banco, planilha_v2).ativos_afetados == ["FRIG"]


def test_ativo_removido_e_nao_ativo_ignorado(banco, planilha, planilha_v2):
    sincronizar(banco, planilha)
    banco.mudar_status(banco.criar_anuncio("LEVE"), Status.ativo)
    banco.criar_anuncio("FRIG")  # em_analise: não conta
    assert sincronizar(banco, planilha_v2).ativos_afetados == ["LEVE"]


def test_produto_removido_que_volta_e_novo(banco, planilha, planilha_v2):
    sincronizar(banco, planilha)
    sincronizar(banco, planilha_v2)
    assert sincronizar(banco, planilha).novos == ["LEVE"]
    assert "LEVE" in banco.skus_ativos()


def test_total_alertas(banco, planilha):
    r = sincronizar(banco, planilha)
    assert r.total_alertas == sum(len(p.alertas) for p in banco.produtos()) > 0


def test_registra_importacao(banco, planilha):
    sincronizar(banco, planilha)
    linhas = banco._con.execute("SELECT arquivo, resumo_json FROM importacoes").fetchall()
    assert len(linhas) == 1 and str(planilha) == linhas[0]["arquivo"]


def test_planilha_invalida_nao_altera_banco(banco, planilha, planilha_sem_coluna):
    sincronizar(banco, planilha)
    with pytest.raises(PlanilhaInvalida):
        sincronizar(banco, planilha_sem_coluna)
    assert len(banco.produtos()) == len(SKUS_FIXTURE)


def test_erro_no_meio_faz_rollback(banco, planilha, planilha_v2, monkeypatch):
    sincronizar(banco, planilha)
    original = banco.marcar_removido

    def falha(sku):
        original(sku)
        raise RuntimeError("boom")

    monkeypatch.setattr(banco, "marcar_removido", falha)
    with pytest.raises(RuntimeError):
        sincronizar(banco, planilha_v2)
    assert "LEVE" in banco.skus_ativos()
    assert banco.produto("FRIG").custo == Decimal("87.99")


@pytest.mark.parametrize("status", [Status.publicado_pausado, Status.aguardando_mapeamento,
                                    Status.mapeado])
def test_anuncio_no_ml_ainda_nao_ativo_conta_como_afetado(banco, planilha, planilha_v2, status):
    sincronizar(banco, planilha)
    banco.mudar_status(banco.criar_anuncio("FRIG"), status)
    banco.mudar_status(banco.criar_anuncio("LEVE"), Status.aprovado)  # ainda não está no ML
    assert sincronizar(banco, planilha_v2).ativos_afetados == ["FRIG"]
