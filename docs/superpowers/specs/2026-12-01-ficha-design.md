# Ficha técnica mais rica — Design (2026-12-01)

## Intenção
Preencher os atributos que viram filtro no ML (cor, material, voltagem, capacidade…), hoje vazios por
falta de dados, sem inventar nada e mostrando ao operador de onde veio cada valor.

## Fontes de fato (decisão do usuário)
1. Planilha + descrição/especificações da WeDrop (como hoje): origem "fornecedor".
2. **Fotos**: só o que é visível sem dúvida — cor, formato e quantidade de peças/unidades. Origem "foto".
3. **Anúncios de outros vendedores com o mesmo EAN**: só valores que **pelo menos 2 vendedores diferentes**
   informam igual. Origem "mesmo_ean".

## Comportamento
- Concorrentes do mesmo EAN: os resultados da busca por EAN (só esses; não os da busca por nome) têm os
  atributos lidos pelo multiget do ML (`GET /items?ids=...`, até 20). O sistema calcula o consenso: para
  cada atributo, o valor (normalizado) informado por ≥2 vendedores distintos (`seller_id`). Vai ao agente
  como `atributos_mesmo_ean: [{id, nome, valor, vendedores}]`.
- Fotos: o agente da ficha recebe as 3 primeiras fotos da ordem já usada (fundo branco/resolução).
- O agente devolve cada atributo com `origem` ("fornecedor" | "foto" | "mesmo_ean").
- Conferência automática depois da IA (descarta e avisa):
  - origem "mesmo_ean" com valor diferente do consenso;
  - origem "foto" em atributo que não seja de cor, formato ou quantidade (pelo nome do atributo);
  - atributo do tipo lista com valor fora dos valores permitidos (comparação sem acento/maiúscula; corrige
    para a grafia do ML quando bater);
  - atributo número+unidade fora do formato "número unidade" ou com unidade não permitida.
- Agente recebe, por atributo: id, nome, tipo (`value_type`), unidades permitidas, valores permitidos,
  tags e relevância; o prompt manda priorizar obrigatórios e os de relevância principal (filtros).
- Produto sem EAN numa categoria que exige GTIN: preencher `EMPTY_GTIN_REASON` com o valor da própria
  definição do atributo cujo nome indica "não tem código"; se a definição não existir, nada é preenchido
  (continua bloqueando como hoje).
- Aprovação: novo bloco "Ficha técnica" com atributo, valor e origem ("fornecedor", "pela foto",
  "por N anúncios com o mesmo EAN"); os fixos (SKU, GTIN, marca) aparecem como "planilha".
- Rascunhos antigos (sem origem) continuam válidos (origem opcional).

## Abordagens
Uma só sensata: consenso calculado em código (conferível) + agente com fontes explícitas + validação
determinística. Deixar o agente decidir sozinho o consenso foi descartado (não conferível); buscar fichas
em sites externos foi descartado (fora das fontes aprovadas).

## Restrições / riscos
- O multiget e o campo `seller_id` são da API pública do ML; se a busca por EAN vier vazia (403), a fonte
  "mesmo_ean" simplesmente não existe naquele produto.
- Custo de IA sobe um pouco (3 imagens na ficha).

## Decisões do Claude (corrigíveis)
- Palavras-chave de atributo visual: "cor", "formato", "forma", "quantidade", "unidades", "peças".
- Normalização de valores: sem acento, minúsculas, espaços únicos.
- Ordem de precedência na conferência: fornecedor > mesmo_ean > foto (se o agente repetir um id, fica o
  de maior precedência).
