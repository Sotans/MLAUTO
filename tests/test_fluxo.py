from decimal import Decimal

import pytest

from anuncios.agentes.esquemas import AtributoValor, Problema, Rascunho
from anuncios.agentes.gerador import Dependencias
from anuncios.catalogo.modelos import ProdutoCatalogo
from anuncios.config import Config
from anuncios.db import Status
from anuncios.fluxo import (
    TransicaoInvalida, aprovar, ativar, descartar_item, marcar_mapeado, montar_payload, publicar,
    MARCA_CRIACAO, reabrir, rejeitar, voltar_para_rascunho)
from anuncios.ml.cliente import MLErro


def produto(**kw):
    base = dict(sku="S1", sku_base="S1", nome="Tenda de Camping", marca="Acme",
                categoria_fornecedor="c", fornecedor="f", uf="SP", disponivel=True,
                custo=Decimal("50"), ean="7891234567895", ncm=None, peso_kg=1.25,
                largura_cm=10.0, altura_cm=20.0, comprimento_cm=30.0,
                imagem_url="https://x.com/i.jpg", alertas=[])
    base.update(kw)
    return ProdutoCatalogo(**base)


def rascunho(**kw):
    base = dict(sku="S1", category_id="MLB1", titulo="Tenda de Camping 4 Pessoas",
                descricao="Tenda resistente.", atributos=[AtributoValor(id="BRAND", value_name="Acme")],
                preco={"preco": "199.9", "custo": "50", "abaixo_do_piso": False},
                imagens=["/tmp/foto1.jpg", "https://x.com/i2.jpg"], listing_type_id="gold_special",
                problemas=[], custo_llm_usd=0.0)
    base.update(kw)
    return Rascunho(**base)


class MLFalso:
    def __init__(self, status_criado="paused", falha_descricao=0, erro_criar=None,
                 achado_por_sku=None, status_atual="paused"):
        self.chamadas = []
        self.status_criado = status_criado
        self.falha_descricao = falha_descricao
        self.erro_criar = erro_criar
        self.achado_por_sku = achado_por_sku
        self.status_atual = status_atual
        self.payloads = []

    def atributos_obrigatorios(self, cat):
        self.chamadas.append("obrigatorios")
        return ["BRAND"]

    def comissao(self, preco, cat, lt):
        return (preco * Decimal("0.12")).quantize(Decimal("0.01"))

    def custo_frete(self, preco, peso_g, dims, lt):
        return Decimal("20")

    def subir_imagem(self, caminho):
        self.chamadas.append(("subir_imagem", str(caminho)))
        return "PIC1"

    def criar_item(self, payload):
        self.chamadas.append("criar_item")
        self.payloads.append(payload)
        if self.erro_criar:
            raise self.erro_criar
        self.status_atual = self.status_criado
        return {"id": "MLB123", "status": self.status_criado}

    def definir_descricao(self, item_id, texto):
        self.chamadas.append(("descricao", item_id))
        if self.falha_descricao:
            self.falha_descricao -= 1
            raise MLErro(500, "falhou")

    def mudar_status_item(self, item_id, status):
        self.chamadas.append(("mudar_status_item", item_id, status))
        self.status_atual = status

    def status_item(self, item_id):
        self.chamadas.append("status_item")
        return self.status_atual

    def buscar_item_por_sku(self, sku):
        self.chamadas.append(("buscar_sku", sku))
        return self.achado_por_sku


def montar(banco, ml, status=Status.rascunho, prod=None, r=None):
    banco.upsert_produto(prod or produto())
    aid = banco.criar_anuncio("S1")
    if r is not None or status != Status.em_analise:
        banco.mudar_status(aid, Status.rascunho, rascunho_json=(r or rascunho()).model_dump_json())
    deps = Dependencias(banco, ml, None, Config())
    return aid, deps


def aprovado(banco, ml, **kw):
    aid, deps = montar(banco, ml, **kw)
    banco.mudar_status(aid, Status.aprovado)
    return aid, deps


# ---- aprovar / rejeitar

def test_aprovar_com_bloqueio_recusa(banco):
    aid, deps = montar(banco, MLFalso(), r=rascunho(titulo=""))
    with pytest.raises(TransicaoInvalida, match="Título vazio"):
        aprovar(aid, deps)
    a = banco.anuncio(aid)
    assert a.status == Status.rascunho
    assert any(p["severidade"] == "bloqueia" for p in a.rascunho["problemas"])


def test_aprovar_ok_revalida_e_guarda_problemas(banco):
    ml = MLFalso()
    # problema determinístico antigo (origem "regra") é recalculado; o velho some
    aid, deps = montar(banco, ml, r=rascunho(problemas=[
        Problema(campo="x", mensagem="velho", severidade="bloqueia", origem="regra")]))
    aprovar(aid, deps)
    a = banco.anuncio(aid)
    assert a.status == Status.aprovado
    assert all(p["mensagem"] != "velho" for p in a.rascunho["problemas"])
    assert "obrigatorios" in ml.chamadas


def test_aprovar_com_edicao_substitui_rascunho(banco):
    aid, deps = montar(banco, MLFalso(), r=rascunho(titulo=""))
    aprovar(aid, deps, rascunho_editado=rascunho(titulo="Titulo Corrigido"))
    a = banco.anuncio(aid)
    assert a.status == Status.aprovado
    assert a.rascunho["titulo"] == "Titulo Corrigido"


def test_aprovar_so_de_rascunho(banco):
    aid, deps = aprovado(banco, MLFalso())
    with pytest.raises(TransicaoInvalida):
        aprovar(aid, deps)


def test_rejeitar(banco):
    aid, deps = montar(banco, MLFalso())
    rejeitar(aid, deps, "foto ruim")
    a = banco.anuncio(aid)
    assert a.status == Status.rejeitado
    assert "foto ruim" in a.erro


def test_rejeitar_so_de_rascunho(banco):
    aid, deps = aprovado(banco, MLFalso())
    with pytest.raises(TransicaoInvalida):
        rejeitar(aid, deps, "x")


# ---- payload

def test_montar_payload():
    p = montar_payload(rascunho(), [{"id": "PIC1"}, {"source": "https://x.com/i2.jpg"}])
    assert p == {
        "title": "Tenda de Camping 4 Pessoas", "category_id": "MLB1", "price": 199.9,
        "currency_id": "BRL", "available_quantity": 1, "buying_mode": "buy_it_now",
        "condition": "new", "listing_type_id": "gold_special", "status": "paused",
        "pictures": [{"id": "PIC1"}, {"source": "https://x.com/i2.jpg"}],
        "attributes": [{"id": "BRAND", "value_name": "Acme"}],
    }
    assert isinstance(p["price"], float)


# ---- publicar

def test_publicar_cria_pausado_e_aguarda_mapeamento(banco):
    ml = MLFalso()
    aid, deps = aprovado(banco, ml)
    publicar(aid, deps)
    a = banco.anuncio(aid)
    assert a.status == Status.aguardando_mapeamento
    assert a.ml_item_id == "MLB123"
    assert ml.payloads[0]["status"] == "paused"
    assert ml.payloads[0]["pictures"] == [{"id": "PIC1"}, {"source": "https://x.com/i2.jpg"}]
    assert ("descricao", "MLB123") in ml.chamadas


def test_publicar_pausa_se_ml_criar_ativo(banco):
    ml = MLFalso(status_criado="active")
    aid, deps = aprovado(banco, ml)
    publicar(aid, deps)
    assert ("mudar_status_item", "MLB123", "paused") in ml.chamadas
    assert banco.anuncio(aid).status == Status.aguardando_mapeamento


def test_falha_na_descricao_guarda_item_e_nao_duplica(banco):
    ml = MLFalso(falha_descricao=1)
    aid, deps = aprovado(banco, ml)
    publicar(aid, deps)
    a = banco.anuncio(aid)
    assert a.status == Status.erro_publicacao
    assert a.ml_item_id == "MLB123"
    assert a.erro.startswith("MLErro: ")
    publicar(aid, deps)
    assert ml.chamadas.count("criar_item") == 1
    assert ml.chamadas.count(("buscar_sku", "S1")) == 1  # só antes de criar; o retry usa o id guardado
    assert banco.anuncio(aid).status == Status.aguardando_mapeamento


def test_publicar_exige_aprovado(banco):
    ml = MLFalso()
    aid, deps = montar(banco, ml)
    with pytest.raises(TransicaoInvalida):
        publicar(aid, deps)
    assert "criar_item" not in ml.chamadas


def test_publicar_recusa_produto_indisponivel(banco):
    ml = MLFalso()
    aid, deps = aprovado(banco, ml)
    banco.upsert_produto(produto(disponivel=False))
    with pytest.raises(TransicaoInvalida):
        publicar(aid, deps)
    banco.upsert_produto(produto())
    banco.marcar_removido("S1")
    with pytest.raises(TransicaoInvalida):
        publicar(aid, deps)
    assert "criar_item" not in ml.chamadas


@pytest.mark.parametrize("r", [
    rascunho(problemas=[Problema(campo="x", mensagem="m", severidade="bloqueia")]),
    rascunho(preco={"preco": "10", "abaixo_do_piso": True}),
])
def test_publicar_recusa_rascunho_com_bloqueio_ou_abaixo_do_piso(banco, r):
    ml = MLFalso()
    aid, deps = aprovado(banco, ml, r=r)
    with pytest.raises(TransicaoInvalida):
        publicar(aid, deps)
    assert "criar_item" not in ml.chamadas


def test_erro_apos_criar_item_sem_resposta_adota_item_existente(banco):
    ml = MLFalso(erro_criar=MLErro(503, "timeout"))
    criar = ml.criar_item

    def cria_e_falha(payload):  # o item chega a ser criado, mas a resposta se perde
        ml.achado_por_sku = "MLB777"
        return criar(payload)
    ml.criar_item = cria_e_falha
    aid, deps = aprovado(banco, ml)
    publicar(aid, deps)
    a = banco.anuncio(aid)
    assert a.status == Status.erro_publicacao
    assert a.ml_item_id == "MLB777"
    assert a.erro.startswith("MLErro: ")
    ml.erro_criar = None
    publicar(aid, deps)  # continua do item achado, sem criar outro
    assert ml.chamadas.count("criar_item") == 1
    assert banco.anuncio(aid).status == Status.aguardando_mapeamento


def test_erro_ao_criar_sem_item_achado_fica_sem_id(banco):
    ml = MLFalso(erro_criar=MLErro(400, "ruim"))
    aid, deps = aprovado(banco, ml)
    publicar(aid, deps)
    a = banco.anuncio(aid)
    assert a.status == Status.erro_publicacao and a.ml_item_id is None
    assert ("buscar_sku", "S1") in ml.chamadas


def test_retry_sem_id_adota_item_por_sku_e_pula_criar(banco):
    ml = MLFalso(achado_por_sku="MLB555")
    aid, deps = aprovado(banco, ml)
    banco.mudar_status(aid, Status.erro_publicacao, erro="MLErro: x")
    banco.mudar_status(aid, Status.erro_publicacao, MARCA_CRIACAO)  # houve tentativa de criar
    publicar(aid, deps)
    a = banco.anuncio(aid)
    assert "criar_item" not in ml.chamadas
    assert a.ml_item_id == "MLB555"
    assert a.status == Status.aguardando_mapeamento
    eventos = [e for e in banco._con.execute("SELECT para_status FROM eventos WHERE anuncio_id=?", (aid,))]
    assert "publicado_pausado" in [e["para_status"] for e in eventos]


def test_item_nao_pausado_apos_descricao_vira_erro(banco):
    ml = MLFalso(status_criado="active")
    ml.mudar_status_item = lambda *a: None  # pausa não surte efeito
    aid, deps = aprovado(banco, ml)
    publicar(aid, deps)
    a = banco.anuncio(aid)
    assert a.status == Status.erro_publicacao
    assert a.ml_item_id == "MLB123"


# ---- mapeamento / ativação

def aguardando(banco, ml, **kw):
    aid, deps = aprovado(banco, ml, **kw)
    publicar(aid, deps)
    ml.chamadas.clear()
    return aid, deps


def test_marcar_mapeado_ativa(banco):
    ml = MLFalso()
    aid, deps = aguardando(banco, ml)
    marcar_mapeado(aid, deps)
    assert ("mudar_status_item", "MLB123", "active") in ml.chamadas
    assert banco.anuncio(aid).status == Status.ativo


def test_marcar_mapeado_produto_indisponivel_nao_ativa(banco):
    ml = MLFalso()
    aid, deps = aguardando(banco, ml)
    banco.upsert_produto(produto(disponivel=False))
    marcar_mapeado(aid, deps)
    a = banco.anuncio(aid)
    assert a.status == Status.mapeado
    assert a.erro == "Produto indisponível no fornecedor — anúncio não ativado"
    assert not any(c[0] == "mudar_status_item" for c in ml.chamadas if isinstance(c, tuple))


def test_marcar_mapeado_so_de_aguardando(banco):
    aid, deps = aprovado(banco, MLFalso())
    with pytest.raises(TransicaoInvalida):
        marcar_mapeado(aid, deps)


def test_marcar_mapeado_falha_ao_ativar_fica_mapeado(banco):
    ml = MLFalso()
    aid, deps = aguardando(banco, ml)

    def falha(*a):
        raise MLErro(500, "x")
    ml.mudar_status_item = falha
    marcar_mapeado(aid, deps)
    a = banco.anuncio(aid)
    assert a.status == Status.mapeado and a.erro.startswith("MLErro: ")


def test_ativar_so_de_mapeado(banco):
    ml = MLFalso()
    aid, deps = aguardando(banco, ml)
    with pytest.raises(TransicaoInvalida):
        ativar(aid, deps)
    assert not any(c[0] == "mudar_status_item" for c in ml.chamadas if isinstance(c, tuple))


def test_ativar_depois_de_resolver_indisponibilidade(banco):
    ml = MLFalso()
    aid, deps = aguardando(banco, ml)
    banco.upsert_produto(produto(disponivel=False))
    marcar_mapeado(aid, deps)
    with pytest.raises(TransicaoInvalida):
        ativar(aid, deps)
    assert banco.anuncio(aid).status == Status.mapeado
    banco.upsert_produto(produto())
    ativar(aid, deps)
    a = banco.anuncio(aid)
    assert a.status == Status.ativo and a.erro is None


# ---- pausa sempre / recálculo de preço

def test_retry_apos_falha_ao_pausar_termina_pausado(banco):
    ml = MLFalso(status_criado="active")
    original = ml.mudar_status_item
    ml.mudar_status_item = lambda *a: (_ for _ in ()).throw(MLErro(500, "x"))
    aid, deps = aprovado(banco, ml)
    publicar(aid, deps)
    a = banco.anuncio(aid)
    assert a.status == Status.erro_publicacao and a.ml_item_id == "MLB123"
    ml.mudar_status_item = original
    publicar(aid, deps)
    assert banco.anuncio(aid).status == Status.aguardando_mapeamento
    assert ml.status_atual == "paused" and ml.chamadas.count("criar_item") == 1


def test_adotar_item_ativo_por_sku_pausa(banco):
    ml = MLFalso(achado_por_sku="MLB555", status_atual="active")
    aid, deps = aprovado(banco, ml)
    banco.mudar_status(aid, Status.erro_publicacao, erro="x")
    banco.mudar_status(aid, Status.erro_publicacao, MARCA_CRIACAO)  # houve tentativa de criar
    publicar(aid, deps)
    assert ("mudar_status_item", "MLB555", "paused") in ml.chamadas
    assert banco.anuncio(aid).status == Status.aguardando_mapeamento


def test_retry_com_item_ativo_apos_descricao_pausa(banco):
    ml = MLFalso(falha_descricao=1)
    aid, deps = aprovado(banco, ml)
    publicar(aid, deps)
    ml.status_atual = "active"  # alguém ativou manualmente
    publicar(aid, deps)
    assert ml.status_atual == "paused"
    assert banco.anuncio(aid).status == Status.aguardando_mapeamento


def test_aprovar_preco_editado_abaixo_do_piso_recusa(banco):
    aid, deps = montar(banco, MLFalso())
    with pytest.raises(TransicaoInvalida, match="piso"):
        aprovar(aid, deps, rascunho_editado=rascunho(
            preco={"preco": "60.00", "abaixo_do_piso": False}))
    assert banco.anuncio(aid).status == Status.rascunho


def test_aprovar_recalcula_preco_com_custo_atual(banco):
    aid, deps = montar(banco, MLFalso())
    banco.upsert_produto(produto(custo=Decimal("190")))  # custo subiu depois do rascunho
    with pytest.raises(TransicaoInvalida, match="piso"):
        aprovar(aid, deps)


def test_aprovar_guarda_preco_recalculado(banco):
    aid, deps = montar(banco, MLFalso())
    aprovar(aid, deps)
    p = banco.anuncio(aid).rascunho["preco"]
    assert p["abaixo_do_piso"] is False and p["custo"] == "50" and p["frete"] == "20.00"


def test_aprovar_reaplica_atributos_do_catalogo(banco):
    aid, deps = montar(banco, MLFalso())
    aprovar(aid, deps, rascunho_editado=rascunho(atributos=[AtributoValor(id="BRAND", value_name="Outra")]))
    attrs = {x["id"]: x["value_name"] for x in banco.anuncio(aid).rascunho["atributos"]}
    assert attrs["SELLER_SKU"] == "S1" and attrs["GTIN"] == "7891234567895" and attrs["BRAND"] == "Acme"


def test_aprovar_sem_medidas_bloqueia(banco):
    aid, deps = montar(banco, MLFalso(), prod=produto(peso_kg=None))
    with pytest.raises(TransicaoInvalida, match="frete"):
        aprovar(aid, deps)


def test_marcar_mapeado_produto_removido_nao_ativa(banco):
    ml = MLFalso()
    aid, deps = aguardando(banco, ml)
    banco.marcar_removido("S1")
    marcar_mapeado(aid, deps)
    a = banco.anuncio(aid)
    assert a.status == Status.mapeado and a.erro.startswith("Produto indisponível")


# ---- margem e alertas conferidos de novo com o catálogo atual (C1, I2, I6, menor 7)

def test_integracao_custo_sobe_depois_de_aprovar_recusa_publicar(banco, construir_planilha):
    from anuncios.catalogo.sincronizar import sincronizar
    from tests.conftest import linha
    sincronizar(banco, construir_planilha([linha(SKU="S1", **{"Preço": "50"})], nome="v1.xlsx"))
    aid = banco.criar_anuncio("S1")
    banco.mudar_status(aid, Status.rascunho,
                       rascunho_json=rascunho(preco={"preco": "99.90"}).model_dump_json())
    ml = MLFalso()
    deps = Dependencias(banco, ml, None, Config())
    aprovar(aid, deps)
    assert banco.anuncio(aid).status == Status.aprovado
    sincronizar(banco, construir_planilha([linha(SKU="S1", **{"Preço": "95"})], nome="v2.xlsx"))
    with pytest.raises(TransicaoInvalida, match="piso"):
        publicar(aid, deps)
    a = banco.anuncio(aid)
    assert a.status == Status.rascunho and a.ml_item_id is None and "piso" in a.erro
    assert "criar_item" not in ml.chamadas


@pytest.mark.parametrize("alerta", ["sku_duplicado", "custo_invalido", "ean_duplicado"])
def test_publicar_recusa_alerta_surgido_depois_de_aprovar(banco, alerta):
    ml = MLFalso()
    aid, deps = aprovado(banco, ml)
    banco.upsert_produto(produto(alertas=[alerta]))
    with pytest.raises(TransicaoInvalida):
        publicar(aid, deps)
    assert banco.anuncio(aid).status == Status.rascunho
    assert "criar_item" not in ml.chamadas


def test_publicar_com_item_existente_e_margem_ruim_fica_em_erro_pausado(banco):
    ml = MLFalso(falha_descricao=1)
    aid, deps = aprovado(banco, ml)
    publicar(aid, deps)
    assert banco.anuncio(aid).status == Status.erro_publicacao
    banco.upsert_produto(produto(custo=Decimal("190")))
    ml.status_atual = "active"
    with pytest.raises(TransicaoInvalida, match="piso"):
        publicar(aid, deps)
    a = banco.anuncio(aid)
    assert a.status == Status.erro_publicacao and a.ml_item_id == "MLB123" and "piso" in a.erro
    assert ml.status_atual == "paused"
    assert ml.chamadas.count("criar_item") == 1


def test_publicar_nao_adota_anuncio_antigo_criado_fora_do_sistema(banco):
    ml = MLFalso(achado_por_sku="MLB555", status_atual="active")
    aid, deps = aprovado(banco, ml)
    with pytest.raises(TransicaoInvalida, match="MLB555"):
        publicar(aid, deps)
    a = banco.anuncio(aid)
    assert a.status == Status.rejeitado and a.ml_item_id is None and "MLB555" in a.erro
    assert "criar_item" not in ml.chamadas
    assert not any(c[0] in ("mudar_status_item", "descricao") for c in ml.chamadas if isinstance(c, tuple))
    assert ml.status_atual == "active"  # o anúncio antigo não é tocado


def test_retry_sem_tentativa_de_criacao_nao_adota(banco):
    ml = MLFalso(achado_por_sku="MLB555")
    aid, deps = aprovado(banco, ml)
    banco.mudar_status(aid, Status.erro_publicacao, erro="MLErro: x")  # erro antes de criar
    with pytest.raises(TransicaoInvalida):
        publicar(aid, deps)
    assert banco.anuncio(aid).status == Status.rejeitado


def test_publicar_de_aprovado_busca_sku_antes_de_criar(banco):
    ml = MLFalso()
    aid, deps = aprovado(banco, ml)
    publicar(aid, deps)
    assert ml.chamadas.index(("buscar_sku", "S1")) < ml.chamadas.index("criar_item")


def test_marcar_mapeado_com_custo_maior_nao_ativa(banco):
    ml = MLFalso()
    aid, deps = aguardando(banco, ml)
    banco.upsert_produto(produto(custo=Decimal("190")))
    marcar_mapeado(aid, deps)
    a = banco.anuncio(aid)
    assert a.status == Status.mapeado and "piso" in a.erro
    assert ("mudar_status_item", "MLB123", "active") not in ml.chamadas


def test_ativar_com_custo_maior_recusa(banco):
    ml = MLFalso()
    aid, deps = aguardando(banco, ml)
    banco.upsert_produto(produto(custo=Decimal("190")))
    marcar_mapeado(aid, deps)
    with pytest.raises(TransicaoInvalida, match="piso"):
        ativar(aid, deps)
    assert banco.anuncio(aid).status == Status.mapeado
    assert ("mudar_status_item", "MLB123", "active") not in ml.chamadas
    banco.upsert_produto(produto())
    ativar(aid, deps)
    assert banco.anuncio(aid).status == Status.ativo


def test_ativar_com_sku_duplicado_recusa(banco):
    ml = MLFalso()
    aid, deps = aguardando(banco, ml)
    banco.upsert_produto(produto(alertas=["sku_duplicado"]))
    marcar_mapeado(aid, deps)
    a = banco.anuncio(aid)
    assert a.status == Status.mapeado and "SKU repetido" in a.erro


def test_verificar_margem_ok_e_falha(banco):
    from anuncios.fluxo import verificar_margem
    aid, deps = aprovado(banco, MLFalso())
    assert verificar_margem(banco.anuncio(aid), deps) == []
    banco.upsert_produto(produto(custo=Decimal("190")))
    msgs = verificar_margem(banco.anuncio(aid), deps)
    assert len(msgs) == 1 and "piso" in msgs[0]


# ---- bloqueios do revisor (IA) só passam com liberação explícita (I3)

def _revisor(sev="bloqueia", origem="revisor"):
    return Problema(campo="titulo", mensagem="parece produto licenciado", severidade=sev, origem=origem)


@pytest.mark.parametrize("origem", ["revisor", "gerador"])
def test_aprovar_bloqueio_do_revisor_recusa_e_mantem_problema(banco, origem):
    aid, deps = montar(banco, MLFalso(), r=rascunho(problemas=[_revisor(origem=origem)]))
    with pytest.raises(TransicaoInvalida, match="licenciado"):
        aprovar(aid, deps)
    a = banco.anuncio(aid)
    assert a.status == Status.rascunho
    assert any(p["mensagem"] == "parece produto licenciado" and p["severidade"] == "bloqueia"
               and p["origem"] == origem for p in a.rascunho["problemas"])


def test_aprovar_liberando_revisor_vira_aviso(banco):
    aid, deps = montar(banco, MLFalso(), r=rascunho(problemas=[_revisor(), _revisor("aviso")]))
    aprovar(aid, deps, liberar_revisor=True)
    a = banco.anuncio(aid)
    assert a.status == Status.aprovado
    ps = [p for p in a.rascunho["problemas"] if p["origem"] == "revisor"]
    assert {(p["severidade"], p["mensagem"]) for p in ps} == {
        ("aviso", "parece produto licenciado (liberado pelo operador)"),
        ("aviso", "parece produto licenciado")}
    publicar(aid, deps)
    assert banco.anuncio(aid).status == Status.aguardando_mapeamento


def test_aprovar_liberar_revisor_nao_libera_regra(banco):
    aid, deps = montar(banco, MLFalso(), r=rascunho(titulo="", problemas=[_revisor()]))
    with pytest.raises(TransicaoInvalida, match="Título vazio"):
        aprovar(aid, deps, liberar_revisor=True)
    assert banco.anuncio(aid).status == Status.rascunho


def test_aprovar_mantem_aviso_do_revisor(banco):
    aid, deps = montar(banco, MLFalso(), r=rascunho(problemas=[_revisor("aviso")]))
    aprovar(aid, deps)
    assert any(p["origem"] == "revisor" for p in banco.anuncio(aid).rascunho["problemas"])


def test_problema_antigo_sem_origem_e_regra():
    assert Problema(campo="x", mensagem="m", severidade="aviso").origem == "regra"


# ---- saídas de erro_publicacao e rejeitado (I5)

def test_voltar_para_rascunho_sem_item(banco):
    ml = MLFalso(erro_criar=MLErro(400, "ruim"))
    aid, deps = aprovado(banco, ml)
    publicar(aid, deps)
    assert banco.anuncio(aid).status == Status.erro_publicacao
    voltar_para_rascunho(aid, deps)
    a = banco.anuncio(aid)
    assert a.status == Status.rascunho and a.erro is None and a.rascunho is not None


def test_voltar_para_rascunho_com_item_recusa(banco):
    ml = MLFalso(falha_descricao=1)
    aid, deps = aprovado(banco, ml)
    publicar(aid, deps)
    with pytest.raises(TransicaoInvalida, match="Descartar"):
        voltar_para_rascunho(aid, deps)
    assert banco.anuncio(aid).status == Status.erro_publicacao


@pytest.mark.parametrize("status", [Status.aprovado, Status.aguardando_mapeamento, Status.ativo])
def test_voltar_para_rascunho_so_de_erro(banco, status):
    aid, deps = aprovado(banco, MLFalso())
    banco.mudar_status(aid, status)
    with pytest.raises(TransicaoInvalida):
        voltar_para_rascunho(aid, deps)


def test_descartar_item_de_erro_publicacao(banco):
    ml = MLFalso(falha_descricao=1)
    aid, deps = aprovado(banco, ml)
    publicar(aid, deps)
    descartar_item(aid, deps)
    a = banco.anuncio(aid)
    assert ("mudar_status_item", "MLB123", "closed") in ml.chamadas
    assert a.status == Status.rascunho and a.ml_item_id is None and a.erro is None


def test_descartar_item_de_aguardando_mapeamento(banco):
    ml = MLFalso()
    aid, deps = aguardando(banco, ml)
    descartar_item(aid, deps)
    assert ("mudar_status_item", "MLB123", "closed") in ml.chamadas
    assert banco.anuncio(aid).status == Status.rascunho


def test_descartar_item_falha_no_ml_mantem_estado(banco):
    ml = MLFalso()
    aid, deps = aguardando(banco, ml)

    def falha(*a):
        raise MLErro(500, "x")
    ml.mudar_status_item = falha
    with pytest.raises(MLErro):
        descartar_item(aid, deps)
    a = banco.anuncio(aid)
    assert a.status == Status.aguardando_mapeamento and a.ml_item_id == "MLB123"
    assert a.erro.startswith("MLErro")


def test_descartar_item_sem_item_recusa(banco):
    ml = MLFalso(erro_criar=MLErro(400, "ruim"))
    aid, deps = aprovado(banco, ml)
    publicar(aid, deps)
    with pytest.raises(TransicaoInvalida):
        descartar_item(aid, deps)
    assert not any(c[0] == "mudar_status_item" for c in ml.chamadas if isinstance(c, tuple))


@pytest.mark.parametrize("status", [Status.mapeado, Status.ativo, Status.publicado_pausado])
def test_descartar_item_estado_invalido(banco, status):
    ml = MLFalso()
    aid, deps = aprovado(banco, ml)
    banco.mudar_status(aid, status, ml_item_id="MLB123")
    with pytest.raises(TransicaoInvalida):
        descartar_item(aid, deps)
    assert ("mudar_status_item", "MLB123", "closed") not in ml.chamadas


def test_reabrir_rejeitado(banco):
    aid, deps = montar(banco, MLFalso())
    rejeitar(aid, deps, "foto ruim")
    reabrir(aid, deps)
    a = banco.anuncio(aid)
    assert a.status == Status.em_analise and a.erro is None


def test_reabrir_so_de_rejeitado(banco):
    aid, deps = montar(banco, MLFalso())
    with pytest.raises(TransicaoInvalida):
        reabrir(aid, deps)


def test_payload_nao_envia_origem_nem_detalhes_internos():
    from anuncios.agentes.esquemas import AtributoValor
    r = rascunho(atributos=[AtributoValor(id="COLOR", value_name="Preto", origem="foto", nome="Cor", vendedores=None),
                            AtributoValor(id="VOLTAGE", value_name="220V", origem="mesmo_ean", nome="Voltagem",
                                          vendedores=3)])
    p = montar_payload(r, [])
    assert p["attributes"] == [{"id": "COLOR", "value_name": "Preto"}, {"id": "VOLTAGE", "value_name": "220V"}]
