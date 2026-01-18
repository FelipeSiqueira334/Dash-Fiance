import io
from datetime import date
from decimal import Decimal
from typing import Callable, Iterable, List, Optional, Tuple

from ofxparse import OfxParser
from sqlalchemy.orm import Session

from ..models import Transaction

ClassifierFn = Callable[[Optional[str], Optional[str], float], Tuple[Optional[str], float]]


def _iter_transactions(ofx_obj) -> Iterable:
    """
    Yield OFX transactions supporting both single `account` and plural `accounts`.
    """
    yielded = set()

    def _yield_from_account(account):
        statement = getattr(account, "statement", None)
        if not statement:
            return
        for tx in getattr(statement, "transactions", []) or []:
            if id(tx) in yielded:
                continue
            yielded.add(id(tx))
            yield tx

    single_account = getattr(ofx_obj, "account", None)
    if single_account:
        yield from _yield_from_account(single_account)

    accounts = getattr(ofx_obj, "accounts", []) or []
    for account in accounts:
        yield from _yield_from_account(account)


def _normalize_text(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def process_ofx(
    file_obj,
    db: Session,
    classify_fn: Optional[ClassifierFn] = None,
) -> List[Transaction]:
    """
    Parse an OFX file object, upsert transactions by FITID, and optionally classify uncategorized items.
    """
    # Reset file pointer and parse using bytes to avoid encoding issues.
    file_obj.seek(0)
    raw_bytes = file_obj.read()
    buffer = io.BytesIO(raw_bytes)
    text_wrapper = io.TextIOWrapper(buffer, encoding="latin-1", errors="replace")
    text_wrapper.seek(0)
    ofx_data = OfxParser.parse(text_wrapper)

    processed: List[Transaction] = []
    for tx in _iter_transactions(ofx_data):
        fitid = _normalize_text(getattr(tx, "id", None)) or _normalize_text(getattr(tx, "fitid", None))
        if not fitid:
            # FITID is required to avoid duplicates; skip if missing.
            continue

        payee = _normalize_text(getattr(tx, "payee", None))
        memo = _normalize_text(getattr(tx, "memo", None))
        tx_date_raw = getattr(tx, "date", None)
        tx_date: Optional[date] = tx_date_raw.date() if tx_date_raw else None

        raw_amount = getattr(tx, "amount", None)
        amount = Decimal(str(raw_amount)) if raw_amount is not None else None
        if amount is None or tx_date is None:
            continue

        existing = db.query(Transaction).filter(Transaction.fitid == fitid).first()
        transaction = existing or Transaction(fitid=fitid)

        transaction.payee = payee
        transaction.memo = memo
        transaction.date = tx_date
        transaction.amount = amount

        if not transaction.category and classify_fn:
            category, confidence = classify_fn(payee, memo, float(amount))
            if category and confidence >= 0.5:
                transaction.category = category

        if not existing:
            db.add(transaction)

        processed.append(transaction)

    return processed
