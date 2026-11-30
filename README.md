# editais-pdi

Sistema multiagente baseado em LLM para captar e triar editais de fomento à pesquisa (PD&I). Ele coleta os editais no portal da agência, lê o PDF de cada um e extrai 18 informações (prazos, valores, quem pode participar, regras de propriedade intelectual etc.), sempre com o trecho do edital que comprova cada valor.

Trabalho de Conclusão de Curso em Engenharia de Computação na UNIFEI. A FAPEMIG é o estudo de caso; o código específico do portal fica isolado num módulo só.

## Como funciona

1. **Coleta**: lê a lista de chamadas pela API do portal e baixa os PDFs.
2. **Texto**: extrai o texto de cada PDF e corrige os problemas comuns (ligaduras, rodapés do SEI).
3. **Extração**: um CrewAI Flow passa cada edital por três agentes:
   - **Varredura**: encontra o documento principal do edital;
   - **Extração**: tenta primeiro por regras; o que elas não acham vai para um LLM local (Qwen3.5 2B no Ollama), que só recebe os trechos relevantes;
   - **Consolidação**: confere a consistência dos valores e monta a planilha de revisão humana.
4. **Avaliação**: compara o resultado de cada modo com um gabarito anotado à mão.

Todo valor precisa vir com uma citação literal do edital. Se a citação não existir no texto, o valor é descartado: é a principal barreira contra valores inventados pelo modelo.

## Instalação (Windows, PowerShell)

Precisa do Python 3.11 e do [Ollama](https://ollama.com).

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
pip install -e .
pytest -q
```

Para baixar os modelos usados:

```powershell
ollama pull qwen3.5:2b
ollama pull hf.co/unsloth/Qwen3.5-2B-GGUF:Q4_K_M
```

## Como usar

```powershell
# 1. Coletar a lista de editais e baixar os PDFs de alguns deles
python -m editais.fapemig_collector
python -m editais.downloader --ids FAPEMIG-193,FAPEMIG-195
python -m editais.extractor --ids FAPEMIG-193,FAPEMIG-195

# 2. Escolher o documento principal de cada edital (à mão) em documentos_principais.csv

# 3. Extrair os campos
python -m editais.pipeline FAPEMIG-193 FAPEMIG-195 --model hf.co/unsloth/Qwen3.5-2B-GGUF:Q4_K_M

# 4. Avaliar contra o gabarito
python -m editais.gold gold/gabarito_teste_v0.tsv          # confere o gabarito
python -m editais.evaluation gold/gabarito_teste_v0.tsv --judgments gold/julgamentos_teste_v0.csv
```

O pipeline tem três modos, que servem para comparar o papel de cada parte:

| Modo | O que faz |
|---|---|
| `hybrid` (padrão) | regras primeiro, LLM nos campos que elas não acharam |
| `rules` | só regras |
| `llm` | LLM nos 18 campos, com a mesma busca de trechos |

As saídas ficam em `output/`: um JSON por edital em `output/extractions/<modo>/`, a planilha de revisão em `output/revisao_campos.xlsx` e o registro de cada execução em `output/runs/`.

### Avaliação complementar com o DeepEval (opcional)

A avaliação principal é a do `editais.evaluation`. O DeepEval entra como camada complementar, com dependência separada:

```powershell
pip install -r requirements-eval.txt

# 1. Mesma régua do gabarito no formato do DeepEval (sem LLM juiz); os números batem com o evaluation
python -m editais.deepeval_eval gabarito gold/gabarito_teste_v0.tsv --judgments gold/julgamentos_teste_v0.csv

# 2. Testes de regressão: regras nunca erram em silêncio; nenhum modo piora em relação a evals/baseline.json
deepeval test run evals/test_deepeval.py

# 3. G-Eval (LLM como juiz) nos campos julgados à mão, e concordância do juiz com o humano
python -m editais.deepeval_eval juiz gold/julgamentos_teste_v0.csv --judge ollama:hf.co/unsloth/Qwen3.5-2B-GGUF:Q4_K_M --limit 3
python -m editais.deepeval_eval juiz gold/julgamentos_teste_v0.csv --judge openrouter:<modelo>   # precisa de OPENROUTER_API_KEY
```

O juiz recebe o valor extraído e o valor do gabarito, dá uma nota de 0 a 1, e a nota vira categoria por faixas fixas (abaixo de 0,25 errado, de 0,25 a 0,75 parcial, a partir de 0,75 correto). O resultado é a concordância com o julgamento do autor (exata, binária correto/não correto e kappa de Cohen). Use `--exclude-modes` para tirar os modos gerados pela mesma família de modelo do juiz. A telemetria do DeepEval fica desligada.

## Estrutura

```
src/editais/
  fapemig_collector.py   coleta pela API do portal
  downloader.py          download dos PDFs
  extractor.py           extração do texto dos PDFs
  textnorm.py            limpeza do texto (ligaduras, rodapé do SEI)
  structure.py           títulos, seções e onde começam os anexos
  topics.py              tópicos do edital por regras (catálogo do TCC1)
  compare_versions.py    comparação entre versões de um edital (retificações)
  excel_writer.py        planilha do catálogo
  corpus.py              acesso ao documento principal de cada edital
  schema.py              os 18 campos e o formato de cada registro
  evidence.py            checagem literal das citações
  rules.py               extração por regras
  llm.py                 chamada estruturada ao Ollama
  llm_extraction.py      busca de trechos e extração com o LLM
  consolidation.py       consistência e planilha de revisão
  pipeline.py            o CrewAI Flow com os três agentes
  gold.py                leitura e conferência dos gabaritos
  evaluation.py          comparação com o gabarito
  deepeval_eval.py       camada complementar com o DeepEval (gabarito e juiz)
evals/
  test_deepeval.py       testes de regressão para `deepeval test run`
  baseline.json          linha de base dos testes (avaliação de 15/11)
scripts/
  check_env.py           registra versões e hardware
  bench_ollama.py        mede velocidade e repetibilidade do modelo
tests/
docs/
  decisoes.md            decisões de projeto (D1, D2...) citadas nos comentários
  guia_anotacao.md       regras para anotar os gabaritos
gold/                    gabaritos e julgamentos manuais
data/                    PDFs e textos baixados (fora do Git)
output/                  resultados (fora do Git)
```

### Arquivos preenchidos à mão

- `documentos_principais.csv`: qual PDF é o texto principal de cada edital, e por quê.
- `revisao_escopo.csv`: editais que ficaram fora do escopo na triagem do TCC1 (sem anexos ou só com resultados).
- `gold/`: os gabaritos de desenvolvimento e de teste, e os julgamentos dos campos de texto.

## Condição agêntica

Para comparar o workflow com um agente que decide sozinho o que buscar no edital, existe um repositório separado, `editais-pdi-agents`. Ele usa este pacote (mesmos campos, mesma checagem literal e mesma avaliação) e acrescenta os modos `agent` e `agent_hybrid`.

## Limitações conhecidas

- Só a FAPEMIG foi testada; a limpeza do texto foi calibrada nos documentos do SEI de Minas Gerais.
- A busca de trechos usa palavras-chave, sem embeddings, e foi o principal ponto fraco nos editais de teste.
- Cronogramas em tabela não são reconstruídos.
- PDFs digitalizados (sem texto) não são lidos, porque não há OCR.
- A checagem literal garante que o trecho existe, mas não que ele responde à pergunta certa; por isso existe a revisão humana.
