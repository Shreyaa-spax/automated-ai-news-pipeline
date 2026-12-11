"""AI-assisted annotation suggestions for the NewsLens relevance classifier.

For every *eligible* record in an annotation candidate CSV this module produces
an **unverified** suggested relevance label (``1`` / ``0`` / ``uncertain``), a
confidence score, and a short reason, and writes them to a separate output CSV.

Reused infrastructure
---------------------
The LLM providers are the ones already wired in ``src/llm/orchestrator.py``:
Gemini (``google-genai``, ``GEMINI_API_KEY``) and Groq (``groq``,
``GROQ_API_KEY``). The same environment variable names and default models are
reused so no unrelated integration is introduced. ``orchestrator.py`` itself is
*not* imported because it captures API keys at import time, exposes an async
API, and falls back to a MOCK response — that fallback would invent suggestions,
which is explicitly forbidden here.

Safety properties
-----------------
* Network calls are disabled unless the caller passes ``enabled=True`` (CLI:
  ``--enable-ai``). With ``enabled=False`` no provider is contacted.
* Importing this module performs no network I/O and imports no provider client
  library (``google``/``groq`` are imported lazily, only inside a call).
* Human/verified fields (``relevance_label``, ``human_label``, ...) are never
  written; suggestions live only in dedicated ``suggestion*`` columns.
* Every successful suggestion is tagged
  ``suggestion_status == "AI-generated-unverified"``; failures are tagged with a
  distinct status and a blank ``suggested_relevance_label`` so they can never be
  mistaken for labels.
* API keys are never logged.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from functools import partial
from typing import Any, Callable

_SRC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from ml import UNCERTAIN_LABEL
from ml.dataset_loader import ANNOTATION_COLUMNS, read_csv, write_csv
from ml.labels import LabelError, normalize_label
from ml.paths import (
    annotation_queue_path,
    human_verified_evaluation_path,
    labelled_news_path,
    provisional_training_path,
    suggestion_queue_path,
)
from ml.preprocess import combine_title_description, is_usable_text, normalize_whitespace

# --------------------------------------------------------------------------- #
# Schema
# --------------------------------------------------------------------------- #

#: Marker that lets downstream modules distinguish an unverified suggestion.
SUGGESTION_STATUS = "AI-generated-unverified"

# Non-success statuses. ``suggested_relevance_label`` stays blank for all of
# these, so a failure can never be read as a label.
STATUS_DISABLED = "provider_disabled"
STATUS_NOT_CONFIGURED = "provider_not_configured"
STATUS_NO_TEXT = "skipped_no_text"
STATUS_INVALID_RESPONSE = "invalid_response"
STATUS_TIMEOUT = "timeout"
STATUS_RATE_LIMITED = "rate_limited"
STATUS_PROVIDER_ERROR = "provider_error"
STATUS_NOT_PROCESSED = "not_processed"

#: Columns appended to the annotation schema. ``suggestion_confidence`` is kept
#: categorical (High/Medium/Low) for compatibility with
#: ``provisional_workflow`` and the label-quality audit; the numeric 0-1 score
#: lives in the separate ``suggestion_confidence_score`` column.
SUGGESTION_COLUMNS = ANNOTATION_COLUMNS + [
    "suggested_relevance_label",
    "suggestion_confidence",
    "suggestion_confidence_score",
    "suggestion_reason",
    "suggestion_status",
    "suggestion_provider",
    "suggestion_model",
]

_SUGGESTION_FIELDS = SUGGESTION_COLUMNS[len(ANNOTATION_COLUMNS):]

# Providers, env keys and default models mirror ``src/llm/orchestrator.py``.
PROVIDER_ORDER = ("gemini", "groq")
PROVIDER_KEY_ENV = {
    "gemini": "GEMINI_API_KEY",
    "groq": "GROQ_API_KEY",
}
DEFAULT_PROVIDER_MODELS = {
    "gemini": "gemini-2.5-flash",
    "groq": "llama-3.3-70b-versatile",
}

_JSON_OBJECT = re.compile(r"\{.*\}", re.DOTALL)
_CODE_FENCE = re.compile(r"^```[a-zA-Z0-9_]*\s*|\s*```$")
_MAX_REASON_CHARS = 300
_MAX_PROMPT_FIELD_CHARS = 1500

ProviderCallable = Callable[[str], str]


class ProviderUnavailable(RuntimeError):
    """Raised when no usable provider/key can be resolved."""


# --------------------------------------------------------------------------- #
# Prompt + response parsing
# --------------------------------------------------------------------------- #

_PROMPT_TEMPLATE = (
    "You label AI-industry news for a relevance classifier.\n"
    "Decide whether the item is RELEVANT, NOT RELEVANT, or UNCERTAIN.\n"
    "Relevant (1): AI models/products, AI companies/startups, AI research, AI "
    "policy/regulation, or material AI-industry/business developments.\n"
    "Not relevant (0): non-AI topics, or AI mentioned only incidentally; "
    "advertisements/sponsored content are NOT relevant.\n"
    "Uncertain: the text is too vague to decide from the fields below.\n"
    "Return ONLY minified JSON: "
    '{{"label": "1"|"0"|"uncertain", "confidence": <number 0-1>, '
    '"reason": "<at most 25 words>"}}.\n'
    "Headline: {headline}\nDescription: {description}"
)


def build_prompt(row: dict[str, Any]) -> str:
    """Build the classification prompt for one annotation record."""
    headline = normalize_whitespace(row.get("headline"))[:_MAX_PROMPT_FIELD_CHARS]
    description = normalize_whitespace(row.get("description"))[:_MAX_PROMPT_FIELD_CHARS]
    return _PROMPT_TEMPLATE.format(headline=headline, description=description)


def parse_provider_response(raw: str) -> tuple[str, float, str]:
    """Return ``(label, confidence, reason)`` or raise ``ValueError``.

    The label is always one of ``"1"``, ``"0"`` or ``"uncertain"``. Any missing,
    malformed, or out-of-range field raises ``ValueError`` so the caller can mark
    the record as an invalid response instead of inventing a label.
    """
    if raw is None:
        raise ValueError("empty response")
    text = str(raw).strip()
    if not text:
        raise ValueError("empty response")
    text = _CODE_FENCE.sub("", text).strip()
    match = _JSON_OBJECT.search(text)
    if not match:
        raise ValueError("no JSON object in response")
    try:
        payload = json.loads(match.group(0))
    except json.JSONDecodeError as exc:
        raise ValueError(f"malformed JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError("response JSON is not an object")

    try:
        label = normalize_label(payload.get("label"))
    except LabelError as exc:
        raise ValueError(str(exc)) from exc
    if label not in (0, 1, UNCERTAIN_LABEL):
        raise ValueError(f"invalid or blank label: {payload.get('label')!r}")
    label_value = str(label)  # 1 -> "1", 0 -> "0", uncertain -> "uncertain"

    try:
        score = float(payload.get("confidence"))
    except (TypeError, ValueError) as exc:
        raise ValueError("missing or non-numeric confidence") from exc
    if not 0.0 <= score <= 1.0:
        raise ValueError("confidence is outside [0, 1]")

    reason = re.sub(r"\s+", " ", str(payload.get("reason") or "")).strip()
    return label_value, score, reason[:_MAX_REASON_CHARS]


def confidence_band(score: float) -> str:
    """Map a 0-1 score to the categorical band existing consumers expect."""
    if score >= 0.75:
        return "High"
    if score >= 0.5:
        return "Medium"
    return "Low"


# --------------------------------------------------------------------------- #
# Provider adapters (lazy client imports; no module-level network/key work)
# --------------------------------------------------------------------------- #

def _call_gemini(text: str, model: str, timeout: float) -> str:
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        raise ProviderUnavailable("GEMINI_API_KEY is not configured")
    from google import genai  # lazy import: never loaded at module import time

    client = genai.Client(api_key=key)
    response = client.models.generate_content(model=model, contents=text)
    return response.text


def _call_groq(text: str, model: str, timeout: float) -> str:
    key = os.getenv("GROQ_API_KEY")
    if not key:
        raise ProviderUnavailable("GROQ_API_KEY is not configured")
    from groq import Groq  # lazy import: never loaded at module import time

    client = Groq(api_key=key, timeout=timeout)
    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": text}],
        temperature=0,
    )
    return response.choices[0].message.content


def build_provider_callable(provider: str, model: str, timeout: float) -> ProviderCallable:
    """Return a ``prompt -> text`` callable for a supported provider."""
    name = (provider or "").strip().lower()
    if name == "gemini":
        return partial(_call_gemini, model=model, timeout=timeout)
    if name == "groq":
        return partial(_call_groq, model=model, timeout=timeout)
    raise ProviderUnavailable(f"Unsupported provider: {provider!r}")


def resolve_default_provider(
    provider: str | None, model_override: str, timeout: float
) -> tuple[str, str, ProviderCallable]:
    """Pick the first configured provider and return ``(name, model, callable)``.

    Raises ``ProviderUnavailable`` when no API key is configured, so the caller
    marks records instead of inventing suggestions.
    """
    candidates = [provider] if provider else list(PROVIDER_ORDER)
    for candidate in candidates:
        name = (candidate or "").strip().lower()
        if name not in PROVIDER_KEY_ENV:
            raise ProviderUnavailable(f"Unsupported provider: {candidate!r}")
        if os.getenv(PROVIDER_KEY_ENV[name]):
            model = model_override or DEFAULT_PROVIDER_MODELS[name]
            return name, model, build_provider_callable(name, model, timeout)
    raise ProviderUnavailable(
        "No LLM provider API key is configured (set GEMINI_API_KEY or GROQ_API_KEY)."
    )


# --------------------------------------------------------------------------- #
# Core generation
# --------------------------------------------------------------------------- #

def _is_transient(message: str) -> bool:
    lowered = message.lower()
    return any(
        code in lowered
        for code in ("429", "rate", "too many", "500", "502", "503", "504", "timeout", "timed out")
    )


def _is_rate_limited(message: str) -> bool:
    lowered = message.lower()
    return any(code in lowered for code in ("429", "rate limit", "rate-limit", "too many"))


def _call_with_timeout(callable_: ProviderCallable, prompt: str, timeout: float) -> str:
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(callable_, prompt)
        return future.result(timeout=timeout)


def _suggestion_fields(
    status: str,
    provider: str = "",
    model: str = "",
    label: str = "",
    score: float | None = None,
    reason: str = "",
) -> dict[str, str]:
    return {
        "suggested_relevance_label": label,
        "suggestion_confidence": confidence_band(score) if score is not None else "",
        "suggestion_confidence_score": "" if score is None else f"{score:.2f}",
        "suggestion_reason": reason,
        "suggestion_status": status,
        "suggestion_provider": provider,
        "suggestion_model": model,
    }


def _attempt_suggestion(
    prompt: str,
    callable_: ProviderCallable,
    provider: str,
    model: str,
    timeout: float,
    retries: int,
) -> dict[str, str]:
    """Call the provider once (with transient retries) and return suggestion fields."""
    raw = None
    for attempt in range(retries + 1):
        try:
            raw = _call_with_timeout(callable_, prompt, timeout)
            break
        except (FuturesTimeoutError, TimeoutError):
            return _suggestion_fields(STATUS_TIMEOUT, provider, model)
        except ProviderUnavailable:
            return _suggestion_fields(STATUS_NOT_CONFIGURED, provider, model)
        except Exception as exc:  # noqa: BLE001 - classify any provider failure
            message = str(exc)
            if _is_transient(message) and attempt < retries:
                time.sleep(min(30.0, 2 ** attempt))
                continue
            status = STATUS_RATE_LIMITED if _is_rate_limited(message) else STATUS_PROVIDER_ERROR
            return _suggestion_fields(status, provider, model)

    try:
        label, score, reason = parse_provider_response(raw)
    except ValueError:
        return _suggestion_fields(STATUS_INVALID_RESPONSE, provider, model)
    return _suggestion_fields(SUGGESTION_STATUS, provider, model, label, score, reason)


def generate_suggestions(
    rows: list[dict[str, Any]],
    *,
    enabled: bool = False,
    provider: str | None = None,
    model_name: str = "",
    provider_callable: ProviderCallable | None = None,
    limit: int | None = None,
    timeout: float = 30.0,
    retries: int = 2,
    sleep_seconds: float = 0.0,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Attach unverified suggestion columns to each record.

    Returns ``(out_rows, report)``. ``out_rows`` preserves the input order and
    every non-suggestion field (including human labels) unchanged.

    ``provider_callable`` is an injection seam for tests; when supplied together
    with ``enabled=True`` it is used instead of resolving a real provider, and no
    network call is made by default adapters.
    """
    counts: Counter[str] = Counter()
    resolved_provider = (provider or "").strip().lower()
    resolved_model = model_name
    resolve_error: str | None = None

    if enabled and provider_callable is None:
        try:
            resolved_provider, resolved_model, provider_callable = resolve_default_provider(
                provider, model_name, timeout
            )
        except ProviderUnavailable as exc:
            resolve_error = str(exc)
    elif enabled and provider_callable is not None and not resolved_provider:
        resolved_provider = resolved_provider or "custom"

    out_rows: list[dict[str, Any]] = []
    processed = 0
    for row in rows:
        result = dict(row)
        for field in _SUGGESTION_FIELDS:
            result[field] = ""
        text = combine_title_description(row.get("headline"), row.get("description"))

        if not is_usable_text(text):
            result.update(_suggestion_fields(STATUS_NO_TEXT, resolved_provider, resolved_model))
            counts[STATUS_NO_TEXT] += 1
            out_rows.append(result)
            continue

        if limit is not None and processed >= limit:
            result.update(_suggestion_fields(STATUS_NOT_PROCESSED, resolved_provider, resolved_model))
            counts[STATUS_NOT_PROCESSED] += 1
            out_rows.append(result)
            continue

        if not enabled:
            result.update(_suggestion_fields(STATUS_DISABLED, resolved_provider, resolved_model))
            counts[STATUS_DISABLED] += 1
            out_rows.append(result)
            continue

        if provider_callable is None:  # resolve_error is set
            result.update(_suggestion_fields(STATUS_NOT_CONFIGURED, resolved_provider, resolved_model))
            counts[STATUS_NOT_CONFIGURED] += 1
            out_rows.append(result)
            continue

        processed += 1
        result.update(
            _attempt_suggestion(
                build_prompt(row),
                provider_callable,
                resolved_provider,
                resolved_model,
                timeout,
                retries,
            )
        )
        counts[result["suggestion_status"]] += 1
        out_rows.append(result)
        if sleep_seconds:
            time.sleep(sleep_seconds)

    report = {
        "enabled": bool(enabled),
        "provider": resolved_provider,
        "model": resolved_model,
        "total_rows": len(rows),
        "processed": processed,
        "status_counts": {status: int(count) for status, count in sorted(counts.items())},
    }
    if resolve_error:
        report["error"] = resolve_error
    return out_rows, report


# --------------------------------------------------------------------------- #
# CSV helpers + CLI
# --------------------------------------------------------------------------- #

def _protected_output_paths() -> set[str]:
    return {
        os.path.normcase(os.path.abspath(path))
        for path in (
            labelled_news_path(),
            human_verified_evaluation_path(),
            provisional_training_path(),
        )
    }


def generate_suggestions_to_csv(
    input_path: str,
    output_path: str,
    **kwargs: Any,
) -> dict[str, Any]:
    """Read ``input_path``, generate suggestions, and write ``output_path``."""
    if os.path.normcase(os.path.abspath(input_path)) == os.path.normcase(os.path.abspath(output_path)):
        raise ValueError("Output path must differ from the input path.")
    if os.path.normcase(os.path.abspath(output_path)) in _protected_output_paths():
        raise ValueError("Refusing to overwrite a human label, evaluation, or provisional training file.")
    rows = read_csv(input_path)
    out_rows, report = generate_suggestions(rows, **kwargs)
    write_csv(output_path, out_rows, SUGGESTION_COLUMNS)
    report["input_path"] = input_path
    report["output_path"] = output_path
    report["columns"] = list(SUGGESTION_COLUMNS)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", default=annotation_queue_path())
    parser.add_argument("--output", default=suggestion_queue_path())
    parser.add_argument(
        "--enable-ai",
        action="store_true",
        help="Explicitly allow LLM API calls. Without this flag no provider is contacted.",
    )
    parser.add_argument("--provider", choices=PROVIDER_ORDER, default=None)
    parser.add_argument("--model", default="", help="Override the provider default model.")
    parser.add_argument("--limit", type=int, default=None, help="Only process the first N eligible rows.")
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--sleep", type=float, default=0.0, help="Delay between provider calls, in seconds.")
    args = parser.parse_args(argv)

    if not os.path.exists(args.input):
        parser.error(f"input file not found: {args.input}")

    try:
        report = generate_suggestions_to_csv(
            args.input,
            args.output,
            enabled=args.enable_ai,
            provider=args.provider,
            model_name=args.model,
            limit=args.limit,
            timeout=args.timeout,
            sleep_seconds=args.sleep,
        )
    except ProviderUnavailable as exc:
        print(f"Provider unavailable: {exc}")
        return 2

    print(f"Wrote suggestions to {args.output}")
    print(f"  enabled={report['enabled']} provider={report['provider'] or '(none)'} model={report['model'] or '(none)'}")
    print(f"  total_rows={report['total_rows']} processed={report['processed']}")
    for status, count in report["status_counts"].items():
        print(f"    {status}: {count}")
    if not args.enable_ai:
        print("AI calls were NOT enabled; no suggestions were generated (use --enable-ai).")
    print("Every generated suggestion is marked AI-generated-unverified and is never a human label.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
