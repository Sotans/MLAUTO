"""Orquestra os agentes e gera o rascunho de um anúncio."""
import difflib
import json
import unicodedata
from dataclasses import asdict, dataclass
from typing import Callable
from decimal import Decimal

from anuncios.agentes import prompts
from anuncios.agentes.esquemas import (
    AtributoValor, Copy, EscolhaCategoria, FichaTecnica, Problema, Rascunho, Revisao,
    SelecaoImagens, preco_para_dict)
from anuncios.agentes.llm import LLM, imagem_para_conteudo
from anuncios.agentes.ficha import conferir_atributos, consenso_mesmo_ean, motivo_sem_gtin, resumo_atributos
from anuncios.agentes.termos import limpar_nome, termos_frequentes
from anuncios.config import Config
from anuncios.db import Banco, Status
from anuncios.imagens import fotos_do_sku
from anuncios.ml.cliente import MLClient
from anuncios.preco import ResultadoPreco, calcular_preco
from anuncios.regras import menciona_garantia, problemas_descricao, problemas_titulo, validar

MAX_FOTOS = 10
FOTOS_NA_FICHA = 3
MAX_CONCORRENTES = 20


def com_atributos_fixos(atributos: list[AtributoValor], produto) -> list[AtributoValor]:
    """Atributos do catálogo (SELLER_SKU, GTIN, BRAND) sempre prevalecem sobre os demais."""
    fixos = {"SELLER_SKU": produto.sku}
    if produto.ean:
        fixos["GTIN"] = produto.ean
    if produto.marca:
        fixos["BRAND"] = produto.marca
    attrs = [a for a in atributos if a.id not in fixos]
    return attrs + [AtributoValor(id=k, value_name=v, origem="planilha") for k, v in fixos.items()]


def _com_nomes(attrs: list[AtributoValor], atributos_categoria: list[dict],
               consenso: list[dict]) -> list[AtributoValor]:
    """Acrescenta o nome legível e, para valores do mesmo EAN, quantos vendedores os informam."""
    nomes = {a.get("id"): a.get("name") for a in atributos_categoria}
    vendedores = {c["id"]: c["vendedores"] for c in consenso}
    return [a.model_copy(update={
        "nome": nomes.get(a.id) or a.nome,
        "vendedores": vendedores.get(a.id) if a.origem == "mesmo_ean" else None}) for a in attrs]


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


def _concorrentes_resumo(concorrentes: list[dict]) -> list[dict]:
    return [{
        "title": c.get("title"), "price": c.get("price"),
        "sold_quantity": c.get("sold_quantity"),
        "free_shipping": (c.get("shipping") or {}).get("free_shipping"),
    } for c in concorrentes[:MAX_CONCORRENTES]]


MIN_CONCORRENTES_EAN = 5
LIMIAR_SEMELHANCA = 0.85
MAX_CARACTERES_SEMELHANCA = 5000  # limita o custo da comparação (quadrática no pior caso)


def _descricao_com_problema(descricao: str, conteudo_forn: dict | None) -> bool:
    """Bloqueio, menção a garantia ou cópia quase literal da WeDrop."""
    return bool(problemas_descricao(descricao) or menciona_garantia(descricao) or (
        conteudo_forn and _semelhanca(descricao, conteudo_forn["descricao"]) >= LIMIAR_SEMELHANCA))


def _semelhanca(a: str, b: str) -> float:
    """0 a 1: quanto dois textos são iguais (sem acentos, maiúsculas e espaços extras)."""
    def norm(s: str) -> str:
        d = unicodedata.normalize("NFKD", s)
        return " ".join("".join(c for c in d if not unicodedata.combining(c)).casefold().split())
    if not a.strip() or not b.strip():
        return 0.0
    na, nb = norm(a)[:MAX_CARACTERES_SEMELHANCA], norm(b)[:MAX_CARACTERES_SEMELHANCA]
    # autojunk=False: com o padrão, letras comuns viram "lixo" em textos longos e a semelhança despenca
    return difflib.SequenceMatcher(None, na, nb, autojunk=False).ratio()


def _buscar_concorrentes(ml, produto) -> tuple[list[dict], list[dict]]:
    """(todos, só_do_ean): primeiro pelo EAN (mesmo produto); se vierem poucos, completa pelo nome limpo."""
    achados: list[dict] = []
    if produto.ean:
        achados = list(ml.buscar_concorrentes(produto.ean))
    por_ean = achados[:MAX_CONCORRENTES]
    if len(achados) < MIN_CONCORRENTES_EAN:
        vistos = {c.get("id") or c.get("title") for c in achados}
        for c in ml.buscar_concorrentes(limpar_nome(produto.nome)):
            chave = c.get("id") or c.get("title")
            if chave not in vistos:
                vistos.add(chave)
                achados.append(c)
    return achados[:MAX_CONCORRENTES], por_ean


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


def _ordem_pre_ia(f) -> tuple:
    """Fundo branco primeiro, depois maior resolução (menor lado), depois nome."""
    return (not f.fundo_branco, -min(f.largura, f.altura), f.caminho.name)


def _escolher_fotos(produto, dados_prod: dict, deps: "Dependencias", aviso) -> tuple[list[str], bool]:
    """Escolhe e ordena as fotos; devolve (imagens, principal_conforme)."""
    llm, cfg = deps.llm, deps.cfg
    fotos = sorted(fotos_do_sku(cfg.caminhos.imagens, produto.sku), key=_ordem_pre_ia)
    if not fotos:
        if not produto.imagem_url:
            aviso("imagens", "sem .zip de fotos")
            return [], True
        aviso("imagens", "sem .zip de fotos; usando apenas a imagem principal do catálogo")
        conteudo = _texto({"produto": dados_prod})
        conteudo.append(imagem_para_conteudo(produto.imagem_url))
        sel = llm.estruturado("imagens", prompts.SISTEMA_IMAGENS, conteudo, SelecaoImagens)
        if sel.observacoes.strip():
            aviso("imagens", f"Agente de imagens: {sel.observacoes.strip()}")
        return [produto.imagem_url], sel.principal_conforme

    usadas = fotos[:MAX_FOTOS]
    conteudo = _texto({"produto": dados_prod})
    for f in usadas:
        conteudo.append({"type": "text", "text": (
            f"Arquivo: {f.caminho.name} | {f.largura}x{f.altura} px | "
            f"fundo branco: {'sim' if f.fundo_branco else 'não'}")})
        conteudo.append(imagem_para_conteudo(str(f.caminho)))
    sel = llm.estruturado("imagens", prompts.SISTEMA_IMAGENS, conteudo, SelecaoImagens)
    if sel.observacoes.strip():
        aviso("imagens", f"Agente de imagens: {sel.observacoes.strip()}")
    por_nome = {f.caminho.name: f for f in usadas}
    # só as fotos que o agente escolheu, na ordem dele (as demais foram rejeitadas)
    escolhidas = [por_nome[n] for n in dict.fromkeys(sel.ordem) if n in por_nome]
    if not escolhidas:
        aviso("imagens", "Agente de imagens não selecionou fotos; revise as imagens")
        if produto.imagem_url:
            return [produto.imagem_url], sel.principal_conforme
        escolhidas = list(usadas)
    principal_ok = sel.principal_conforme
    if not escolhidas[0].fundo_branco:
        branca = next((f for f in escolhidas if f.fundo_branco), None)
        if branca:
            escolhidas.remove(branca)
            escolhidas.insert(0, branca)
            # a avaliação da IA era da foto anterior; a nova principal precisa de conferência humana
            aviso("imagens", f"Foto principal trocada por {branca.caminho.name}, que tem fundo branco "
                             f"(a IA tinha escolhido {sel.ordem[0] if sel.ordem else 'outra'}); confira se ela "
                             "não tem texto, logotipo ou moldura")
            principal_ok = True
        else:
            aviso("imagens", "Nenhuma foto com fundo branco; use a ferramenta de imagens do Mercado Livre "
                             "na foto principal", destaque=True)
    return [str(f.caminho.resolve()) for f in escolhidas], principal_ok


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

    def aviso(campo: str, msg: str, sev: str = "aviso", origem: str = "gerador", destaque: bool = False) -> None:
        extras.append(Problema(campo=campo, mensagem=msg, severidade=sev,  # type: ignore[arg-type]
                               origem=origem, destaque=destaque))  # type: ignore[arg-type]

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
    brutos, por_ean = _buscar_concorrentes(ml, produto)
    consenso: list[dict] = []
    if por_ean:
        try:
            consenso = consenso_mesmo_ean(ml.itens([c.get("id") for c in por_ean]))
        except Exception as e:  # noqa: BLE001 - a ficha segue sem essa fonte
            aviso("ficha", f"Não consegui ler a ficha dos anúncios com o mesmo EAN ({type(e).__name__}); "
                           "a ficha usou só o fornecedor e as fotos")
    concorrentes = _concorrentes_resumo(brutos)
    termos = termos_frequentes([c.get("title") or "" for c in brutos])
    tendencias = ml.tendencias(cat)

    # 3. ficha técnica, depois título e descrição (o título usa a ficha)
    pedido_ficha = _texto({"produto": dados_prod, "categoria": cat,
                           "atributos_categoria": resumo_atributos(atributos),
                           "obrigatorios": obrigatorios, "atributos_mesmo_ean": consenso})
    for f in sorted(fotos_do_sku(cfg.caminhos.imagens, produto.sku), key=_ordem_pre_ia)[:FOTOS_NA_FICHA]:
        pedido_ficha.append(imagem_para_conteudo(str(f.caminho)))
    ficha = llm.estruturado("ficha", prompts.SISTEMA_FICHA, pedido_ficha, FichaTecnica)
    aceitos, reprovados = conferir_atributos(ficha.atributos, atributos, consenso)
    for msg in reprovados:
        aviso("ficha", msg)
    if not produto.ean and "GTIN" in obrigatorios:
        motivo = motivo_sem_gtin(atributos)
        if motivo:
            aceitos.append(motivo)
    attrs = _com_nomes(com_atributos_fixos(aceitos, produto), atributos, consenso)
    nomes_attr = {a.get("id"): a.get("name") for a in atributos}
    nome_cat = next((c.get("category_name") for c in candidatas if c.get("category_id") == cat), None)
    pedido_copy = _texto({
        "produto": dados_prod, "categoria": nome_cat or cat,
        "ficha": [{"atributo": nomes_attr.get(a.id) or a.id, "valor": a.value_name} for a in attrs],
        "termos_frequentes": termos, "tendencias": tendencias, "concorrentes": concorrentes})
    copy = llm.estruturado("copy", prompts.SISTEMA_COPY, pedido_copy, Copy)
    reprovado = problemas_titulo(copy.titulo, cfg)
    if reprovado:  # uma nova tentativa, dizendo o que estava errado
        pedido_copy = pedido_copy + [{"type": "text", "text": (
            f"O título anterior foi reprovado: \"{copy.titulo}\". Problemas: {'; '.join(reprovado)}. "
            "Escreva outro título seguindo todas as regras; repita a descrição se ela já estava correta.")}]
        nova = llm.estruturado("copy", prompts.SISTEMA_COPY, pedido_copy, Copy)
        # só o título falhou: a primeira descrição é mantida se não tinha nenhum problema
        copy = nova if _descricao_com_problema(copy.descricao, conteudo_forn) else \
            nova.model_copy(update={"descricao": copy.descricao})
    if conteudo_forn and _semelhanca(copy.descricao, conteudo_forn["descricao"]) >= LIMIAR_SEMELHANCA:
        aviso("descricao", "Descrição muito parecida com a da WeDrop; peça para gerar de novo ou reescreva "
                           "com outras palavras")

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
    imagens, principal_ok = _escolher_fotos(produto, dados_prod, deps, aviso)
    if not principal_ok:
        aviso("imagens", "A IA avaliou que a foto principal pode ter texto, logotipo, moldura ou não "
                         "mostrar bem o produto")

    # 6. validação e revisão
    r = Rascunho(
        sku=produto.sku, category_id=cat, titulo=copy.titulo.strip(), descricao=copy.descricao,
        atributos=attrs, preco=preco, imagens=imagens, listing_type_id=lt,
        problemas=[], custo_llm_usd=0.0, palavras_chave=copy.palavras_chave,
        palavras_descartadas=[d.model_dump() for d in copy.descartadas])
    problemas = validar(r, produto, obrigatorios, banco.eans_duplicados(), cfg) + extras
    revisao = llm.estruturado(
        "revisor", prompts.SISTEMA_REVISOR,
        _texto({"rascunho": r.model_dump(), "produto": dados_prod}), Revisao)
    do_revisor = [Problema(campo=p.campo, mensagem=p.mensagem, severidade=p.severidade, origem="revisor")
                  for p in revisao.problemas]
    r.problemas = _sem_duplicatas(problemas + do_revisor)
    r.custo_llm_usd = getattr(llm, "custo_usd", 0.0) - custo_antes
    return r
