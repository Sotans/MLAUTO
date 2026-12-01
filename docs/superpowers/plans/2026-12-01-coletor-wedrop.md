# Coletor WeDrop — Plano de Implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use `- [ ]`.

**Goal:** Robô que coleta fotos (.zip), descrição e especificações de cada SKU na WeDrop e entrega aos agentes.
**Architecture:** `anuncios.wedrop.coletor` (Playwright síncrono) + tabela `conteudo_fornecedor` no Banco +
`anuncios.wedrop.servico.coletar_lote` chamado pelo painel; `Dependencias.coletor` opcional (fábrica).
**Tech Stack:** Python, playwright (sync), sqlite, streamlit; testes com um site falso local (http.server).
**Spec:** `docs/superpowers/specs/2026-12-01-coletor-wedrop-design.md`

## Global Constraints
- Base URL padrão `https://dash.wedrop.com.br`; seletores: textbox "E-mail:", textbox "Senha", button "Entrar",
  textbox "Buscar por nome ou SKU", links `a[href*="/catalog/"]`, button "Baixar Todas", tab "Descrição".
- Arquivo: `{caminhos.imagens}/{SKU}.zip`; sessão: `data/wedrop_sessao.json` (gitignored via data/).
- Pausa padrão entre produtos: 3.0 s (injetável). Navegador headless; `executable_path` opcional via env
  `ANUNCIOS_CHROMIUM` (para ambientes com navegador fora do padrão).
- Mensagens em português. Senha nunca em logs/erros.
- `playwright` vira dependência do pyproject.

## Review Focus
1. Busca devolve SKU parecido antes do exato → deve abrir o exato (Task 1).
2. Sessão expirada no meio do lote → refaz login sozinho (Task 1).
3. Produto já tem .zip e conteúdo → não visitar de novo (Task 2).
4. Senha errada → interrompe o lote, não marca nada como coletado (Task 2).
5. Coletor ausente (sem credenciais) → painel funciona como antes, com instrução de configuração (Task 3).

### Task 1: Coletor Playwright + site falso de testes
Files: `src/anuncios/wedrop/__init__.py`, `src/anuncios/wedrop/coletor.py`, `tests/wedrop/site_falso.py`,
`tests/wedrop/conftest.py`, `tests/wedrop/test_coletor.py`, `pyproject.toml`.
Produces: `ConteudoFornecedor(sku, descricao, especificacoes: dict[str,str], zip_path: Path|None)`,
`WeDropErro`, `LoginRecusado(WeDropErro)`, `ProdutoNaoEncontrado(WeDropErro)`,
`ColetorWeDrop(email, senha, pasta_imagens, sessao, base_url=..., pausa_s=3.0, executable_path=None, dormir=time.sleep)`
context manager; `.coletar(sku, baixar_fotos=True) -> ConteudoFornecedor`.
- [ ] Testes (RED): coleta completa (descrição, specs MARCA=FRATELLI, zip válido); senha errada → LoginRecusado;
  busca com parecido primeiro → abre o exato; SKU inexistente → ProdutoNaoEncontrado; sessão salva reaproveitada
  (1 login para 2 coletores); sessão expirada → relogin; pausa chamada entre produtos.
- [ ] Implementar; GREEN; commit `feat: coletor da WeDrop`.

### Task 2: Banco + coleta em lote
Files: `src/anuncios/db.py`, `src/anuncios/wedrop/servico.py`, `tests/wedrop/test_servico.py`, `tests/test_db.py`.
Produces: `Banco.salvar_conteudo(c: ConteudoFornecedor)`, `Banco.conteudo(sku) -> dict|None`
(`{"descricao", "especificacoes"}`), `coletar_lote(skus, deps, progresso=None) -> list[tuple[str, str|None]]`.
- [ ] Testes (RED): pula SKU completo; erro por SKU segue o lote; LoginRecusado interrompe e propaga;
  salva conteúdo; baixa só o que falta (zip existente → baixar_fotos=False).
- [ ] Implementar; GREEN; commit.

### Task 3: Integração (agentes, serviços, painel, demo, README)
Files: `agentes/gerador.py` (`Dependencias.coletor=None`, `_dados_produto` com `descricao_fornecedor`,
`especificacoes_fornecedor`), `agentes/prompts.py`, `painel/servicos.py` (fábrica real se WEDROP_* no env; `ColetorDemo`),
`painel/abas.py` (coleta no Analisar + botão "Baixar da WeDrop"), `README.md`, `.env.example`, testes.
- [ ] Testes (RED): agentes recebem descrição do fornecedor; Analisar chama coletor antes do rascunho; botão na aba
  Fotos; sem coletor mostra instrução; servicos monta coletor só com as duas variáveis; demo usa ColetorDemo.
- [ ] Implementar; GREEN; suite inteira; commit.
