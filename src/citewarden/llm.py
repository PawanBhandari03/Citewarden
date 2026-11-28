"""LLM providers behind one interface, with a fallback chain.

Gemini (free tier)  ->  Gemini stronger model  ->  Groq (free tier)  ->  deterministic mock

Every call asks for JSON that matches a schema. The answer is validated in code; invalid
JSON, a timeout or an error moves to the next provider, and every fallback is logged.
The model never calls tools: it only returns structured proposals that the agent's code
checks and executes (see policy.py).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Callable

from .http import Http, HttpError

# Rough list prices per 1M tokens (input, output), used only for the cost meter.
# Free-tier calls cost $0; the meter shows what the same run would cost on a paid tier.
PRICES = {
    "gemini-3.5-flash-lite": (0.10, 0.40),
    "gemini-3.8-flash": (0.30, 2.50),
    "openai/gpt-oss-120b": (0.15, 0.60),
    "mock": (0.0, 0.0),
}


@dataclass
class LLMResult:
    data: dict
    provider: str
    model: str
    input_tokens: int
    output_tokens: int

    @property
    def est_cost_usd(self) -> float:
        pin, pout = PRICES.get(self.model, (0.3, 2.5))
        return (self.input_tokens * pin + self.output_tokens * pout) / 1_000_000


class LLMError(Exception):
    pass


def validate(data: Any, schema: dict) -> None:
    """Small JSON-schema subset validator (type/required/properties/items/enum/min/max)."""
    t = schema.get("type")
    if t == "object":
        if not isinstance(data, dict):
            raise LLMError("expected object")
        for key in schema.get("required", []):
            if key not in data:
                raise LLMError(f"missing key '{key}'")
        for key, sub in schema.get("properties", {}).items():
            if key in data:
                validate(data[key], sub)
    elif t == "array":
        if not isinstance(data, list):
            raise LLMError("expected array")
        for item in data:
            validate(item, schema.get("items", {}))
    elif t == "string":
        if not isinstance(data, str):
            raise LLMError("expected string")
        if "enum" in schema and data not in schema["enum"]:
            raise LLMError(f"'{data}' not in {schema['enum']}")
    elif t == "integer":
        if isinstance(data, bool) or not isinstance(data, int):
            raise LLMError("expected integer")
        if "minimum" in schema and data < schema["minimum"]:
            raise LLMError("below minimum")
        if "maximum" in schema and data > schema["maximum"]:
            raise LLMError("above maximum")
    elif t == "boolean":
        if not isinstance(data, bool):
            raise LLMError("expected boolean")


def _gemini_schema(schema: dict) -> dict:
    """Convert our schema to Gemini's responseSchema dialect (uppercase types)."""
    out: dict = {"type": schema["type"].upper()}
    if "properties" in schema:
        out["properties"] = {k: _gemini_schema(v) for k, v in schema["properties"].items()}
    if "required" in schema:
        out["required"] = schema["required"]
    if "items" in schema:
        out["items"] = _gemini_schema(schema["items"])
    if "enum" in schema:
        out["enum"] = schema["enum"]
    return out


def _parse_json(text: str) -> dict:
    text = text.strip()
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise LLMError("no JSON object in reply")
    return json.loads(m.group(0))


class GeminiProvider:
    name = "gemini"

    def __init__(self, http: Http, key: str, model: str) -> None:
        self.http, self.key, self.model = http, key, model

    async def complete(self, system: str, user: str, schema: dict) -> LLMResult:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {
                "temperature": 0.2,
                "responseMimeType": "application/json",
                "responseSchema": _gemini_schema(schema),
            },
        }
        r = await self.http.post(url, json_body=body, headers={"x-goog-api-key": self.key})
        if r.status >= 400:
            raise LLMError(f"gemini HTTP {r.status}: {r.text[:200]}")
        d = r.json()
        try:
            text = d["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError) as exc:
            raise LLMError(f"gemini: no content ({d.get('promptFeedback', '')})") from exc
        usage = d.get("usageMetadata", {})
        return LLMResult(_parse_json(text), self.name, self.model,
                         usage.get("promptTokenCount", 0), usage.get("candidatesTokenCount", 0))


class GroqProvider:
    name = "groq"

    def __init__(self, http: Http, key: str, model: str) -> None:
        self.http, self.key, self.model = http, key, model

    async def complete(self, system: str, user: str, schema: dict) -> LLMResult:
        body = {
            "model": self.model,
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system + "\nReply with ONE JSON object matching this schema:\n"
                 + json.dumps(schema)},
                {"role": "user", "content": user},
            ],
        }
        r = await self.http.post("https://api.groq.com/openai/v1/chat/completions", json_body=body,
                                 headers={"Authorization": f"Bearer {self.key}"})
        if r.status >= 400:
            raise LLMError(f"groq HTTP {r.status}: {r.text[:200]}")
        d = r.json()
        usage = d.get("usage", {})
        return LLMResult(_parse_json(d["choices"][0]["message"]["content"]), self.name, self.model,
                         usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0))


class MockProvider:
    """Deterministic stand-in: same task, same inputs -> same answer. No network, no key."""

    name = "mock"
    model = "mock"

    def __init__(self, handlers: dict[str, Callable[[dict], dict]]) -> None:
        self.handlers = handlers

    async def complete_task(self, task: str, inputs: dict) -> LLMResult:
        if task not in self.handlers:
            raise LLMError(f"mock has no handler for {task}")
        data = self.handlers[task](inputs)
        return LLMResult(data, self.name, self.model, 0, 0)


class LLMChain:
    def __init__(self, providers: list, mock: MockProvider, on_fallback: Callable | None = None) -> None:
        self.providers = providers
        self.mock = mock
        self.on_fallback = on_fallback

    @property
    def mode(self) -> str:
        return "live" if self.providers else "mock"

    async def run(self, task: str, system: str, user: str, schema: dict, inputs: dict) -> LLMResult:
        errors = []
        for p in self.providers:
            try:
                res = await p.complete(system, user, schema)
                validate(res.data, schema)
                return res
            except (LLMError, HttpError, json.JSONDecodeError, KeyError, ValueError) as exc:
                errors.append(f"{p.name}/{p.model}: {exc}")
                if self.on_fallback:
                    self.on_fallback(task, f"{p.name}/{p.model}", str(exc)[:300])
        res = await self.mock.complete_task(task, inputs)
        validate(res.data, schema)
        if errors:
            res.provider = "mock-fallback"
        return res
