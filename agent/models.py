"""Model chain: our local model first. OpenAI is an emergency backup that stays OFF
unless a human sets VEP_EMERGENCY_OPENAI=1, and is used only when the local model fails."""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from typing import Any

from agent.mcp_client import redact

Messages = list[dict[str, str]]
# chat(messages, temperature) -> (reply text, input tokens, output tokens)
Chat = Callable[[Messages, float], tuple[str, int, int]]


def openai_compatible(model: str, base_url: str | None, api_key: str) -> Chat:
    def chat(messages: Messages, temperature: float) -> tuple[str, int, int]:
        from openai import OpenAI

        client = OpenAI(base_url=base_url, api_key=api_key, timeout=120, max_retries=1)
        res = client.chat.completions.create(model=model, messages=messages, temperature=temperature, max_tokens=1024)  # type: ignore[arg-type]
        u = res.usage
        return res.choices[0].message.content or "", u.prompt_tokens if u else 0, u.completion_tokens if u else 0

    return chat


def chain(links: list[tuple[str, Chat]]) -> Chat:
    def chat(messages: Messages, temperature: float) -> tuple[str, int, int]:
        errors = []
        for name, link in links:
            try:
                return link(messages, temperature)
            except Exception as e:
                errors.append(f"{name}: {type(e).__name__}: {e}")
                print(redact(f"WARNING: model {errors[-1]}"), file=sys.stderr)
        raise RuntimeError(redact("every model failed: " + "; ".join(errors)))

    return chat


def default_chat(role: str = "agent") -> Chat:
    """role ``proposer`` may use a different local model (VEP_PROPOSER_MODEL[_URL]), so the
    consensus check does not share the actor's mistakes."""
    model = os.environ.get("VEP_MODEL", "default_model")
    url = os.environ.get("VEP_MODEL_URL", "http://127.0.0.1:8095/v1")
    if role == "proposer":
        model = os.environ.get("VEP_PROPOSER_MODEL", model)
        url = os.environ.get("VEP_PROPOSER_MODEL_URL", url)
    links = [("local", openai_compatible(model, url, "local"))]
    key = os.environ.get("OPENAI_API_KEY")
    if os.environ.get("VEP_EMERGENCY_OPENAI") == "1" and key:
        links.append(("openai-emergency", openai_compatible(os.environ.get("OPENAI_MODEL", "gpt-4.1"), None, key)))
    return chain(links)
