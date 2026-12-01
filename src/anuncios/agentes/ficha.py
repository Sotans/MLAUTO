"""Ficha técnica: consenso dos anúncios com o mesmo EAN e conferência dos atributos devolvidos pela IA."""
import re
import unicodedata
from collections import Counter

from anuncios.agentes.esquemas import AtributoValor

# atributos que identificam o anúncio do outro vendedor, não o produto
_INTERNOS = {"SELLER_SKU", "GTIN", "EMPTY_GTIN_REASON"}


def normalizar(valor: str) -> str:
    """Sem acento, minúsculas e sem espaços (\"220 V\" == \"220v\")."""
    d = unicodedata.normalize("NFKD", valor or "")
    return "".join(c for c in d if not unicodedata.combining(c)).casefold().replace(" ", "")


def consenso_mesmo_ean(itens: list[dict], minimo: int = 2) -> list[dict]:
    """Atributos cujo mesmo valor é informado por pelo menos `minimo` vendedores diferentes."""
    vendedores: dict[str, dict[str, set]] = {}   # id -> valor normalizado -> sellers
    grafia: dict[tuple[str, str], str] = {}
    nomes: dict[str, str] = {}
    for it in itens:
        seller = it.get("seller_id")
        for a in it.get("attributes") or []:
            aid, valor = a.get("id"), (a.get("value_name") or "").strip()
            if not aid or aid in _INTERNOS or not valor:
                continue
            k = normalizar(valor)
            nomes.setdefault(aid, a.get("name") or aid)
            grafia.setdefault((aid, k), valor)
            vendedores.setdefault(aid, {}).setdefault(k, set()).add(seller)
    saida = []
    for aid, por_valor in vendedores.items():
        contagem = Counter({k: len(s) for k, s in por_valor.items()})
        (k, n), *resto = contagem.most_common()
        if resto and resto[0][1] == n:
            continue  # dois valores empatados no topo: não há consenso
        if n >= minimo:
            saida.append({"id": aid, "nome": nomes[aid], "valor": grafia[(aid, k)], "vendedores": n})
    return saida


# ---------------------------------------------------------------- entrada e conferência da IA

# o sistema define estes a partir da planilha; o que a IA devolver para eles é ignorado
_DO_SISTEMA = {"SELLER_SKU", "GTIN", "EMPTY_GTIN_REASON"}
# atributos que podem vir da foto: ids conhecidos do ML ou nomes com estas palavras inteiras
_IDS_VISUAIS = {"COLOR", "MAIN_COLOR", "SECONDARY_COLOR", "SHAPE", "PIECES_NUMBER", "UNITS_PER_PACK"}
_RE_NOME_VISUAL = re.compile(
    r"\b(?:cor|cores|formato)\b|\bquantidade de (?:pecas|unidades)\b|\b(?:pecas|unidades)\b")
_ORIGENS_DA_IA = {"fornecedor", "foto", "mesmo_ean"}
_PRECEDENCIA = {"fornecedor": 0, "mesmo_ean": 1, "foto": 2}
_RE_NUMERO_UNIDADE = re.compile(r"^\s*(\d+(?:[.,]\d+)*)\s*([^\d\s].*?)\s*$")


def resumo_atributos(atributos: list[dict]) -> list[dict]:
    """O que o agente precisa saber de cada atributo da categoria."""
    saida = []
    for a in atributos:
        tags = a.get("tags") or {}
        saida.append({
            "id": a.get("id"), "nome": a.get("name"), "tipo": a.get("value_type"),
            "valores": [v.get("name") for v in a.get("values") or []],
            "unidades": [u.get("name") or u.get("id") for u in a.get("allowed_units") or []],
            "obrigatorio": bool(tags.get("required") or tags.get("catalog_required")),
            "relevancia": a.get("relevance"),
        })
    return saida


def _eh_visual(aid: str, nome: str) -> bool:
    d = unicodedata.normalize("NFKD", nome or "")
    n = "".join(c for c in d if not unicodedata.combining(c)).casefold()
    return aid in _IDS_VISUAIS or bool(_RE_NOME_VISUAL.search(n))


def _numero(texto: str) -> str:
    """\"1.000\" -> \"1000\" (milhar), \"1,5\" -> \"1.5\" (decimal)."""
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", texto):
        return texto.replace(".", "")
    return texto.replace(",", ".")


def conferir_atributos(attrs: list[AtributoValor], atributos_categoria: list[dict],
                       consenso: list[dict]) -> tuple[list[AtributoValor], list[str]]:
    """Mantém só valores sustentados pela fonte declarada e no formato do ML; devolve (aceitos, avisos)."""
    defs = {a.get("id"): a for a in atributos_categoria}
    por_consenso = {c["id"]: normalizar(c["valor"]) for c in consenso}
    escolhidos: dict[str, AtributoValor] = {}
    # a IA só declara fornecedor, foto ou mesmo_ean; nome é sempre o da categoria (preenchido depois)
    attrs = [a.model_copy(update={"origem": a.origem if a.origem in _ORIGENS_DA_IA else "fornecedor",
                                  "nome": None, "vendedores": None}) for a in attrs]
    for a in attrs:  # um valor por atributo, pela fonte de maior precedência
        atual = escolhidos.get(a.id)
        if atual is None or _PRECEDENCIA.get(a.origem, 0) < _PRECEDENCIA.get(atual.origem, 0):
            escolhidos[a.id] = a
    aceitos, avisos = [], []
    for a in escolhidos.values():
        if a.id in _DO_SISTEMA:
            continue
        d = defs.get(a.id)
        if d is None:
            avisos.append(f"Atributo {a.id} não existe nesta categoria; descartado")
            continue
        nome, valor = d.get("name") or a.id, a.value_name.strip()
        if a.origem == "mesmo_ean" and por_consenso.get(a.id) != normalizar(valor):
            avisos.append(f"{nome}: \"{valor}\" não bate com o consenso dos anúncios com o mesmo EAN; descartado")
            continue
        if a.origem == "foto" and not _eh_visual(a.id, nome):
            avisos.append(f"{nome}: só cor, formato e quantidade podem vir da foto; descartado")
            continue
        tipo = d.get("value_type")
        if tipo == "list" or (tipo == "boolean" and d.get("values")):
            certo = next((v.get("name") for v in d.get("values") or []
                          if normalizar(v.get("name") or "") == normalizar(valor)), None)
            if certo is None:
                avisos.append(f"{nome}: \"{valor}\" não está entre os valores aceitos pelo ML; descartado")
                continue
            valor = certo
        elif tipo == "number_unit":
            m = _RE_NUMERO_UNIDADE.match(valor)
            unidades = {normalizar(u.get("name") or u.get("id") or ""): (u.get("name") or u.get("id"))
                        for u in d.get("allowed_units") or []}
            unidade = unidades.get(normalizar(m.group(2))) if m else None
            if not m or (unidades and unidade is None):
                avisos.append(f"{nome}: \"{valor}\" fora do formato número e unidade aceita; descartado")
                continue
            valor = f"{_numero(m.group(1))} {unidade or m.group(2)}"
        aceitos.append(a.model_copy(update={"value_name": valor}))
    return aceitos, avisos


def motivo_sem_gtin(atributos_categoria: list[dict]) -> AtributoValor | None:
    """O valor de EMPTY_GTIN_REASON que diz que o produto não tem código, como a categoria define."""
    d = next((a for a in atributos_categoria if a.get("id") == "EMPTY_GTIN_REASON"), None)
    for v in (d or {}).get("values") or []:
        n = normalizar(v.get("name") or "")
        if "naotem" in n or "naopossui" in n or "semcodigo" in n:
            return AtributoValor(id="EMPTY_GTIN_REASON", value_name=v["name"], origem="planilha")
    return None
