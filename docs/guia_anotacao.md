# Guia de anotação dos 18 campos

Regras usadas para montar os gabaritos em `gold/`. A versão atual é de 12/11/2026; se algum ponto contrariar o gabarito de desenvolvimento, vale este guia e a divergência vai na coluna de observação.

Antes de salvar um gabarito, rode a conferência automática:

```powershell
python -m editais.gold gold/gabarito_teste_v0.tsv
```

## 1. Regras gerais

**Unidade.** Uma linha por par (edital, campo): 18 linhas por edital.

**Fonte.** Apenas o documento principal (o PDF indicado no `documentos_principais.csv`), **incluindo os anexos que estão dentro dele** (o próprio edital declara os anexos como parte da chamada). PDFs separados, o site do portal e o CSV do coletor **não** contam: o sistema não os lê.

**Antes de olhar qualquer valor pré-anotado ou saída do sistema**, leia a pergunta do campo e procure a resposta no PDF. Só depois compare (evita viés de ancoragem).

**Status.** Só dois no gabarito:
- `extraido`: o edital informa; preencha valor, evidência e página.
- `nao_informado`: o edital não diz nada sobre o assunto. Antes de marcar, procure com Ctrl+F pelos termos da seção 3 e registre na observação o que foi procurado. Valor, evidência e página ficam vazios.

`incerto` e `falha` são estados do sistema; nunca use no gabarito. Se o caso for ambíguo, escolha a leitura mais defensável e escreva `ambiguo: <motivo>` na observação.

**Valor (literal).** O trecho mínimo, copiado exatamente como está no PDF, que responde à pergunta. Ex.: `R$ 100.000,00 (cem mil reais)`, `24 meses`, `10 (dez) dias corridos`.

**Valor normalizado.** Para campos de data, dinheiro, prazo e percentual, escreva também a forma padronizada, que é a usada na comparação automática:

| Tipo | Campos | Formato | Exemplo |
|---|---|---|---|
| data | P1, P3 | AAAA-MM-DD | 2021-05-20 |
| data e hora | P2 | AAAA-MM-DD HH:MM (só a data, se não houver hora) | 2021-07-23 17:00 |
| meses | P4 | número inteiro de meses | 24 |
| dinheiro | L1, L2, L3 | número com ponto decimal, sem R$ | 100000.00 |
| percentual ou dinheiro | L4 | número sem % (ou valor, como acima) | 5 |
| dias | E5 | número inteiro de dias | 10 |
| texto | T1-T3, I1, E1-E4, E6 | vazio | |

Se o valor não é convertível (ex.: L3 = "até 10% do valor global"), deixe o normalizado vazio e mantenha o literal.

**Evidência.** Frase copiada literalmente do PDF, que **contém o valor** e tem **no máximo 400 caracteres**. Corte a frase se for maior, mantendo o valor dentro. Não corrija erros de digitação do edital.

**Página.** A página do arquivo PDF (a que o leitor de PDF mostra, contando a partir de 1), não o número impresso no rodapé.

**Campos com vários valores** (P1, P2, P3, I1, E2, E3, E4): um item por valor, na ordem do documento, separados por ` | ` (espaço, barra vertical, espaço), com uma evidência por item na mesma ordem. Se o arquivo de desenvolvimento usar outro separador, siga o dele.

**Conflito dentro do edital** (ex.: o texto diz uma data e o cronograma diz outra): registre os dois valores como itens da lista e escreva `conflito: <onde>` na observação. Na avaliação, qualquer um deles conta como certo, e os conflitos são contados à parte.

**Retificações.** O documento principal já é a versão mais recente. Anote o que **ele** diz.

## 2. Campo a campo

| Campo | O que anotar | Cuidados |
|---|---|---|
| P1 início da submissão | Data(s) de início do período de envio de propostas, uma por entrada ou fase | Não é a data de publicação nem de lançamento. "A partir da publicação" sem data explícita = `nao_informado` (obs.) |
| P2 fim da submissão | Data(s) e hora limite de envio, uma por entrada ou fase | Inclua a hora se houver. Se houver "iniciadas até X, finalizadas até Y", use X (obs. com Y) |
| P3 resultado preliminar | Data(s) de divulgação do **resultado preliminar** de cada etapa (requisitos formais, mérito etc.) | Não é resultado final nem prazo de recurso. Em cronograma em tabela, confira se a data está na mesma linha da descrição |
| P4 prazo de execução | Prazo máximo de execução do projeto | "Até 24 meses" = 24. Prorrogação possível não muda o valor |
| L1 valor global | Total de recursos da chamada | Se o edital só dá valores por linha ou faixa, sem total, = `nao_informado` (obs.) |
| L2 valor mínimo | Mínimo que uma proposta pode solicitar | Parcela de outra agência (ex.: FINEP) ou valor de contrapartida não é mínimo (caso do 132) |
| L3 valor máximo | Máximo por proposta, ou a regra de cálculo | Regra de cálculo fica como texto, sem normalizado |
| L4 contrapartida mínima | Percentual ou valor mínimo exigido do proponente | Se varia por faixa (ex.: faturamento), anote o menor mínimo exigido e escreva `por faixas` na obs. Se o edital diz que **não** exige contrapartida, é `extraido` com o trecho que diz isso |
| T1 tipo de proponente | Quem pode submeter (empresa, pesquisador, ICT...) | É quem submete, não o coordenador nem a equipe. Trecho curto: ex. "empresas brasileiras" |
| T2 titulação mínima | Titulação mínima do proponente ou coordenador | Experiência ou "competência técnica" não é titulação. Sem exigência = `nao_informado` |
| T3 vínculo exigido | Vínculo exigido (empregatício, institucional, societário) | Inclui vínculo do coordenador com a proponente (ex.: "sócio ou empregado com vínculo CLT") |
| I1 propriedade intelectual | Cláusulas literais sobre titularidade, sigilo e divulgação | Procure também nos anexos (termo de outorga, minuta). Uma cláusula por item, cada uma com até 400 caracteres, sem resumir |
| E1 objetivo | A frase que enuncia o objetivo da chamada | Se passar de 400 caracteres, use o trecho inicial que enuncia o objetivo (até 400) |
| E2 áreas ou temas | Áreas, temas ou setores apoiados, um por item | Só o nome de cada item, sem a letra da enumeração. "Todas as áreas" vira um item só |
| E3 critérios de avaliação | Critérios de julgamento do mérito, um por item, com peso se houver | Use o nome do critério, ex.: "Mérito técnico (peso 3)". Fragmentos de tabela sem sentido não contam |
| E4 documentos exigidos | Documentos exigidos **na submissão**, um por item | Não inclua documentos da contratação. Nome curto de cada documento. Título de anexo sozinho não é documento |
| E5 prazo de recurso | Prazo para interpor recurso | Em dias; registre na obs. se são corridos ou úteis |
| E6 prestação de contas | Prazo para prestar contas | Procure também no termo de outorga, em anexo. Texto, ex.: "60 (sessenta) dias contados do término da vigência" |

## 3. Termos para procurar antes de marcar `nao_informado`

| Campo | Termos (Ctrl+F) |
|---|---|
| P1-P3 | cronograma, submissão, inscrição, prazo, resultado preliminar, divulgação |
| P4 | prazo de execução, duração, vigência, meses |
| L1-L3 | valor global, recursos, mínimo, máximo, limite, R$ |
| L4 | contrapartida |
| T1 | proponente, poderão participar, elegíveis, empresa |
| T2 | doutor, mestre, titulação, graduação |
| T3 | vínculo, empregatício, CLT, sócio, servidor |
| I1 | propriedade intelectual, titularidade, sigilo, confidencial, patente |
| E1 | objetivo, finalidade |
| E2 | temas, áreas, setores, linhas |
| E3 | critérios, avaliação, mérito, pontuação, peso |
| E4 | documentos, documentação, anexar |
| E5 | recurso, interposição |
| E6 | prestação de contas, relatório final |

## 4. Colunas

Use as colunas do `gabarito_campos_v0.tsv`. O conteúdo de cada uma segue as definições acima: edital, campo, status, valor literal, valor normalizado, evidência, página, observação (e, no desenvolvimento, `verificado_aluno` = `ok` ou `corrigido`).

Salve como TSV em UTF-8. Abra no VS Code ou importe no Excel com todas as colunas como Texto, para o Excel não converter datas e valores.
