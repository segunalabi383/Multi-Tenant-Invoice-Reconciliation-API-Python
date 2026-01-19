from datetime import datetime
from decimal import Decimal, InvalidOperation


def _tokenize(text: str | None) -> set[str]:
    if not text:
        return set()
    tokens = (
        text.lower()
        .replace("/", " ")
        .replace("-", " ")
        .replace(",", " ")
        .split()
    )
    return {token for token in tokens if len(token) > 2}


def _text_similarity(a: str | None, b: str | None) -> float:
    tokens_a = _tokenize(a)
    tokens_b = _tokenize(b)
    if not tokens_a or not tokens_b:
        return 0.0
    overlap = tokens_a.intersection(tokens_b)
    return len(overlap) / max(len(tokens_a), len(tokens_b))


def _date_distance_days(a: datetime | None, b: datetime | None) -> int | None:
    if not a or not b:
        return None
    return abs((a.date() - b.date()).days)


def calculate_match_score(
    invoice_amount: Decimal,
    transaction_amount: Decimal,
    invoice_date: datetime | None,
    transaction_date: datetime | None,
    invoice_description: str | None,
    transaction_description: str | None,
    vendor_name: str | None = None,
) -> tuple[int, dict[str, object]]:
    score = 0
    details: dict[str, object] = {}

    try:
        diff = abs(invoice_amount - transaction_amount)
        if diff == 0:
            score += 60
            details["amount_match"] = "exact"
        elif invoice_amount > 0 and diff / invoice_amount <= Decimal("0.02"):
            score += 40
            details["amount_match"] = "near"
        elif invoice_amount > 0 and diff / invoice_amount <= Decimal("0.05"):
            score += 20
            details["amount_match"] = "loose"
        else:
            details["amount_match"] = "none"
    except (InvalidOperation, ZeroDivisionError):
        details["amount_match"] = "invalid"

    distance = _date_distance_days(invoice_date, transaction_date)
    if distance is not None:
        details["date_distance_days"] = distance
        if distance <= 3:
            score += 20
        elif distance <= 7:
            score += 10

    similarity = _text_similarity(invoice_description, transaction_description)
    details["text_similarity"] = round(similarity, 2)
    if similarity >= 0.5:
        score += 15
    elif similarity >= 0.2:
        score += 8

    if vendor_name and transaction_description:
        if vendor_name.lower() in transaction_description.lower():
            score += 10
            details["vendor_hint"] = True
        else:
            details["vendor_hint"] = False

    return max(0, min(100, score)), details


def fallback_explanation(details: dict[str, object]) -> str:
    amount = details.get("amount_match")
    distance = details.get("date_distance_days")
    similarity = details.get("text_similarity", 0)
    vendor_hint = details.get("vendor_hint")

    parts = []
    if amount == "exact":
        parts.append("The transaction amount exactly matches the invoice amount.")
    elif amount == "near":
        parts.append("The transaction amount is within a small tolerance of the invoice amount.")
    elif amount == "loose":
        parts.append("The transaction amount is close but not an exact match.")
    elif amount == "none":
        parts.append("The transaction amount differs from the invoice amount.")

    if isinstance(distance, int):
        parts.append(f"The dates are {distance} days apart.")

    if isinstance(similarity, (int, float)) and similarity > 0:
        parts.append("The descriptions share similar keywords.")

    if vendor_hint is True:
        parts.append("The vendor name appears in the transaction description.")

    if not parts:
        parts.append("The match is based on the available invoice and transaction details.")

    return " ".join(parts)
