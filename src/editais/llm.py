"""Chamadas estruturadas ao LLM local, pela API de chat do Ollama.

O Ollama recebe um JSON Schema no parâmetro `format` e só gera respostas nesse formato;
depois o Pydantic valida a resposta de novo do nosso lado (D21, D22).
"""
from dataclasses import dataclass

import requests
from pydantic import BaseModel, ValidationError

from editais.config import DEFAULT_MODEL, NUM_CTX, OLLAMA_URL, SEED

NS_PER_S = 1e9


class LLMError(Exception):
    """O modelo respondeu, mas não com dados válidos para o schema pedido."""


class OllamaUnavailable(Exception):
    """O servidor do Ollama não está rodando ou não responde."""


@dataclass
class LLMResult:
    data: BaseModel          # resposta já validada
    raw: str                 # texto exato devolvido pelo modelo
    prompt_tokens: int
    output_tokens: int
    seconds: float
    near_ctx_limit: bool     # True se o prompt pode ter sido cortado


def inline_refs(schema: dict) -> dict:
    """Troca cada {"$ref": "#/$defs/X"} pela própria definição e remove o "$defs".

    Modelos Pydantic aninhados geram $ref; um schema "achatado" é a entrada mais
    segura para a geração restrita por gramática do Ollama."""
    defs = schema.get("$defs", {})

    def resolve(node):
        if isinstance(node, dict):
            if "$ref" in node:
                return resolve(defs[node["$ref"].split("/")[-1]])
            return {k: resolve(v) for k, v in node.items() if k != "$defs"}
        if isinstance(node, list):
            return [resolve(x) for x in node]
        return node

    return resolve(schema)


def build_payload(prompt: str, schema: type[BaseModel], model: str,
                  system: str | None, num_ctx: int) -> dict:
    messages = [{"role": "system", "content": system}] if system else []
    messages.append({"role": "user", "content": prompt})
    return {
        "model": model,
        "messages": messages,
        "format": inline_refs(schema.model_json_schema()),
        "stream": False,
        "think": False,
        "options": {"temperature": 0, "seed": SEED, "num_ctx": num_ctx},
    }


def ask_json(prompt: str, schema: type[BaseModel], *, model: str = DEFAULT_MODEL,
             system: str | None = None, num_ctx: int = NUM_CTX, timeout: float = 180) -> LLMResult:
    """Envia um prompt e devolve a resposta validada contra o `schema`.

    Levanta LLMError se a resposta não for um JSON válido para o schema, e
    OllamaUnavailable se o servidor do Ollama não responder.
    """
    payload = build_payload(prompt, schema, model, system, num_ctx)
    try:
        r = requests.post(f"{OLLAMA_URL}/api/chat", json=payload, timeout=timeout)
    except requests.ConnectionError as e:
        raise OllamaUnavailable(
            f"Ollama is not reachable at {OLLAMA_URL}. Open the Ollama app or run `ollama serve`."
        ) from e
    r.raise_for_status()
    body = r.json()
    raw = body.get("message", {}).get("content", "")
    try:
        data = schema.model_validate_json(raw)
    except ValidationError as e:
        raise LLMError(f"answer does not match {schema.__name__}: {e.errors()[:3]} | raw={raw[:200]!r}") from e

    prompt_tokens = body.get("prompt_eval_count", 0)
    return LLMResult(
        data=data,
        raw=raw,
        prompt_tokens=prompt_tokens,
        output_tokens=body.get("eval_count", 0),
        seconds=round(body.get("total_duration", 0) / NS_PER_S, 2),
        near_ctx_limit=prompt_tokens >= num_ctx - 64,
    )
