"""drex_decide: Hermes plugin that asks Drex (https://console.nace.ai) for typed decisions.

Standard library only.
"""

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

CLIENT = "drex-hermes/0.1.0"
DEFAULT_BASE_URL = "https://console.nace.ai"
DEFAULT_MODEL = "drex-latest"
TIMEOUT_S = 60
MAX_RETRIES = 2
BACKOFF_S = (1, 2)
MAX_RETRY_AFTER_S = 60

_sleep = time.sleep  # replaced in tests

SCHEMA = {
    "name": "drex_decide",
    "description": (
        "Ask Drex for calibrated decisions about a situation. Returns numbers you can branch on: "
        "a yes/no probability (noul), a pick-one with per-option probabilities (choice), or a score "
        "on an ordered scale (score). Use it for triage, routing and risk calls instead of guessing."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "state": {
                "type": "string",
                "description": "Everything relevant about what to decide. Send it in full, do not shorten it.",
            },
            "questions": {
                "type": "object",
                "description": (
                    "Question id (your choice) to question. At least one. A question is "
                    '{"type":"noul","instructions":"yes/no question"}, or '
                    '{"type":"choice","instructions":"...","criteria":{"option":"what it means"}}, or '
                    '{"type":"score","instructions":"...","criteria":["level 0","level 1"]} (lowest level first).'
                ),
                "additionalProperties": {
                    "type": "object",
                    "properties": {
                        "type": {"type": "string", "enum": ["noul", "choice", "score"]},
                        "instructions": {"type": "string"},
                        "criteria": {
                            "description": "choice: object of option to meaning. score: array of level descriptions.",
                            "anyOf": [
                                {"type": "object", "additionalProperties": {"type": "string"}},
                                {"type": "array", "items": {"type": "string"}},
                            ],
                        },
                    },
                    "required": ["type", "instructions"],
                },
            },
            "model": {
                "type": "string",
                "description": "Optional Drex model id. Defaults to DREX_MODEL, then drex-latest.",
            },
        },
        "required": ["state", "questions"],
    },
}


def _err(message):
    return json.dumps({"error": message})


def _nonempty_str(value):
    return isinstance(value, str) and value.strip() != ""


def validate(args):
    """Return an error string naming the offending path, or None."""
    if not isinstance(args, dict):
        return "arguments: must be an object"
    if not _nonempty_str(args.get("state")):
        return "state: must be a non-empty string"
    if "model" in args and args["model"] is not None and not _nonempty_str(args["model"]):
        return "model: must be a non-empty string when given"
    questions = args.get("questions")
    if not isinstance(questions, dict) or not questions:
        return "questions: must contain at least one question"
    for qid, q in questions.items():
        path = f"questions.{qid}"
        if not isinstance(q, dict):
            return f"{path}: must be an object"
        qtype = q.get("type")
        if qtype not in ("noul", "choice", "score"):
            return f"{path}.type: must be one of noul, choice, score"
        if not _nonempty_str(q.get("instructions")):
            return f"{path}.instructions: must be a non-empty string"
        criteria = q.get("criteria")
        if qtype == "choice" and not (isinstance(criteria, dict) and criteria):
            return f"{path}.criteria: must be an object with options"
        if qtype == "score" and not (isinstance(criteria, list) and criteria):
            return f"{path}.criteria: must be a non-empty array of levels"
    return None


def _post(url, key, body):
    """One HTTP attempt. Returns (status, headers, body_text); status 0 means a network error."""
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-Nace-Client": CLIENT,
            "User-Agent": CLIENT,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            return resp.status, resp.headers, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        try:
            return e.code, e.headers, e.read().decode("utf-8", "replace")
        finally:
            e.close()
    except Exception as e:  # URLError, timeout, connection reset, ...
        return 0, {}, f"{type(e).__name__}: {e}"


def _api_message(text):
    try:
        err = json.loads(text).get("error")
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])
    except Exception:
        pass
    return None


def _retry_after(headers):
    try:
        value = float(headers.get("Retry-After", ""))
    except (TypeError, ValueError):
        return None
    return max(0.0, min(value, MAX_RETRY_AFTER_S))


def drex_decide(args, **kwargs):
    try:
        bad = validate(args)
        if bad:
            return _err(bad)
        key = os.environ.get("DREX_API_KEY", "")
        if not key.strip():
            return _err("DREX_API_KEY is not set")
        base = (os.environ.get("DREX_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        model = args.get("model") or os.environ.get("DREX_MODEL") or DEFAULT_MODEL
        body = {"model": model, "state": args["state"], "questions": args["questions"]}
        url = f"{base}/v1/systemone"

        last = "Drex request failed"
        for attempt in range(MAX_RETRIES + 1):
            status, headers, text = _post(url, key, body)
            if 200 <= status < 300:
                try:
                    decoded = json.loads(text)
                except ValueError:
                    return _err("Drex returned a response that is not JSON")
                return json.dumps(decoded, ensure_ascii=False)
            if status == 401:
                return _err("Drex rejected the API key")
            if status == 422:
                return _err(_api_message(text) or "Drex rejected the request (HTTP 422)")
            if status == 429:
                last = _api_message(text) or "Drex rate limit reached (HTTP 429)"
                wait = _retry_after(headers)
                wait = BACKOFF_S[min(attempt, len(BACKOFF_S) - 1)] if wait is None else wait
            elif status == 0 or status >= 500:
                last = _api_message(text) or (
                    f"Drex request failed ({text})" if status == 0 else f"Drex server error (HTTP {status})"
                )
                wait = BACKOFF_S[min(attempt, len(BACKOFF_S) - 1)]
            else:
                return _err(_api_message(text) or f"Drex rejected the request (HTTP {status})")
            if attempt < MAX_RETRIES:
                _sleep(wait)
        return _err(f"{last} (gave up after {MAX_RETRIES + 1} attempts)")
    except Exception as e:  # never throw out of the tool
        return _err(f"drex_decide failed: {type(e).__name__}: {e}")


def register(ctx):
    ctx.register_tool(
        name="drex_decide",
        toolset="drex",
        schema=SCHEMA,
        handler=drex_decide,
        requires_env=["DREX_API_KEY"],
        description="Typed decisions from Drex (noul, choice, score).",
        emoji="🎯",
    )
    skill = Path(__file__).parent / "skills" / "drex-decide" / "SKILL.md"
    if skill.exists():
        ctx.register_skill("drex-decide", skill, "When and how to call drex_decide.")
