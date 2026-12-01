# Fotos e título — Design curto (2026-12-01)

## Intenção
Melhorar o que mais pesa em clique e ranqueamento no ML: foto principal certa e título com método
(itens 1 e 3 da revisão dos agentes). Fatos continuam vindo só do fornecedor.

## Fotos (decidido)
- Antes da IA, ordenar as fotos por: fundo branco primeiro, depois maior lado menor (resolução), depois nome;
  o agente vê as 10 primeiras dessa ordem (hoje: 10 primeiras por nome).
- Cada foto vai ao agente com: nome, largura x altura em px e "fundo branco: sim/não" (já calculado em imagens.py).
- Prompt ganha a sequência ideal: 1ª fundo branco com produto ocupando a maior parte; depois ângulos,
  detalhe, escala/uso, embalagem/conteúdo; descartar repetidas e as que não mostram o produto.
- Depois da IA: se a 1ª escolhida não tem fundo branco e outra **escolhida** tem, o sistema a coloca em 1º
  e registra um aviso informativo ("foto principal trocada por X, com fundo branco").
- Nenhuma foto escolhida com fundo branco → aviso destacado: "Nenhuma foto com fundo branco; use a
  ferramenta de imagens do Mercado Livre na foto principal" (opção A do usuário: avisa, não bloqueia).
- As observações do agente de imagens aparecem como aviso na aprovação.
- Fallback só com a URL da planilha: continua com o julgamento da IA (sem medir fundo).

## Título (opção 1 escolhida)
- Concorrentes: busca pelo EAN quando houver; se vier menos de 5, completa pela busca do nome limpo
  (sem códigos e sem o trecho depois de " - "); junta sem repetir.
- O sistema calcula os termos mais frequentes nos títulos dos concorrentes (palavras e pares de
  palavras, ignorando artigos/preposições, contados por título, mínimo em 2 títulos, até 15 termos).
- Ordem nova: ficha técnica antes do título; o agente de título recebe dados do produto (inclui
  descrição/especificações da WeDrop), nome da categoria, a ficha preenchida, os termos frequentes e
  as tendências.
- Prompt com passos: (a) dos termos frequentes e tendências, usar só os verdadeiros para este
  produto; (b) ordem produto + marca + modelo + característica principal; (c) aproveitar os 60
  caracteres sem repetir palavras; (d) marca só se for marca real do produto.
- Saída passa a ter `palavras_chave` (usadas) e `descartadas` (termo + motivo); o painel mostra
  ambas abaixo do título na aprovação.
- Se o título violar uma regra fixa (vazio, >60, termo proibido), o sistema pede outro uma vez,
  dizendo o problema; se falhar de novo, segue e a regra bloqueia na aprovação como hoje.

## Abordagens consideradas (título)
1. Método fixo + termos calculados pelo sistema (escolhida): base conferível, custo quase igual.
2. Igual, com 3 opções para o operador escolher: mais cliques por produto.
3. Só reescrever o prompt: barato, mas resultado menos conferível.

## Não-objetivos
Remover fundo de foto; preço x mercado; descrição estruturada; ficha mais rica (próximas etapas).

## Decisões do Claude (corrigíveis)
- Promover foto só entre as que o agente escolheu (respeita descarte).
- Rascunhos antigos sem `palavras_chave` continuam válidos (campos com padrão vazio).
- Stopwords: lista curta em português definida no código.
