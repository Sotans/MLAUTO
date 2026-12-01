"""Regras determinísticas de validação de rascunhos."""
import re
import unicodedata

from anuncios.agentes.esquemas import Problema, Rascunho
from anuncios.catalogo.modelos import ProdutoCatalogo
from anuncios.config import Config

_LIMITE_TITULO = 60

_RE_URL = re.compile(r"https?|www\.|\b\w+\.(?:com|br|net)\b")
_RE_EMAIL = re.compile(r"[\w.+-]+@[\w-]+")
_RE_TELEFONE = re.compile(r"(?<!\d)(?:\d[\s.\-()]*){8,}")
_RE_WHATSAPP = re.compile(r"\b(?:whatsapp|zap)\b")
_RE_HTML = re.compile(r"<[a-zA-Z/][^>]*>")


def _norm(s: str) -> str:
    d = unicodedata.normalize("NFKD", s)
    return "".join(c for c in d if not unicodedata.combining(c)).casefold()


def _contem_termo(texto: str, termos: list[str]) -> str | None:
    t = _norm(texto)
    for termo in termos:
        if _norm(termo) in t:
            return termo
    return None


def _descricao_proibida(desc: str) -> str | None:
    n = _norm(desc)
    for rx, nome in ((_RE_URL, "URL"), (_RE_EMAIL, "e-mail"), (_RE_TELEFONE, "telefone"),
                     (_RE_WHATSAPP, "WhatsApp"), (_RE_HTML, "tag HTML")):
        if rx.search(n):
            return nome
    return None


def problemas_titulo(titulo: str, cfg: Config) -> list[str]:
    """Regras fixas do título (as mesmas que bloqueiam a aprovação)."""
    t = titulo.strip()
    ps = []
    if not t:
        ps.append("Título vazio")
    elif len(t) > _LIMITE_TITULO:
        ps.append(f"Título com mais de {_LIMITE_TITULO} caracteres ({len(t)})")
    termo = _contem_termo(titulo, cfg.termos_proibidos_titulo)
    if termo:
        ps.append(f"Título contém termo proibido: {termo}")
    return ps


_RE_GARANTIA = re.compile(r"\bgarantia")


def menciona_garantia(descricao: str) -> bool:
    return bool(_RE_GARANTIA.search(_norm(descricao)))


def problemas_descricao(descricao: str) -> list[str]:
    """Regras fixas da descrição que bloqueiam a aprovação."""
    if not descricao.strip():
        return ["Descrição vazia"]
    achado = _descricao_proibida(descricao)
    return [f"Descrição contém {achado} (proibido pelo Mercado Livre)"] if achado else []


def problemas_do_produto(produto: ProdutoCatalogo, eans_duplicados: set[str]) -> list[Problema]:
    """Alertas do catálogo que sempre bloqueiam (conferidos na aprovação, publicação e ativação)."""
    ps: list[Problema] = []
    if produto.ean and produto.ean in eans_duplicados:
        ps.append(Problema(campo="ean", mensagem="EAN repetido em outro produto do catálogo",
                           severidade="bloqueia"))
    if "sku_duplicado" in produto.alertas:
        ps.append(Problema(campo="sku", mensagem="SKU repetido na planilha do fornecedor",
                           severidade="bloqueia"))
    if "custo_invalido" in produto.alertas:
        ps.append(Problema(campo="preco", mensagem="Custo do fornecedor inválido na planilha",
                           severidade="bloqueia"))
    return ps


def validar(r: Rascunho, produto: ProdutoCatalogo, obrigatorios: list[str],
            eans_duplicados: set[str], cfg: Config) -> list[Problema]:
    ps: list[Problema] = []

    def add(campo: str, msg: str, sev: str = "bloqueia") -> None:
        ps.append(Problema(campo=campo, mensagem=msg, severidade=sev))  # type: ignore[arg-type]

    for msg in problemas_titulo(r.titulo, cfg):
        add("titulo", msg)

    for msg in problemas_descricao(r.descricao):
        add("descricao", msg)
    if menciona_garantia(r.descricao):
        add("descricao", "Descrição menciona garantia, que a loja não oferece", "aviso")

    presentes = {a.id for a in r.atributos}
    for oid in obrigatorios:
        if oid == "GTIN" and "EMPTY_GTIN_REASON" in presentes:
            continue  # produto sem código de barras, com o motivo que o ML aceita
        if oid not in presentes:
            add("atributos", f"Atributo obrigatório ausente: {oid}")

    ps.extend(problemas_do_produto(produto, eans_duplicados))

    if r.preco.get("abaixo_do_piso"):
        add("preco", "Preço abaixo do piso de margem")

    if not r.imagens:
        add("imagens", "Nenhuma imagem")

    if _contem_termo(produto.nome, cfg.termos_licenciados) or \
            _contem_termo(r.titulo, cfg.termos_licenciados):
        add("titulo", "Possível produto licenciado", "aviso")

    if "peso_invalido" in produto.alertas:
        add("peso", "Peso inválido na planilha do fornecedor", "aviso")
    if "dimensao_invalida" in produto.alertas:
        add("dimensoes", "Dimensões inválidas na planilha do fornecedor", "aviso")
    return ps
