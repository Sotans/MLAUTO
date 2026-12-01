from anuncios.agentes.ficha import consenso_mesmo_ean


def item(seller, **attrs):
    return {"id": f"MLB{seller}", "seller_id": seller,
            "attributes": [{"id": k, "name": k.title(), "value_name": v} for k, v in attrs.items()]}


def test_consenso_exige_dois_vendedores_com_mesmo_valor():
    itens = [item(1, VOLTAGE="220V", COLOR="Preto"), item(2, VOLTAGE="220 v", COLOR="Branco"),
             item(3, VOLTAGE="110V")]
    c = consenso_mesmo_ean(itens)
    assert c == [{"id": "VOLTAGE", "nome": "Voltage", "valor": "220V", "vendedores": 2}]


def test_mesmo_vendedor_com_dois_anuncios_conta_uma_vez():
    assert consenso_mesmo_ean([item(1, COLOR="Preto"), item(1, COLOR="Preto")]) == []


def test_ignora_valores_vazios_e_atributos_internos():
    itens = [item(1, COLOR="", SELLER_SKU="A1", GTIN="789"), item(2, COLOR="", SELLER_SKU="A1", GTIN="789")]
    assert consenso_mesmo_ean(itens) == []


def test_valor_mais_informado_vence():
    itens = [item(1, MATERIAL="Vidro"), item(2, MATERIAL="vidro"), item(3, MATERIAL="Vidro"),
             item(4, MATERIAL="Inox"), item(5, MATERIAL="Inox")]
    assert consenso_mesmo_ean(itens) == [{"id": "MATERIAL", "nome": "Material", "valor": "Vidro", "vendedores": 3}]


def test_sem_itens():
    assert consenso_mesmo_ean([]) == []


# ---------------------------------------------------------------- conferência

from anuncios.agentes.esquemas import AtributoValor
from anuncios.agentes.ficha import conferir_atributos, motivo_sem_gtin, resumo_atributos

CATEGORIA = [
    {"id": "COLOR", "name": "Cor", "value_type": "list", "values": [{"name": "Preto"}, {"name": "Branco"}],
     "tags": {}},
    {"id": "MATERIAL", "name": "Material", "value_type": "string", "values": [], "tags": {}},
    {"id": "CAPACITY", "name": "Capacidade", "value_type": "number_unit",
     "allowed_units": [{"id": "mL", "name": "mL"}, {"id": "L", "name": "L"}], "tags": {}},
    {"id": "VOLTAGE", "name": "Voltagem", "value_type": "string", "tags": {"required": True}, "relevance": 1},
    {"id": "PIECES_NUMBER", "name": "Quantidade de peças", "value_type": "number", "tags": {}},
    {"id": "EMPTY_GTIN_REASON", "name": "Motivo de GTIN vazio", "value_type": "list",
     "values": [{"id": "1", "name": "O produto é um kit"}, {"id": "2", "name": "O produto não tem código cadastrado"}]},
]
CONSENSO = [{"id": "VOLTAGE", "nome": "Voltagem", "valor": "220V", "vendedores": 3}]


def av(i, v, o=None):
    return AtributoValor(id=i, value_name=v, origem=o)


def conferir(attrs):
    return conferir_atributos(attrs, CATEGORIA, CONSENSO)


def test_resumo_atributos_traz_tipo_unidades_e_obrigatorio():
    r = {a["id"]: a for a in resumo_atributos(CATEGORIA)}
    assert r["CAPACITY"]["tipo"] == "number_unit" and r["CAPACITY"]["unidades"] == ["mL", "L"]
    assert r["COLOR"]["valores"] == ["Preto", "Branco"]
    assert r["VOLTAGE"]["obrigatorio"] and r["VOLTAGE"]["relevancia"] == 1


def test_lista_corrige_grafia_e_descarta_fora_da_lista():
    ok, avisos = conferir([av("COLOR", "preto", "foto")])
    assert ok == [av("COLOR", "Preto", "foto")] and avisos == []
    ok, avisos = conferir([av("COLOR", "Roxo", "foto")])
    assert ok == [] and "Roxo" in avisos[0]


def test_mesmo_ean_precisa_bater_com_consenso():
    ok, _ = conferir([av("VOLTAGE", "220 v", "mesmo_ean")])
    assert ok == [av("VOLTAGE", "220 v", "mesmo_ean")]
    ok, avisos = conferir([av("VOLTAGE", "110V", "mesmo_ean")])
    assert ok == [] and "consenso" in avisos[0]


def test_foto_so_para_cor_formato_quantidade():
    ok, avisos = conferir([av("MATERIAL", "Vidro", "foto"), av("PIECES_NUMBER", "4", "foto")])
    assert ok == [av("PIECES_NUMBER", "4", "foto")] and "Material" in avisos[0]


def test_numero_com_unidade():
    ok, _ = conferir([av("CAPACITY", "300ml", "fornecedor")])
    assert ok == [av("CAPACITY", "300 mL", "fornecedor")]
    ok, avisos = conferir([av("CAPACITY", "300 xícaras", "fornecedor")])
    assert ok == [] and avisos


def test_precedencia_quando_id_repete():
    ok, _ = conferir([av("COLOR", "Branco", "foto"), av("COLOR", "Preto", "fornecedor")])
    assert ok == [av("COLOR", "Preto", "fornecedor")]


def test_atributo_fora_da_categoria_descartado_e_fixos_sem_aviso():
    ok, avisos = conferir([av("XYZ", "1"), av("SELLER_SKU", "A"), av("MATERIAL", "Vidro")])
    assert ok == [av("MATERIAL", "Vidro", "fornecedor")] and len(avisos) == 1 and "XYZ" in avisos[0]


def test_motivo_sem_gtin():
    m = motivo_sem_gtin(CATEGORIA)
    assert m.id == "EMPTY_GTIN_REASON" and m.value_name == "O produto não tem código cadastrado"
    assert motivo_sem_gtin([]) is None


# ---------------------------------------------------------------- correções da revisão

CAT2 = CATEGORIA + [
    {"id": "BODY_MATERIAL", "name": "Material do corpo", "value_type": "string"},
    {"id": "PLATFORM", "name": "Plataforma", "value_type": "string"},
    {"id": "BATTERIES_QTY", "name": "Quantidade de pilhas", "value_type": "number"},
    {"id": "MAIN_COLOR", "name": "Cor principal", "value_type": "string"},
    {"id": "SHAPE", "name": "Formato", "value_type": "string"},
    {"id": "UNITS_PER_PACK", "name": "Unidades por kit", "value_type": "number"},
    {"id": "IS_KIT", "name": "É kit", "value_type": "boolean",
     "values": [{"id": "242085", "name": "Sim"}, {"id": "242084", "name": "Não"}]},
]


def test_foto_nao_aceita_nomes_que_so_contem_as_letras():
    attrs = [av("BODY_MATERIAL", "Vidro", "foto"), av("PLATFORM", "PC", "foto"), av("BATTERIES_QTY", "2", "foto")]
    ok, avisos = conferir_atributos(attrs, CAT2, [])
    assert ok == [] and len(avisos) == 3


def test_foto_aceita_cor_formato_e_quantidade_de_pecas_unidades():
    attrs = [av("MAIN_COLOR", "Preto", "foto"), av("SHAPE", "Redondo", "foto"),
             av("PIECES_NUMBER", "4", "foto"), av("UNITS_PER_PACK", "2", "foto")]
    ok, _ = conferir_atributos(attrs, CAT2, [])
    assert [a.id for a in ok] == ["MAIN_COLOR", "SHAPE", "PIECES_NUMBER", "UNITS_PER_PACK"]


def test_ia_nao_pode_declarar_origem_planilha_nem_nome():
    attrs = [AtributoValor(id="VOLTAGE", value_name="110V", origem="planilha", nome="Nome inventado")]
    ok, avisos = conferir_atributos(attrs, CAT2, CONSENSO)
    assert ok == [AtributoValor(id="VOLTAGE", value_name="110V", origem="fornecedor", nome=None)]


def test_ia_nao_preenche_motivo_sem_gtin():
    ok, avisos = conferir_atributos([av("EMPTY_GTIN_REASON", "O produto é um kit")], CAT2, [])
    assert ok == [] and avisos == []


def test_empate_no_topo_nao_e_consenso():
    itens = [item(1, COLOR="Preto"), item(2, COLOR="Preto"), item(3, COLOR="Branco"), item(4, COLOR="Branco")]
    assert consenso_mesmo_ean(itens) == []


def test_booleano_usa_valores_do_ml():
    ok, _ = conferir_atributos([av("IS_KIT", "sim")], CAT2, [])
    assert ok[0].value_name == "Sim"
    ok, avisos = conferir_atributos([av("IS_KIT", "yes")], CAT2, [])
    assert ok == [] and avisos


def test_numero_com_unidade_milhar_e_virgula():
    ok, _ = conferir_atributos([av("CAPACITY", "1.000 mL")], CAT2, [])
    assert ok[0].value_name == "1000 mL"
    ok, _ = conferir_atributos([av("CAPACITY", "1,5 L")], CAT2, [])
    assert ok[0].value_name == "1.5 L"
