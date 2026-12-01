"""Termos que os concorrentes usam nos títulos, e limpeza do nome do produto para a busca."""
import re
import unicodedata
from collections import Counter

# palavras sem valor de busca (artigos, preposições, conjunções)
_IGNORAR = {
    "a", "o", "as", "os", "um", "uma", "uns", "umas", "e", "ou", "de", "da", "do", "das", "dos",
    "em", "no", "na", "nos", "nas", "para", "pra", "por", "com", "sem", "ao", "aos", "à", "às",
}
_RE_PALAVRA = re.compile(r"[^\W_]+(?:[.,][^\W_]+)*", re.UNICODE)
# códigos de fornecedor: com separador (TW883-6, 1.26052.01) ou letras maiúsculas seguidas de dígitos (CO9115676)
_RE_CODIGO = re.compile(r"^(?=.*\d)[A-Z0-9]+(?:[-./][A-Z0-9]+)+$|^[A-Z]{2,}\d{2,}[A-Z0-9]*$")


def _chave(s: str) -> str:
    d = unicodedata.normalize("NFKD", s)
    return "".join(c for c in d if not unicodedata.combining(c)).casefold()


def termos_frequentes(titulos: list[str], limite: int = 15, minimo: int = 2) -> list[str]:
    """Palavras e pares de palavras mais presentes nos títulos (cada título conta uma vez por termo).

    Acentos e maiúsculas não separam termos; devolve a grafia mais comum, em minúsculas.
    Empate: o termo visto primeiro vem antes.
    """
    contagem: Counter[str] = Counter()
    grafias: dict[str, Counter[str]] = {}
    ordem: dict[str, int] = {}
    for titulo in titulos:
        palavras = [p.lower() for p in _RE_PALAVRA.findall(titulo or "")]
        unigramas = [p for p in palavras if _chave(p) not in _IGNORAR]
        bigramas = [f"{a} {b}" for a, b in zip(palavras, palavras[1:])
                    if _chave(a) not in _IGNORAR and _chave(b) not in _IGNORAR]
        vistos: set[str] = set()
        for termo in unigramas + bigramas:
            k = _chave(termo)
            ordem.setdefault(k, len(ordem))
            grafias.setdefault(k, Counter())[termo] += 1
            if k not in vistos:
                vistos.add(k)
                contagem[k] += 1
    escolhidos = sorted((k for k, n in contagem.items() if n >= minimo), key=lambda k: (-contagem[k], ordem[k]))
    return [grafias[k].most_common(1)[0][0] for k in escolhidos[:limite]]


def limpar_nome(nome: str) -> str:
    """Nome do produto sem a variação depois de " - " (cor, tamanho) e sem códigos do fornecedor."""
    base = nome.split(" - ")[0]
    palavras = [p for p in base.split() if not _RE_CODIGO.match(p)]
    return " ".join(palavras)
