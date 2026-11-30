"""Free LLM access with fallbacks: Gemini free tier -> Groq free tier -> Pollinations (anonymous, last resort).

Set LLM_PROVIDER=gemini|groq|pollinations to put a provider first. Models are tried in order and the chain moves
on when a model is retired (404), unknown (400), busy (503) or rate limited (429). Pin your own with GEMINI_MODEL /
GROQ_MODEL / POLLINATIONS_TEXT_MODEL (comma-separated lists work too).

POLLINATIONS_TOKEN is NEVER sent with text calls: it is reserved for the manually chosen "AI cartoon subjects"
style (anim/assets.py), so normal runs never spend the account balance. Anonymous Pollinations text may stop
working at any time (their docs now ask for a key); after a 401/402/403 it is skipped for the rest of the run.
"""
from __future__ import annotations

import json
import logging
import os
import random
import re
import time
from typing import Callable

import requests

log = logging.getLogger("shortsgen.llm")
TIMEOUT = 120


class LLMError(RuntimeError):
    pass


class ModelUnavailable(LLMError):
    """This model can't serve right now (retired / unknown / overloaded / rate-limited): try the next model."""


class ProviderDisabled(LLMError):
    """The provider refuses us (auth/balance): skip it for the rest of the run."""


# --------------------------------------------------------------------------- providers
_MODEL_OVERRIDE: dict = {}
_DISABLED: dict[str, str] = {}          # provider -> reason (for this process)
_BAD_MODELS: set[str] = set()           # "provider:model" that 404'd (retired) - don't retry them this run

# measured Nov 2026 on a free key: 3.5-flash with low thinking ~7 s, 3.5-flash-lite ~1 s, 3.6/3.8-flash 35-60 s or
# 503 "high demand". The 2.5 models return 404 "no longer available to new users".
GEMINI_MODELS = ["gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-flash-latest",
                 "gemini-flash-lite-latest"]
GROQ_MODELS = ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "qwen/qwen3.6-27b", "openai/gpt-oss-20b"]
POLLINATIONS_MODELS = ["openai", "openai-fast"]


_BUSY: dict[str, float] = {}             # "provider:model" -> monotonic time until which it is skipped (503/429)
BUSY_COOLDOWN = 75.0


def _busy(provider: str, model: str, seconds: float = BUSY_COOLDOWN) -> None:
    _BUSY[f"{provider}:{model}"] = time.monotonic() + max(5.0, min(300.0, seconds))


def _not_busy(provider: str, models: list[str]) -> list[str]:
    """Skip models that said 'high demand' / 'rate limited' a moment ago (saves 5-30 s per call in a 503 storm);
    if all are cooling down, try the one that frees up first."""
    now = time.monotonic()
    free = [m for m in models if _BUSY.get(f"{provider}:{m}", 0) <= now]
    return free or sorted(models, key=lambda m: _BUSY.get(f"{provider}:{m}", 0))[:1]


def _models(env: str, defaults: list[str], provider: str) -> list[str]:
    pinned = [m.strip() for m in (os.getenv(env) or "").split(",") if m.strip()]
    out = list(dict.fromkeys(pinned + defaults))
    return [m for m in out if f"{provider}:{m}" not in _BAD_MODELS] or out[:1]


def _err_text(r: requests.Response) -> str:
    try:
        d = r.json()
        e = d.get("error", d) if isinstance(d, dict) else d
        msg = e.get("message") if isinstance(e, dict) else str(e)
    except ValueError:
        msg = r.text
    return re.sub(r"\s+", " ", str(msg or ""))[:300]


def _check(r: requests.Response, provider: str, model: str) -> None:
    """Raise a short, readable error (never the full URL: prompts used to be in it)."""
    if r.ok:
        return
    msg = f"{provider} {model}: HTTP {r.status_code} {_err_text(r)}"
    if r.status_code == 404 or (r.status_code == 400 and re.search(r"model", r.text, re.I)):
        _BAD_MODELS.add(f"{provider}:{model}")
        raise ModelUnavailable(msg)
    if r.status_code == 429 and re.search(r"quota|per day|daily|limit: 0", r.text, re.I):
        _BAD_MODELS.add(f"{provider}:{model}")       # daily free quota used up: skip this model for the rest of the run
        raise ModelUnavailable(msg)
    if r.status_code in (429, 500, 502, 503, 504):
        try:
            wait = float(r.headers.get("retry-after") or 0)
        except (TypeError, ValueError):
            wait = 0.0
        _busy(provider, model, wait or (BUSY_COOLDOWN if r.status_code in (429, 503) else 20))
        raise ModelUnavailable(msg)
    if r.status_code in (401, 402, 403):
        raise ProviderDisabled(msg)
    raise LLMError(msg)


def _try_models(provider: str, models: list[str], call: Callable[[str], str]) -> str:
    errs = []
    for m in _not_busy(provider, models):
        try:
            return call(m)
        except ModelUnavailable as e:
            errs.append(str(e))
            log.info("LLM %s: model %s unavailable, trying the next one (%s)", provider, m, str(e)[:160])
            time.sleep(1)
        except requests.Timeout:
            errs.append(f"{provider} {m}: timeout")
    raise LLMError(" ; ".join(errs[-3:]) or f"{provider}: no model answered")


def _pollinations(system: str, prompt: str, temperature: float, want_json: bool) -> str:
    """Anonymous OpenAI-compatible endpoints (no token, ever). POST only - long prompts in a GET URL give 404."""
    def call(model: str) -> str:
        body = {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                "temperature": temperature, "seed": random.randint(1, 10**9), "private": True}
        if want_json:
            body["response_format"] = {"type": "json_object"}
        last = None
        for url in ("https://text.pollinations.ai/openai", "https://gen.pollinations.ai/v1/chat/completions"):
            r = requests.post(url, json=body, headers={"Content-Type": "application/json"}, timeout=TIMEOUT)
            try:
                _check(r, "pollinations", model)
                content = r.json()["choices"][0]["message"].get("content") or ""
                if content.strip():
                    return content
                last = LLMError(f"pollinations {model}: empty reply from {url}")
            except ModelUnavailable as e:
                last = e
            except ProviderDisabled as e:   # this host wants a key now: try the other host, then give up
                last = e
        if isinstance(last, ProviderDisabled):
            raise last
        raise last or LLMError("pollinations: no reply")

    models = [_MODEL_OVERRIDE["pollinations"]] if _MODEL_OVERRIDE.get("pollinations") else []
    return _try_models("pollinations", models + _models("POLLINATIONS_TEXT_MODEL", POLLINATIONS_MODELS, "pollinations"), call)


def _gemini(system: str, prompt: str, temperature: float, want_json: bool) -> str:
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        raise ProviderDisabled("GEMINI_API_KEY not set")

    def call(model: str) -> str:
        body = {"systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": temperature}}
        if want_json:
            body["generationConfig"]["responseMimeType"] = "application/json"
        if re.match(r"gemini-(3|4|flash)", model):     # long "thinking" makes 3.x Flash 5-10x slower; not needed here
            body["generationConfig"]["thinkingConfig"] = {"thinkingLevel": os.getenv("GEMINI_THINKING", "low")}
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        r = requests.post(url, headers={"x-goog-api-key": key}, json=body, timeout=90)
        for opt in ("thinking", "temperature"):        # a model that rejects an option: drop it and retry once
            if r.status_code == 400 and opt in r.text.lower():
                gc = body["generationConfig"]
                gc.pop("thinkingConfig" if opt == "thinking" else "temperature", None)
                r = requests.post(url, headers={"x-goog-api-key": key}, json=body, timeout=90)
        _check(r, "gemini", model)
        data = r.json()
        cands = data.get("candidates") or []
        if not cands:
            raise ModelUnavailable(f"gemini {model}: no candidates ({str(data.get('promptFeedback', ''))[:120]})")
        return "".join(p.get("text", "") for p in (cands[0].get("content") or {}).get("parts", []) if not p.get("thought"))

    return _try_models("gemini", _models("GEMINI_MODEL", GEMINI_MODELS, "gemini"), call)


def _groq(system: str, prompt: str, temperature: float, want_json: bool) -> str:
    key = os.getenv("GROQ_API_KEY")
    if not key:
        raise ProviderDisabled("GROQ_API_KEY not set")

    def call(model: str) -> str:
        body = {"model": model,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                "temperature": temperature, "max_tokens": 8192}
        if want_json:
            body["response_format"] = {"type": "json_object"}
        r = requests.post("https://api.groq.com/openai/v1/chat/completions", json=body,
                          headers={"Authorization": f"Bearer {key}"}, timeout=TIMEOUT)
        _check(r, "groq", model)
        return r.json()["choices"][0]["message"].get("content") or ""

    return _try_models("groq", _models("GROQ_MODEL", GROQ_MODELS, "groq"), call)


PROVIDERS: dict[str, Callable] = {"pollinations": _pollinations, "gemini": _gemini, "groq": _groq}


def missing_keys() -> list[str]:
    """Keyed providers whose API key is not present in the environment (secret missing / misnamed)."""
    return [p for p in ("gemini", "groq") if not (os.getenv(f"{p.upper()}_API_KEY") or "").strip()]


_WARNED_KEYS = False


def provider_order() -> list[str]:
    order = ["gemini", "groq", "pollinations"]
    first = (os.getenv("LLM_PROVIDER") or "").strip().lower()
    if first in order:
        order.remove(first)
        order.insert(0, first)
    off = {x.strip() for x in (os.getenv("LLM_DISABLE") or "").lower().split(",") if x.strip()}
    global _WARNED_KEYS
    if not _WARNED_KEYS:
        log.info("LLM keys in this job: GEMINI_API_KEY=%s GROQ_API_KEY=%s (order: Gemini -> Groq -> Pollinations)",
                 "set" if "gemini" not in missing_keys() else "MISSING", "set" if "groq" not in missing_keys() else "MISSING")
    if not _WARNED_KEYS and missing_keys():
        log.warning("LLM: no key for %s in this environment - only the remaining providers will be used",
                    ", ".join(missing_keys()))
    _WARNED_KEYS = True
    # skip keyed providers without keys, providers switched off, and providers that refused us this run
    return [p for p in order if p not in off and p not in _DISABLED
            and (p == "pollinations" or (os.getenv(f"{p.upper()}_API_KEY") or "").strip())]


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
             want_json: bool = False, retries_per_provider: int = 2, reviewer: bool = False, rotate: int = 0) -> str:
    """rotate=k starts with the k-th provider (e.g. Groq when Gemini keeps missing the brief); the rest stay as
    fallbacks in order, so a rotation never removes a provider."""
    errors = []
    order = reviewer_order() if reviewer else provider_order()
    if rotate and len(order) > 1:
        k = rotate % len(order)
        order = order[k:] + order[:k]
    if reviewer and order == ["pollinations"]:
        _MODEL_OVERRIDE["pollinations"] = os.getenv("POLLINATIONS_REVIEW_MODEL", "openai-fast")
    try:
        return _complete(order, prompt, system, temperature, want_json, retries_per_provider, errors)
    finally:
        _MODEL_OVERRIDE.pop("pollinations", None)


def _complete(order, prompt, system, temperature, want_json, retries_per_provider, errors) -> str:
    for name in order:
        if name in _DISABLED:
            continue
        fn = PROVIDERS[name]
        for attempt in range(retries_per_provider):
            try:
                out = fn(system, prompt, temperature, want_json)
                if out and out.strip():
                    log.info("LLM reply via %s (%d chars)", name, len(out))
                    return out
                raise LLMError("empty reply")
            except ProviderDisabled as e:
                errors.append(f"{name}: {e}")
                _DISABLED[name] = str(e)
                log.warning("LLM %s skipped for this run: %s", name, e)
                break
            except Exception as e:
                errors.append(f"{name}#{attempt + 1}: {str(e)[:400]}")
                log.warning("LLM %s attempt %d failed: %s", name, attempt + 1, str(e)[:400])
                time.sleep(3 * (attempt + 1))
    missing = missing_keys()
    hint = (" | not tried: " + ", ".join(f"{p} ({p.upper()}_API_KEY is empty in this job - add it under Settings > "
                                         f"Secrets and variables > Actions > Repository secrets)" for p in missing)) if missing else ""
    raise LLMError("All LLM providers failed: " + " | ".join(errors[-8:]) + hint)


def complete_json(prompt: str, system: str, validate: Callable[[dict], str | None] | None = None,
                  temperature: float = 0.9, attempts: int = 4, reviewer: bool = False,
                  salvage: Callable[[dict], float | None] | None = None, rotate_after: int | None = None) -> dict:
    """Ask for JSON, parse robustly and validate. validate() returns an error string or None.
    Validation feedback is fed back to the model on the next attempt.

    salvage(data) -> score (higher = better) or None: rates an answer that failed validation but is still usable
    (e.g. a script a bit under the word target). The best one is kept and returned instead of raising when every
    attempt misses, so a near-miss never ends the run. rotate_after=k: from attempt k on, a different provider
    writes first (a model that keeps returning the same short answer rarely fixes itself)."""
    feedback = ""
    last_err = None
    best, best_score = None, None
    for i in range(attempts):
        p = prompt + (f"\n\nYour previous answer had a problem: {feedback}\nFix it and return ONLY valid JSON." if feedback else "")
        rot = 1 if (rotate_after is not None and i >= rotate_after) else 0
        try:
            raw = complete(p, system=system, temperature=temperature, want_json=True, reviewer=reviewer,
                           **({"rotate": rot} if rot else {}))
            data = parse_json(raw)
            if isinstance(data, list):
                data = {"items": data}
            err = validate(data) if validate else None
            if err:
                feedback, last_err = err, err
                log.warning("LLM JSON validation failed (attempt %d): %s", i + 1, err)
                if salvage:
                    try:
                        sc = salvage(data)
                    except Exception:
                        sc = None
                    if sc is not None and (best_score is None or sc > best_score):
                        best, best_score = data, sc
                continue
            return data
        except (ValueError, LLMError) as e:
            feedback, last_err = "the output was not valid JSON", str(e)
            log.warning("LLM JSON attempt %d failed: %s", i + 1, e)
            if "All LLM providers failed" in str(e) and best is not None:
                break                                 # nobody is answering: use the best answer we already have
    if best is not None:
        log.warning("LLM: no attempt passed validation (%s) - using the best attempt (score %.1f)", last_err, best_score)
        return best
    raise LLMError(f"Could not get valid JSON after {attempts} attempts: {last_err}")
