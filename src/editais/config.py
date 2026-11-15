"""Configurações do projeto: pastas, identificação do coletor e parâmetros do LLM."""
from pathlib import Path

# src/editais/config.py -> parents[2] é a raiz do projeto
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
OUTPUT_DIR = PROJECT_ROOT / "output"
MAIN_DOCS_CSV = PROJECT_ROOT / "documentos_principais.csv"

# Identifica o coletor sem expor dados pessoais (D29)
USER_AGENT = "editais-pdi/0.1 (+https://github.com/enzokozo/editais-pdi)"
REQUEST_DELAY_SECONDS = 1.5

# Servidor local do Ollama, na porta padrão
OLLAMA_URL = "http://localhost:11434"

# Parâmetros fixos das chamadas ao LLM (D22). As avaliações usaram a Q4,
# passada com --model hf.co/unsloth/Qwen3.5-2B-GGUF:Q4_K_M
DEFAULT_MODEL = "qwen3.5:2b"
NUM_CTX = 4096
SEED = 42
