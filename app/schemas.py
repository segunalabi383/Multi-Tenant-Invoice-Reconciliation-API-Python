from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class TenantCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class TenantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    created_at: datetime


class InvoiceCreate(BaseModel):
    invoice_number: str | None = Field(default=None, max_length=100)
    amount: Decimal = Field(gt=Decimal("0.00"))
    currency: str = Field(default="USD", min_length=3, max_length=3)
    invoice_date: datetime | None = None
    description: str | None = Field(default=None, max_length=500)
    vendor_id: str | None = None


class InvoiceFilters(BaseModel):
    status: str | None = None
    vendor_id: str | None = None
    date_from: datetime | None = None
    date_to: datetime | None = None
    min_amount: Decimal | None = None
    max_amount: Decimal | None = None


class InvoiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, json_encoders={Decimal: float})

    id: str
    tenant_id: str
    vendor_id: str | None
    invoice_number: str | None
    amount: Decimal
    currency: str
    invoice_date: datetime | None
    description: str | None
    status: str
    created_at: datetime


class BankTransactionImportItem(BaseModel):
    external_id: str | None = Field(default=None, max_length=100)
    posted_at: datetime
    amount: Decimal = Field(gt=Decimal("0.00"))
    currency: str = Field(default="USD", min_length=3, max_length=3)
    description: str | None = Field(default=None, max_length=500)


class BankTransactionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, json_encoders={Decimal: float})

    id: str
    tenant_id: str
    external_id: str | None
    posted_at: datetime
    amount: Decimal
    currency: str
    description: str | None
    created_at: datetime


class ImportResult(BaseModel):
    created_count: int
    skipped_count: int
    transactions: list[BankTransactionOut]


class MatchOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    invoice_id: str
    bank_transaction_id: str
    score: int
    status: str
    created_at: datetime


class ReconcileResult(BaseModel):
    matches: list[MatchOut]


class ExplainResponse(BaseModel):
    explanation: str
    confidence: str


class ErrorResponse(BaseModel):
    detail: str
