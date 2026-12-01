from decimal import Decimal

import httpx
import pytest
import respx

from anuncios.ml.cliente import MLClient, MLErro

BASE = "https://api.mercadolibre.com"


class FakeTokens:
    def __init__(self):
        self.token = "t1"
        self.renovacoes = 0

    def access_token(self):
        return self.token

    def user_id(self):
        return 42

    def renovar(self):
        self.renovacoes += 1
        self.token = "t2"


@pytest.fixture
def tokens():
    return FakeTokens()


@pytest.fixture
def esperas():
    return []


@pytest.fixture
def ml(tokens, esperas):
    with httpx.Client() as http:
        yield MLClient(tokens, http, dormir=esperas.append)


@respx.mock
def test_prever_categoria(ml):
    itens = [{"category_id": "MLB1", "category_name": "Cat", "domain_name": "Dom"}]
    rota = respx.get(f"{BASE}/sites/MLB/domain_discovery/search").respond(json=itens)
    assert ml.prever_categoria("fone bluetooth") == itens
    req = rota.calls[0].request
    assert req.url.params["q"] == "fone bluetooth" and req.url.params["limit"] == "5"
    assert req.headers["Authorization"] == "Bearer t1"


@respx.mock
def test_atributos_categoria(ml):
    attrs = [{"id": "BRAND", "tags": {}}]
    respx.get(f"{BASE}/categories/MLB1/attributes").respond(json=attrs)
    assert ml.atributos_categoria("MLB1") == attrs


@respx.mock
def test_atributos_obrigatorios_filtra_tags(ml):
    respx.get(f"{BASE}/categories/MLB1/attributes").respond(json=[
        {"id": "BRAND", "tags": {"required": True}},
        {"id": "GTIN", "tags": {"catalog_required": True}},
        {"id": "COLOR", "tags": {"allow_variations": True}},
        {"id": "SEM_TAGS"},
    ])
    assert ml.atributos_obrigatorios("MLB1") == ["BRAND", "GTIN"]


@respx.mock
def test_buscar_concorrentes(ml):
    rota = respx.get(f"{BASE}/sites/MLB/search").respond(json={"results": [{"id": "MLB9"}]})
    assert ml.buscar_concorrentes("fone", limite=3) == [{"id": "MLB9"}]
    params = rota.calls[0].request.url.params
    assert params["q"] == "fone" and params["limit"] == "3"


@respx.mock
def test_busca_concorrentes_403_retorna_vazio(ml):
    respx.get(f"{BASE}/sites/MLB/search").respond(403, json={"message": "forbidden"})
    assert ml.buscar_concorrentes("fone") == []


@respx.mock
def test_tendencias(ml):
    respx.get(f"{BASE}/trends/MLB/MLB1").respond(json=[{"keyword": "a"}, {"keyword": "b"}])
    assert ml.tendencias("MLB1") == ["a", "b"]


@respx.mock
def test_tendencias_erro_retorna_vazio(ml):
    respx.get(f"{BASE}/trends/MLB/MLB1").respond(404, json={})
    assert ml.tendencias("MLB1") == []


@respx.mock
def test_comissao(ml):
    rota = respx.get(f"{BASE}/sites/MLB/listing_prices").respond(json={"sale_fee_amount": 12.9})
    assert ml.comissao(Decimal("100.00"), "MLB1", "gold_special") == Decimal("12.9")
    params = rota.calls[0].request.url.params
    assert params["price"] == "100.00"
    assert params["category_id"] == "MLB1" and params["listing_type_id"] == "gold_special"


@respx.mock
def test_custo_frete(ml):
    rota = respx.get(f"{BASE}/users/42/shipping_options/free").respond(
        json={"coverage": {"all_country": {"list_cost": 23.45}}})
    assert ml.custo_frete(Decimal("99.90"), 500, (10, 20, 30), "gold_special") == Decimal("23.45")
    params = rota.calls[0].request.url.params
    assert params["dimensions"] == "10x20x30,500"
    assert params["item_price"] == "99.90"
    assert params["listing_type_id"] == "gold_special"
    assert params["condition"] == "new" and params["mode"] == "me2"


@respx.mock
def test_custo_frete_indisponivel(ml):
    respx.get(f"{BASE}/users/42/shipping_options/free").respond(json={"coverage": {}})
    with pytest.raises(MLErro) as e:
        ml.custo_frete(Decimal("10"), 100, (1, 1, 1), "gold_special")
    assert e.value.status == 200 and "frete indisponível" in e.value.corpo


@respx.mock
def test_subir_imagem(ml, tmp_path):
    arq = tmp_path / "a.jpg"
    arq.write_bytes(b"\xff\xd8dados")
    rota = respx.post(f"{BASE}/pictures/items/upload").respond(json={"id": "PIC1"})
    assert ml.subir_imagem(arq) == "PIC1"
    req = rota.calls[0].request
    assert req.headers["content-type"].startswith("multipart/form-data")
    assert b'name="file"' in req.content and b"dados" in req.content


@respx.mock
def test_criar_item(ml):
    rota = respx.post(f"{BASE}/items").respond(201, json={"id": "MLB7", "status": "active"})
    assert ml.criar_item({"title": "x"}) == {"id": "MLB7", "status": "active"}
    import json
    assert json.loads(rota.calls[0].request.content) == {"title": "x"}


@respx.mock
def test_definir_descricao(ml):
    import json
    rota = respx.post(f"{BASE}/items/MLB7/description").respond(201, json={})
    assert ml.definir_descricao("MLB7", "texto") is None
    assert json.loads(rota.calls[0].request.content) == {"plain_text": "texto"}


@respx.mock
def test_mudar_status_item(ml):
    import json
    rota = respx.put(f"{BASE}/items/MLB7").respond(json={})
    assert ml.mudar_status_item("MLB7", "paused") is None
    assert json.loads(rota.calls[0].request.content) == {"status": "paused"}


@respx.mock
def test_status_item(ml):
    respx.get(f"{BASE}/items/MLB7").respond(json={"id": "MLB7", "status": "paused"})
    assert ml.status_item("MLB7") == "paused"


@respx.mock
def test_429_tenta_de_novo_e_sucede(ml, esperas):
    rota = respx.get(f"{BASE}/items/MLB7").mock(side_effect=[
        httpx.Response(429), httpx.Response(503), httpx.Response(200, json={"status": "active"})])
    assert ml.status_item("MLB7") == "active"
    assert rota.call_count == 3
    assert esperas == [1, 2]


@respx.mock
def test_erro_5xx_esgota_tentativas(ml, esperas):
    rota = respx.get(f"{BASE}/items/MLB7").respond(500, text="quebrou")
    with pytest.raises(MLErro) as e:
        ml.status_item("MLB7")
    assert e.value.status == 500 and e.value.corpo == "quebrou"
    assert rota.call_count == 4
    assert esperas == [1, 2, 4]


@respx.mock
def test_erro_de_rede_vira_mlerro_status_0(ml, esperas):
    respx.get(f"{BASE}/items/MLB7").mock(side_effect=httpx.ConnectError("sem rede"))
    with pytest.raises(MLErro) as e:
        ml.status_item("MLB7")
    assert e.value.status == 0 and "sem rede" in e.value.corpo
    assert esperas == [1, 2, 4]


@respx.mock
def test_401_renova_token_uma_vez(ml, tokens):
    rota = respx.get(f"{BASE}/items/MLB7").mock(side_effect=[
        httpx.Response(401), httpx.Response(200, json={"status": "active"})])
    assert ml.status_item("MLB7") == "active"
    assert tokens.renovacoes == 1
    assert rota.calls[0].request.headers["Authorization"] == "Bearer t1"
    assert rota.calls[1].request.headers["Authorization"] == "Bearer t2"


@respx.mock
def test_401_persistente_nao_repete_indefinidamente(ml, tokens):
    rota = respx.get(f"{BASE}/items/MLB7").respond(401, json={"message": "no"})
    with pytest.raises(MLErro) as e:
        ml.status_item("MLB7")
    assert e.value.status == 401
    assert tokens.renovacoes == 1 and rota.call_count == 2


@respx.mock
def test_outro_4xx_levanta_mlerro_truncado(ml):
    respx.get(f"{BASE}/items/MLB7").respond(400, text="x" * 900)
    with pytest.raises(MLErro) as e:
        ml.status_item("MLB7")
    assert e.value.status == 400 and len(e.value.corpo) == 500


@respx.mock
def test_criar_item_5xx_nao_repete(ml, esperas):
    rota = respx.post(f"{BASE}/items").respond(500, text="erro")
    with pytest.raises(MLErro) as e:
        ml.criar_item({"title": "x"})
    assert e.value.status == 500
    assert rota.call_count == 1 and esperas == []


@respx.mock
def test_criar_item_erro_de_rede_nao_repete(ml, esperas):
    rota = respx.post(f"{BASE}/items").mock(side_effect=httpx.ReadTimeout("perdeu"))
    with pytest.raises(MLErro) as e:
        ml.criar_item({"title": "x"})
    assert e.value.status == 0
    assert rota.call_count == 1 and esperas == []


@respx.mock
def test_criar_item_429_ainda_repete(ml, esperas):
    rota = respx.post(f"{BASE}/items").mock(side_effect=[
        httpx.Response(429), httpx.Response(201, json={"id": "MLB7", "status": "active"})])
    assert ml.criar_item({"title": "x"})["id"] == "MLB7"
    assert rota.call_count == 2 and esperas == [1]


@respx.mock
def test_buscar_item_por_sku_encontrado(ml):
    rota = respx.get(f"{BASE}/users/42/items/search").respond(json={"results": ["MLB1", "MLB2"]})
    respx.get(f"{BASE}/items/MLB1").respond(json={"id": "MLB1", "status": "paused"})
    assert ml.buscar_item_por_sku("SKU-1") == "MLB1"
    assert rota.calls[0].request.url.params["seller_sku"] == "SKU-1"


@respx.mock
def test_buscar_item_por_sku_vazio(ml):
    respx.get(f"{BASE}/users/42/items/search").respond(json={"results": []})
    assert ml.buscar_item_por_sku("SKU-1") is None


@respx.mock
def test_corpo_200_nao_json_vira_mlerro(ml):
    respx.get(f"{BASE}/items/MLB7").respond(200, text="<html>oops</html>")
    with pytest.raises(MLErro) as e:
        ml.status_item("MLB7")
    assert e.value.status == 200 and "oops" in e.value.corpo


@respx.mock
def test_buscar_item_por_sku_ignora_fechados(ml):
    respx.get(f"{BASE}/users/42/items/search").respond(json={"results": ["MLB1", "MLB2"]})
    respx.get(f"{BASE}/items/MLB1").respond(json={"id": "MLB1", "status": "closed"})
    respx.get(f"{BASE}/items/MLB2").respond(json={"id": "MLB2", "status": "active"})
    assert ml.buscar_item_por_sku("SKU-1") == "MLB2"


@respx.mock
def test_buscar_item_por_sku_so_fechados_e_none(ml):
    respx.get(f"{BASE}/users/42/items/search").respond(json={"results": ["MLB1"]})
    respx.get(f"{BASE}/items/MLB1").respond(json={"id": "MLB1", "status": "closed"})
    assert ml.buscar_item_por_sku("SKU-1") is None


@respx.mock
def test_mudar_status_item_closed(ml):
    import json
    rota = respx.put(f"{BASE}/items/MLB7").respond(json={})
    ml.mudar_status_item("MLB7", "closed")
    assert json.loads(rota.calls[0].request.content) == {"status": "closed"}


@respx.mock
def test_itens_multiget_devolve_so_os_encontrados(ml):
    rota = respx.get(f"{BASE}/items").respond(json=[
        {"code": 200, "body": {"id": "MLB1", "seller_id": 10, "attributes": []}},
        {"code": 404, "body": {"message": "not found"}},
    ])
    assert ml.itens(["MLB1", "MLB2"]) == [{"id": "MLB1", "seller_id": 10, "attributes": []}]
    assert rota.calls.last.request.url.params["ids"] == "MLB1,MLB2"


@respx.mock
def test_itens_lista_vazia_nao_chama_api(ml):
    assert ml.itens([]) == []


@respx.mock
def test_itens_limita_a_vinte(ml):
    rota = respx.get(f"{BASE}/items").respond(json=[])
    ml.itens([f"MLB{i}" for i in range(30)])
    assert len(rota.calls.last.request.url.params["ids"].split(",")) == 20
