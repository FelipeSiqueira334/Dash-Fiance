from datetime import date, datetime
from typing import List, Optional

from fastapi import Depends, FastAPI, File, HTTPException, Path, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from .db import Base, engine, get_db
from .models import Transaction
from .services.llm_finance import ALLOWED_CATEGORIES, classify_transaction
from .services.ofx_ingest import process_ofx

Base.metadata.create_all(bind=engine)


def _ensure_manual_category_column() -> None:
    # Defensive migration to add manual_category without breaking existing data.
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE transactions ADD COLUMN IF NOT EXISTS manual_category VARCHAR"))


_ensure_manual_category_column()

app = FastAPI(title="OFX Importer", version="0.1.0")

DEFAULT_LIMIT = 200
MAX_LIMIT = 1000
SORT_OPTIONS = {
    "date_desc": Transaction.date.desc(),
    "date_asc": Transaction.date.asc(),
    "amount_desc": Transaction.amount.desc(),
    "amount_asc": Transaction.amount.asc(),
    "created_desc": Transaction.created_at.desc(),
    "created_asc": Transaction.created_at.asc(),
}

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

from pydantic import BaseModel, ConfigDict, Field  # noqa: E402


class TransactionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    date: date
    amount: float
    payee: Optional[str]
    memo: Optional[str]
    fitid: str
    category: Optional[str]
    manual_category: Optional[str]
    created_at: Optional[datetime]


class TransactionsListResponse(BaseModel):
    total_count: int
    items: List[TransactionResponse]


class ReclassifyRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    from_date: Optional[date] = Field(None, alias="from")
    to_date: Optional[date] = Field(None, alias="to")
    only_uncategorized: bool = True


class ManualCategoryUpdate(BaseModel):
    manual_category: Optional[str]

    def normalized(self) -> Optional[str]:
        if self.manual_category is None:
            return None
        value = self.manual_category.strip().lower()
        return value or None


@app.post("/import/ofx")
async def import_ofx(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    if not file.filename.lower().endswith(".ofx"):
        raise HTTPException(status_code=400, detail="Only .ofx files are accepted.")

    try:
        transactions = process_ofx(file.file, db, classify_transaction)
        db.commit()
        return {"imported": len(transactions)}
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=f"Failed to process OFX: {exc}")


@app.post("/transactions/reclassify")
def reclassify_transactions(payload: ReclassifyRequest, db: Session = Depends(get_db)):
    query = db.query(Transaction).filter(Transaction.manual_category.is_(None))

    if payload.from_date:
        query = query.filter(Transaction.date >= payload.from_date)
    if payload.to_date:
        query = query.filter(Transaction.date <= payload.to_date)
    if payload.only_uncategorized:
        query = query.filter(Transaction.category.is_(None))

    updated = 0
    try:
        for tx in query.all():
            category, confidence = classify_transaction(tx.payee, tx.memo, float(tx.amount))
            if category and confidence >= 0.5:
                tx.category = category
                updated += 1
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=f"Reclassification failed: {exc}")

    return {"updated": updated}


@app.get("/transactions", response_model=TransactionsListResponse)
def list_transactions(
    db: Session = Depends(get_db),
    date_from: Optional[date] = Query(None, alias="from"),
    date_to: Optional[date] = Query(None, alias="to"),
    category: Optional[str] = Query(None),
    q: Optional[str] = Query(None, description="Text search in payee or memo"),
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    offset: int = Query(0, ge=0),
    sort: str = Query("date_desc"),
):
    query = db.query(Transaction)
    if date_from:
        query = query.filter(Transaction.date >= date_from)
    if date_to:
        query = query.filter(Transaction.date <= date_to)
    if category:
        # Use manual_category when present; fall back to category.
        query = query.filter(func.coalesce(Transaction.manual_category, Transaction.category) == category)
    if q:
        pattern = f"%{q.strip().lower()}%"
        query = query.filter(
            func.lower(func.coalesce(Transaction.memo, "")).like(pattern)
            | func.lower(func.coalesce(Transaction.payee, "")).like(pattern)
        )

    total_count = query.count()

    order_clause = SORT_OPTIONS.get(sort, SORT_OPTIONS["date_desc"])

    results = (
        query.order_by(order_clause, Transaction.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    items: List[TransactionResponse] = []
    for row in results:
        effective_category = row.manual_category or row.category
        items.append(
            TransactionResponse(
                id=row.id,
                date=row.date,
                amount=float(row.amount),
                payee=row.payee,
                memo=row.memo,
                fitid=row.fitid,
                category=effective_category,
                manual_category=row.manual_category,
                created_at=row.created_at,
            )
        )

    return TransactionsListResponse(total_count=total_count, items=items)


@app.get("/meta/options")
def get_meta_options():
    return {
        "categories": ALLOWED_CATEGORIES,
        "sort_options": list(SORT_OPTIONS.keys()),
        "default_limit": DEFAULT_LIMIT,
        "max_limit": MAX_LIMIT,
    }


@app.patch("/transactions/{transaction_id}", response_model=TransactionResponse)
def set_manual_category(
    transaction_id: str = Path(...),
    payload: ManualCategoryUpdate = None,
    db: Session = Depends(get_db),
):
    tx = db.query(Transaction).filter(Transaction.id == transaction_id).first()
    if not tx:
        raise HTTPException(status_code=404, detail="Transaction not found")

    new_value = payload.normalized() if payload else None
    if new_value and new_value not in ALLOWED_CATEGORIES:
        raise HTTPException(status_code=400, detail="Invalid category")

    tx.manual_category = new_value
    db.commit()
    db.refresh(tx)

    effective_category = tx.manual_category or tx.category
    return TransactionResponse(
        id=tx.id,
        date=tx.date,
        amount=float(tx.amount),
        payee=tx.payee,
        memo=tx.memo,
        fitid=tx.fitid,
        category=effective_category,
        manual_category=tx.manual_category,
        created_at=tx.created_at,
    )
