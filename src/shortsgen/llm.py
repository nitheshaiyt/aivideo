"""Free LLM access with fallbacks: Pollinations (no key) -> Gemini free tier -> Groq free tier.

Set LLM_PROVIDER=gemini|groq|pollinations to put a provider first.
"""
from __future__ import annotations

import json
import logging
import os
import random
import re
import time
from typing import Callable
from urllib.parse import quote

import requests

log = logging.getLogger("shortsgen.llm")
TIMEOUT = 120


class LLMError(RuntimeError):
    pass


# --------------------------------------------------------------------------- providers
_MODEL_OVERRIDE: dict = {}


def _pollinations(system: str, prompt: str, temperature: float, want_json: bool) -> str:
    model = _MODEL_OVERRIDE.get("pollinations") or os.getenv("POLLINATIONS_TEXT_MODEL", "openai")
    headers = {"Content-Type": "application/json"}
    if os.getenv("POLLINATIONS_TOKEN"):  # optional free token from auth.pollinations.ai
        headers["Authorization"] = f"Bearer {os.environ['POLLINATIONS_TOKEN']}"
    body = {
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        "temperature": temperature,
        "seed": random.randint(1, 10**9),
        "private": True,
    }
    if want_json:
        body["response_format"] = {"type": "json_object"}
    try:
        r = requests.post("https://text.pollinations.ai/openai", json=body, headers=headers, timeout=TIMEOUT)
        r.raise_for_status()
        data = r.json()
        return data["choices"][0]["message"]["content"]
    except Exception as e:  # fall back to the simple GET endpoint
        log.warning("pollinations POST failed (%s); trying GET endpoint", e)
        url = "https://text.pollinations.ai/" + quote(prompt[:6000])
        params = {"system": system[:2000], "model": model, "seed": random.randint(1, 10**9), "private": "true"}
        if want_json:
            params["json"] = "true"
        r = requests.get(url, params=params, timeout=TIMEOUT)
        r.raise_for_status()
        return r.text


def _gemini(system: str, prompt: str, temperature: float, want_json: bool) -> str:
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        raise LLMError("GEMINI_API_KEY not set")
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": temperature},
    }
    if want_json:
        body["generationConfig"]["responseMimeType"] = "application/json"
    r = requests.post(url, params={"key": key}, json=body, timeout=TIMEOUT)
    r.raise_for_status()
    data = r.json()
    return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])


def _groq(system: str, prompt: str, temperature: float, want_json: bool) -> str:
    key = os.getenv("GROQ_API_KEY")
    if not key:
        raise LLMError("GROQ_API_KEY not set")
    body = {
        "model": os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile"),
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        "temperature": temperature,
    }
    if want_json:
        body["response_format"] = {"type": "json_object"}
    r = requests.post("https://api.groq.com/openai/v1/chat/completions", json=body,
                      headers={"Authorization": f"Bearer {key}"}, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


PROVIDERS: dict[str, Callable] = {"pollinations": _pollinations, "gemini": _gemini, "groq": _groq}


def provider_order() -> list[str]:
    order = ["pollinations", "gemini", "groq"]
    first = (os.getenv("LLM_PROVIDER") or "").strip().lower()
    if first in order:
        order.remove(first)
        order.insert(0, first)
    # skip keyed providers without keys
    return [p for p in order if p == "pollinations" or os.getenv(f"{p.upper()}_API_KEY")]


# --------------------------------------------------------------------------- JSON parsing
def _strip_noise(text: str) -> str:
    text = text.strip()
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)  # reasoning models
    m = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.S)
    if m:
        text = m.group(1)
    return text.strip()


def _balanced_block(text: str) -> str | None:
    start = None
    for i, ch in enumerate(text):
        if ch in "{[":
            start = i
            break
    if start is None:
        return None
    open_ch = text[start]
    close_ch = "}" if open_ch == "{" else "]"
    depth, in_str, esc = 0, False, False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    return text[start:]  # truncated - let the repair step try


def parse_json(text: str):
    """Robustly extract a JSON object from an LLM reply."""
    if not text:
        raise ValueError("empty reply")
    cleaned = _strip_noise(text)
    candidates = [cleaned]
    blk = _balanced_block(cleaned)
    if blk:
        candidates.append(blk)
    for c in candidates:
        for attempt in (c, _repair(c)):
            try:
                return json.loads(attempt)
            except Exception:
                continue
    raise ValueError(f"could not parse JSON from reply: {text[:300]!r}")


def _repair(s: str) -> str:
    s = s.replace("\u201c", '"').replace("\u201d", '"').replace("\u2019", "'")
    s = re.sub(r",\s*([}\]])", r"\1", s)            # trailing commas
    s = re.sub(r"//[^\n\"]*\n", "\n", s)            # line comments
    # close unbalanced brackets (truncated output)
    opens = s.count("{") - s.count("}")
    opens_sq = s.count("[") - s.count("]")
    if s.count('"') % 2 == 1:
        s += '"'
    s += "]" * max(0, opens_sq) + "}" * max(0, opens)
    return s


# --------------------------------------------------------------------------- public API
def reviewer_order() -> list[str]:
    """'Second AI' for reviews / fact-checks: a different provider than the writer when one is configured
    (writer = provider_order()[0]); with only Pollinations, a different Pollinations model."""
    order = provider_order()
    if len(order) > 1:
        return order[1:] + order[:1]
    return order


def complete(prompt: str, system: str = "You are a helpful assistant.", temperature: float = 0.9,
             want_json: bool = False, retries_per_provider: int = 2, reviewer: bool = False) -> str:
    errors = []
    order = reviewer_order() if reviewer else provider_order()
    if reviewer and order == ["pollinations"]:
        _MODEL_OVERRIDE["pollinations"] = os.getenv("POLLINATIONS_REVIEW_MODEL", "mistral")
    try:
        return _complete(order, prompt, system, temperature, want_json, retries_per_provider, errors)
    finally:
        _MODEL_OVERRIDE.pop("pollinations", None)


def _complete(order, prompt, system, temperature, want_json, retries_per_provider, errors) -> str:
    for name in order:
        fn = PROVIDERS[name]
        for attempt in range(retries_per_provider):
            try:
                out = fn(system, prompt, temperature, want_json)
                if out and out.strip():
                    log.info("LLM reply via %s (%d chars)", name, len(out))
                    return out
                raise LLMError("empty reply")
            except Exception as e:
                errors.append(f"{name}#{attempt + 1}: {e}")
                log.warning("LLM %s attempt %d failed: %s", name, attempt + 1, e)
                time.sleep(3 * (attempt + 1))
    raise LLMError("All LLM providers failed: " + " | ".join(errors[-6:]))


def complete_json(prompt: str, system: str, validate: Callable[[dict], str | None] | None = None,
                  temperature: float = 0.9, attempts: int = 4, reviewer: bool = False) -> dict:
    """Ask for JSON, parse robustly and validate. validate() returns an error string or None.
    Validation feedback is fed back to the model on the next attempt."""
    feedback = ""
    last_err = None
    for i in range(attempts):
        p = prompt + (f"\n\nYour previous answer had a problem: {feedback}\nFix it and return ONLY valid JSON." if feedback else "")
        try:
            raw = complete(p, system=system, temperature=temperature, want_json=True, reviewer=reviewer)
            data = parse_json(raw)
            if isinstance(data, list):
                data = {"items": data}
            err = validate(data) if validate else None
            if err:
                feedback, last_err = err, err
                log.warning("LLM JSON validation failed (attempt %d): %s", i + 1, err)
                continue
            return data
        except (ValueError, LLMError) as e:
            feedback, last_err = "the output was not valid JSON", str(e)
            log.warning("LLM JSON attempt %d failed: %s", i + 1, e)
    raise LLMError(f"Could not get valid JSON after {attempts} attempts: {last_err}")
