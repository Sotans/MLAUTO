"""Ficha técnica: consenso dos anúncios com o mesmo EAN e conferência dos atributos devolvidos pela IA."""
import unicodedata
from collections import Counter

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
        k, n = max(contagem.items(), key=lambda kv: kv[1])  # empate: o primeiro visto (dict mantém ordem)
        if n >= minimo:
            saida.append({"id": aid, "nome": nomes[aid], "valor": grafia[(aid, k)], "vendedores": n})
    return saida
