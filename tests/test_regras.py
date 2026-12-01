from decimal import Decimal

import pytest

from anuncios.agentes.esquemas import AtributoValor, Rascunho
from anuncios.catalogo.modelos import ProdutoCatalogo
from anuncios.config import Config
from anuncios.regras import validar

CFG = Config()


def produto(**kw):
    base = dict(sku="S1", sku_base="S1", nome="Tenda de Camping", marca="M",
                categoria_fornecedor="c", fornecedor="f", uf="SP", disponivel=True,
                custo=Decimal("10"), ean="789", ncm=None, peso_kg=1.0, largura_cm=1.0,
                altura_cm=1.0, comprimento_cm=1.0, imagem_url=None, alertas=[])
    base.update(kw)
    return ProdutoCatalogo(**base)


def rascunho(**kw):
    base = dict(sku="S1", category_id="MLB1", titulo="Tenda Camping 4 Pessoas",
                descricao="Tenda de 2,20m x 2,40m com capacidade de 70 Litros de bagagem.",
                atributos=[AtributoValor(id="BRAND", value_name="X")],
                preco={"preco": "99.90", "abaixo_do_piso": False}, imagens=["a.jpg"],
                listing_type_id="gold_special", problemas=[], custo_llm_usd=0.0)
    base.update(kw)
    return Rascunho(**base)


def run(r=None, p=None, obrig=("BRAND",), dup=frozenset()):
    return validar(r or rascunho(), p or produto(), list(obrig), set(dup), CFG)


def msgs(ps, sev=None):
    return [(p.campo, p.severidade) for p in ps if sev is None or p.severidade == sev]


def test_rascunho_limpo_sem_problemas():
    assert run() == []


def test_titulo_vazio():
    assert ("titulo", "bloqueia") in msgs(run(rascunho(titulo="  ")))


def test_titulo_longo():
    assert ("titulo", "bloqueia") in msgs(run(rascunho(titulo="a" * 61)))
    assert run(rascunho(titulo="a" * 60)) == []


def test_titulo_com_acento_proibido():
    assert ("titulo", "bloqueia") in msgs(run(rascunho(titulo="PROMOÇÃO Tenda")))
    assert ("titulo", "bloqueia") in msgs(run(rascunho(titulo="Tenda FRETE GRATIS")))


@pytest.mark.parametrize("desc", [
    "veja http://x.com", "www.loja.com.br", "loja.com", "a@b.com", "ligue (11) 98765-4321",
    "11 9876 5432", "chame no WhatsApp", "chame no zap", "texto <b>x</b>", "<br/>",
])
def test_descricao_proibida(desc):
    assert ("descricao", "bloqueia") in msgs(run(rascunho(descricao=desc)))


def test_descricao_medidas_sao_limpas():
    assert run(rascunho(descricao="Mede 2,20m x 2,40m, 70 Litros, 1.5 kg, 3 x 4 x 5 cm")) == []


def test_atributo_obrigatorio_ausente():
    ps = run(obrig=("BRAND", "COLOR"))
    assert ("atributos", "bloqueia") in msgs(ps)
    assert any("COLOR" in p.mensagem for p in ps)


def test_ean_duplicado():
    ps = run(dup={"789"})
    assert any(p.campo == "ean" and p.severidade == "bloqueia"
               and p.mensagem == "EAN repetido em outro produto do catálogo" for p in ps)


def test_abaixo_do_piso():
    r = rascunho(preco={"preco": "1", "abaixo_do_piso": True})
    assert ("preco", "bloqueia") in msgs(run(r))


def test_sem_imagens():
    assert ("imagens", "bloqueia") in msgs(run(rascunho(imagens=[])))


def test_licenciado_aviso():
    ps = run(rascunho(titulo="Boneco Minecraft"), produto(nome="Boneco MINECRAFT"))
    assert ("titulo", "aviso") in msgs(ps)
    assert any("licenciado" in p.mensagem for p in ps)
    ps = run(p=produto(nome="Bola Pokémon"))
    assert any(p.severidade == "aviso" and "licenciado" in p.mensagem for p in ps)


def test_alertas_peso_dimensao_aviso():
    ps = run(p=produto(alertas=["peso_invalido", "dimensao_invalida"]))
    assert [p.severidade for p in ps] == ["aviso", "aviso"]


def test_custo_invalido_bloqueia():
    ps = run(p=produto(alertas=["custo_invalido"]))
    assert any(p.campo == "preco" and p.severidade == "bloqueia"
               and p.mensagem == "Custo do fornecedor inválido na planilha" for p in ps)


def test_sku_duplicado_bloqueia():
    ps = run(p=produto(alertas=["sku_duplicado"]))
    assert any(p.campo == "sku" and p.severidade == "bloqueia"
               and p.mensagem == "SKU repetido na planilha do fornecedor" for p in ps)


def test_problemas_titulo():
    from anuncios.regras import problemas_titulo
    cfg = Config()
    assert problemas_titulo("Tenda de Camping 4 Pessoas", cfg) == []
    assert problemas_titulo("", cfg) == ["Título vazio"]
    assert problemas_titulo("x" * 61, cfg) == ["Título com mais de 60 caracteres (61)"]
    assert problemas_titulo("Tenda PROMOÇÃO", cfg) == ["Título contém termo proibido: promoção"]


def test_descricao_vazia_bloqueia():
    assert ("descricao", "bloqueia") in msgs(run(rascunho(descricao="   ")))


def test_descricao_com_garantia_gera_aviso():
    assert ("descricao", "aviso") in msgs(run(rascunho(descricao="Tenda resistente. Garantia de 90 dias.")))


def test_garantido_nao_dispara_aviso_de_garantia():
    assert ("descricao", "aviso") not in msgs(run(rascunho(descricao="Encaixe garantido e firme.")))


def test_gtin_obrigatorio_aceita_motivo_sem_gtin():
    from anuncios.agentes.esquemas import AtributoValor
    r = rascunho(atributos=[AtributoValor(id="BRAND", value_name="Acme"),
                            AtributoValor(id="EMPTY_GTIN_REASON", value_name="O produto não tem código cadastrado")])
    assert not any("GTIN" in p.mensagem for p in validar(r, produto(), ["BRAND", "GTIN"], set(), Config()))
