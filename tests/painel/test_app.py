from decimal import Decimal
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from anuncios.agentes.esquemas import AtributoValor, Rascunho
from anuncios.agentes.gerador import Dependencias
from anuncios.catalogo.modelos import ProdutoCatalogo
from anuncios.config import Config
from anuncios.db import Status
from anuncios.painel.servicos import LLMDemo, MLFalso

APP = str(Path(__file__).parents[2] / "src" / "anuncios" / "painel" / "app.py")


def produto(sku="S1", **kw):
    base = dict(sku=sku, sku_base=sku, nome="Tenda de Camping", marca="Acme",
                categoria_fornecedor="Camping", fornecedor="Forn A", uf="SP", disponivel=True,
                custo=Decimal("50"), ean="7891234567895", ncm=None, peso_kg=1.25,
                largura_cm=10.0, altura_cm=20.0, comprimento_cm=30.0,
                imagem_url="https://x.com/i.jpg", alertas=[])
    base.update(kw)
    return ProdutoCatalogo(**base)


def rascunho(sku="S1"):
    return Rascunho(
        sku=sku, category_id="MLB1", titulo="Tenda de Camping 4 Pessoas", descricao="Tenda resistente.",
        atributos=[AtributoValor(id="BRAND", value_name="Acme")],
        preco={"preco": "199.90", "custo": "50", "comissao": "0", "frete": "0", "imposto": "0",
               "lucro": "0", "abaixo_do_piso": False},
        imagens=["https://x.com/i.jpg"], listing_type_id="gold_special", problemas=[], custo_llm_usd=0.0)


@pytest.fixture
def deps(banco, tmp_path):
    cfg = Config.model_validate({"caminhos": {
        "banco": str(tmp_path / "b.db"), "entrada": str(tmp_path / "entrada"),
        "imagens": str(tmp_path / "entrada" / "imagens")}, "tamanho_lote": 2})
    (tmp_path / "entrada").mkdir()
    return Dependencias(banco, MLFalso(), LLMDemo(), cfg)


def abrir(deps):
    at = AppTest.from_file(APP, default_timeout=30)
    at.session_state["deps"] = deps
    return at.run()


def aguardando(deps, sku="S1"):
    deps.banco.upsert_produto(produto(sku))
    aid = deps.banco.criar_anuncio(sku)
    deps.banco.mudar_status(aid, Status.rascunho, rascunho_json=rascunho(sku).model_dump_json())
    deps.banco.mudar_status(aid, Status.aguardando_mapeamento, ml_item_id="MLB999")
    return aid


def test_app_abre_sem_erros(deps):
    at = abrir(deps)
    assert not at.exception
    assert [t.label for t in at.tabs] == [
        "Catálogo", "Fotos pendentes", "Aprovação", "Mapeamento", "Status"]


def test_aba_mapeamento_lista_aguardando(deps):
    aguardando(deps)
    at = abrir(deps)
    assert not at.exception
    textos = [c.value for c in at.code]
    assert "S1" in textos
    assert any("MLB999" in m.value for m in at.markdown)
    assert any(b.label == "Mapeado" for b in at.button)


def test_clicar_mapeado_chama_marcar_mapeado(deps):
    aid = aguardando(deps)
    at = abrir(deps)
    next(b for b in at.button if b.label == "Mapeado").click()
    at.run()
    assert not at.exception
    assert deps.banco.anuncio(aid).status == Status.ativo
    assert ("mudar_status_item", "MLB999", "active") in deps.ml.chamadas


def test_analisar_respeita_lote_e_continua_apos_erro(deps):
    for s in ("A", "B", "C"):
        deps.banco.upsert_produto(produto(s))
    deps.banco.upsert_produto(produto("RUIM", nome="falha"))
    deps.ml.falhar_categoria_para = {"falha"}
    at = abrir(deps)
    at.multiselect(key="selecao").set_value(["RUIM", "A", "B"]).run()  # lote = 2 -> RUIM, A
    next(b for b in at.button if b.label == "Analisar").click()
    at.run()
    assert not at.exception
    assert any("RUIM" in e.value for e in at.error)
    assert deps.banco.anuncios(Status.rascunho)[0].sku == "A"
    assert {a.sku for a in deps.banco.anuncios()} == {"RUIM", "A"}


def test_aprovar_com_edicao(deps):
    deps.banco.upsert_produto(produto())
    aid = deps.banco.criar_anuncio("S1")
    deps.banco.mudar_status(aid, Status.rascunho, rascunho_json=rascunho().model_dump_json())
    at = abrir(deps)
    at.text_input(key=f"titulo_{aid}").set_value("Tenda Nova 4 Pessoas")
    at.number_input(key=f"preco_{aid}").set_value(210.0)
    next(b for b in at.button if b.label == "Aprovar").click()
    at.run()
    assert not at.exception
    a = deps.banco.anuncio(aid)
    assert a.status == Status.aprovado
    assert a.rascunho["titulo"] == "Tenda Nova 4 Pessoas"
    assert a.rascunho["preco"]["preco"] == "210.00"


def test_transicao_invalida_vira_warning(deps, monkeypatch):
    from anuncios import fluxo

    def recusa(*a, **kw):
        raise fluxo.TransicaoInvalida("Não é possível marcar como mapeado anúncio em 'ativo'")
    monkeypatch.setattr(fluxo, "marcar_mapeado", recusa)
    aguardando(deps)
    at = abrir(deps)
    next(b for b in at.button if b.label == "Mapeado").click()
    at.run()
    assert not at.exception
    assert any("Não é possível marcar" in w.value for w in at.warning)


def test_status_mostra_contagem(deps):
    aguardando(deps)
    at = abrir(deps)
    assert not at.exception
    assert any(m.label == "aguardando_mapeamento" and m.value == "1" for m in at.metric)


def test_aprovar_liberando_bloqueio_do_revisor(deps):
    from anuncios.agentes.esquemas import Problema
    deps.banco.upsert_produto(produto())
    aid = deps.banco.criar_anuncio("S1")
    r = rascunho().model_copy(update={"problemas": [
        Problema(campo="titulo", mensagem="licenciado?", severidade="bloqueia", origem="revisor")]})
    deps.banco.mudar_status(aid, Status.rascunho, rascunho_json=r.model_dump_json())
    at = abrir(deps)
    next(b for b in at.button if b.label == "Aprovar").click()
    at.run()
    assert deps.banco.anuncio(aid).status == Status.rascunho
    assert any("licenciado?" in w.value for w in at.warning)
    at.checkbox(key=f"liberar_{aid}").check()
    next(b for b in at.button if b.label == "Aprovar").click()
    at.run()
    assert not at.exception
    assert deps.banco.anuncio(aid).status == Status.aprovado


def erro_publicacao(deps, sku="S1", item=None):
    deps.banco.upsert_produto(produto(sku))
    aid = deps.banco.criar_anuncio(sku)
    deps.banco.mudar_status(aid, Status.rascunho, rascunho_json=rascunho(sku).model_dump_json())
    deps.banco.mudar_status(aid, Status.erro_publicacao, erro="MLErro: falhou",
                            **({"ml_item_id": item} if item else {}))
    return aid


def test_erro_publicacao_sem_item_volta_para_rascunho(deps):
    aid = erro_publicacao(deps)
    at = abrir(deps)
    assert not any(b.label == "Descartar item no ML" for b in at.button)
    next(b for b in at.button if b.label == "Voltar para rascunho").click()
    at.run()
    assert not at.exception
    assert deps.banco.anuncio(aid).status == Status.rascunho


def test_erro_publicacao_com_item_descarta_e_avisa(deps):
    aid = erro_publicacao(deps, item="MLB-DEMO-0009")
    deps.ml.itens["MLB-DEMO-0009"] = "paused"
    at = abrir(deps)
    assert any("O item pode estar ativo no ML" in w.value for w in at.warning)
    assert not any(b.label == "Voltar para rascunho" for b in at.button)
    next(b for b in at.button if b.label == "Descartar item no ML").click()
    at.run()
    assert not at.exception
    a = deps.banco.anuncio(aid)
    assert a.status == Status.rascunho and a.ml_item_id is None
    assert deps.ml.itens["MLB-DEMO-0009"] == "closed"


def test_reabrir_rejeitado_no_painel(deps):
    deps.banco.upsert_produto(produto())
    aid = deps.banco.criar_anuncio("S1")
    deps.banco.mudar_status(aid, Status.rascunho, rascunho_json=rascunho().model_dump_json())
    deps.banco.mudar_status(aid, Status.rejeitado, erro="foto ruim")
    at = abrir(deps)
    next(b for b in at.button if b.label == "Reabrir").click()
    at.run()
    assert not at.exception
    assert deps.banco.anuncio(aid).status == Status.em_analise


def test_mlfalso_demo_ignora_item_fechado():
    ml = MLFalso()
    item = ml.criar_item({"attributes": [{"id": "SELLER_SKU", "value_name": "S1"}]})["id"]
    assert ml.buscar_item_por_sku("S1") == item
    ml.mudar_status_item(item, "closed")
    assert ml.buscar_item_por_sku("S1") is None


def test_variaveis_ausentes_erro_claro(tmp_path, monkeypatch):
    import shutil

    from anuncios.painel import servicos
    shutil.copy(Path(__file__).parents[2] / "config.toml", tmp_path / "config.toml")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(servicos, "load_dotenv", lambda *a, **k: None)
    monkeypatch.delenv("ANUNCIOS_DEMO", raising=False)
    for v in ("ML_CLIENT_SECRET", "ML_REDIRECT_URI", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("ML_CLIENT_ID", "x")
    monkeypatch.setenv("ML_REDIRECT_URI", "")
    with pytest.raises(servicos.ConfiguracaoAusente) as e:
        servicos.montar_dependencias()
    msg = str(e.value)
    assert "ML_CLIENT_SECRET" in msg and "ML_REDIRECT_URI" in msg and "ANTHROPIC_API_KEY" in msg
    assert "ML_CLIENT_ID" not in msg and ".env" in msg


def test_app_mostra_erro_de_configuracao(monkeypatch):
    from anuncios.painel import servicos

    def falha():
        raise servicos.ConfiguracaoAusente("Faltam variáveis no arquivo .env: ML_CLIENT_ID")
    monkeypatch.setattr(servicos, "montar_dependencias", falha)
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    assert any("ML_CLIENT_ID" in e.value for e in at.error)
    assert not at.tabs
