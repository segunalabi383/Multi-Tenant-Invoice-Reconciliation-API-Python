from datetime import datetime

import strawberry
from sqlalchemy.orm import Session

from app.schemas import BankTransactionImportItem, InvoiceCreate, InvoiceFilters
from app.services import (
    confirm_match,
    create_invoice,
    create_tenant,
    delete_invoice,
    explain_match,
    import_bank_transactions,
    list_bank_transactions,
    list_invoices,
    list_matches,
    list_tenants,
    reconcile,
)


@strawberry.type
class TenantType:
    id: str
    name: str
    created_at: datetime


@strawberry.type
class InvoiceType:
    id: str
    tenant_id: str
    vendor_id: str | None
    invoice_number: str | None
    amount: float
    currency: str
    invoice_date: datetime | None
    description: str | None
    status: str
    created_at: datetime


@strawberry.type
class BankTransactionType:
    id: str
    tenant_id: str
    external_id: str | None
    posted_at: datetime
    amount: float
    currency: str
    description: str | None
    created_at: datetime


@strawberry.type
class MatchType:
    id: str
    invoice_id: str
    bank_transaction_id: str
    score: int
    status: str
    created_at: datetime


@strawberry.type
class ExplainType:
    explanation: str
    confidence: str


@strawberry.input
class InvoiceInput:
    invoice_number: str | None = None
    amount: float
    currency: str = "USD"
    invoice_date: datetime | None = None
    description: str | None = None
    vendor_id: str | None = None


@strawberry.input
class InvoiceFiltersInput:
    status: str | None = None
    vendor_id: str | None = None
    date_from: datetime | None = None
    date_to: datetime | None = None
    min_amount: float | None = None
    max_amount: float | None = None


@strawberry.input
class BankTransactionInput:
    external_id: str | None = None
    posted_at: datetime
    amount: float
    currency: str = "USD"
    description: str | None = None


def _invoice_to_type(invoice) -> InvoiceType:
    return InvoiceType(
        id=invoice.id,
        tenant_id=invoice.tenant_id,
        vendor_id=invoice.vendor_id,
        invoice_number=invoice.invoice_number,
        amount=float(invoice.amount),
        currency=invoice.currency,
        invoice_date=invoice.invoice_date,
        description=invoice.description,
        status=invoice.status,
        created_at=invoice.created_at,
    )


def _tenant_to_type(tenant) -> TenantType:
    return TenantType(
        id=tenant.id,
        name=tenant.name,
        created_at=tenant.created_at,
    )


def _transaction_to_type(transaction) -> BankTransactionType:
    return BankTransactionType(
        id=transaction.id,
        tenant_id=transaction.tenant_id,
        external_id=transaction.external_id,
        posted_at=transaction.posted_at,
        amount=float(transaction.amount),
        currency=transaction.currency,
        description=transaction.description,
        created_at=transaction.created_at,
    )


def _match_to_type(match) -> MatchType:
    return MatchType(
        id=match.id,
        invoice_id=match.invoice_id,
        bank_transaction_id=match.bank_transaction_id,
        score=match.score,
        status=match.status,
        created_at=match.created_at,
    )


@strawberry.type
class Query:
    @strawberry.field
    def tenants(self, info) -> list[TenantType]:
        db: Session = info.context["db"]
        return [_tenant_to_type(tenant) for tenant in list_tenants(db)]

    @strawberry.field
    def invoices(
        self,
        info,
        tenant_id: str,
        filters: InvoiceFiltersInput | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> list[InvoiceType]:
        db: Session = info.context["db"]
        filters_model = InvoiceFilters(**(filters.__dict__ if filters else {}))
        return [
            _invoice_to_type(invoice)
            for invoice in list_invoices(db, tenant_id, filters_model, limit, offset)
        ]

    @strawberry.field
    def bank_transactions(
        self,
        info,
        tenant_id: str,
        limit: int | None = None,
        offset: int | None = None,
    ) -> list[BankTransactionType]:
        db: Session = info.context["db"]
        return [
            _transaction_to_type(txn)
            for txn in list_bank_transactions(db, tenant_id, limit=limit, offset=offset)
        ]

    @strawberry.field
    def match_candidates(self, info, tenant_id: str) -> list[MatchType]:
        db: Session = info.context["db"]
        return [_match_to_type(match) for match in list_matches(db, tenant_id, "proposed")]

    @strawberry.field
    def explain_reconciliation(
        self,
        info,
        tenant_id: str,
        invoice_id: str,
        transaction_id: str,
    ) -> ExplainType:
        db: Session = info.context["db"]
        result = explain_match(db, tenant_id, invoice_id, transaction_id)
        return ExplainType(explanation=result.explanation, confidence=result.confidence)


@strawberry.type
class Mutation:
    @strawberry.mutation
    def create_tenant(self, info, name: str) -> TenantType:
        db: Session = info.context["db"]
        tenant = create_tenant(db, name)
        return _tenant_to_type(tenant)

    @strawberry.mutation
    def create_invoice(self, info, tenant_id: str, input: InvoiceInput) -> InvoiceType:
        db: Session = info.context["db"]
        payload = InvoiceCreate(**input.__dict__)
        invoice = create_invoice(db, tenant_id, payload)
        return _invoice_to_type(invoice)

    @strawberry.mutation
    def delete_invoice(self, info, tenant_id: str, invoice_id: str) -> bool:
        db: Session = info.context["db"]
        delete_invoice(db, tenant_id, invoice_id)
        return True

    @strawberry.mutation
    def import_bank_transactions(
        self,
        info,
        tenant_id: str,
        input: list[BankTransactionInput],
        idempotency_key: str,
    ) -> list[BankTransactionType]:
        db: Session = info.context["db"]
        items = [BankTransactionImportItem(**item.__dict__) for item in input]
        result = import_bank_transactions(db, tenant_id, items, idempotency_key)
        return [_transaction_to_type(txn) for txn in result.transactions]

    @strawberry.mutation
    def reconcile(self, info, tenant_id: str) -> list[MatchType]:
        db: Session = info.context["db"]
        return [_match_to_type(match) for match in reconcile(db, tenant_id)]

    @strawberry.mutation
    def confirm_match(self, info, tenant_id: str, match_id: str) -> MatchType:
        db: Session = info.context["db"]
        return _match_to_type(confirm_match(db, tenant_id, match_id))


schema = strawberry.Schema(query=Query, mutation=Mutation)
