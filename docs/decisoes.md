# Decisões de projeto

Cada decisão tem um número (D1, D2...) para poder ser citada nos comentários do código e no texto do TCC. A justificativa completa, com as referências bibliográficas, está no trabalho escrito.

## Coleta e texto

| # | Decisão | Por quê |
|---|---|---|
| D1 | Coletar pela API interna do portal, e não raspando o HTML | A API devolve dados estruturados, é mais estável que o HTML e o robots.txt permite o acesso |
| D2 | Respeitar o robots.txt, usar User-Agent identificado e pausa de 1,5 s entre pedidos | Boa prática de acesso a dados públicos, sem sobrecarregar o portal |
| D3 | Tratar cada edital como uma família de PDFs e escolher o documento principal mais recente; a escolha é feita à mão e registrada no `documentos_principais.csv`, com o motivo | Retificações mudam prazos e regras; ler a versão errada dá dado errado |
| D4 | Normalizar o texto (ligaduras, rodapés do SEI) antes de qualquer busca | Sem isso, duas versões quase iguais do mesmo edital pareciam 42% parecidas; com a limpeza, 99,5% |
| D5 | Detectar a estrutura do documento por regras, sem LLM | É auditável, rápido e não gasta a memória da GPU |
| D7 | Anexos contam como parte do edital | O próprio edital declara isso (ex.: FAPEMIG-116, item 16.21) |
| D29 | User-Agent com o endereço do repositório, sem e-mail pessoal | Repositório público: identifica o projeto sem expor dados pessoais |
| D32 | Código específico de portal fica isolado em `<portal>_collector.py` | O problema do trabalho é a pulverização de portais; a FAPEMIG é o estudo de caso |
| D44 | A Varredura do Flow usa o catálogo já coletado; coleta, download e extração de texto rodam em lote, antes | Os scripts de coleta já funcionavam; a latência medida não inclui a coleta |

## Extração

| # | Decisão | Por quê |
|---|---|---|
| D10 | Cascata: regra, depois busca de trechos, depois LLM só sobre os trechos | Cabe em 4 GB de VRAM e usa o modelo só onde a regra falha |
| D11 | Todo valor extraído precisa de uma citação literal, conferida por código | Se o trecho não existe no texto, o valor é descartado: é a barreira contra valores inventados |
| D12 | O estado `nao_informado` é diferente de erro | O edital pode não falar de um assunto; preencher seria inventar |
| D21 | Saída estruturada imposta pelo Ollama (JSON Schema no parâmetro `format`) | Reduz JSON inválido. Formato certo não garante conteúdo certo, por isso a checagem literal continua |
| D22 | Temperatura 0, seed 42, raciocínio (`think`) desligado e `num_ctx` 4096 | Repetibilidade e latência; o padrão do modelo é temperatura 1 com raciocínio ligado |
| D26 | Esquema com 18 campos em 5 grupos (P prazos, L valores, T proponente, I propriedade intelectual, E complementares) | As 4 variáveis do TCC1 desdobradas em campos que dão para conferir |
| D36 | As chamadas de extração vão direto à API do Ollama; o CrewAI orquestra o Flow | Controle exato dos parâmetros da D22, que pela camada do CrewAI não dava para garantir |
| D37 | O LLM copia o valor como está escrito; o código converte datas e valores | Conversão por código é exata e testável; pedir a data convertida fez o modelo desistir de um prazo |
| D38 | A citação só vale se for literal, contiver o valor e tiver até 400 caracteres | Copiar um trecho enorme passaria numa checagem de substring sem provar nada |
| D39 | Campos de lista guardam uma citação por item; regra de cálculo fica como texto | Mantém a checagem literal também nos campos de vários valores |
| D40 | P1, P2 e P3 são listas | Há editais com várias entradas ou fases |
| D41 | Uma regra nunca declara `nao_informado`; sem acerto, o campo fica `incerto` | Uma regex que não casa não prova que o edital é omisso |
| D45 | No modo "só LLM", o modelo responde os 18 campos com a mesma busca de trechos do híbrido | Isola o efeito das regras |
| D46 | Busca de trechos por palavras-chave, em janelas de 6 linhas, até ~8.000 caracteres por grupo, sem embeddings | Corte de escopo em 08/11 |
| D47 | O `nao_informado` do LLM quer dizer "não encontrado nos trechos" | Se a busca errar o trecho, o modelo nega algo que existe; por isso os falsos "não informado" são medidos |
| D48 | Validação campo a campo, sem nova tentativa | Com temperatura 0 a nova tentativa repete a resposta e só dobra o tempo |
| D49 | Ollama fora do ar faz o edital inteiro falhar, com mensagem clara | Melhor que 18 campos em `falha` sem motivo |

## Orquestração, revisão e avaliação

| # | Decisão | Por quê |
|---|---|---|
| D8 | Gabarito manual, com conjunto de desenvolvimento e de teste separados | Ajustar e medir nos mesmos dados dá resultado otimista |
| D13 | Um edital por vez, em sequência | Uma GPU de 4 GB faz uma chamada de LLM por vez |
| D15 | Revisão humana numa planilha simples, de onde sai a TCH | O TCC1 exige validação humana antes do uso |
| D16 | Comparar só regras, só LLM e híbrido no mesmo gabarito | Mostra onde o LLM realmente acrescenta |
| D24 | CrewAI Flow com passos definidos (Varredura, Extração, Consolidação) | O processo é sequencial e conhecido; modelos de 2B erram em ciclos longos de uso de ferramentas |
| D35 | Telemetria e rastreamento do CrewAI desligados | Coerência com a execução local por proteção de dados |
| D42 | Revisão em `output/revisao_campos.xlsx`, sem apagar decisões já tomadas | Proteger o trabalho de quem revisa |
| D43 | Consistência entre campos (mínimo ≤ máximo ≤ global) e faixas plausíveis viram pendência | Pega erros que a checagem literal não pega |
| D50 | Avaliação por script próprio contra o gabarito; `crewai test` não usado | O `crewai test` dá nota de 1 a 10 sem gabarito, só com juiz da OpenAI, e avalia uma `Crew`, não um Flow |
| D56 | DeepEval como camada complementar: métricas determinísticas sobre as categorias do `evaluation.py` (testes de regressão) e G-Eval nos campos julgados à mão, medido pela concordância com o autor | Usar a ferramenta sem trocar a régua verificada por notas de um juiz; o juiz só é avaliado, não avalia o sistema |
| D57 | Erro silencioso = errado + inventado + falso "não informado" | Nos três casos o sistema afirma algo (um valor, ou que o edital não trata do assunto) e erra sem marcar dúvida; só `incerto` e `falha` chegam à revisão como pendência |
| D51-D55 | Condição agêntica num repositório separado, `editais-pdi-agents` | Compara o workflow com um agente que escolhe as próprias buscas; detalhes no README daquele repositório |

## Ambiente

| # | Decisão | Por quê |
|---|---|---|
| D17 | Versões medidas com `scripts/check_env.py` e fixadas com `==` | Reprodutibilidade |
| D18 | `venv` + pip, sem Poetry | Menos ferramentas para manter no prazo |
| D19 | Modelo Qwen3.5 2B em duas quantizações (Q8 e Q4) | Mede o custo de qualidade da compressão para caber em 4 GB; a Q4 roda inteira na GPU |
| D33 | PyMuPDF 2.1 mantido | Em 10/11, o texto extraído foi idêntico ao da versão 1.x nos editais de desenvolvimento |
| D34 | Latência medida sem cache de prompt, com mediana e carga inicial separada | O cache inflava a velocidade medida |
