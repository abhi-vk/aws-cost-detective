"""Plain-English summary of the findings, from an LLM if one is configured.

Works with any OpenAI-compatible chat API. Default: Groq (free tier, no card).
Hugging Face, Gemini or OpenAI work too: change the env vars.

  LLM_API_KEY   API key (Groq: gsk_...)              no key -> rule-based
  LLM_BASE_URL  default https://api.groq.com/openai/v1
  LLM_MODEL     default openai/gpt-oss-120b

Privacy: only check names, details and costs are sent. Resource IDs and the
account ID never leave the machine.
"""

import json
import os
import urllib.error
import urllib.request

from . import __version__
from .report import CHECK_TITLES, total_monthly
from .scanners import Finding

DEFAULT_BASE_URL = "https://api.groq.com/openai/v1"
DEFAULT_MODEL = "openai/gpt-oss-120b"


def rule_based_summary(findings: list[Finding]) -> str:
    """Deterministic fallback: biggest savings first. Always available."""
    if not findings:
        return "No waste found. Nothing to do."
    by_check: dict[str, float] = {}
    for f in findings:
        by_check[f.check] = by_check.get(f.check, 0) + (f.monthly_cost or 0)
    ranked = sorted(by_check.items(), key=lambda kv: kv[1], reverse=True)
    lines = [f"Estimated waste: ${total_monthly(findings):.2f}/month. Fix in this order:"]
    for n, (check, cost) in enumerate(ranked, 1):
        count = sum(1 for f in findings if f.check == check)
        lines.append(f"{n}. {CHECK_TITLES[check]}: {count} item(s), about ${cost:.2f}/month.")
    return "\n".join(lines)


def _prompt(findings: list[Finding]) -> str:
    safe = [{"check": f.check, "detail": f.detail, "monthly_cost_usd": f.monthly_cost} for f in findings]
    return (
        "You are a FinOps assistant. These are idle or orphaned AWS resources found by a scanner. "
        "Write a short summary for an engineer (max 6 bullet points): the total waste, which fixes "
        "save the most, and any risk to check before deleting (for example data on a volume). "
        "Use only the data given; don't invent resources or prices.\n\n"
        f"Total: ${total_monthly(findings):.2f}/month\nFindings: {json.dumps(safe)}"
    )


def summarize(findings: list[Finding]) -> tuple[str, str]:
    """Returns (summary, source). Never raises: any LLM problem -> rule-based."""
    key = os.environ.get("LLM_API_KEY")
    if not key or not findings:
        return rule_based_summary(findings), "rule-based"

    base = os.environ.get("LLM_BASE_URL", DEFAULT_BASE_URL).rstrip("/")
    model = os.environ.get("LLM_MODEL", DEFAULT_MODEL)
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": _prompt(findings)}],
        # Room for reasoning models (gpt-oss "thinks" before answering, and
        # those tokens count too); the prompt still asks for a short answer.
        "max_tokens": 1000,
        "temperature": 0.2,
    }).encode()
    req = urllib.request.Request(
        f"{base}/chat/completions",
        data=body,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            # Groq sits behind Cloudflare, which blocks Python's default
            # "Python-urllib" user agent (HTTP 403, "error code: 1010").
            "User-Agent": f"aws-cost-detective/{__version__}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            text = (json.load(resp)["choices"][0]["message"].get("content") or "").strip()
        if text:
            return text, f"AI ({model})"
        note = "empty reply (token limit reached?)"
    except urllib.error.HTTPError as exc:  # the API answered with an error: say which
        reason = exc.read().decode(errors="replace")[:200]
        note = f"HTTP {exc.code}: {reason}"
    except Exception as exc:  # network down, timeout, unexpected response shape
        note = type(exc).__name__
    # Either way the report still works, with the rule-based summary.
    return rule_based_summary(findings) + f"\n\n_(AI summary unavailable: {note})_", "rule-based"
