from decimal import Decimal

import pytest
from PIL import Image

from anuncios.agentes.esquemas import (
    AtributoValor, Copy, EscolhaCategoria, FichaTecnica, Problema, Revisao, SelecaoImagens)
from anuncios.agentes.gerador import Dependencias, JaAnunciadoNoML, gerar_rascunho
from anuncios.agentes.llm import LLMFalso
from anuncios.catalogo.modelos import ProdutoCatalogo
from anuncios.config import Config
from anuncios.ml.cliente import MLErro
from anuncios.db import Status


def produto(**kw):
    base = dict(sku="S1", sku_base="S1", nome="Tenda de Camping", marca="Acme",
                categoria_fornecedor="c", fornecedor="f", uf="SP", disponivel=True,
                custo=Decimal("50"), ean="7891234567895", ncm=None, peso_kg=1.25,
                largura_cm=10.0, altura_cm=20.0, comprimento_cm=30.0,
                imagem_url="https://x.com/i.jpg", alertas=[])
    base.update(kw)
    return ProdutoCatalogo(**base)


class MLFalso:
    def __init__(self, erro=None, existente=None):
        self.erro = erro
        self.existente = existente
        self.frete_args = []

    def buscar_item_por_sku(self, sku):
        return self.existente

    def itens(self, ids):
        self.ids_lidos = list(ids)
        return [{"id": i, "seller_id": n, "attributes": [{"id": "BRAND", "name": "Marca", "value_name": "Acme"}]}
                for n, i in enumerate(ids)]

    def prever_categoria(self, texto):
        if self.erro:
            raise self.erro
        return [{"category_id": "MLB1", "category_name": "Tendas"},
                {"category_id": "MLB2", "category_name": "Outras"}]

    def atributos_categoria(self, cat):
        return [{"id": "BRAND", "name": "Marca", "tags": {"required": True},
                 "values": [{"id": "1", "name": "Acme"}], "hint": "x"}]

    def atributos_obrigatorios(self, cat):
        return ["BRAND"]

    def buscar_concorrentes(self, texto, limite=20):
        return [{"title": "Tenda", "price": 99, "sold_quantity": 5,
                 "shipping": {"free_shipping": True}, "id": "MLB9"}]

    def tendencias(self, cat):
        return ["tenda"]

    def comissao(self, preco, cat, lt):
        return preco * Decimal("0.14")

    def custo_frete(self, preco, peso_g, dims, lt):
        self.frete_args.append((peso_g, dims))
        return Decimal("20")


def respostas(**over):
    r = {
        "categoria": EscolhaCategoria(category_id="MLB1", justificativa="ok"),
        "copy": Copy(titulo="Tenda de Camping Acme 4 Pessoas",
                     descricao="Tenda de camping para quatro pessoas."),
        "ficha": FichaTecnica(atributos=[AtributoValor(id="BRAND", value_name="Errada"),
                                         AtributoValor(id="SELLER_SKU", value_name="ERRADO")]),
        "imagens": SelecaoImagens(ordem=["b.jpg", "inexistente.jpg", "a.jpg"],
                                  principal_conforme=True, observacoes=""),
        "revisor": Revisao(problemas=[]),
    }
    r.update(over)
    return r


def montar(tmp_path, banco, prod=None, ml=None, resp=None, fotos=("a.jpg", "b.jpg")):
    prod = prod or produto()
    banco.upsert_produto(prod)
    aid = banco.criar_anuncio(prod.sku)
    cfg = Config()
    cfg.caminhos.imagens = tmp_path / "imgs"
    pasta = cfg.caminhos.imagens / prod.sku
    if fotos:
        pasta.mkdir(parents=True)
        for f in fotos:
            Image.new("RGB", (600, 600), "white").save(pasta / f)
    llm = LLMFalso(resp or respostas())
    return aid, Dependencias(banco=banco, ml=ml or MLFalso(), llm=llm, cfg=cfg)


def test_rascunho_completo_salvo_como_rascunho(tmp_path, banco):
    aid, deps = montar(tmp_path, banco)
    r = gerar_rascunho(aid, deps)
    a = banco.anuncio(aid)
    assert a.status == Status.rascunho
    assert a.rascunho["titulo"] == r.titulo == "Tenda de Camping Acme 4 Pessoas"
    assert r.category_id == "MLB1" and r.listing_type_id == "gold_special"
    assert [p.rsplit("/", 1)[-1] for p in r.imagens] == ["b.jpg", "a.jpg"]
    assert r.preco["abaixo_do_piso"] is False
    assert deps.ml.frete_args == [] or deps.ml.frete_args[0] == (1250, (20, 10, 30))
    assert not a.erro
    assert r.problemas == []
    assert [c["papel"] for c in deps.llm.chamadas] == ["categoria", "ficha", "copy", "imagens", "revisor"]


def test_seller_sku_e_gtin_sempre_do_catalogo(tmp_path, banco):
    aid, deps = montar(tmp_path, banco)
    r = gerar_rascunho(aid, deps)
    d = {a.id: a.value_name for a in r.atributos}
    assert d["SELLER_SKU"] == "S1" and d["GTIN"] == "7891234567895" and d["BRAND"] == "Acme"
    assert sum(1 for a in r.atributos if a.id == "SELLER_SKU") == 1


def test_categoria_fora_das_candidatas_usa_primeira(tmp_path, banco):
    resp = respostas(categoria=EscolhaCategoria(category_id="MLB999", justificativa="x"))
    aid, deps = montar(tmp_path, banco, resp=resp)
    r = gerar_rascunho(aid, deps)
    assert r.category_id == "MLB1"
    assert any(p.severidade == "aviso" and p.campo == "categoria" for p in r.problemas)


def test_sem_zip_usa_imagem_principal_com_aviso(tmp_path, banco):
    aid, deps = montar(tmp_path, banco, fotos=())
    r = gerar_rascunho(aid, deps)
    assert r.imagens == ["https://x.com/i.jpg"]
    assert any(p.severidade == "aviso" and "sem .zip de fotos" in p.mensagem for p in r.problemas)


def test_sem_medidas_bloqueia(tmp_path, banco):
    aid, deps = montar(tmp_path, banco, prod=produto(peso_kg=None))
    r = gerar_rascunho(aid, deps)
    assert any(p.severidade == "bloqueia" and p.mensagem == "sem peso/medidas para calcular frete"
               for p in r.problemas)
    assert deps.ml.frete_args == []
    assert r.preco["frete"] == "0.00" or Decimal(r.preco["frete"]) == 0


def test_erro_no_ml_mantem_em_analise_com_erro(tmp_path, banco):
    aid, deps = montar(tmp_path, banco, ml=MLFalso(erro=MLErro(500, "falhou")))
    with pytest.raises(MLErro):
        gerar_rascunho(aid, deps)
    a = banco.anuncio(aid)
    assert a.status == Status.em_analise and "MLErro" in a.erro


def test_custo_invalido_nao_quebra(tmp_path, banco):
    aid, deps = montar(tmp_path, banco, prod=produto(custo=Decimal("0"), alertas=["custo_invalido"]))
    r = gerar_rascunho(aid, deps)
    assert r.preco["abaixo_do_piso"] is True
    assert banco.anuncio(aid).status == Status.rascunho


def test_foto_principal_nao_conforme_e_problemas_do_revisor(tmp_path, banco):
    resp = respostas(
        imagens=SelecaoImagens(ordem=[], principal_conforme=False, observacoes=""),
        revisor=Revisao(problemas=[Problema(campo="x", mensagem="y", severidade="aviso"),
                                   Problema(campo="x", mensagem="y", severidade="aviso")]))
    aid, deps = montar(tmp_path, banco, resp=resp)
    r = gerar_rascunho(aid, deps)
    assert [p.mensagem for p in r.problemas].count("y") == 1
    assert any("logotipo" in p.mensagem for p in r.problemas)
    # o agente não escolheu nenhuma foto: cai na imagem do catálogo, com aviso
    assert r.imagens == ["https://x.com/i.jpg"]
    assert any(p.mensagem == "Agente de imagens não selecionou fotos; revise as imagens"
               and p.severidade == "aviso" for p in r.problemas)


def test_fotos_rejeitadas_pelo_agente_nao_entram(tmp_path, banco):
    resp = respostas(imagens=SelecaoImagens(ordem=["b.jpg", "b.jpg"], principal_conforme=True,
                                            observacoes="a.jpg tem marca d'água"))
    aid, deps = montar(tmp_path, banco, resp=resp)
    r = gerar_rascunho(aid, deps)
    assert [p.rsplit("/", 1)[-1] for p in r.imagens] == ["b.jpg"]


def test_agente_sem_fotos_e_sem_imagem_do_catalogo_usa_arquivos(tmp_path, banco):
    resp = respostas(imagens=SelecaoImagens(ordem=["x.jpg"], principal_conforme=True, observacoes=""))
    aid, deps = montar(tmp_path, banco, prod=produto(imagem_url=None), resp=resp)
    r = gerar_rascunho(aid, deps)
    assert [p.rsplit("/", 1)[-1] for p in r.imagens] == ["a.jpg", "b.jpg"]
    assert any("não selecionou fotos" in p.mensagem for p in r.problemas)


def test_origem_dos_problemas(tmp_path, banco):
    resp = respostas(
        categoria=EscolhaCategoria(category_id="MLB999", justificativa="x"),
        revisor=Revisao(problemas=[Problema(campo="t", mensagem="r", severidade="bloqueia",
                                            origem="regra")]))
    aid, deps = montar(tmp_path, banco, prod=produto(peso_kg=None), resp=resp)
    r = gerar_rascunho(aid, deps)
    origem = {p.mensagem: p.origem for p in r.problemas}
    assert origem["r"] == "revisor"  # o LLM não decide a origem
    assert origem["sem peso/medidas para calcular frete"] == "regra"  # recalculado na aprovação
    assert any(p.campo == "categoria" and p.origem == "gerador" for p in r.problemas)


def test_status_invalido_nao_gera(tmp_path, banco):
    aid, deps = montar(tmp_path, banco)
    banco.mudar_status(aid, Status.aprovado)
    with pytest.raises(ValueError):
        gerar_rascunho(aid, deps)


def test_sku_ja_anunciado_no_ml_rejeita_sem_gastar_ia(tmp_path, banco):
    aid, deps = montar(tmp_path, banco, ml=MLFalso(existente="MLB900"))
    with pytest.raises(JaAnunciadoNoML, match="MLB900"):
        gerar_rascunho(aid, deps)
    a = banco.anuncio(aid)
    assert a.status == Status.rejeitado
    assert "MLB900" in a.erro
    assert deps.llm.chamadas == []


def test_agentes_recebem_descricao_do_fornecedor(tmp_path, banco):
    from anuncios.wedrop.coletor import ConteudoFornecedor
    aid, deps = montar(tmp_path, banco)
    banco.salvar_conteudo(ConteudoFornecedor("S1", "Lona impermeável com costura selada.", {"CAPACIDADE": "4 pessoas"}))
    gerar_rascunho(aid, deps)
    for papel in ("copy", "ficha", "revisor"):
        texto = next(c for c in deps.llm.chamadas if c["papel"] == papel)["conteudo"][0]["text"]
        assert "Lona impermeável com costura selada." in texto and "4 pessoas" in texto


def test_prompt_trata_descricao_do_fornecedor_como_fato():
    from anuncios.agentes.prompts import SISTEMA_COPY
    assert "descricao_fornecedor" in SISTEMA_COPY


# ---------------------------------------------------------------- fotos (fundo branco, ordem)

def _fotos(tmp_path, specs):
    """specs: [(nome, cor, lado)]; cria as fotos na pasta do SKU S1."""
    pasta = tmp_path / "imgs" / "S1"
    pasta.mkdir(parents=True, exist_ok=True)
    for nome, cor, lado in specs:
        img = Image.new("RGB", (lado, lado), cor)
        if cor == "white":  # produto no meio de um fundo branco
            from PIL import ImageDraw
            ImageDraw.Draw(img).rectangle([lado // 4, lado // 4, 3 * lado // 4, 3 * lado // 4], fill="navy")
        img.save(pasta / nome)


def _nomes_enviados(deps):
    c = next(c for c in deps.llm.chamadas if c["papel"] == "imagens")["conteudo"]
    return [b["text"] for b in c if b["type"] == "text" and b["text"].startswith("Arquivo:")]


def test_fotos_ordenadas_fundo_branco_e_resolucao_antes_da_ia(tmp_path, banco):
    _fotos(tmp_path, [("a_ambiente.jpg", "olive", 1200), ("b_branca_peq.jpg", "white", 600),
                      ("c_branca_grande.jpg", "white", 1200)])
    resp = respostas(imagens=SelecaoImagens(ordem=["a_ambiente.jpg"], principal_conforme=False, observacoes=""))
    aid, deps = montar(tmp_path, banco, resp=resp, fotos=())
    gerar_rascunho(aid, deps)
    enviados = _nomes_enviados(deps)
    assert enviados[0].startswith("Arquivo: c_branca_grande.jpg") and "1200x1200 px" in enviados[0]
    assert "fundo branco: sim" in enviados[0]
    assert enviados[1].startswith("Arquivo: b_branca_peq.jpg")
    assert enviados[2].startswith("Arquivo: a_ambiente.jpg") and "fundo branco: não" in enviados[2]


def test_no_maximo_dez_fotos_as_melhores(tmp_path, banco):
    _fotos(tmp_path, [(f"x{i:02d}.jpg", "olive", 600) for i in range(10)] + [("z_branca.jpg", "white", 600)])
    resp = respostas(imagens=SelecaoImagens(ordem=["z_branca.jpg"], principal_conforme=True, observacoes=""))
    aid, deps = montar(tmp_path, banco, resp=resp, fotos=())
    gerar_rascunho(aid, deps)
    enviados = _nomes_enviados(deps)
    assert len(enviados) == 10 and enviados[0].startswith("Arquivo: z_branca.jpg")


def test_promove_foto_branca_escolhida_para_principal(tmp_path, banco):
    _fotos(tmp_path, [("amb.jpg", "olive", 800), ("branca.jpg", "white", 800)])
    resp = respostas(imagens=SelecaoImagens(ordem=["amb.jpg", "branca.jpg"], principal_conforme=False,
                                            observacoes=""))
    aid, deps = montar(tmp_path, banco, resp=resp, fotos=())
    r = gerar_rascunho(aid, deps)
    assert [p.rsplit("/", 1)[-1] for p in r.imagens] == ["branca.jpg", "amb.jpg"]
    assert any("branca.jpg" in p.mensagem and p.severidade == "aviso" for p in r.problemas)
    assert not any("fundo branco" in p.mensagem and "Nenhuma" in p.mensagem for p in r.problemas)


def test_sem_foto_branca_avisa_ferramenta_do_ml(tmp_path, banco):
    _fotos(tmp_path, [("amb.jpg", "olive", 800)])
    resp = respostas(imagens=SelecaoImagens(ordem=["amb.jpg"], principal_conforme=True, observacoes=""))
    aid, deps = montar(tmp_path, banco, resp=resp, fotos=())
    r = gerar_rascunho(aid, deps)
    avisos = [p for p in r.problemas if "Nenhuma foto com fundo branco" in p.mensagem]
    assert len(avisos) == 1 and avisos[0].severidade == "aviso"
    assert "ferramenta de imagens do Mercado Livre" in avisos[0].mensagem


def test_nao_promove_foto_branca_descartada(tmp_path, banco):
    _fotos(tmp_path, [("amb.jpg", "olive", 800), ("branca.jpg", "white", 800)])
    resp = respostas(imagens=SelecaoImagens(ordem=["amb.jpg"], principal_conforme=True, observacoes=""))
    aid, deps = montar(tmp_path, banco, resp=resp, fotos=())
    r = gerar_rascunho(aid, deps)
    assert [p.rsplit("/", 1)[-1] for p in r.imagens] == ["amb.jpg"]
    assert any("Nenhuma foto com fundo branco" in p.mensagem for p in r.problemas)


def test_observacoes_do_agente_de_imagens_viram_aviso(tmp_path, banco):
    _fotos(tmp_path, [("branca.jpg", "white", 800)])
    resp = respostas(imagens=SelecaoImagens(ordem=["branca.jpg"], principal_conforme=True,
                                            observacoes="Foto 2 tem marca d'água; descartada."))
    aid, deps = montar(tmp_path, banco, resp=resp, fotos=())
    r = gerar_rascunho(aid, deps)
    assert any("marca d'água" in p.mensagem and p.campo == "imagens" for p in r.problemas)


def test_prompt_imagens_tem_sequencia_ideal():
    from anuncios.agentes.prompts import SISTEMA_IMAGENS
    for trecho in ("fundo branco: sim", "ângulos", "detalhe", "embalagem"):
        assert trecho in SISTEMA_IMAGENS


# ---------------------------------------------------------------- concorrentes e termos

class MLBusca(MLFalso):
    def __init__(self, por_texto):
        super().__init__()
        self.por_texto, self.buscas = por_texto, []

    def buscar_concorrentes(self, texto, limite=20):
        self.buscas.append(texto)
        return self.por_texto.get(texto, [])


def _item(i, titulo):
    return {"id": f"MLB{i}", "title": titulo, "price": 10, "sold_quantity": 1, "shipping": {}}


def test_busca_concorrentes_pelo_ean_e_completa_pelo_nome(tmp_path, banco):
    ml = MLBusca({"7891234567895": [_item(1, "Tenda Camping 4 Pessoas")],
                  "Tenda de Camping": [_item(1, "Tenda Camping 4 Pessoas"), _item(2, "Barraca Tenda Camping")]})
    aid, deps = montar(tmp_path, banco, ml=ml)
    gerar_rascunho(aid, deps)
    assert ml.buscas == ["7891234567895", "Tenda de Camping"]
    texto = next(c for c in deps.llm.chamadas if c["papel"] == "copy")["conteudo"][0]["text"]
    assert texto.count("MLB1") <= 1 and "Barraca Tenda Camping" in texto
    assert '"termos_frequentes": ["tenda", "camping", "tenda camping"]' in texto


def test_ean_com_cinco_ou_mais_nao_busca_pelo_nome(tmp_path, banco):
    ml = MLBusca({"7891234567895": [_item(i, f"Tenda {i}") for i in range(5)]})
    aid, deps = montar(tmp_path, banco, ml=ml)
    gerar_rascunho(aid, deps)
    assert ml.buscas == ["7891234567895"]


def test_sem_ean_busca_pelo_nome_limpo(tmp_path, banco):
    ml = MLBusca({})
    aid, deps = montar(tmp_path, banco, prod=produto(ean=None, nome="Tenda de Camping - Verde"), ml=ml)
    gerar_rascunho(aid, deps)
    assert ml.buscas == ["Tenda de Camping"]


# ---------------------------------------------------------------- título com método

class LLMSequencia(LLMFalso):
    """Devolve, para cada papel, o próximo item da lista (ou o único valor)."""

    def estruturado(self, papel, sistema, conteudo, esquema):
        r = self.respostas[papel]
        if isinstance(r, list):
            self.chamadas.append({"papel": papel, "sistema": sistema, "conteudo": conteudo, "esquema": esquema})
            return r.pop(0)
        return super().estruturado(papel, sistema, conteudo, esquema)


def _copy(titulo, **kw):
    return Copy(titulo=titulo, descricao="Tenda de camping para quatro pessoas.", **kw)


def test_copy_recebe_ficha_categoria_e_termos(tmp_path, banco):
    aid, deps = montar(tmp_path, banco)
    gerar_rascunho(aid, deps)
    texto = next(c for c in deps.llm.chamadas if c["papel"] == "copy")["conteudo"][0]["text"]
    assert '"categoria": "Tendas"' in texto
    assert '"ficha"' in texto and "Acme" in texto
    assert '"termos_frequentes"' in texto


def test_titulo_reprovado_e_refeito_uma_vez(tmp_path, banco):
    aid, deps = montar(tmp_path, banco)
    deps.llm = LLMSequencia({**respostas(), "copy": [_copy("Tenda PROMOÇÃO Camping"), _copy("Tenda de Camping Acme 4 Pessoas")]})
    r = gerar_rascunho(aid, deps)
    copies = [c for c in deps.llm.chamadas if c["papel"] == "copy"]
    assert len(copies) == 2
    pedido = copies[1]["conteudo"][-1]["text"]
    assert "Tenda PROMOÇÃO Camping" in pedido and "termo proibido" in pedido
    assert r.titulo == "Tenda de Camping Acme 4 Pessoas"


def test_titulo_reprovado_duas_vezes_segue_com_bloqueio(tmp_path, banco):
    aid, deps = montar(tmp_path, banco)
    deps.llm = LLMSequencia({**respostas(), "copy": [_copy("x" * 70), _copy("y" * 70)]})
    r = gerar_rascunho(aid, deps)
    assert len([c for c in deps.llm.chamadas if c["papel"] == "copy"]) == 2
    assert any(p.campo == "titulo" and p.severidade == "bloqueia" for p in r.problemas)


def test_titulo_bom_nao_e_refeito(tmp_path, banco):
    aid, deps = montar(tmp_path, banco)
    gerar_rascunho(aid, deps)
    assert len([c for c in deps.llm.chamadas if c["papel"] == "copy"]) == 1


def test_palavras_chave_salvas_no_rascunho(tmp_path, banco):
    from anuncios.agentes.esquemas import TermoDescartado
    c = _copy("Tenda de Camping Acme 4 Pessoas", palavras_chave=["tenda", "camping"],
              descartadas=[TermoDescartado(termo="impermeável", motivo="não consta nos dados")])
    aid, deps = montar(tmp_path, banco, resp=respostas(copy=c))
    r = gerar_rascunho(aid, deps)
    assert r.palavras_chave == ["tenda", "camping"]
    assert r.palavras_descartadas == [{"termo": "impermeável", "motivo": "não consta nos dados"}]
    assert banco.anuncio(aid).rascunho["palavras_chave"] == ["tenda", "camping"]


def test_prompt_copy_tem_metodo():
    from anuncios.agentes.prompts import SISTEMA_COPY
    for trecho in ("termos_frequentes", "produto + marca + modelo", "palavras_chave", "descartadas"):
        assert trecho in SISTEMA_COPY


def test_concorrentes_vazios_titulo_ainda_gerado(tmp_path, banco):
    ml = MLBusca({})
    aid, deps = montar(tmp_path, banco, ml=ml)
    r = gerar_rascunho(aid, deps)
    texto = next(c for c in deps.llm.chamadas if c["papel"] == "copy")["conteudo"][0]["text"]
    assert '"termos_frequentes": []' in texto and r.titulo


def test_troca_da_principal_nao_contradiz_avaliacao_da_ia(tmp_path, banco):
    _fotos(tmp_path, [("amb.jpg", "olive", 800), ("branca.jpg", "white", 800)])
    resp = respostas(imagens=SelecaoImagens(ordem=["amb.jpg", "branca.jpg"], principal_conforme=False,
                                            observacoes=""))
    aid, deps = montar(tmp_path, banco, resp=resp, fotos=())
    r = gerar_rascunho(aid, deps)
    msgs = [p.mensagem for p in r.problemas if p.campo == "imagens"]
    assert len(msgs) == 1
    assert "branca.jpg" in msgs[0] and "texto" in msgs[0]


def test_avaliacao_da_ia_sem_troca_fala_de_texto_logo(tmp_path, banco):
    _fotos(tmp_path, [("branca.jpg", "white", 800)])
    resp = respostas(imagens=SelecaoImagens(ordem=["branca.jpg"], principal_conforme=False, observacoes=""))
    aid, deps = montar(tmp_path, banco, resp=resp, fotos=())
    r = gerar_rascunho(aid, deps)
    msg = next(p.mensagem for p in r.problemas if p.campo == "imagens")
    assert "logotipo" in msg and "fundo branco" not in msg


def test_sem_foto_branca_e_aviso_em_destaque(tmp_path, banco):
    _fotos(tmp_path, [("amb.jpg", "olive", 800)])
    resp = respostas(imagens=SelecaoImagens(ordem=["amb.jpg"], principal_conforme=True, observacoes=""))
    aid, deps = montar(tmp_path, banco, resp=resp, fotos=())
    r = gerar_rascunho(aid, deps)
    p = next(p for p in r.problemas if "Nenhuma foto com fundo branco" in p.mensagem)
    assert p.destaque and p.severidade == "aviso"


def test_prompt_imagens_avisa_da_troca_automatica():
    from anuncios.agentes.prompts import SISTEMA_IMAGENS
    assert "o sistema coloca em primeiro" in SISTEMA_IMAGENS


# ---------------------------------------------------------------- descrição no padrão WeDrop

def test_descricao_quase_igual_a_da_wedrop_gera_aviso(tmp_path, banco):
    from anuncios.wedrop.coletor import ConteudoFornecedor
    original = "Tenda de camping para quatro pessoas, com lona resistente e montagem rápida."
    aid, deps = montar(tmp_path, banco, resp=respostas(copy=Copy(
        titulo="Tenda de Camping Acme 4 Pessoas", descricao=original + "")))
    banco.salvar_conteudo(ConteudoFornecedor("S1", original, {}))
    r = gerar_rascunho(aid, deps)
    assert any(p.campo == "descricao" and "parecida" in p.mensagem for p in r.problemas)


def test_descricao_reescrita_nao_gera_aviso_de_semelhanca(tmp_path, banco):
    from anuncios.wedrop.coletor import ConteudoFornecedor
    banco.salvar_conteudo(ConteudoFornecedor("S1", "Lona resistente e montagem em minutos, ideal para acampar.", {}))
    aid, deps = montar(tmp_path, banco)
    r = gerar_rascunho(aid, deps)
    assert not any("parecida" in p.mensagem for p in r.problemas)


def test_nova_tentativa_do_titulo_mantem_descricao_boa(tmp_path, banco):
    aid, deps = montar(tmp_path, banco)
    deps.llm = LLMSequencia({**respostas(), "copy": [
        Copy(titulo="x" * 70, descricao="Descrição boa da primeira vez."),
        Copy(titulo="Tenda de Camping Acme 4 Pessoas", descricao="Outra descrição.")]})
    r = gerar_rascunho(aid, deps)
    assert r.titulo == "Tenda de Camping Acme 4 Pessoas" and r.descricao == "Descrição boa da primeira vez."


def test_prompt_descricao_padrao_wedrop_sem_garantia():
    from anuncios.agentes.prompts import SISTEMA_COPY
    for trecho in ("mesma ordem de ideias", "Não mencione garantia", "palavras_chave"):
        assert trecho in SISTEMA_COPY


def test_semelhanca_em_texto_longo():
    from anuncios.agentes.gerador import _semelhanca
    base = ("Perfeita para quem quer preparar café, chá e infusões de forma prática, rápida e com muito "
            "mais sabor. Com um sistema de prensa eficiente, ela permite extrair melhor os aromas e óleos "
            "naturais do pó, resultando em uma bebida mais encorpada e intensa, ideal para usar em casa, "
            "no trabalho ou até em viagens. Seu corpo em vidro facilita visualizar o preparo e a quantidade, "
            "enquanto a estrutura externa em plástico protege e garante firmeza no manuseio diário.")
    quase = base.replace("Perfeita", "Ótima").replace("rápida", "ágil").replace("diário", "do dia a dia")
    assert len(base) > 300
    assert _semelhanca(base, quase) >= 0.85
    assert _semelhanca(base, "Cafeteira de vidro para o dia a dia.") < 0.85
    assert _semelhanca("", base) == 0.0


def test_nova_tentativa_troca_primeira_descricao_com_garantia(tmp_path, banco):
    aid, deps = montar(tmp_path, banco)
    deps.llm = LLMSequencia({**respostas(), "copy": [
        Copy(titulo="x" * 70, descricao="Tenda resistente. Garantia de 90 dias."),
        Copy(titulo="Tenda de Camping Acme 4 Pessoas", descricao="Tenda resistente para acampar.")]})
    r = gerar_rascunho(aid, deps)
    assert r.descricao == "Tenda resistente para acampar."


def test_pedido_de_nova_tentativa_e_so_do_titulo(tmp_path, banco):
    aid, deps = montar(tmp_path, banco)
    deps.llm = LLMSequencia({**respostas(), "copy": [_copy("x" * 70), _copy("Tenda de Camping Acme 4 Pessoas")]})
    gerar_rascunho(aid, deps)
    pedido = [c for c in deps.llm.chamadas if c["papel"] == "copy"][1]["conteudo"][-1]["text"]
    assert "Escreva outro título" in pedido and "Escreva outro título e a descrição" not in pedido


def test_prompt_descricao_exclui_garantia_dos_fatos_mantidos():
    from anuncios.agentes.prompts import SISTEMA_COPY
    assert "exceto garantia, prazo, envio e nota fiscal" in SISTEMA_COPY


def test_semelhanca_texto_de_dois_mil_caracteres_com_poucas_trocas():
    import random
    from anuncios.agentes.gerador import _semelhanca
    random.seed(1)
    palavras = ("cafeteira vidro prensa café aroma sabor encorpada viagem trabalho casa plástico firmeza "
                "preparo quantidade óleos naturais infusões prática rápida intensa").split()
    base = " ".join(random.choice(palavras) for _ in range(300))
    w = base.split()
    for i in range(0, len(w), 20):
        w[i] = "xyz"
    assert len(base) > 2000
    assert _semelhanca(base, " ".join(w)) >= 0.85



# ---------------------------------------------------------------- ficha técnica mais rica

def _texto_ficha(deps):
    return next(c for c in deps.llm.chamadas if c["papel"] == "ficha")["conteudo"]


def test_ficha_recebe_consenso_do_mesmo_ean_e_fotos(tmp_path, banco):
    ml = MLBusca({"7891234567895": [_item(1, "Tenda A"), _item(2, "Tenda B")]})
    aid, deps = montar(tmp_path, banco, ml=ml)
    gerar_rascunho(aid, deps)
    assert ml.ids_lidos == ["MLB1", "MLB2"]
    conteudo = _texto_ficha(deps)
    assert '"atributos_mesmo_ean": [{"id": "BRAND"' in conteudo[0]["text"]
    assert sum(1 for b in conteudo if b["type"] == "image") == 2  # só há 2 fotos no teste


def test_ficha_no_maximo_tres_fotos(tmp_path, banco):
    _fotos(tmp_path, [(f"f{i}.jpg", "white", 600) for i in range(5)])
    aid, deps = montar(tmp_path, banco, fotos=())
    gerar_rascunho(aid, deps)
    assert sum(1 for b in _texto_ficha(deps) if b["type"] == "image") == 3


def test_concorrentes_da_busca_por_nome_nao_entram_no_consenso(tmp_path, banco):
    ml = MLBusca({"Tenda de Camping": [_item(7, "Tenda X"), _item(8, "Tenda Y")]})
    aid, deps = montar(tmp_path, banco, ml=ml)
    gerar_rascunho(aid, deps)
    assert getattr(ml, "ids_lidos", []) == []
    assert '"atributos_mesmo_ean": []' in _texto_ficha(deps)[0]["text"]


def test_falha_ao_ler_anuncios_do_mesmo_ean_segue_com_aviso(tmp_path, banco):
    ml = MLBusca({"7891234567895": [_item(1, "Tenda A")]})
    ml.itens = lambda ids: (_ for _ in ()).throw(MLErro(500, "fora"))
    aid, deps = montar(tmp_path, banco, ml=ml)
    r = gerar_rascunho(aid, deps)
    assert any(p.campo == "ficha" and "mesmo EAN" in p.mensagem for p in r.problemas)


def test_atributo_reprovado_vira_aviso_e_origem_guardada(tmp_path, banco):
    resp = respostas(ficha=FichaTecnica(atributos=[
        AtributoValor(id="BRAND", value_name="Acme", origem="fornecedor"),
        AtributoValor(id="INVENTADO", value_name="x", origem="foto")]))
    aid, deps = montar(tmp_path, banco, resp=resp)
    r = gerar_rascunho(aid, deps)
    assert any(p.campo == "ficha" and "INVENTADO" in p.mensagem for p in r.problemas)
    assert {a.id: a.origem for a in r.atributos}["SELLER_SKU"] == "planilha"


def test_sem_ean_com_gtin_obrigatorio_preenche_motivo(tmp_path, banco):
    class MLGtin(MLFalso):
        def atributos_categoria(self, cat):
            return super().atributos_categoria(cat) + [
                {"id": "GTIN", "name": "Código universal", "tags": {"required": True}},
                {"id": "EMPTY_GTIN_REASON", "name": "Motivo", "value_type": "list",
                 "values": [{"id": "2", "name": "O produto não tem código cadastrado"}]}]

        def atributos_obrigatorios(self, cat):
            return ["BRAND", "GTIN"]
    aid, deps = montar(tmp_path, banco, prod=produto(ean=None), ml=MLGtin())
    r = gerar_rascunho(aid, deps)
    d = {a.id: a.value_name for a in r.atributos}
    assert d["EMPTY_GTIN_REASON"] == "O produto não tem código cadastrado" and "GTIN" not in d
    assert not any("GTIN" in p.mensagem for p in r.problemas)


def test_prompt_ficha_fontes_e_origem():
    from anuncios.agentes.prompts import SISTEMA_FICHA
    for trecho in ("atributos_mesmo_ean", "origem", "cor, formato", "relevancia"):
        assert trecho in SISTEMA_FICHA


def test_rascunho_guarda_nome_e_vendedores_do_atributo(tmp_path, banco):
    ml = MLBusca({"7891234567895": [_item(1, "Tenda A"), _item(2, "Tenda B")]})
    resp = respostas(ficha=FichaTecnica(atributos=[AtributoValor(id="BRAND", value_name="Acme", origem="mesmo_ean")]))
    aid, deps = montar(tmp_path, banco, ml=ml, resp=resp)
    r = gerar_rascunho(aid, deps)
    sku = next(a for a in r.atributos if a.id == "SELLER_SKU")
    assert sku.origem == "planilha"
    marca = next(a for a in r.atributos if a.id == "BRAND")
    assert marca.nome == "Marca"


def test_nome_do_atributo_sempre_vem_da_categoria(tmp_path, banco):
    resp = respostas(ficha=FichaTecnica(atributos=[AtributoValor(id="BRAND", value_name="Acme", nome="Inventado")]))
    aid, deps = montar(tmp_path, banco, resp=resp)
    r = gerar_rascunho(aid, deps)
    assert next(a for a in r.atributos if a.id == "BRAND").nome == "Marca"
