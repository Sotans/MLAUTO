# Descrição no padrão WeDrop — Design curto (2026-12-01, aprovado)

## Decisões do usuário
- A descrição do anúncio segue o padrão das descrições da WeDrop (texto corrido, tom de benefício e uso),
  **reescrita** com palavras próprias (opção B), sem copiar.
- **Sem garantia**: nem bloco na descrição, nem garantia no campo do ML.
- Sem descrição da WeDrop: a IA escreve no mesmo estilo só com ficha e planilha.

## Comportamento
- Com `descricao_fornecedor`: mesma ordem de ideias e tom, tamanho parecido (±30%), todos os fatos
  mantidos e nenhum acrescentado, 2 a 4 palavras-chave do título usadas com naturalidade, parágrafos
  separados por linha em branco, texto puro.
- Proibido: garantia, prazo/forma de envio, nota fiscal, promessas da loja, contatos e códigos (regra atual).
- Regras fixas: descrição vazia bloqueia; menção a "garantia" gera aviso (o vendedor não oferece).
- Aviso quando a descrição ficar quase igual à da WeDrop (semelhança ≥ 0,85), pedindo reescrita.
- Nova tentativa do título não descarta uma descrição boa: se só o título falhou, fica a primeira descrição.
- Demo: texto de exemplo no novo estilo (sem "garantia").

## Decisões do Claude (corrigíveis)
- Medidas e peso não são acrescentados ao texto (o padrão WeDrop não traz; já estão na ficha do ML).
- Semelhança medida com `difflib.SequenceMatcher` sobre texto normalizado; limiar 0,85.
