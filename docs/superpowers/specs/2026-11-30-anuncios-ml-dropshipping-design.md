# Sistema de agentes para anúncios no Mercado Livre (dropshipping) — Design v1

Data: 2026-11-30
Status: rascunho para aprovação

## 1. Intenção e porquê

O usuário vende no Mercado Livre (ML) por dropshipping. Uma plataforma fornecedora
oferece um catálogo com milhares de produtos e cuida de toda a operação pós-venda:
capta a venda na conta ML conectada, obtém a etiqueta e despacha. O gargalo do
usuário é **criar anúncios de qualidade, em volume**. O objetivo deste sistema é
transformar o catálogo do fornecedor em anúncios otimizados no ML com o mínimo de
trabalho manual, sem colocar em risco a reputação da conta.

## 2. Escopo desta versão (v1)

Dentro:
1. Importar o catálogo do fornecedor (CSV/Excel baixado do site) para um banco local,
   detectando novos, removidos e alterações de preço/estoque.
2. Agentes que, para um produto escolhido, produzem o rascunho do anúncio: categoria,
   título, descrição, ficha técnica (atributos), preço e seleção de imagens.
3. Revisão automática de regras do ML + aprovação humana.
4. Publicação via API do ML **em estado pausado**, com o SKU do fornecedor no anúncio.
5. Etapa de captação/mapeamento na plataforma **feita manualmente pelo usuário**
   (caminho C, fase B), com o sistema guiando e depois ativando o anúncio.

Fora (versões futuras, nesta ordem provável):
- Robô (Playwright) para baixar o CSV automaticamente.
- Robô para disparar captação e confirmar o mapeamento na plataforma.
- Agente monitor pós-publicação (visitas, conversão, perguntas, concorrência).
- Produção de vídeos, testes A/B, respostas automáticas a perguntas, Product Ads.
- Escolha de categorias/nichos para atacar (será analisada **depois** que o catálogo
  estiver extraído — decisão do usuário).

## 3. Objetivos, não-objetivos, anti-objetivos

Objetivos
- Ir do produto do catálogo a um anúncio ativo e mapeado com poucos cliques do usuário.
- Anúncios com ficha técnica completa, título otimizado e preço que respeita margem.
- Visibilidade clara de em que etapa cada produto está.

Não-objetivos
- Gerenciar pedidos, etiquetas, envio ou estoque após o mapeamento — a plataforma faz isso.
- Gerar imagens do zero por IA. Imagens vêm do fornecedor; IA (inclusive a ferramenta
  de IA de imagens do próprio ML) é só complemento.

Anti-objetivos (falha mesmo que "funcione")
- **Anúncio ativo no ML sem estar mapeado na plataforma** (venda não captada).
- Anúncio publicado com preço abaixo do piso de margem.
- Imagens/descrições que não correspondem ao produto real (risco de reclamação e punição).
- Publicação sem aprovação humana na v1.

## 4. Restrições e fatos do domínio

- Linguagem: **Python** (decisão do usuário).
- Catálogo chega como **CSV ou Excel** baixado manualmente do site da plataforma.
- A plataforma **não precisa** que o anúncio nasça nela: ela capta anúncios já existentes
  na conta ML conectada. Após captar, o anúncio precisa ser **mapeado** a um produto do
  fornecedor; o mapeamento liga a sincronização de estoque e a captação de vendas.
- Na tela de mapeamento, **se o anúncio tiver o SKU do fornecedor, a plataforma sugere
  o produto correspondente**; caso contrário, há uma barra de busca manual.
- API do ML: OAuth2 com `access_token` de ~6h e renovação por `refresh_token`.
  O SKU vai no atributo `SELLER_SKU` do item.
- Não se sabe se a plataforma tem API própria; o usuário vai perguntar ao suporte. Se
  houver, as fases de robô são substituídas por chamadas de API.

### 4.1 O arquivo do catálogo (analisado em 2026-11-30)

Planilha `.xlsx`, aba `Produtos`, 5.455 linhas, 17 colunas: SKU, Nome do Produto, Marca,
Categoria (62 categorias próprias do fornecedor, não do ML), Fornecedor (52), Estado do
Fornecedor, Disponibilidade, Preço, EAN, NCM, CEST, Peso (kg), Largura/Altura/Comprimento
(cm), Peso da Caixa (kg), Imagem Principal (URL).

Fatos que o importador precisa tratar:
- **Só 1.430 itens estão "Disponível"** (4.025 "Indisponível"). Apenas disponíveis
  entram no fluxo de anúncio; os demais ficam no banco para o relatório de mudanças.
- **SKU e EAN devem ser lidos como texto** (EAN perde zero à esquerda se lido como número).
  Há 2 SKUs duplicados — tratar como erro de dados e sinalizar.
- **Peso com unidade misturada**: a coluna diz kg, mas ~2.176 linhas estão claramente
  em gramas (ex.: frigideira = 600, bicicleta = 2500). Regra: valor ≥ 50 é tratado como
  gramas; resultado implausível para o tipo de produto é sinalizado. 2 itens com peso 0.
- **Dimensões** com zeros e valores absurdos (ex.: 1899 cm) → sinalizar para revisão.
- `Peso da Caixa` é sempre 0 — ignorar. `CEST` quase sempre vazio — opcional.
- **EAN repetido em produtos diferentes** (449 linhas; ex.: o mesmo EAN em blocos de
  montar de 63 e 128 peças). EAN do fornecedor não é 100% confiável: o revisor deve
  bloquear EAN duplicado entre produtos distintos e pedir decisão do usuário.
- **Variações** não têm coluna própria: aparecem como linhas separadas com SKU base +
  sufixo de cor (ex.: `0156-AZ`, `0156-RS`, `0156-VD`). ~680 linhas (~12%) estão em grupos.
- **Uma única imagem por produto** no arquivo (`Imagem Principal`, 16 sem imagem).
- **Preço** é tratado como o **custo** do produto para o usuário.
- Nomes com personagens/licenças (ex.: "Minecraft") aparecem — risco de denúncia de
  propriedade intelectual.

### 4.2 Imagens e vídeos (fontes)

- **Fotos adicionais**: ficam na página de cada produto na plataforma, com um botão
  "baixar todas" que entrega um **.zip**.
- **Vídeos**: a plataforma tem um banco de vídeos.
- **Criador de imagens do próprio ML**: ferramenta manual na interface do ML.

Na v1 (caminho C, fase manual):
- O painel lista os SKUs do lote que precisam de fotos. O usuário baixa o .zip de cada um
  e salva em `entrada/imagens/` com o **SKU no nome do arquivo** (ex.: `0156-AZ.zip`).
  O sistema descompacta, associa pelo SKU e o agente de imagens escolhe e ordena as fotos.
  Sem .zip, o rascunho usa só a `Imagem Principal` da planilha e fica sinalizado.
- Se nenhuma foto servir como principal (fundo branco etc.), o rascunho é sinalizado e
  o usuário pode usar o criador de imagens do ML depois de publicado.
- **Vídeos ficam fora da v1** (envio manual pelo usuário, se quiser). O robô futuro que
  baixa o catálogo também passa a baixar os .zip de fotos e, depois, os vídeos.

### 4.3 Decisões do usuário sobre negócio

- **Preço = custo + margem**, com **piso de margem em R$**. Ajustes de preço após a
  ativação são **manuais** pelo usuário (mudanças de custo são raras); o sistema não
  reprecifica anúncios ativos, só aponta no relatório de importação quando o custo mudou.
- O catálogo traz EAN, que será enviado como `GTIN` no anúncio.

## 5. Abordagens consideradas (automação do lado da plataforma)

| Abordagem | Resumo | Prós | Contras |
|---|---|---|---|
| A. Robô completo já | Playwright baixa CSV, capta e mapeia | Zero trabalho manual | Mais lento de construir, frágil, feito sem conhecer as telas |
| B. Semiautomático permanente | Usuário baixa CSV e confirma mapeamentos | Rápido e estável | Gargalo com volume alto |
| **C. B agora, evolui para A** | Começa manual; robôs entram depois de conhecer as telas | Resultado rápido, robô construído sobre fluxo validado | Algumas semanas de cliques manuais |

**Escolhida: C** (decisão do usuário). A v1 implementa a parte B; os robôs são versões futuras.

## 6. Fluxo e estados de um produto

```
catalogo → em_analise → rascunho → aprovado → publicado_pausado
        → aguardando_mapeamento → mapeado → ativo
(desvios: rejeitado, erro_publicacao, removido_do_catalogo)
```

1. **Importação**: usuário coloca o CSV/Excel numa pasta (`entrada/`). O importador
   normaliza colunas para um esquema interno, grava no banco e gera um relatório de
   diferenças (novos, removidos, preço/estoque alterados).
2. **Seleção**: na v1, o usuário escolhe quais produtos (ou lote) levar para análise.
3. **Agentes** geram o rascunho (seção 7).
4. **Revisor** valida regras; problemas voltam ao agente responsável ou ficam sinalizados.
5. **Aprovação humana** no painel: aprovar, editar ou rejeitar.
6. **Publicação** via API: item criado **pausado**, com `SELLER_SKU` = SKU do fornecedor,
   estoque inicial igual ao do catálogo.
7. **Mapeamento (manual)**: o painel lista os anúncios aguardando mapeamento com
   título, ID do ML e SKU. O usuário dispara a captação na plataforma, aceita a sugestão
   pelo SKU e marca "mapeado" no painel.
8. **Ativação**: ao marcar "mapeado", o sistema ativa o anúncio no ML via API.

Se o produto sumir do catálogo ou zerar estoque antes da ativação, o sistema não ativa
e sinaliza.

## 7. Agentes (v1)

- **Orquestrador**: conduz um produto pelo fluxo, chama os agentes, grava resultados.
- **Categoria/Pesquisa**: usa o preditor de categoria do ML e busca concorrentes do mesmo
  produto (preço, títulos, atributos, vendidos, frete grátis/Full). Saída estruturada.
- **Copy/SEO**: título (≤60 caracteres, palavras-chave reais, sem termos proibidos) e
  descrição em texto puro, a partir dos dados do fornecedor + pesquisa.
- **Ficha técnica**: preenche atributos obrigatórios e o máximo de opcionais da categoria.
- **Preço**: calcula preço a partir de custo do fornecedor + comissão ML (tipo de anúncio)
  + frete + impostos + margem; nunca abaixo do piso configurado.
- **Imagens**: seleciona e ordena as imagens do fornecedor; checa requisitos da foto
  principal (fundo branco, resolução, sem texto/logo). Se não houver imagem conforme,
  sinaliza para o usuário (que pode usar a ferramenta de IA do ML ou o fornecedor).
- **Revisor**: checagem final contra regras do ML e contra os dados do fornecedor
  (nada inventado).

## 8. Decisões tomadas pelo Claude (corrigíveis pelo usuário)

- Orquestração com a API do Claude / Claude Agent SDK; acesso ao ML encapsulado em um
  módulo de ferramentas (possível servidor MCP), reutilizável pelos agentes.
- Modelos: mais forte no orquestrador e revisor, intermediário em copy/pesquisa,
  leve em tarefas repetitivas.
- Banco **SQLite** na v1 (migrável para Postgres), com histórico de versões dos anúncios.
- Painel simples em **Streamlit** para importação, aprovação e mapeamento.
- Parâmetros de negócio em um arquivo de configuração: margem mínima, alíquota de
  imposto, tipo de anúncio padrão (Clássico/Premium).
- Execução local na máquina do usuário na v1.
- **Um anúncio por SKU na v1.** Variações agrupadas (um anúncio com várias cores) ficam
  para depois: só ~12% do catálogo tem variações, e um SKU por anúncio deixa o
  mapeamento 1-para-1 na plataforma. O banco já guarda o "SKU base" para permitir
  agrupar mais tarde.
- **Produtos com marca famosa/licença** (personagens, marcas de terceiros) não são
  descartados automaticamente: o revisor sinaliza e o usuário decide na aprovação.
- **Catálogo do ML**: quando o ML associar o produto a um item de catálogo pelo GTIN,
  o sistema aceita a associação; isso é registrado no rascunho para o usuário ver.
- Processamento em **lotes** de tamanho configurável (começar com ~10–20 produtos por
  lote) e registro do custo de API por anúncio, para calibrar modelos depois.
- Pesquisa de concorrência apenas por **endpoints oficiais** do ML que o app tiver acesso
  (preditor de categoria, tendências, busca quando disponível). Sem scraping do ML na v1;
  se a busca de concorrentes estiver restrita, o agente segue só com categoria/tendências
  e o preço usa a regra de margem.
- Custo de frete para o cálculo de preço: obtido pelos endpoints de custo de envio do ML
  a partir de peso/dimensões do catálogo; se o catálogo não trouxer medidas, o produto
  fica sinalizado para o usuário.
- Após a ativação, **estoque é responsabilidade da plataforma** (via mapeamento). O sistema
  apenas mostra no relatório de importação os anúncios ativos cujo produto saiu do
  catálogo, sem pausar sozinho na v1.

## 9. Deixado para o construtor

- Esquema exato do banco e mapeamento de colunas do CSV (depende do arquivo real).
- Estrutura de pastas, testes, logging, tratamento de limites de requisição da API.
- Prompts dos agentes e formato das saídas estruturadas.

## 10. Pendências e pré-requisitos do usuário

- **[Pendente — teste do usuário]** Confirmar se a plataforma capta anúncios **pausados**
  e se a sugestão por SKU lê o campo SKU do anúncio. Se não captar pausados, o passo 6
  do fluxo precisa ser revisto antes da implementação da publicação (o importador e os
  agentes podem ser construídos antes).
- Arquivo de exemplo do catálogo: ✅ recebido (seção 4.1).
- App criado no ML Developers (client_id/secret, URL de redirect).
- Chave da API do Claude.
- Resposta do suporte da plataforma sobre API/integração (não bloqueia a v1).
