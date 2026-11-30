# Anúncios ML v1 — Plano de Implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Transformar o catálogo do fornecedor (xlsx) em anúncios no Mercado Livre gerados por agentes, aprovados pelo usuário, publicados pausados e ativados só depois do mapeamento manual na plataforma.

**Architecture:** Pacote Python `anuncios` com camadas separadas: importador do catálogo → SQLite → cliente da API do ML → agentes (Claude via `anthropic`, saídas estruturadas Pydantic) + regras determinísticas → fluxo de estados → painel Streamlit. Toda chamada externa (ML, Claude) passa por uma interface injetável, para os testes usarem dublês.

**Tech Stack:** Python ≥ 3.11, pandas + openpyxl, SQLite (`sqlite3`), httpx, pydantic v2, anthropic SDK, Pillow, Streamlit; testes com pytest + respx.

**Spec:** `docs/superpowers/specs/2026-11-30-anuncios-ml-dropshipping-design.md`

## Global Constraints

- Raiz do projeto: `/home/user/anuncios-ml` (repositório git novo). Código em `src/anuncios/`, testes em `tests/`.
- Python ≥ 3.11. Dependências: `anthropic`, `httpx`, `pydantic>=2`, `pandas`, `openpyxl`, `pillow`, `streamlit`, `python-dotenv`; dev: `pytest`, `respx`.
- Segredos só em `.env` (não versionado): `ANTHROPIC_API_KEY`, `ML_CLIENT_ID`, `ML_CLIENT_SECRET`, `ML_REDIRECT_URI`. `data/` e `entrada/` no `.gitignore`.
- Parâmetros de negócio em `config.toml` (versionado, sem segredos).
- Modelo Claude: padrão `claude-opus-5-5` para todos os papéis, configurável por papel em `config.toml` (`[modelos]`). Sem sufixo de data.
- **Nunca ativar no ML um anúncio que não esteja com status `mapeado`.**
- **Nunca publicar com lucro abaixo de `margem_minima_rs`.**
- Nenhum anúncio é publicado sem status `aprovado` (aprovação humana).
- Título ≤ 60 caracteres; descrição em texto puro.
- Site ML: `MLB`, moeda `BRL`, condição `new`, `buying_mode` `buy_it_now`.
- Textos de interface e mensagens em português.

## Review Focus

1. **Planilha com colunas renomeadas/faltando** → importação aborta com mensagem listando as colunas ausentes e não altera o banco. (Task 2)
2. **Reimportar o mesmo arquivo** → zero novos, zero alterações, nenhuma linha duplicada. (Task 3)
3. **Falha no meio da publicação** (item criado, descrição falhou) → anúncio fica `publicado_pausado` com `ml_item_id` salvo; nova tentativa não cria outro item. (Task 10)
4. **Marcar "mapeado" um produto que ficou indisponível/removido** → não ativa; fica `mapeado` com erro explicativo. (Task 10)
5. **Token do ML expirado no meio de um lote** → renova sozinho; se a renovação falhar, erro `MLAuthError` claro e nada é marcado como publicado. (Task 4)

---

### Task 1: Esqueleto do projeto e configuração

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `.env.example`, `config.toml`, `src/anuncios/__init__.py`, `src/anuncios/config.py`
- Move: `/home/user/docs` → `/home/user/anuncios-ml/docs`
- Test: `tests/test_config.py`

**Interfaces:**
- Produces: `carregar_config(caminho: Path = Path("config.toml")) -> Config` (pydantic). Campos:
  - `preco: ConfigPreco` → `margem_alvo_pct: Decimal` (0.30), `margem_minima_rs: Decimal` (10.00), `imposto_pct: Decimal` (0.06), `listing_type_id: str` ("gold_special")
  - `modelos: dict[str, str]` papéis `categoria`, `copy`, `ficha`, `imagens`, `revisor`; todos `"claude-opus-5-5"`
  - `termos_proibidos_titulo: list[str]` = `["frete grátis", "frete gratis", "promoção", "promocao", "oferta", "desconto", "barato", "melhor preço"]`
  - `termos_licenciados: list[str]` = `["minecraft", "disney", "marvel", "barbie", "pokemon", "hot wheels", "peppa", "patrulha canina", "frozen"]`
  - `caminhos: ConfigCaminhos` → `banco: Path` ("data/anuncios.db"), `tokens_ml: Path` ("data/ml_tokens.json"), `entrada: Path` ("entrada"), `imagens: Path` ("entrada/imagens")
  - `tamanho_lote: int` (15)

- [ ] **Step 1:** `git init /home/user/anuncios-ml`, mover `docs/`, criar `pyproject.toml` (pacote `src/`, deps acima, `[tool.pytest.ini_options] pythonpath=["src"]`), `.gitignore` (`.env`, `data/`, `entrada/`, `__pycache__/`, `.venv/`), `.env.example` com as 4 variáveis vazias. Instalar: `pip install -e .[dev]`.
- [ ] **Step 2: Teste que falha**

```python
def test_config_padrao(tmp_path):
    cfg = carregar_config(Path("config.toml"))
    assert cfg.preco.margem_minima_rs == Decimal("10.00")
    assert cfg.modelos["revisor"] == "claude-opus-5-5"
    assert "promoção" in cfg.termos_proibidos_titulo

def test_config_invalida(tmp_path):
    p = tmp_path / "c.toml"; p.write_text("[preco]\nmargem_minima_rs = -1\n")
    with pytest.raises(ValueError):
        carregar_config(p)
```

- [ ] **Step 3:** `pytest tests/test_config.py -v` → FAIL (import).
- [ ] **Step 4:** Implementar `config.py` (tomllib + pydantic; `margem_minima_rs` ≥ 0, percentuais entre 0 e 1) e `config.toml` com os valores acima.
- [ ] **Step 5:** `pytest tests/test_config.py -v` → PASS.
- [ ] **Step 6:** Commit `chore: esqueleto do projeto e configuração`.

---

### Task 2: Leitura e normalização da planilha

**Files:**
- Create: `src/anuncios/catalogo/__init__.py`, `src/anuncios/catalogo/modelos.py`, `src/anuncios/catalogo/importador.py`
- Test: `tests/catalogo/test_importador.py` (gera xlsx pequeno com pandas em `tmp_path`)

**Interfaces:**
- Produces:
  - `COLUNAS_ESPERADAS: tuple[str, ...]` — exatamente: `SKU, Nome do Produto, Marca, Categoria, Fornecedor, Estado do Fornecedor, Disponibilidade, Preço, EAN, NCM, CEST, Peso (kg), Largura (cm), Altura (cm), Comprimento (cm), Peso da Caixa (kg), Imagem Principal`
  - `@dataclass ProdutoCatalogo`: `sku: str, sku_base: str, nome: str, marca: str, categoria_fornecedor: str, fornecedor: str, uf: str, disponivel: bool, custo: Decimal, ean: str | None, ncm: str | None, peso_kg: float | None, largura_cm: float | None, altura_cm: float | None, comprimento_cm: float | None, imagem_url: str | None, alertas: list[str]`
  - `class PlanilhaInvalida(Exception)` (mensagem lista colunas ausentes)
  - `ler_planilha(caminho: Path) -> list[ProdutoCatalogo]` (aceita `.xlsx` e `.csv`)
- Códigos de alerta: `peso_em_gramas`, `peso_invalido`, `dimensao_invalida`, `sem_imagem`, `sem_ean`, `sku_duplicado`, `ean_duplicado`.

Regras (do spec 4.1):
- Ler `SKU`, `EAN`, `NCM` como texto (`dtype=str`); EAN sem `.0`, só dígitos; vazio → `None` + `sem_ean`.
- `disponivel = Disponibilidade.strip() == "Disponível"`.
- Peso: valor ≥ 50 → dividir por 1000 + `peso_em_gramas`; resultado 0 ou > 30 kg → `peso_invalido` e `peso_kg=None`.
- Dimensão 0 ou > 200 cm → `dimensao_invalida` e valor `None`.
- `sku_base` = SKU sem sufixo final `-[A-Z0-9]+` (`0156-AZ` → `0156`; `3692` → `3692`).
- `Peso da Caixa` e `CEST` ignorados.
- SKU repetido: mantém a primeira linha, as duas recebem `sku_duplicado`. EAN igual em SKUs diferentes: todas recebem `ean_duplicado`.

- [ ] **Step 1: Testes que falham**

```python
def test_le_e_normaliza(planilha):  # fixture com 4 linhas
    ps = {p.sku: p for p in ler_planilha(planilha)}
    assert ps["0156-AZ"].sku_base == "0156"
    assert ps["0156-AZ"].ean == "0631911390524"         # zero à esquerda preservado
    assert ps["FRIG"].peso_kg == 0.6 and "peso_em_gramas" in ps["FRIG"].alertas
    assert ps["LEVE"].peso_kg == 0.3 and ps["LEVE"].alertas == []
    assert ps["INDISP"].disponivel is False
    assert ps["CAIXA"].largura_cm is None and "dimensao_invalida" in ps["CAIXA"].alertas

def test_ean_duplicado_marca_todos(planilha_ean_dup):
    assert all("ean_duplicado" in p.alertas for p in ler_planilha(planilha_ean_dup))

def test_coluna_faltando(tmp_path):
    ...  # xlsx sem "Preço" e "EAN"
    with pytest.raises(PlanilhaInvalida, match="Preço.*EAN|EAN.*Preço"):
        ler_planilha(arquivo)

def test_planilha_real_amostra():  # pula se o arquivo não existir
    ps = ler_planilha(Path("tests/dados/catalogo-exemplo.xlsx"))
    assert len(ps) == 5453 and sum(p.disponivel for p in ps) > 1000
```

- [ ] **Step 2:** Copiar a planilha do usuário para `tests/dados/catalogo-exemplo.xlsx` (adicionar ao `.gitignore`; o teste usa `pytest.mark.skipif` quando ausente). Rodar → FAIL.
- [ ] **Step 3:** Implementar `ler_planilha`.
- [ ] **Step 4:** `pytest tests/catalogo -v` → PASS.
- [ ] **Step 5:** Commit `feat: importador da planilha do fornecedor`.

---

### Task 3: Banco de dados e relatório de importação

**Files:**
- Create: `src/anuncios/db.py`, `src/anuncios/catalogo/sincronizar.py`
- Test: `tests/test_db.py`, `tests/catalogo/test_sincronizar.py`

**Interfaces:**
- Consumes: `ProdutoCatalogo`, `ler_planilha` (Task 2)
- Produces:
  - `class Status(StrEnum)`: `em_analise, rascunho, aprovado, rejeitado, publicado_pausado, aguardando_mapeamento, mapeado, ativo, erro_publicacao`
  - `class Banco` (`__init__(caminho: Path)`, cria tabelas):
    - `produtos(sku PK, dados_json, disponivel, custo TEXT, removido_em, atualizado_em)`
    - `anuncios(id PK, sku UNIQUE, status, rascunho_json, ml_item_id, erro, criado_em, atualizado_em)`
    - `eventos(id PK, anuncio_id, de_status, para_status, detalhe, em)`
    - `importacoes(id PK, arquivo, em, resumo_json)`
  - Métodos: `upsert_produto(p: ProdutoCatalogo) -> None`, `produto(sku) -> ProdutoCatalogo | None`, `produtos(somente_disponiveis: bool = False) -> list[ProdutoCatalogo]`, `marcar_removido(sku)`, `skus_ativos() -> set[str]`, `eans_duplicados() -> set[str]`, `criar_anuncio(sku) -> int` (status `em_analise`), `anuncio(id) -> Anuncio`, `anuncios(status: Status | None = None) -> list[Anuncio]`, `mudar_status(id, para: Status, detalhe: str = "", **campos) -> None` (grava evento; `campos` ∈ `rascunho_json, ml_item_id, erro`)
  - `@dataclass Anuncio`: `id, sku, status: Status, rascunho: dict | None, ml_item_id: str | None, erro: str | None`
  - `@dataclass RelatorioImportacao`: `novos: list[str], removidos: list[str], custo_alterado: list[tuple[str, Decimal, Decimal]], disponibilidade_alterada: list[tuple[str, bool]], ativos_afetados: list[str], total_alertas: int`
  - `sincronizar(banco: Banco, caminho: Path) -> RelatorioImportacao` — lê a planilha **antes** de tocar no banco; tudo numa transação.
- `ativos_afetados` = SKUs com anúncio `ativo` que foram removidos, ficaram indisponíveis ou mudaram de custo (spec: só aponta, não pausa).

- [ ] **Step 1: Testes que falham**

```python
def test_primeira_importacao_tudo_novo(banco, planilha):
    r = sincronizar(banco, planilha)
    assert sorted(r.novos) == sorted(SKUS_FIXTURE) and r.removidos == []

def test_reimportar_mesmo_arquivo_nao_muda_nada(banco, planilha):
    sincronizar(banco, planilha); r = sincronizar(banco, planilha)
    assert (r.novos, r.removidos, r.custo_alterado, r.disponibilidade_alterada) == ([], [], [], [])
    assert len(banco.produtos()) == len(SKUS_FIXTURE)

def test_mudancas_detectadas(banco, planilha, planilha_v2):  # v2: sem LEVE, FRIG custo 99.90
    sincronizar(banco, planilha); r = sincronizar(banco, planilha_v2)
    assert r.removidos == ["LEVE"]
    assert r.custo_alterado == [("FRIG", Decimal("87.99"), Decimal("99.90"))]

def test_ativo_afetado(banco, planilha, planilha_v2):
    sincronizar(banco, planilha)
    aid = banco.criar_anuncio("FRIG"); banco.mudar_status(aid, Status.ativo)
    assert sincronizar(banco, planilha_v2).ativos_afetados == ["FRIG"]

def test_planilha_invalida_nao_altera_banco(banco, planilha, planilha_sem_coluna):
    sincronizar(banco, planilha)
    with pytest.raises(PlanilhaInvalida): sincronizar(banco, planilha_sem_coluna)
    assert len(banco.produtos()) == len(SKUS_FIXTURE)

def test_mudar_status_registra_evento(banco): ...  # evento com de/para
```

- [ ] **Step 2:** Rodar → FAIL. **Step 3:** Implementar. **Step 4:** `pytest tests -v` → PASS.
- [ ] **Step 5:** Commit `feat: banco SQLite e sincronização do catálogo`.

---

### Task 4: Autenticação OAuth do Mercado Livre

**Files:**
- Create: `src/anuncios/ml/__init__.py`, `src/anuncios/ml/auth.py`, `src/anuncios/ml/login.py`
- Test: `tests/ml/test_auth.py` (respx)

**Interfaces:**
- Produces:
  - `class MLAuthError(Exception)`
  - `class TokenStore(caminho: Path, client_id: str, client_secret: str, redirect_uri: str, http: httpx.Client)`:
    - `url_autorizacao() -> str` → `https://auth.mercadolivre.com.br/authorization?response_type=code&client_id=...&redirect_uri=...`
    - `trocar_codigo(code: str) -> None` → `POST https://api.mercadolibre.com/oauth/token` (`grant_type=authorization_code`), salva `access_token`, `refresh_token`, `user_id`, `expira_em` (agora + `expires_in`)
    - `access_token() -> str` — renova com `grant_type=refresh_token` se faltarem < 5 min; salva o novo `refresh_token` (o ML troca a cada renovação); falha → `MLAuthError("Renovação do token falhou: faça login de novo com python -m anuncios.ml.login")`
    - `user_id() -> int`
  - `python -m anuncios.ml.login`: imprime a URL, pede a URL de retorno colada, extrai `code`, chama `trocar_codigo`.

- [ ] **Step 1: Testes que falham** — `test_troca_codigo_salva_tokens`, `test_token_valido_nao_renova` (nenhuma chamada HTTP), `test_token_expirando_renova_e_salva_novo_refresh`, `test_renovacao_falha_levanta_mlautherror` (400 no `/oauth/token`), `test_arquivo_tokens_ausente_levanta_mlautherror`.
- [ ] **Step 2:** FAIL. **Step 3:** Implementar (gravação atômica do JSON: escreve `.tmp` e renomeia). **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat: OAuth do Mercado Livre`.

---

### Task 5: Cliente da API do Mercado Livre

**Files:**
- Create: `src/anuncios/ml/cliente.py`
- Test: `tests/ml/test_cliente.py` (respx)

**Interfaces:**
- Consumes: `TokenStore` (Task 4)
- Produces `class MLClient(tokens: TokenStore, http: httpx.Client)`, base `https://api.mercadolibre.com`, header `Authorization: Bearer`. Em 429/5xx: até 3 novas tentativas com espera exponencial (1s, 2s, 4s; injetável para teste). Em 401: renova o token uma vez e repete. Outros 4xx → `MLErro(status, corpo)`.
  - `prever_categoria(texto: str) -> list[dict]` → `GET /sites/MLB/domain_discovery/search?q=&limit=5` (itens com `category_id`, `category_name`, `domain_name`)
  - `atributos_categoria(category_id: str) -> list[dict]` → `GET /categories/{id}/attributes`
  - `atributos_obrigatorios(category_id: str) -> list[str]` — ids cujas `tags` têm `required` ou `catalog_required`
  - `buscar_concorrentes(texto: str, limite: int = 20) -> list[dict]` → `GET /sites/MLB/search?q=`; **403 → `[]`** (endpoint pode estar restrito, spec seção 8)
  - `tendencias(category_id: str) -> list[str]` → `GET /trends/MLB/{id}`; erro → `[]`
  - `comissao(preco: Decimal, category_id: str, listing_type_id: str) -> Decimal` → `GET /sites/MLB/listing_prices?price=&category_id=&listing_type_id=` → `sale_fee_amount`
  - `custo_frete(preco: Decimal, peso_g: int, dimensoes_cm: tuple[int, int, int], listing_type_id: str) -> Decimal` → `GET /users/{user_id}/shipping_options/free?dimensions={A}x{L}x{C},{peso_g}&item_price=&listing_type_id=&condition=new&mode=me2` → `coverage.all_country.list_cost`
  - `subir_imagem(caminho: Path) -> str` → `POST /pictures/items/upload` (multipart `file`) → `id`
  - `criar_item(payload: dict) -> dict` → `POST /items` (retorna JSON com `id`, `status`)
  - `definir_descricao(item_id: str, texto: str) -> None` → `POST /items/{id}/description` `{"plain_text": texto}`
  - `mudar_status_item(item_id: str, status: Literal["paused", "active"]) -> None` → `PUT /items/{id}`
  - `status_item(item_id: str) -> str` → `GET /items/{id}` → `status`

- [ ] **Step 1: Testes que falham** (um por método, com respostas fixas do respx), mais: `test_429_tenta_de_novo_e_sucede`, `test_401_renova_token_uma_vez`, `test_busca_concorrentes_403_retorna_vazio`, `test_atributos_obrigatorios_filtra_tags`.
- [ ] **Step 2:** FAIL. **Step 3:** Implementar. **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat: cliente da API do Mercado Livre`.

---

### Task 6: Cálculo de preço

**Files:**
- Create: `src/anuncios/preco.py`
- Test: `tests/test_preco.py`

**Interfaces:**
- Consumes: `ConfigPreco` (Task 1)
- Produces:
  - `@dataclass ResultadoPreco`: `preco: Decimal, custo: Decimal, comissao: Decimal, frete: Decimal, imposto: Decimal, lucro: Decimal, abaixo_do_piso: bool`
  - `calcular_preco(custo: Decimal, cfg: ConfigPreco, comissao: Callable[[Decimal], Decimal], frete: Callable[[Decimal], Decimal]) -> ResultadoPreco`

Algoritmo (comissão e frete dependem do preço, por isso iteração):
```
alvo = max(custo * margem_alvo_pct, margem_minima_rs)
p = custo + alvo
repita até 30 vezes:
    novo = (custo + alvo + comissao(p) + frete(p)) / (1 - imposto_pct)
    se |novo - p| < 0.01: pare
    p = novo
preco = arredondar para cima até terminar em ,90  (103.66 → 103.90; 104.95 → 105.90)
lucro = preco - custo - comissao(preco) - frete(preco) - preco*imposto_pct
se lucro < margem_minima_rs: somar 1.00 ao preço e recalcular, até 50 vezes; ainda abaixo → abaixo_do_piso=True
```

- [ ] **Step 1: Testes que falham**

```python
CFG = ConfigPreco(margem_alvo_pct=Decimal("0.30"), margem_minima_rs=Decimal("10"),
                  imposto_pct=Decimal("0.06"), listing_type_id="gold_special")
com = lambda p: (p * Decimal("0.12")).quantize(Decimal("0.01"))
fre = lambda p: Decimal("20") if p >= 79 else Decimal("0")

def test_preco_com_frete_gratis():
    r = calcular_preco(Decimal("50"), CFG, com, fre)
    assert r.preco == Decimal("103.90") and r.frete == Decimal("20")
    assert r.lucro >= Decimal("15") and not r.abaixo_do_piso

def test_produto_barato_usa_margem_minima():
    r = calcular_preco(Decimal("5"), CFG, com, fre)
    assert r.lucro >= Decimal("10") and str(r.preco).endswith(".90")

@pytest.mark.parametrize("custo", [Decimal(c) for c in ("1.5", "29.99", "60", "61.5", "389.99", "4449.99")])
def test_nunca_abaixo_do_piso(custo):
    assert calcular_preco(custo, CFG, com, fre).lucro >= CFG.margem_minima_rs
```

- [ ] **Step 2:** FAIL. **Step 3:** Implementar. **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat: cálculo de preço com piso de margem`.

---

### Task 7: Fotos do fornecedor (.zip)

**Files:**
- Create: `src/anuncios/imagens.py`
- Test: `tests/test_imagens.py` (gera zips e imagens com Pillow em `tmp_path`)

**Interfaces:**
- Produces:
  - `@dataclass Foto`: `caminho: Path, largura: int, altura: int, fundo_branco: bool`
  - `skus_sem_fotos(pasta: Path, skus: list[str]) -> list[str]` — SKUs sem `{SKU}.zip` nem pasta `{SKU}/` já extraída
  - `fotos_do_sku(pasta: Path, sku: str) -> list[Foto]` — extrai `{SKU}.zip` (nome do arquivo comparado sem diferenciar maiúsculas) em `pasta/{SKU}/`, ignora o que não é `.jpg/.jpeg/.png/.webp`, inclui subpastas, ignora `__MACOSX`, protege contra caminhos com `..` (zip slip), ordena por nome; descarta fotos com lado menor < 500 px
  - `tem_fundo_branco(caminho: Path) -> bool` — heurística: ≥ 90% dos pixels da borda (faixa de 2% em cada lado) com R, G e B ≥ 240

- [ ] **Step 1: Testes que falham** — `test_extrai_e_filtra_nao_imagens`, `test_ignora_macosx_e_subpastas`, `test_zip_slip_ignorado` (entrada `../x.jpg` não sai da pasta), `test_descarta_menor_que_500px`, `test_fundo_branco_detectado` (produto quadrado colorido no meio de fundo branco → True; fundo cinza → False), `test_skus_sem_fotos`, `test_nome_zip_maiusculas_minusculas`.
- [ ] **Step 2:** FAIL. **Step 3:** Implementar. **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat: leitura das fotos do fornecedor`.

---

### Task 8: Camada de LLM e regras determinísticas do revisor

**Files:**
- Create: `src/anuncios/agentes/__init__.py`, `src/anuncios/agentes/llm.py`, `src/anuncios/agentes/esquemas.py`, `src/anuncios/regras.py`
- Test: `tests/agentes/test_llm.py`, `tests/test_regras.py`

**Interfaces:**
- Produces:
  - `esquemas.py` (pydantic): `EscolhaCategoria(category_id: str, justificativa: str)`, `Copy(titulo: str, descricao: str)`, `AtributoValor(id: str, value_name: str)`, `FichaTecnica(atributos: list[AtributoValor])`, `SelecaoImagens(ordem: list[str], principal_conforme: bool, observacoes: str)`, `Problema(campo: str, mensagem: str, severidade: Literal["bloqueia", "aviso"])`, `Revisao(problemas: list[Problema])`, `Rascunho(sku: str, category_id: str, titulo: str, descricao: str, atributos: list[AtributoValor], preco: dict, imagens: list[str], listing_type_id: str, problemas: list[Problema], custo_llm_usd: float)`
  - `class LLM(Protocol)`: `estruturado(papel: str, sistema: str, conteudo: list[dict], esquema: type[T]) -> T`
  - `class ClaudeLLM(cliente: anthropic.Anthropic, modelos: dict[str, str])` — `client.messages.parse(model=modelos[papel], max_tokens=16000, system=sistema, messages=[{"role": "user", "content": conteudo}], output_format=esquema)` → `response.parsed_output`. Se `stop_reason == "refusal"` → `LLMRecusou(papel)`. Acumula `custo_usd` a partir de `response.usage` (preço por modelo num dicionário em `llm.py`, ex.: Opus 5.5 = US$4/US$20 por milhão).
  - `class LLMFalso(respostas: dict[str, BaseModel | Exception])` — dublê para testes; registra chamadas em `.chamadas`.
  - `imagem_para_conteudo(caminho_ou_url: str) -> dict` — bloco `image` (base64 para arquivo local, `{"type": "url"}` para URL).
  - `regras.validar(r: Rascunho, produto: ProdutoCatalogo, obrigatorios: list[str], eans_duplicados: set[str], cfg: Config) -> list[Problema]`:
    - título vazio ou > 60 caracteres → bloqueia
    - título com termo de `termos_proibidos_titulo` (sem diferenciar maiúsculas/acentos) → bloqueia
    - descrição com URL, e-mail, telefone (≥ 8 dígitos seguidos, ignorando espaços/traços), "whatsapp" ou tag HTML → bloqueia
    - id obrigatório ausente em `atributos` → bloqueia
    - EAN em `eans_duplicados` → bloqueia ("EAN repetido em outro produto do catálogo")
    - `preco["abaixo_do_piso"]` → bloqueia
    - `imagens` vazio → bloqueia
    - nome/título com termo de `termos_licenciados` → aviso ("possível produto licenciado")
    - alertas `peso_invalido`/`dimensao_invalida` no produto → aviso

- [ ] **Step 1: Testes que falham** — `test_claude_llm_usa_modelo_do_papel` (cliente falso com `messages.parse` mockado; confere `model` e `output_format`), `test_recusa_levanta_llmrecusou`, `test_custo_acumulado`; em `test_regras.py` um teste por regra, mais `test_rascunho_limpo_sem_problemas` e `test_titulo_com_acento_proibido` (`"PROMOÇÃO"` bloqueia).
- [ ] **Step 2:** FAIL. **Step 3:** Implementar. **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat: camada de LLM e regras do revisor`.

---

### Task 9: Agentes e geração do rascunho

**Files:**
- Create: `src/anuncios/agentes/prompts.py`, `src/anuncios/agentes/gerador.py`
- Test: `tests/agentes/test_gerador.py`

**Interfaces:**
- Consumes: `Banco`, `MLClient`, `calcular_preco`, `fotos_do_sku`, `LLM`, `regras.validar`, `Config`
- Produces:
  - `prompts.py`: constantes de sistema `SISTEMA_CATEGORIA`, `SISTEMA_COPY`, `SISTEMA_FICHA`, `SISTEMA_IMAGENS`, `SISTEMA_REVISOR` (em português; cada uma diz o papel, as regras do ML do spec seção 7 e "use apenas fatos dos dados do fornecedor; não invente características")
  - `@dataclass Dependencias`: `banco: Banco, ml: MLClient, llm: LLM, cfg: Config`
  - `gerar_rascunho(anuncio_id: int, deps: Dependencias) -> Rascunho`

Sequência de `gerar_rascunho` (anúncio deve estar `em_analise` ou `rascunho`):
1. `candidatas = ml.prever_categoria(produto.nome)`; papel `categoria` escolhe uma (`EscolhaCategoria`); `category_id` fora das candidatas → usa a primeira candidata + aviso.
2. `atributos = ml.atributos_categoria(cat)`, `obrigatorios = ml.atributos_obrigatorios(cat)`, `concorrentes = ml.buscar_concorrentes(produto.nome)` (só título, preço, `sold_quantity`, frete grátis), `tendencias = ml.tendencias(cat)`.
3. Papel `copy` → `Copy`. Papel `ficha` → `FichaTecnica` (recebe a lista de atributos da categoria com valores permitidos). Depois o código **sobrescreve** `SELLER_SKU=sku`, `GTIN=ean` (se houver), `BRAND=marca`.
4. Preço: `calcular_preco(produto.custo, cfg.preco, lambda p: ml.comissao(p, cat, lt), lambda p: ml.custo_frete(p, peso_g, dims, lt))`; peso/dimensões ausentes → frete `0` + problema bloqueante "sem peso/medidas para calcular frete".
5. Fotos: `fotos_do_sku`; se vazio, usar `produto.imagem_url` + aviso "sem .zip de fotos". Papel `imagens` recebe as fotos (como imagens) e devolve `SelecaoImagens`; `ordem` só com nomes existentes.
6. Problemas = `regras.validar(...)` + papel `revisor` (`Revisao`, recebe rascunho + dados do fornecedor).
7. Salva via `banco.mudar_status(id, Status.rascunho, rascunho_json=...)`. Qualquer exceção → continua `em_analise` com `erro=str(e)` e relança.

- [ ] **Step 1: Testes que falham** (com `LLMFalso` e `MLClient` falso):
  - `test_rascunho_completo_salvo_como_rascunho`
  - `test_seller_sku_e_gtin_sempre_do_catalogo` (LLM devolve `SELLER_SKU` errado → rascunho tem o SKU do catálogo)
  - `test_categoria_fora_das_candidatas_usa_primeira`
  - `test_sem_zip_usa_imagem_principal_com_aviso`
  - `test_sem_medidas_bloqueia`
  - `test_erro_no_ml_mantem_em_analise_com_erro`
- [ ] **Step 2:** FAIL. **Step 3:** Implementar. **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat: agentes geram rascunho do anúncio`.

---

### Task 10: Aprovação, publicação pausada, mapeamento e ativação

**Files:**
- Create: `src/anuncios/fluxo.py`
- Test: `tests/test_fluxo.py`

**Interfaces:**
- Consumes: `Banco`, `MLClient`, `Rascunho`, `Dependencias`
- Produces:
  - `class TransicaoInvalida(Exception)`
  - `aprovar(banco, anuncio_id, rascunho_editado: Rascunho | None = None) -> None` — só de `rascunho`; recusa se houver problema `bloqueia` (depois de revalidar com `regras.validar`)
  - `rejeitar(banco, anuncio_id, motivo: str) -> None`
  - `montar_payload(r: Rascunho, imagens_ml: list[dict]) -> dict` — `title, category_id, price, currency_id="BRL", available_quantity, buying_mode="buy_it_now", condition="new", listing_type_id, pictures=imagens_ml, attributes`
  - `publicar(anuncio_id, deps) -> None`:
    1. Exige `aprovado`, ou `publicado_pausado`/`erro_publicacao` (nova tentativa).
    2. Produto indisponível/removido → `TransicaoInvalida`.
    3. Se `ml_item_id` vazio: sobe fotos locais (`subir_imagem` → `{"id": ...}`; URLs → `{"source": url}`), `criar_item(payload)` com `"status": "paused"`; se a resposta vier com status ≠ `paused`, chama `mudar_status_item(id, "paused")` na hora; grava **imediatamente** `publicado_pausado` + `ml_item_id`.
    4. `definir_descricao`; confere `status_item == "paused"`; → `aguardando_mapeamento`.
    5. Erro em qualquer passo → `erro_publicacao` com `erro`, **mantendo** `ml_item_id`.
    - `available_quantity`: 1 enquanto pausado (a plataforma sincroniza o estoque real após o mapeamento).
  - `marcar_mapeado(anuncio_id, deps) -> None` — só de `aguardando_mapeamento` → `mapeado`; se produto disponível e não removido → `mudar_status_item(id, "active")` → `ativo`; senão fica `mapeado` com `erro="Produto indisponível no fornecedor — anúncio não ativado"`.
  - `ativar(anuncio_id, deps) -> None` — só de `mapeado` (para reativar depois de resolver o problema).

- [ ] **Step 1: Testes que falham**
  - `test_aprovar_com_bloqueio_recusa`
  - `test_publicar_cria_pausado_e_aguarda_mapeamento`
  - `test_publicar_pausa_se_ml_criar_ativo`
  - `test_falha_na_descricao_guarda_item_e_nao_duplica` (2ª chamada a `publicar` não chama `criar_item`)
  - `test_publicar_exige_aprovado`
  - `test_marcar_mapeado_ativa`
  - `test_marcar_mapeado_produto_indisponivel_nao_ativa`
  - `test_ativar_so_de_mapeado` (de `aguardando_mapeamento` → `TransicaoInvalida`)
- [ ] **Step 2:** FAIL. **Step 3:** Implementar. **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat: fluxo de publicação, mapeamento e ativação`.

---

### Task 11: Painel Streamlit

**Files:**
- Create: `src/anuncios/painel/app.py`, `src/anuncios/painel/servicos.py` (monta `Dependencias` a partir de `.env` + `config.toml`)
- Test: `tests/painel/test_app.py` (`streamlit.testing.v1.AppTest`, com `Dependencias` falsas injetadas via `st.session_state["deps"]`)

**Interfaces:**
- Consumes: tudo acima.
- Produces: `streamlit run src/anuncios/painel/app.py`, com abas:
  1. **Catálogo** — botão "Importar planilha" (lista arquivos `.xlsx`/`.csv` em `entrada/`, roda `sincronizar`, mostra o `RelatorioImportacao` com destaque para `ativos_afetados`); tabela de produtos disponíveis com filtro por categoria do fornecedor, fornecedor e alertas; seleção múltipla → "Analisar" (cria anúncios `em_analise` e roda `gerar_rascunho` um por um, limitado a `tamanho_lote`, com barra de progresso; erros por produto não param o lote).
  2. **Fotos pendentes** — `skus_sem_fotos` dos anúncios `em_analise`/`rascunho`, com instrução: "Baixe o .zip na plataforma e salve em entrada/imagens/ com o nome {SKU}.zip".
  3. **Aprovação** — por rascunho: fotos, título/descrição/preço editáveis, composição do preço (custo, comissão, frete, imposto, lucro), problemas (bloqueios em vermelho, avisos em amarelo); botões Aprovar / Rejeitar / Gerar de novo. Botão "Publicar aprovados".
  4. **Mapeamento** — anúncios `aguardando_mapeamento` (título, `ml_item_id`, SKU com botão de copiar), passo a passo ("1. Na plataforma, rode a captação de anúncios. 2. Aceite a sugestão pelo SKU. 3. Volte aqui e clique em Mapeado"), botão "Mapeado". Seção com `mapeado` não ativados e `erro_publicacao` (com "Tentar de novo"/"Ativar").
  5. **Status** — contagem por status e últimos eventos; custo de LLM acumulado.

- [ ] **Step 1: Testes que falham** — `test_app_abre_sem_erros`, `test_aba_mapeamento_lista_aguardando`, `test_clicar_mapeado_chama_marcar_mapeado`.
- [ ] **Step 2:** FAIL. **Step 3:** Implementar. **Step 4:** PASS.
- [ ] **Step 5:** Rodar o painel de verdade com a planilha de exemplo e `LLMFalso`/ML falso (modo `ANUNCIOS_DEMO=1` em `servicos.py`) e conferir com Playwright que as 5 abas renderizam; screenshot para o usuário.
- [ ] **Step 6:** Commit `feat: painel de operação`.

---

### Task 12: README de operação

**Files:**
- Create: `README.md`

- [ ] **Step 1:** Escrever em português: instalação, criar app no ML Developers (redirect URI), preencher `.env`, `python -m anuncios.ml.login`, rotina diária (baixar planilha → `entrada/` → importar → analisar lote → baixar .zip → aprovar → publicar → mapear na plataforma → marcar Mapeado), ajustes em `config.toml`, e a pendência do teste "plataforma capta anúncios pausados?".
- [ ] **Step 2:** `pytest -q` → todos passam.
- [ ] **Step 3:** Commit `docs: guia de operação`.
