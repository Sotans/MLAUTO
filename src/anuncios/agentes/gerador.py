"""Orquestra os agentes e gera o rascunho de um anúncio."""
import json
from dataclasses import asdict, dataclass
from typing import Callable
from decimal import Decimal

from anuncios.agentes import prompts
from anuncios.agentes.esquemas import (
    AtributoValor, Copy, EscolhaCategoria, FichaTecnica, Problema, Rascunho, Revisao,
    SelecaoImagens, preco_para_dict)
from anuncios.agentes.llm import LLM, imagem_para_conteudo
from anuncios.config import Config
from anuncios.db import Banco, Status
from anuncios.imagens import fotos_do_sku
from anuncios.ml.cliente import MLClient
from anuncios.preco import ResultadoPreco, calcular_preco
from anuncios.regras import validar

MAX_FOTOS = 10
MAX_CONCORRENTES = 20


def com_atributos_fixos(atributos: list[AtributoValor], produto) -> list[AtributoValor]:
    """Atributos do catálogo (SELLER_SKU, GTIN, BRAND) sempre prevalecem sobre os demais."""
    fixos = {"SELLER_SKU": produto.sku}
    if produto.ean:
        fixos["GTIN"] = produto.ean
    if produto.marca:
        fixos["BRAND"] = produto.marca
    attrs = [a for a in atributos if a.id not in fixos]
    return attrs + [AtributoValor(id=k, value_name=v) for k, v in fixos.items()]


def frete_fn_para(produto, ml, listing_type_id: str):
    """Função preço -> frete, ou None se faltam peso/medidas."""
    medidas = _medidas(produto)
    if medidas is None:
        return None
    peso_g, dims = medidas
    return lambda p: ml.custo_frete(p, peso_g, dims, listing_type_id)


@dataclass
class Dependencias:
    banco: Banco
    ml: MLClient
    llm: LLM
    cfg: Config
    coletor: Callable | None = None  # fábrica do coletor da WeDrop (None = não configurado)


def _texto(dados) -> list[dict]:
    return [{"type": "text", "text": json.dumps(dados, ensure_ascii=False, default=str)}]


def _dados_produto(p) -> dict:
    d = asdict(p)
    d["custo"] = str(p.custo)
    return d


def _atributos_resumo(atributos: list[dict]) -> list[dict]:
    return [{
        "id": a.get("id"), "name": a.get("name"),
        "values": [v.get("name") for v in a.get("values") or []],
        "tags": a.get("tags"),
    } for a in atributos]


def _concorrentes_resumo(concorrentes: list[dict]) -> list[dict]:
    return [{
        "title": c.get("title"), "price": c.get("price"),
        "sold_quantity": c.get("sold_quantity"),
        "free_shipping": (c.get("shipping") or {}).get("free_shipping"),
    } for c in concorrentes[:MAX_CONCORRENTES]]


def _medidas(p) -> tuple[int, tuple[int, int, int]] | None:
    vals = (p.peso_kg, p.altura_cm, p.largura_cm, p.comprimento_cm)
    if any(v is None or v <= 0 for v in vals):
        return None
    return round(p.peso_kg * 1000), (round(p.altura_cm), round(p.largura_cm), round(p.comprimento_cm))


def _sem_duplicatas(problemas: list[Problema]) -> list[Problema]:
    vistos, saida = set(), []
    for p in problemas:
        chave = (p.campo, p.mensagem)
        if chave not in vistos:
            vistos.add(chave)
            saida.append(p)
    return saida


class JaAnunciadoNoML(Exception):
    """O SKU já tem um anúncio (não fechado) na conta do ML, criado fora deste sistema."""


def msg_ja_anunciado(item_id: str) -> str:
    return (f"Este SKU já tem um anúncio seu no Mercado Livre ({item_id}), criado fora do sistema. "
            "O sistema não cria um segundo anúncio do mesmo produto (o ML proíbe duplicados) "
            "e não altera o anúncio antigo.")


def gerar_rascunho(anuncio_id: int, deps: Dependencias) -> Rascunho:
    banco, ml, llm, cfg = deps.banco, deps.ml, deps.llm, deps.cfg
    anuncio = banco.anuncio(anuncio_id)
    if anuncio.status not in (Status.em_analise, Status.rascunho):
        raise ValueError(f"Anúncio {anuncio_id} em status {anuncio.status}; esperado em_analise ou rascunho")
    try:
        existente = ml.buscar_item_por_sku(anuncio.sku)
    except Exception as e:
        banco.mudar_status(anuncio_id, Status.em_analise, "falha ao gerar rascunho",
                           erro=f"{type(e).__name__}: {e}")
        raise
    if existente:  # antes de gastar IA
        msg = msg_ja_anunciado(existente)
        banco.mudar_status(anuncio_id, Status.rejeitado, "já anunciado no ML", erro=msg)
        raise JaAnunciadoNoML(msg)
    try:
        r = _gerar(anuncio, deps)
        banco.mudar_status(anuncio_id, Status.rascunho, "rascunho gerado",
                           rascunho_json=r.model_dump_json(), erro="")
        return r
    except Exception as e:
        banco.mudar_status(anuncio_id, Status.em_analise, "falha ao gerar rascunho",
                           erro=f"{type(e).__name__}: {e}")
        raise


def _gerar(anuncio, deps: Dependencias) -> Rascunho:
    banco, ml, llm, cfg = deps.banco, deps.ml, deps.llm, deps.cfg
    custo_antes = getattr(llm, "custo_usd", 0.0)
    produto = banco.produto(anuncio.sku)
    if produto is None:
        raise LookupError(f"Produto {anuncio.sku} não encontrado no catálogo")
    dados_prod = _dados_produto(produto)
    conteudo_forn = banco.conteudo(produto.sku)
    if conteudo_forn:
        dados_prod["descricao_fornecedor"] = conteudo_forn["descricao"]
        dados_prod["especificacoes_fornecedor"] = conteudo_forn["especificacoes"]
    lt = cfg.preco.listing_type_id
    extras: list[Problema] = []

    def aviso(campo: str, msg: str, sev: str = "aviso", origem: str = "gerador") -> None:
        extras.append(Problema(campo=campo, mensagem=msg, severidade=sev,  # type: ignore[arg-type]
                               origem=origem))  # type: ignore[arg-type]

    # 1. categoria
    candidatas = ml.prever_categoria(produto.nome)
    if not candidatas:
        raise LookupError("Preditor de categoria do ML não devolveu candidatas")
    escolha = llm.estruturado(
        "categoria", prompts.SISTEMA_CATEGORIA,
        _texto({"produto": dados_prod, "categorias_candidatas": candidatas}), EscolhaCategoria)
    ids = [c["category_id"] for c in candidatas]
    cat = escolha.category_id
    if cat not in ids:
        cat = ids[0]
        aviso("categoria", f"Categoria escolhida ({escolha.category_id}) fora das candidatas; "
                           f"usada a primeira ({cat})")

    # 2. pesquisa
    atributos = ml.atributos_categoria(cat)
    obrigatorios = ml.atributos_obrigatorios(cat)
    concorrentes = _concorrentes_resumo(ml.buscar_concorrentes(produto.nome))
    tendencias = ml.tendencias(cat)

    # 3. copy e ficha
    copy = llm.estruturado(
        "copy", prompts.SISTEMA_COPY,
        _texto({"produto": dados_prod, "concorrentes": concorrentes, "tendencias": tendencias}), Copy)
    ficha = llm.estruturado(
        "ficha", prompts.SISTEMA_FICHA,
        _texto({"produto": dados_prod, "categoria": cat,
                "atributos_categoria": _atributos_resumo(atributos),
                "obrigatorios": obrigatorios, "concorrentes": concorrentes}), FichaTecnica)
    attrs = com_atributos_fixos(ficha.atributos, produto)

    # 4. preço
    frete_fn = frete_fn_para(produto, ml, lt)
    if frete_fn is None:
        aviso("frete", "sem peso/medidas para calcular frete", "bloqueia", "regra")  # recalculado na aprovação
        frete_fn = lambda p: Decimal("0")  # noqa: E731
    try:
        preco = preco_para_dict(calcular_preco(
            produto.custo, cfg.preco, lambda p: ml.comissao(p, cat, lt), frete_fn))
    except ValueError:
        zero = Decimal("0")
        preco = preco_para_dict(ResultadoPreco(zero, zero, zero, zero, zero, zero, True))

    # 5. imagens
    fotos = sorted(fotos_do_sku(cfg.caminhos.imagens, produto.sku), key=lambda f: f.caminho.name)
    imagens: list[str] = []
    if fotos:
        usadas = fotos[:MAX_FOTOS]
        conteudo = _texto({"produto": dados_prod})
        for f in usadas:
            conteudo.append({"type": "text", "text": f"Arquivo: {f.caminho.name}"})
            conteudo.append(imagem_para_conteudo(str(f.caminho)))
        sel = llm.estruturado("imagens", prompts.SISTEMA_IMAGENS, conteudo, SelecaoImagens)
        por_nome = {f.caminho.name: f for f in usadas}
        # só as fotos que o agente escolheu, na ordem dele (as demais foram rejeitadas)
        nomes = [n for n in dict.fromkeys(sel.ordem) if n in por_nome]
        if nomes:
            imagens = [str(por_nome[n].caminho.resolve()) for n in nomes]
        else:
            aviso("imagens", "Agente de imagens não selecionou fotos; revise as imagens")
            imagens = [produto.imagem_url] if produto.imagem_url else \
                [str(f.caminho.resolve()) for f in usadas]
        principal_ok = sel.principal_conforme
    elif produto.imagem_url:
        aviso("imagens", "sem .zip de fotos; usando apenas a imagem principal do catálogo")
        conteudo = _texto({"produto": dados_prod})
        conteudo.append(imagem_para_conteudo(produto.imagem_url))
        sel = llm.estruturado("imagens", prompts.SISTEMA_IMAGENS, conteudo, SelecaoImagens)
        imagens = [produto.imagem_url]
        principal_ok = sel.principal_conforme
    else:
        aviso("imagens", "sem .zip de fotos")
        principal_ok = True
    if not principal_ok:
        aviso("imagens", "Foto principal pode não atender às regras do ML (fundo branco)")

    # 6. validação e revisão
    r = Rascunho(
        sku=produto.sku, category_id=cat, titulo=copy.titulo.strip(), descricao=copy.descricao,
        atributos=attrs, preco=preco, imagens=imagens, listing_type_id=lt,
        problemas=[], custo_llm_usd=0.0)
    problemas = validar(r, produto, obrigatorios, banco.eans_duplicados(), cfg) + extras
    revisao = llm.estruturado(
        "revisor", prompts.SISTEMA_REVISOR,
        _texto({"rascunho": r.model_dump(), "produto": dados_prod}), Revisao)
    do_revisor = [Problema(campo=p.campo, mensagem=p.mensagem, severidade=p.severidade, origem="revisor")
                  for p in revisao.problemas]
    r.problemas = _sem_duplicatas(problemas + do_revisor)
    r.custo_llm_usd = getattr(llm, "custo_usd", 0.0) - custo_antes
    return r
