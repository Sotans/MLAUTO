from decimal import Decimal

import pytest

from anuncios.catalogo.importador import ler_planilha
from anuncios.db import Anuncio, Banco, Status


def test_roundtrip_produto_igual(banco, planilha):
    for p in ler_planilha(planilha):
        banco.upsert_produto(p)
        assert banco.produto(p.sku) == p
        assert isinstance(banco.produto(p.sku).custo, Decimal)


def test_produto_inexistente(banco):
    assert banco.produto("NADA") is None


def test_upsert_atualiza_e_reativa(banco, planilha):
    p = ler_planilha(planilha)[0]
    banco.upsert_produto(p)
    banco.marcar_removido(p.sku)
    assert p.sku not in banco.skus_ativos()
    p.custo = Decimal("1.23")
    banco.upsert_produto(p)
    assert p.sku in banco.skus_ativos()
    assert banco.produto(p.sku).custo == Decimal("1.23")


def test_produtos_somente_disponiveis_e_sem_removidos(banco, planilha):
    for p in ler_planilha(planilha):
        banco.upsert_produto(p)
    banco.marcar_removido("LEVE")
    todos = {p.sku for p in banco.produtos()}
    assert "LEVE" not in todos and "INDISP" in todos
    assert "INDISP" not in {p.sku for p in banco.produtos(somente_disponiveis=True)}


def test_eans_duplicados(banco, planilha_ean_dup):
    for p in ler_planilha(planilha_ean_dup):
        banco.upsert_produto(p)
    assert banco.eans_duplicados() == {"7891111111116"}
    banco.marcar_removido("A1")
    banco.marcar_removido("B1")
    assert banco.eans_duplicados() == set()


def test_criar_anuncio_e_unicidade(banco):
    aid = banco.criar_anuncio("FRIG")
    a = banco.anuncio(aid)
    assert isinstance(a, Anuncio)
    assert (a.sku, a.status, a.rascunho, a.ml_item_id, a.erro) == ("FRIG", Status.em_analise, None, None, None)
    with pytest.raises(Exception):
        banco.criar_anuncio("FRIG")


def test_mudar_status_registra_evento(banco):
    aid = banco.criar_anuncio("FRIG")
    banco.mudar_status(aid, Status.rascunho, "gerado", rascunho_json='{"titulo": "x"}')
    a = banco.anuncio(aid)
    assert a.status == Status.rascunho and a.rascunho == {"titulo": "x"}
    ev = banco._con.execute("SELECT anuncio_id, de_status, para_status, detalhe, em FROM eventos").fetchall()
    assert len(ev) == 1
    assert tuple(ev[0])[:4] == (aid, "em_analise", "rascunho", "gerado")
    assert ev[0]["em"].endswith("+00:00")


def test_mudar_status_campo_invalido(banco):
    aid = banco.criar_anuncio("FRIG")
    with pytest.raises(ValueError):
        banco.mudar_status(aid, Status.erro_publicacao, status="x")


def test_listar_anuncios_por_status(banco):
    a, b = banco.criar_anuncio("A"), banco.criar_anuncio("B")
    banco.mudar_status(b, Status.ativo, ml_item_id="MLB1")
    assert [x.id for x in banco.anuncios()] == [a, b]
    assert [x.sku for x in banco.anuncios(Status.ativo)] == ["B"]
    assert banco.anuncio(b).ml_item_id == "MLB1"


def test_persiste_entre_conexoes(tmp_path, planilha):
    caminho = tmp_path / "x.db"
    b = Banco(caminho)
    p = ler_planilha(planilha)[0]
    b.upsert_produto(p)
    b.fechar()
    b2 = Banco(caminho)
    try:
        assert b2.produto(p.sku) == p
    finally:
        b2.fechar()


def test_produto_removido(banco, planilha):
    p = ler_planilha(planilha)[0]
    assert banco.produto_removido(p.sku) is True  # inexistente conta como removido
    banco.upsert_produto(p)
    assert banco.produto_removido(p.sku) is False
    banco.marcar_removido(p.sku)
    assert banco.produto_removido(p.sku) is True
    banco.upsert_produto(p)
    assert banco.produto_removido(p.sku) is False


def test_eventos_recentes_do_mais_novo_ao_mais_antigo(banco):
    from anuncios.db import Status
    aid = banco.criar_anuncio("S1")
    banco.mudar_status(aid, Status.rascunho, "um")
    banco.mudar_status(aid, Status.aprovado, "dois")
    ev = banco.eventos_recentes(limite=1)
    assert len(ev) == 1 and ev[0]["detalhe"] == "dois" and ev[0]["sku"] == "S1"
    assert [e["detalhe"] for e in banco.eventos_recentes()] == ["dois", "um"]
