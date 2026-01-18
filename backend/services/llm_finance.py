import json
import os
import unicodedata
from typing import Optional, Tuple

from openai import OpenAI

ALLOWED_CATEGORIES = [
    "income",
    "transfer",
    "groceries",
    "restaurants",
    "transport",
    "bills",
    "subscriptions",
    "health",
    "education",
    "shopping",
    "housing",
    "fees",
    "investment",
    "other",
]


def _get_client() -> Optional[OpenAI]:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return None
    return OpenAI(api_key=api_key)


def _apply_heuristics(payee: Optional[str], memo: Optional[str], amount: float) -> Optional[str]:
    """
    Simple, obvious rules before calling LLM.
    """
    memo_text = (memo or "").upper()
    payee_text = (payee or "").upper()
    combined = f"{memo_text} {payee_text}".strip()
    combined_ascii = "".join(
        ch for ch in unicodedata.normalize("NFKD", combined) if not unicodedata.combining(ch)
    )

    target = combined_ascii or combined

    if any(keyword in target for keyword in ("PIX", "TED", "DOC")):
        return "transfer"

    if amount > 0 and any(keyword in target for keyword in ("SALARIO", "RECEB")):
        return "income"

    if any(keyword in target for keyword in ("CARREFOUR", "ATACADAO", "PAO DE ACUCAR", "EXTRA", "ASSAI", "MERCADO")):
        return "groceries"

    return None


def classify_transaction(payee: Optional[str], memo: Optional[str], amount: float) -> Tuple[Optional[str], float]:
    """
    Use OpenAI to classify a transaction. Returns (category, confidence).
    If no API key is configured or classification fails, returns (None, 0.0).
    """
    heuristic = _apply_heuristics(payee, memo, amount)
    if heuristic:
        return heuristic, 1.0

    client = _get_client()
    if not client:
        return None, 0.0

    model = os.getenv("OPENAI_MODEL", "gpt-4.1")

    prompt = (
        "You are a financial transaction classifier for Brazil.\n"
        f"Allowed categories (lowercase only): {', '.join(ALLOWED_CATEGORIES)}.\n"
        "Return one of these categories and a confidence between 0 and 1.\n"
        "If uncertain, return category 'other'.\n"
        "Respond strictly as JSON with keys 'category' and 'confidence'."
    )

    content = {
        "payee": payee or "",
        "memo": memo or "",
        "amount": amount,
    }

    try:
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": prompt},
                {"role": "user", "content": json.dumps(content)},
            ],
            max_tokens=100,
            temperature=0.2,
            response_format={"type": "json_object"},
        )
        message = response.choices[0].message.content or "{}"
        cleaned = message.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.strip("`").lstrip("json").strip()
        parsed = json.loads(cleaned)
        category = parsed.get("category")
        confidence = float(parsed.get("confidence", 0.0) or 0.0)
        if category not in ALLOWED_CATEGORIES:
            category = "other"
        return category, confidence
    except Exception:
        # Avoid leaking keys/errors to callers.
        return None, 0.0


def apply_rules_and_llm(
    payee: Optional[str],
    memo: Optional[str],
    amount: float,
    client: Optional[OpenAI] = None,
) -> Tuple[Optional[str], float]:
    """
    Exposed helper to reuse heuristics + LLM pipeline.
    """
    return classify_transaction(payee, memo, amount)
