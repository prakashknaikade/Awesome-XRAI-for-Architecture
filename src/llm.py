"""A small, provider-neutral client for schema-constrained LLM calls.

Default: a local Ollama server (free, private, nothing leaves the machine).

    XRAI_LLM_MODEL     model name                (default: gemma4:latest)
    XRAI_LLM_BASE_URL  OpenAI-compatible endpoint, e.g. https://api.openai.com/v1,
                       an OpenRouter/vLLM/LM Studio URL, or Ollama's /v1.
                       Unset: Ollama's native API at OLLAMA_HOST or localhost:11434.
    XRAI_LLM_API_KEY   bearer token for XRAI_LLM_BASE_URL, if it needs one

Every call asks for JSON matching a schema. The answer is parsed and returned
as a dict; validating its *content* is the caller's job, because a model can
satisfy a schema and still be wrong.
"""
from __future__ import annotations

import json
import os

import requests

DEFAULT_MODEL = "gemma4:latest"


class LLMError(Exception):
    pass


def settings() -> dict:
    base = os.environ.get("XRAI_LLM_BASE_URL", "").rstrip("/")
    host = os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
    if not host.startswith("http"):
        host = "http://" + host
    return {
        "model": os.environ.get("XRAI_LLM_MODEL", DEFAULT_MODEL),
        "mode": "openai" if base else "ollama",
        "url": base or host,
        "api_key": os.environ.get("XRAI_LLM_API_KEY", ""),
    }


def status() -> dict:
    """Is the configured model reachable? Never raises."""
    cfg = settings()
    out = {"model": cfg["model"], "provider": cfg["mode"], "url": cfg["url"], "available": False}
    try:
        if cfg["mode"] == "ollama":
            tags = requests.get(f"{cfg['url']}/api/tags", timeout=5).json()
            names = [m["name"] for m in tags.get("models", [])]
            out["installed_models"] = names
            out["available"] = cfg["model"] in names or f"{cfg['model']}:latest" in names
            if not out["available"]:
                out["hint"] = f"run: ollama pull {cfg['model']}  (or set XRAI_LLM_MODEL to one of the installed models)"
        else:
            headers = {"Authorization": f"Bearer {cfg['api_key']}"} if cfg["api_key"] else {}
            resp = requests.get(f"{cfg['url']}/models", headers=headers, timeout=10)
            out["available"] = resp.ok
            if not resp.ok:
                out["hint"] = f"{cfg['url']}/models answered HTTP {resp.status_code}"
    except requests.RequestException as exc:
        out["hint"] = (f"cannot reach {cfg['url']} ({type(exc).__name__}). "
                       + ("Is Ollama running? Start it with: ollama serve" if cfg["mode"] == "ollama" else ""))
    return out


def complete_json(system: str, user: str, schema: dict, *, model: str | None = None,
                  temperature: float = 0.0, timeout: int = 600) -> dict:
    """One chat turn whose answer must be JSON matching `schema`."""
    cfg = settings()
    model = model or cfg["model"]
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    try:
        if cfg["mode"] == "ollama":
            resp = requests.post(f"{cfg['url']}/api/chat", timeout=timeout, json={
                "model": model, "messages": messages, "stream": False, "format": schema,
                # Reasoning models spend minutes "thinking" before a short JSON
                # answer; the schema already structures the work.
                "think": False,
                "options": {"temperature": temperature, "num_ctx": 16384},
            })
            resp.raise_for_status()
            text = resp.json()["message"]["content"]
        else:
            headers = {"Authorization": f"Bearer {cfg['api_key']}"} if cfg["api_key"] else {}
            resp = requests.post(f"{cfg['url']}/chat/completions", headers=headers, timeout=timeout, json={
                "model": model, "messages": messages, "temperature": temperature,
                "response_format": {"type": "json_schema",
                                    "json_schema": {"name": "answer", "schema": schema, "strict": False}},
            })
            resp.raise_for_status()
            text = resp.json()["choices"][0]["message"]["content"]
    except requests.RequestException as exc:
        raise LLMError(f"{cfg['mode']} call to {model} failed: {exc}") from exc
    except (KeyError, IndexError, ValueError, TypeError) as exc:
        raise LLMError(f"unexpected response from {model}: {exc}") from exc
    if not isinstance(text, str):
        # A refusal, or a reasoning model that ran out of tokens: content is null.
        raise LLMError(f"{model} returned no text")
    try:
        answer = json.loads(text)
    except json.JSONDecodeError as exc:
        raise LLMError(f"{model} did not return JSON: {text[:200]!r}") from exc
    if not isinstance(answer, dict):
        raise LLMError(f"{model} returned JSON that is not an object: {text[:200]!r}")
    return answer
