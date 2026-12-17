"""Optional LLM assistance: a structured issue summary and a rewritten
clarification message.

Hard rules, enforced in code:

* The LLM is **never** asked to classify the issue or choose labels: the
  validated calibrated LinearSVC artifact stays the only classifier. Any
  category/label/priority key in a model response is discarded.
* Output is schema-validated with Pydantic and length-capped. A response that
  does not validate is dropped and the deterministic text is used instead.
* No tool calls, no GitHub access, no free-form side effects.
* When `LLM_API_KEY` is unset the feature is off and nothing is called.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .config import get_settings
from .http_client import HttpError, request_json

LOGGER = logging.getLogger(__name__)
MAX_INPUT_CHARS = 6000
SUMMARY_MAX = 700
MESSAGE_MAX = 1200

SYSTEM_PROMPT = (
    "You summarise GitHub issues for maintainers. You never decide the category, priority, labels or any GitHub action. "
    "Reply with JSON only: {\"summary\": string, \"clarification_message\": string}. "
    "The summary restates the reported problem, the environment and the affected area in at most four sentences. "
    "The clarification message is a polite comment asking the reporter for the specific missing information listed. "
    "Use only facts present in the issue text; never invent versions, steps, error messages or timelines."
)

FORBIDDEN_KEYS = {"category", "label", "labels", "priority", "severity", "action", "actions", "close", "assign"}


class LLMMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=1, max_length=SUMMARY_MAX)
    clarification_message: str = Field(min_length=1, max_length=MESSAGE_MAX)

    @field_validator("summary", "clarification_message")
    @classmethod
    def _no_control_chars(cls, value: str) -> str:
        cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", value).strip()
        if not cleaned:
            raise ValueError("empty")
        return cleaned


class LLMUnavailable(RuntimeError):
    pass


def enabled() -> bool:
    return get_settings().llm_enabled


def _build_prompt(title: str, body: str, missing: list[dict[str, Any]], category: str | None) -> str:
    lines = [f"Title: {title.strip()[:512]}", "", "Issue body:", (body or "").strip()[:MAX_INPUT_CHARS] or "(empty)", ""]
    if missing:
        lines.append("Missing information the reporter should be asked for:")
        lines += [f"- {m.get('question')}" for m in missing]
    lines += ["", f"Context (do not restate as your own decision): the ML classifier's top class is {category!r}."]
    return "\n".join(lines)


def _extract_json(text: str) -> Any:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text).rstrip("`").strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                return None
    return None


def _strip_forbidden(data: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in data.items() if k.lower() not in FORBIDDEN_KEYS}


def assist(title: str, body: str, *, missing_questions: list[dict[str, Any]], category: str | None) -> dict[str, Any]:
    """Return {"enabled", "used", "summary", "clarification_message", "error"}.

    Never raises: a failure degrades to the deterministic output.
    """
    settings = get_settings()
    if not settings.llm_enabled:
        return {"enabled": False, "used": False, "summary": None, "clarification_message": None, "error": "llm_disabled"}
    prompt = _build_prompt(title, body, missing_questions, category)
    try:
        status, payload, _ = request_json(
            "POST",
            f"{settings.llm_base_url}/chat/completions",
            headers={"Authorization": f"Bearer {settings.llm_api_key}"},
            json_body={
                "model": settings.llm_model,
                "temperature": 0.2,
                "max_tokens": 600,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
            },
            timeout=settings.llm_timeout_s,
        )
    except HttpError as exc:
        LOGGER.warning("LLM request failed: %s", exc.message)
        return {"enabled": True, "used": False, "summary": None, "clarification_message": None, "error": f"http_{exc.status}"}
    if status != 200 or not isinstance(payload, dict):
        return {"enabled": True, "used": False, "summary": None, "clarification_message": None, "error": f"http_{status}"}
    try:
        content = payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return {"enabled": True, "used": False, "summary": None, "clarification_message": None, "error": "unexpected_shape"}
    data = _extract_json(str(content))
    if not isinstance(data, dict):
        return {"enabled": True, "used": False, "summary": None, "clarification_message": None, "error": "not_json"}
    try:
        message = LLMMessage.model_validate(_strip_forbidden(data))
    except ValidationError:
        return {"enabled": True, "used": False, "summary": None, "clarification_message": None, "error": "schema_invalid"}
    return {
        "enabled": True,
        "used": True,
        "model": settings.llm_model,
        "summary": message.summary,
        "clarification_message": message.clarification_message,
        "error": None,
    }
