"""Aprovação, publicação pausada, mapeamento e ativação de anúncios."""
from decimal import Decimal
from pathlib import Path

from anuncios.agentes.esquemas import Rascunho
from anuncios.agentes.gerador import Dependencias
from anuncios.db import Anuncio, Status
from anuncios.regras import validar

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


def aprovar(anuncio_id: int, deps: Dependencias, rascunho_editado: Rascunho | None = None) -> None:
    a = _anuncio(deps, anuncio_id, {Status.rascunho}, "aprovar")
    r = rascunho_editado if rascunho_editado is not None else _rascunho(a)
    if r.sku != a.sku:
        raise TransicaoInvalida(f"Rascunho do SKU {r.sku} não pertence ao anúncio do SKU {a.sku}")
    produto = deps.banco.produto(a.sku)
    if produto is None:
        raise TransicaoInvalida(f"Produto {a.sku} não está no catálogo")
    obrigatorios = deps.ml.atributos_obrigatorios(r.category_id)
    r = r.model_copy(update={"problemas": validar(
        r, produto, obrigatorios, deps.banco.eans_duplicados(), deps.cfg)})
    bloqueios = _bloqueios(r)
    if bloqueios:
        deps.banco.mudar_status(anuncio_id, Status.rascunho, "aprovação recusada: " + "; ".join(bloqueios),
                                rascunho_json=r.model_dump_json())
        raise TransicaoInvalida("Problemas bloqueantes: " + "; ".join(bloqueios))
    deps.banco.mudar_status(anuncio_id, Status.aprovado, rascunho_json=r.model_dump_json())


def rejeitar(anuncio_id: int, deps: Dependencias, motivo: str) -> None:
    _anuncio(deps, anuncio_id, {Status.rascunho}, "rejeitar")
    deps.banco.mudar_status(anuncio_id, Status.rejeitado, motivo, erro=motivo)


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


def publicar(anuncio_id: int, deps: Dependencias) -> None:
    banco = deps.banco
    a = _anuncio(deps, anuncio_id,
                 {Status.aprovado, Status.publicado_pausado, Status.erro_publicacao}, "publicar")
    r = _rascunho(a)
    if _bloqueios(r) or r.preco.get("abaixo_do_piso"):
        raise TransicaoInvalida("Rascunho com problema bloqueante ou preço abaixo do piso")
    _checar_produto(deps, a.sku)

    item_id = a.ml_item_id
    status = a.status
    try:
        if not item_id and status == Status.erro_publicacao:
            achado = deps.ml.buscar_item_por_sku(a.sku)
            if achado:
                item_id = achado
                banco.mudar_status(anuncio_id, Status.publicado_pausado,
                                   "item existente adotado pelo SKU", ml_item_id=item_id)
                status = Status.publicado_pausado
    except Exception as e:
        banco.mudar_status(anuncio_id, Status.erro_publicacao, erro=_erro(e))
        return

    if not item_id:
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
        status = Status.publicado_pausado
        try:
            if resp.get("status") != "paused":
                deps.ml.mudar_status_item(item_id, "paused")
        except Exception as e:
            banco.mudar_status(anuncio_id, Status.erro_publicacao, erro=_erro(e))
            return

    try:
        deps.ml.definir_descricao(item_id, r.descricao)
        atual = deps.ml.status_item(item_id)
        if atual != "paused":
            raise RuntimeError(f"item {item_id} não está pausado (status: {atual})")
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
