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


def test_valor_mais_informado_vence_empate_pelo_primeiro():
    itens = [item(1, MATERIAL="Vidro"), item(2, MATERIAL="vidro"), item(3, MATERIAL="Inox"), item(4, MATERIAL="Inox")]
    assert consenso_mesmo_ean(itens) == [{"id": "MATERIAL", "nome": "Material", "valor": "Vidro", "vendedores": 2}]


def test_sem_itens():
    assert consenso_mesmo_ean([]) == []
