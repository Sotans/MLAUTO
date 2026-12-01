# Fotos e Título — Plano de Implementação

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. Steps use `- [ ]`.

**Goal:** Foto principal com fundo branco quando existir e título com método baseado em termos reais dos concorrentes.
**Architecture:** Mudanças em `agentes/gerador.py` (ordem das etapas, fotos, concorrentes), novo `agentes/termos.py`
(funções puras), `agentes/prompts.py`, `agentes/esquemas.py`, `regras.py` (helper de título) e o cartão de aprovação.
**Tech Stack:** Python, pydantic, pytest. **Spec:** `docs/superpowers/specs/2026-12-01-fotos-titulo-design.md`

## Global Constraints
- Ordem das fotos antes da IA: fundo branco primeiro, depois maior `min(largura, altura)`, depois nome. Máximo 10.
- Termos: unigramas e bigramas, contagem por título (document frequency), mínimo 2 títulos, até 15 termos.
- Concorrentes: EAN primeiro; se < 5 resultados, completa com nome limpo; sem repetir `id`; até 20.
- Título: regenerar no máximo 1 vez quando `problemas_titulo` não vazio.
- Campos novos com padrão vazio (rascunhos antigos continuam válidos). Textos em português.

## Review Focus
1. Nenhuma foto escolhida com fundo branco → aviso destacado (não bloqueia).
2. Agente descarta todas as fotos brancas → não promove foto descartada.
3. Concorrentes vazios (busca 403) → termos vazios, título ainda gerado.
4. Título reprovado duas vezes → segue com problema bloqueante normal.
5. Rascunho antigo sem `palavras_chave` abre no painel.

### Task 1: Fotos
Files: `agentes/gerador.py`, `agentes/prompts.py`, `tests/agentes/test_gerador.py`.
- [ ] RED: ordem pré-IA (branca de alta resolução primeiro; 11ª foto excluída); metadados no texto
  ("1200x1200 px", "fundo branco: sim"); promoção da 1ª branca escolhida com aviso; sem branca → aviso
  "Nenhuma foto com fundo branco"; não promove descartada; observações viram aviso.
- [ ] GREEN; commit.

### Task 2: Termos e concorrentes
Files: `agentes/termos.py`, `agentes/gerador.py`, `tests/agentes/test_termos.py`, `tests/agentes/test_gerador.py`.
Produces: `limpar_nome(nome: str) -> str`, `termos_frequentes(titulos: list[str], limite=15, minimo=2) -> list[str]`.
- [ ] RED: termos (stopwords ignoradas, bigramas, contagem por título, mínimo 2, limite); limpar_nome remove
  trecho após " - " e códigos; gerador busca por EAN e completa pelo nome sem repetir.
- [ ] GREEN; commit.

### Task 3: Título com método
Files: `agentes/esquemas.py` (`Copy.palavras_chave`, `Copy.descartadas: list[TermoDescartado(termo, motivo)]`,
`Rascunho.palavras_chave`, `Rascunho.palavras_descartadas`), `regras.py` (`problemas_titulo(titulo, cfg) -> list[str]`),
`agentes/gerador.py` (ficha antes do copy; entrada do copy; regenerar 1x), `agentes/prompts.py`, `painel/abas.py`, testes.
- [ ] RED: ordem de papéis categoria, ficha, copy, imagens, revisor; copy recebe ficha, termos e categoria;
  regenera 1x com o problema no pedido; não regenera se ok; palavras-chave salvas no rascunho; painel mostra;
  rascunho antigo abre.
- [ ] GREEN; suíte; commit.
