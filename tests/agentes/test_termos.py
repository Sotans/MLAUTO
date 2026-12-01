from anuncios.agentes.termos import limpar_nome, termos_frequentes

TITULOS = [
    "Cafeteira Francesa Prensa 350ml Vidro Inox",
    "Cafeteira Francesa de Vidro 600ml com Filtro Inox",
    "Prensa Francesa Cafeteira Vidro Borossilicato 1 Litro",
    "Chaleira Elétrica 1,8L Inox",
]


def test_conta_por_titulo_e_exige_minimo_de_dois():
    t = termos_frequentes(TITULOS)
    assert t[0] in ("cafeteira", "vidro", "francesa")  # aparecem em 3 títulos
    assert "chaleira" not in t  # só 1 título
    assert "cafeteira francesa" in t  # bigrama em 2 títulos


def test_ignora_artigos_e_preposicoes():
    t = termos_frequentes(TITULOS)
    assert "de" not in t and "com" not in t


def test_repeticao_no_mesmo_titulo_conta_uma_vez():
    t = termos_frequentes(["Inox Inox Inox", "Panela"])
    assert t == []


def test_limite():
    titulos = [" ".join(f"t{i}" for i in range(30))] * 2
    assert len(termos_frequentes(titulos, limite=15)) == 15


def test_ignora_acentos_e_maiusculas_na_contagem():
    assert "eletrica" in termos_frequentes(["Panela Elétrica", "panela eletrica 5L"]) or \
        "elétrica" in termos_frequentes(["Panela Elétrica", "panela eletrica 5L"])


def test_lista_vazia():
    assert termos_frequentes([]) == []


def test_limpar_nome_remove_cor_e_codigos():
    assert limpar_nome("Fogareiro Portátil Flex a Gás - Azul") == "Fogareiro Portátil Flex a Gás"
    assert limpar_nome("Kit Bloco TW883-6 Magnético 63 Peças") == "Kit Bloco Magnético 63 Peças"
    assert limpar_nome("  Barraca de Camping  Impermeável ") == "Barraca de Camping Impermeável"
