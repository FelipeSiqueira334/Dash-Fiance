import uuid
from datetime import datetime

from sqlalchemy import Column, Date, DateTime, Numeric, String, UniqueConstraint, func

from .db import Base


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (UniqueConstraint("fitid", name="uq_transactions_fitid"),)

    id = Column(String, primary_key=True, index=True, default=lambda: str(uuid.uuid4()))
    date = Column(Date, nullable=False, index=True)
    amount = Column(Numeric(14, 2), nullable=False)
    payee = Column(String, nullable=True)
    memo = Column(String, nullable=True)
    fitid = Column(String, nullable=False)
    category = Column(String, nullable=True)
    manual_category = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"<Transaction {self.id} {self.payee} {self.amount}>"
