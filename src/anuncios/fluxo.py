"""Aprovação, publicação pausada, mapeamento e ativação de anúncios."""
from decimal import Decimal
from pathlib import Path

from anuncios.agentes.esquemas import Problema, Rascunho, preco_para_dict
from anuncios.agentes.gerador import (
    Dependencias, com_atributos_fixos, frete_fn_para, msg_ja_anunciado)
from anuncios.db import MARCA_CRIACAO, Anuncio, Status  # noqa: F401 (MARCA_CRIACAO reexportado)
from anuncios.preco import avaliar_preco
from anuncios.regras import problemas_do_produto, validar

MSG_INDISPONIVEL = "Produto indisponível no fornecedor — anúncio não ativado"


class TransicaoInvalida(Exception):
    """A operação não é permitida no estado atual do anúncio."""


def _erro(e: Exception) -> str:
    return f"{type(e).__name__}: {e}"


def _anuncio(deps: Dependencias, anuncio_id: int, permitidos: set[Status], acao: str) -> Anuncio:
    a = deps.banco.anuncio(anuncio_id)
    if a.status not in permitidos:
        raise TransicaoInvalida(f"Não é possível {acao} anúncio em '{a.status.value}'")
    return a


def _rascunho(a: Anuncio) -> Rascunho:
    if not a.rascunho:
        raise TransicaoInvalida("Anúncio sem rascunho")
    return Rascunho.model_validate(a.rascunho)


def _bloqueios(r: Rascunho) -> list[str]:
    return [p.mensagem for p in r.problemas if p.severidade == "bloqueia"]


def _checar_produto(deps: Dependencias, sku: str) -> None:
    p = deps.banco.produto(sku)
    if p is None or deps.banco.produto_removido(sku) or not p.disponivel:
        raise TransicaoInvalida("Produto indisponível ou removido do catálogo do fornecedor")


def _preco_atual(r: Rascunho) -> Decimal:
    try:
        return Decimal(str(r.preco["preco"]))
    except Exception:
        return Decimal("0")


def _reavaliar_preco(r: Rascunho, produto, deps: Dependencias) -> tuple[dict, list[Problema]]:
    """Decompõe o preço do rascunho com o custo atual do catálogo, comissão e frete do ML."""
    cat, lt = r.category_id, r.listing_type_id
    frete_fn = frete_fn_para(produto, deps.ml, lt)
    extra: list[Problema] = []
    if frete_fn is None:
        extra.append(Problema(campo="frete", mensagem="sem peso/medidas para calcular frete",
                              severidade="bloqueia"))
        frete_fn = lambda p: Decimal("0")  # noqa: E731
    preco_atual = _preco_atual(r)
    novo_preco = preco_para_dict(avaliar_preco(
        preco_atual, produto.custo, deps.cfg.preco,
        lambda p: deps.ml.comissao(p, cat, lt), frete_fn))
    if novo_preco["preco"] == "0":
        novo_preco["preco"] = str(preco_atual)  # mantém o valor informado para o editor ver
    return novo_preco, extra


def verificar_margem(a: Anuncio, deps: Dependencias) -> list[str]:
    """Bloqueios do preço e do catálogo atuais: piso de margem com o custo de hoje e alertas
    determinísticos do produto. Lista vazia = pode seguir."""
    r = _rascunho(a)
    produto = deps.banco.produto(a.sku)
    if produto is None:
        return [f"Produto {a.sku} não está no catálogo"]
    preco, extra = _reavaliar_preco(r, produto, deps)
    msgs = [p.mensagem for p in extra]
    if preco["abaixo_do_piso"]:
        msgs.append(f"Preço R$ {_preco_atual(r):.2f} abaixo do piso de margem com o custo atual "
                    f"(R$ {produto.custo:.2f}; lucro R$ {Decimal(preco['lucro']):.2f})")
    msgs += [p.mensagem for p in problemas_do_produto(produto, deps.banco.eans_duplicados())]
    return msgs


SUFIXO_LIBERADO = " (liberado pelo operador)"


def _problemas_dos_agentes(r: Rascunho, liberar_revisor: bool) -> list[Problema]:
    """Problemas não determinísticos (revisor/gerador) seguem no rascunho; com liberação do
    operador, os bloqueantes viram aviso."""
    saida = []
    for p in r.problemas:
        if p.origem == "regra":
            continue  # recalculados a seguir
        if liberar_revisor and p.severidade == "bloqueia":
            p = p.model_copy(update={"severidade": "aviso", "mensagem": p.mensagem + SUFIXO_LIBERADO})
        saida.append(p)
    return saida


def aprovar(anuncio_id: int, deps: Dependencias, rascunho_editado: Rascunho | None = None,
            liberar_revisor: bool = False) -> None:
    """Regras determinísticas sempre bloqueiam; bloqueios do revisor (IA) só passam com
    `liberar_revisor=True`."""
    a = _anuncio(deps, anuncio_id, {Status.rascunho}, "aprovar")
    r = rascunho_editado if rascunho_editado is not None else _rascunho(a)
    if r.sku != a.sku:
        raise TransicaoInvalida(f"Rascunho do SKU {r.sku} não pertence ao anúncio do SKU {a.sku}")
    dos_agentes = _problemas_dos_agentes(r, liberar_revisor)
    produto = deps.banco.produto(a.sku)
    if produto is None:
        raise TransicaoInvalida(f"Produto {a.sku} não está no catálogo")
    novo_preco, extra = _reavaliar_preco(r, produto, deps)
    r = r.model_copy(update={"preco": novo_preco,
                             "atributos": com_atributos_fixos(r.atributos, produto)})
    obrigatorios = deps.ml.atributos_obrigatorios(r.category_id)
    r = r.model_copy(update={"problemas": extra + validar(
        r, produto, obrigatorios, deps.banco.eans_duplicados(), deps.cfg) + dos_agentes})
    bloqueios = _bloqueios(r)
    if bloqueios:
        deps.banco.mudar_status(anuncio_id, Status.rascunho, "aprovação recusada: " + "; ".join(bloqueios),
                                rascunho_json=r.model_dump_json())
        dica = ""
        if any(p.severidade == "bloqueia" for p in dos_agentes):
            dica = (" (bloqueios do revisor/IA podem ser liberados marcando "
                    "'Ignorar bloqueios do revisor (IA)')")
        raise TransicaoInvalida("Problemas bloqueantes: " + "; ".join(bloqueios) + dica)
    deps.banco.mudar_status(anuncio_id, Status.aprovado, rascunho_json=r.model_dump_json(), erro=None)


def rejeitar(anuncio_id: int, deps: Dependencias, motivo: str) -> None:
    _anuncio(deps, anuncio_id, {Status.rascunho}, "rejeitar")
    deps.banco.mudar_status(anuncio_id, Status.rejeitado, motivo, erro=motivo)


def reabrir(anuncio_id: int, deps: Dependencias) -> None:
    """rejeitado -> em_analise (pode ser analisado de novo no Catálogo)."""
    _anuncio(deps, anuncio_id, {Status.rejeitado}, "reabrir")
    deps.banco.mudar_status(anuncio_id, Status.em_analise, "reaberto pelo operador", erro=None)


def voltar_para_rascunho(anuncio_id: int, deps: Dependencias) -> None:
    """erro_publicacao sem item no ML -> rascunho, para corrigir e aprovar de novo."""
    a = _anuncio(deps, anuncio_id, {Status.erro_publicacao}, "voltar para rascunho")
    if a.ml_item_id:
        raise TransicaoInvalida(f"Já existe o item {a.ml_item_id} no Mercado Livre; "
                                "use Descartar item no ML ou Tentar de novo")
    deps.banco.mudar_status(anuncio_id, Status.rascunho, "voltou para rascunho", erro=None)


def descartar_item(anuncio_id: int, deps: Dependencias) -> None:
    """Fecha o item no ML (definitivo) e volta o anúncio para rascunho sem item."""
    a = _anuncio(deps, anuncio_id, {Status.erro_publicacao, Status.aguardando_mapeamento},
                 "descartar o item de")
    if not a.ml_item_id:
        raise TransicaoInvalida("Anúncio sem item no Mercado Livre")
    try:
        deps.ml.mudar_status_item(a.ml_item_id, "closed")
        atual = deps.ml.status_item(a.ml_item_id)
        if atual != "closed":
            raise RuntimeError(f"item {a.ml_item_id} não foi fechado (status: {atual})")
    except Exception as e:
        deps.banco.mudar_status(anuncio_id, a.status, "falha ao descartar item", erro=_erro(e))
        raise
    deps.banco.mudar_status(anuncio_id, Status.rascunho, f"item {a.ml_item_id} fechado no ML",
                            ml_item_id=None, erro=None)


def montar_payload(r: Rascunho, imagens_ml: list[dict]) -> dict:
    return {
        "title": r.titulo,
        "category_id": r.category_id,
        "price": float(Decimal(str(r.preco["preco"])).quantize(Decimal("0.01"))),
        "currency_id": "BRL",
        "available_quantity": 1,  # só enquanto pausado; o estoque real vem após o mapeamento
        "buying_mode": "buy_it_now",
        "condition": "new",
        "listing_type_id": r.listing_type_id,
        "status": "paused",
        "pictures": imagens_ml,
        "attributes": [{"id": x.id, "value_name": x.value_name} for x in r.atributos],
    }


def _imagens_ml(r: Rascunho, deps: Dependencias) -> list[dict]:
    out = []
    for img in r.imagens:
        if img.startswith(("http://", "https://")):
            out.append({"source": img})
        else:
            out.append({"id": deps.ml.subir_imagem(Path(img))})
    return out


def _recuperar_item(deps: Dependencias, sku: str) -> str | None:
    try:
        return deps.ml.buscar_item_por_sku(sku)
    except Exception:
        return None


def _garantir_pausado(deps: Dependencias, item_id: str) -> None:
    if deps.ml.status_item(item_id) == "paused":
        return
    deps.ml.mudar_status_item(item_id, "paused")
    atual = deps.ml.status_item(item_id)
    if atual != "paused":
        raise RuntimeError(f"item {item_id} não está pausado (status: {atual})")


def _recusar_por_margem(deps: Dependencias, a: Anuncio, item_id: str | None, msgs: list[str]) -> None:
    texto = "Margem/catálogo mudou desde a aprovação: " + "; ".join(msgs)
    if not item_id:
        deps.banco.mudar_status(a.id, Status.rascunho, "publicação recusada", erro=texto)
        raise TransicaoInvalida(texto + ". Anúncio voltou para rascunho; revise e aprove de novo.")
    try:  # o item já existe no ML: mantém pausado
        _garantir_pausado(deps, item_id)
    except Exception as e:
        texto += f" (falha ao confirmar pausa: {_erro(e)})"
    deps.banco.mudar_status(a.id, Status.erro_publicacao, "publicação recusada", erro=texto,
                            ml_item_id=item_id)
    raise TransicaoInvalida(texto)


def publicar(anuncio_id: int, deps: Dependencias) -> None:
    banco = deps.banco
    a = _anuncio(deps, anuncio_id,
                 {Status.aprovado, Status.publicado_pausado, Status.erro_publicacao}, "publicar")
    r = _rascunho(a)
    if _bloqueios(r) or r.preco.get("abaixo_do_piso"):
        raise TransicaoInvalida("Rascunho com problema bloqueante ou preço abaixo do piso")
    _checar_produto(deps, a.sku)

    item_id = a.ml_item_id
    if not item_id:
        # um item deste SKU pode já existir (falha anterior sem resposta): nunca duplicar
        try:
            achado = deps.ml.buscar_item_por_sku(a.sku)
        except Exception as e:
            banco.mudar_status(anuncio_id, Status.erro_publicacao, erro=_erro(e))
            return
        if achado and not banco.tentou_criar(anuncio_id):
            # anúncio antigo, criado fora do sistema: nunca adotar nem alterar
            msg = msg_ja_anunciado(achado)
            banco.mudar_status(anuncio_id, Status.rejeitado, "já anunciado no ML", erro=msg)
            raise TransicaoInvalida(msg)
        if achado:
            item_id = achado
            banco.mudar_status(anuncio_id, Status.publicado_pausado,
                               "item existente adotado pelo SKU", ml_item_id=item_id)

    try:
        bloqueios = verificar_margem(a, deps)
    except Exception as e:
        banco.mudar_status(anuncio_id, Status.erro_publicacao, erro=_erro(e),
                           **({"ml_item_id": item_id} if item_id else {}))
        return
    if bloqueios:
        _recusar_por_margem(deps, a, item_id, bloqueios)

    if not item_id:
        banco.mudar_status(anuncio_id, banco.anuncio(anuncio_id).status, MARCA_CRIACAO)
        try:
            resp = deps.ml.criar_item(montar_payload(r, _imagens_ml(r, deps)))
            item_id = resp["id"]
        except Exception as e:
            # pode ter sido criado antes da falha: guarda o id para a próxima tentativa continuar dele
            achado = _recuperar_item(deps, a.sku)
            campos = {"ml_item_id": achado} if achado else {}
            banco.mudar_status(anuncio_id, Status.erro_publicacao, erro=_erro(e), **campos)
            return
        banco.mudar_status(anuncio_id, Status.publicado_pausado, "item criado", ml_item_id=item_id)

    try:
        _garantir_pausado(deps, item_id)
        deps.ml.definir_descricao(item_id, r.descricao)
        _garantir_pausado(deps, item_id)
    except Exception as e:
        banco.mudar_status(anuncio_id, Status.erro_publicacao, erro=_erro(e))
        return
    banco.mudar_status(anuncio_id, Status.aguardando_mapeamento, erro=None)


def _tentar_ativar(deps: Dependencias, a: Anuncio) -> None:
    """mapeado -> ativo; qualquer falha deixa o anúncio em mapeado com o erro."""
    p = deps.banco.produto(a.sku)
    if p is None or deps.banco.produto_removido(a.sku) or not p.disponivel:
        deps.banco.mudar_status(a.id, Status.mapeado, "não ativado", erro=MSG_INDISPONIVEL)
        return
    try:
        bloqueios = verificar_margem(a, deps)
    except Exception as e:
        deps.banco.mudar_status(a.id, Status.mapeado, "falha ao conferir margem", erro=_erro(e))
        return
    if bloqueios:
        deps.banco.mudar_status(a.id, Status.mapeado, "não ativado",
                                erro="Não ativado: " + "; ".join(bloqueios))
        return
    try:
        deps.ml.mudar_status_item(a.ml_item_id, "active")
    except Exception as e:
        deps.banco.mudar_status(a.id, Status.mapeado, "falha ao ativar", erro=_erro(e))
        return
    deps.banco.mudar_status(a.id, Status.ativo, erro=None)


def marcar_mapeado(anuncio_id: int, deps: Dependencias) -> None:
    _anuncio(deps, anuncio_id, {Status.aguardando_mapeamento}, "marcar como mapeado")
    deps.banco.mudar_status(anuncio_id, Status.mapeado)
    _tentar_ativar(deps, deps.banco.anuncio(anuncio_id))


def ativar(anuncio_id: int, deps: Dependencias) -> None:
    a = _anuncio(deps, anuncio_id, {Status.mapeado}, "ativar")
    if not a.ml_item_id:
        raise TransicaoInvalida("Anúncio sem item no Mercado Livre")
    _checar_produto(deps, a.sku)
    _tentar_ativar(deps, a)
    if deps.banco.anuncio(anuncio_id).status != Status.ativo:
        raise TransicaoInvalida(deps.banco.anuncio(anuncio_id).erro or "Não foi possível ativar")
