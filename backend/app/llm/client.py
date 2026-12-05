"""The language-model client: one protocol, a deterministic mock, and an optional Anthropic
provider. The mock is the default and needs no key and no network.
"""

import json
import logging
import re
from typing import Any, Protocol

from app.config import Settings

logger = logging.getLogger(__name__)

# Purposes the rest of the system asks for. The mock branches on these strings.
PURPOSE_EXTRACT = "extract_claims"
PURPOSE_NLI = "nli_judgment"
PURPOSE_EXPLAIN = "explain_decision"


class LLMClient(Protocol):
    """Something that turns a prompt into a JSON object matching a schema."""

    @property
    def model_name(self) -> str:
        """Identifier stored in the cache and in the trace (for example "mock")."""
        ...

    def complete(
        self, purpose: str, system: str, prompt: str, schema: dict[str, Any]
    ) -> dict[str, Any]:
        """Return a JSON object. Callers always re-validate against their own models."""
        ...


class MockLLM:
    """Rule-based, deterministic stand-in. Same inputs always give the same output."""

    model_name = "mock"

    def complete(
        self, purpose: str, system: str, prompt: str, schema: dict[str, Any]
    ) -> dict[str, Any]:
        del system, schema  # the mock ignores the schema text; callers validate afterwards
        if purpose == PURPOSE_EXTRACT:
            return {"claims": _extract_from_notes(prompt)}
        if purpose == PURPOSE_NLI:
            return _nli_from_prompt(prompt)
        if purpose == PURPOSE_EXPLAIN:
            return {"text": _explain_from_prompt(prompt)}
        raise ValueError(f"MockLLM has no handler for purpose {purpose!r}")


class AnthropicLLM:
    """Calls the Anthropic Messages API with temperature 0 and a JSON response shape."""

    def __init__(self, api_key: str, model: str) -> None:
        if not api_key:
            raise ValueError(
                "LLM_PROVIDER=anthropic requires ANTHROPIC_API_KEY. "
                "Set the key, or use LLM_PROVIDER=mock."
            )
        if not model:
            raise ValueError(
                "LLM_PROVIDER=anthropic requires LLM_MODEL (for example claude-sonnet-4-5). "
                "Set the model, or use LLM_PROVIDER=mock."
            )
        self._api_key = api_key
        self._model = model
        self.model_name = model

    def complete(
        self, purpose: str, system: str, prompt: str, schema: dict[str, Any]
    ) -> dict[str, Any]:
        try:
            import anthropic
        except ImportError as error:
            raise RuntimeError(
                'The anthropic package is not installed. Run: pip install -e ".[llm]"'
            ) from error

        client = anthropic.Anthropic(api_key=self._api_key)
        schema_text = json.dumps(schema, ensure_ascii=False)
        message = client.messages.create(
            model=self._model,
            max_tokens=1024,
            temperature=0,
            system=system,
            messages=[
                {
                    "role": "user",
                    "content": (
                        f"{prompt}\n\n"
                        f"Respond with a single JSON object matching this schema:\n{schema_text}"
                    ),
                }
            ],
        )
        text = "".join(block.text for block in message.content if hasattr(block, "text"))
        return json.loads(text)


class FallbackLLM:
    """Tries a primary client; on failure logs and falls back to the mock for that call."""

    def __init__(self, primary: LLMClient, fallback: LLMClient | None = None) -> None:
        self._primary = primary
        self._fallback = fallback or MockLLM()
        self.model_name = primary.model_name

    def complete(
        self, purpose: str, system: str, prompt: str, schema: dict[str, Any]
    ) -> dict[str, Any]:
        try:
            return self._primary.complete(purpose, system, prompt, schema)
        except Exception:
            logger.exception(
                "LLM call failed for purpose %s; falling back to %s",
                purpose,
                self._fallback.model_name,
            )
            return self._fallback.complete(purpose, system, prompt, schema)


class DisabledLLM:
    """Raises on every call. Used in replay tests to prove the cache is serving hits.

    `model_name` must match the provider that wrote the cache entries, because the cache
    id includes the model string.
    """

    def __init__(self, model_name: str = "mock") -> None:
        self.model_name = model_name

    def complete(
        self, purpose: str, system: str, prompt: str, schema: dict[str, Any]
    ) -> dict[str, Any]:
        del purpose, system, prompt, schema
        raise RuntimeError("LLM provider is disabled; expected a cache hit")


def get_llm_client(settings: Settings) -> LLMClient:
    """The client configured by settings. Anthropic without a key or model fails here,
    before any decision runs (no network call is made just to construct the client)."""
    if settings.llm_provider == "mock":
        return MockLLM()
    if settings.llm_provider == "anthropic":
        primary = AnthropicLLM(
            api_key=settings.anthropic_api_key.get_secret_value(),
            model=settings.llm_model,
        )
        return FallbackLLM(primary)
    raise ValueError(f"unknown LLM_PROVIDER {settings.llm_provider!r}")


# --- Mock helpers -------------------------------------------------------------

_INCOME_RE = re.compile(
    r"(?:earn|income|salary|make|pays?)\s+"
    r"(?:about\s+|around\s+|roughly\s+|is\s+)?"
    r"(?:rs\.?\s*|inr\s*|₹\s*)?"
    r"(\d[\d,]*(?:\.\d+)?)\s*(k\b)?",
    re.I,
)
_INCOME_RE_ALT = re.compile(
    r"(?:rs\.?\s*|inr\s*|₹\s*)(\d[\d,]*(?:\.\d+)?)\s*(k\b)?\s*(?:per|/)\s*month",
    re.I,
)
_JOB_PATTERN = re.compile(
    r"(?:job|work|employed|employment|role)\s+(?:is\s+|as\s+|type\s+)?"
    r"(permanent|contract|temporary|intern|freelance|consultant)",
    re.I,
)
_JOB_BARE = re.compile(r"\b(permanent|contract|temporary|intern|freelance|consultant)\b", re.I)

_NLI_SYNONYMS: dict[str, frozenset[str]] = {
    "permanent": frozenset({"permanent", "full-time", "full time", "fte", "confirmed"}),
    "contract": frozenset({"contract", "contractual", "fixed-term", "fixed term"}),
    "temporary": frozenset({"temporary", "temp", "casual"}),
    "intern": frozenset({"intern", "internship", "trainee"}),
    "freelance": frozenset({"freelance", "freelancer", "self-employed", "self employed"}),
    "consultant": frozenset({"consultant", "consulting"}),
}


def _extract_from_notes(prompt: str) -> list[dict[str, Any]]:
    """Pull income and employment_type mentions out of the notes section of the prompt."""
    notes = _section(prompt, "notes")
    claims: list[dict[str, Any]] = []
    match = _INCOME_RE.search(notes) or _INCOME_RE_ALT.search(notes)
    if match:
        number = float(match.group(1).replace(",", ""))
        if match.lastindex >= 2 and match.group(2):
            number *= 1000
        claims.append(
            {
                "attribute": "monthly_income",
                "value": number,
                "unit": "INR/month",
                "snippet": match.group(0).strip()[:200],
            }
        )
    job = _JOB_PATTERN.search(notes) or _JOB_BARE.search(notes)
    if job:
        claims.append(
            {
                "attribute": "employment_type",
                "value": job.group(1).lower(),
                "unit": "",
                "snippet": job.group(0).strip()[:200],
            }
        )
    return claims


def _nli_from_prompt(prompt: str) -> dict[str, Any]:
    left = _normalize_job(_section(prompt, "claim_a"))
    right = _normalize_job(_section(prompt, "claim_b"))
    if not left or not right:
        return {"label": "NEUTRAL", "rationale": "One or both statements were empty."}
    if left == right:
        return {"label": "SUPPORT", "rationale": "Both statements name the same employment type."}
    return {
        "label": "CONTRADICT",
        "rationale": f"One side says {left}, the other says {right}.",
    }


def _explain_from_prompt(prompt: str) -> str:
    """Rebuild the template explanation from the structured summary in the prompt."""
    label = _section(prompt, "label").strip()
    reasons_block = _section(prompt, "reasons")
    reasons = [line.strip("- ").strip() for line in reasons_block.splitlines() if line.strip()]
    opening = {
        "APPROVE": "Decision: approve.",
        "REFER_TO_HUMAN": "Decision: refer to a human underwriter.",
        "REJECT": "Decision: reject.",
    }.get(label, f"Decision: {label.lower()}.")
    return " ".join([opening, *reasons])


def _normalize_job(text: str) -> str:
    cleaned = " ".join(text.lower().split())
    for canonical, synonyms in _NLI_SYNONYMS.items():
        if cleaned in synonyms:
            return canonical
    for canonical, synonyms in _NLI_SYNONYMS.items():
        if any(synonym in cleaned for synonym in synonyms):
            return canonical
    return cleaned


def _section(prompt: str, name: str) -> str:
    """Text under a `name:` heading until the next heading or the end."""
    match = re.search(rf"(?im)^{name}\s*:\s*(.*?)(?=^\w+\s*:|\Z)", prompt, re.S)
    return match.group(1).strip() if match else prompt.strip()
