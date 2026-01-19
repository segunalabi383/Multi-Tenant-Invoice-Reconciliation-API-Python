from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.ai import AIClientError, get_ai_client
from app.idempotency import store_response, verify_or_create_record
from app.models import BankTransaction, Invoice, Match, Tenant
from app.scoring import calculate_match_score, fallback_explanation
from app.schemas import (
    BankTransactionImportItem,
    ExplainResponse,
    ImportResult,
    InvoiceCreate,
    InvoiceFilters,
)


def create_tenant(db: Session, name: str) -> Tenant:
    existing = db.query(Tenant).filter(Tenant.name == name).one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail="Tenant already exists.")
    tenant = Tenant(name=name)
    db.add(tenant)
    db.commit()
    db.refresh(tenant)
    return tenant


def list_tenants(db: Session) -> list[Tenant]:
    return db.query(Tenant).order_by(Tenant.created_at.desc()).all()


def _require_tenant(db: Session, tenant_id: str) -> Tenant:
    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).one_or_none()
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found.")
    return tenant


def create_invoice(db: Session, tenant_id: str, payload: InvoiceCreate) -> Invoice:
    _require_tenant(db, tenant_id)
    if payload.invoice_number:
        existing = (
            db.query(Invoice)
            .filter(
                Invoice.tenant_id == tenant_id,
                Invoice.invoice_number == payload.invoice_number,
            )
            .one_or_none()
        )
        if existing:
            raise HTTPException(status_code=409, detail="Invoice already exists.")
    invoice = Invoice(
        tenant_id=tenant_id,
        vendor_id=payload.vendor_id,
        invoice_number=payload.invoice_number,
        amount=payload.amount,
        currency=payload.currency.upper(),
        invoice_date=payload.invoice_date,
        description=payload.description,
    )
    db.add(invoice)
    db.commit()
    db.refresh(invoice)
    return invoice


def list_invoices(
    db: Session,
    tenant_id: str,
    filters: InvoiceFilters,
    limit: int | None = None,
    offset: int | None = None,
) -> list[Invoice]:
    _require_tenant(db, tenant_id)
    query = db.query(Invoice).filter(Invoice.tenant_id == tenant_id)
    if filters.status:
        query = query.filter(Invoice.status == filters.status)
    if filters.vendor_id:
        query = query.filter(Invoice.vendor_id == filters.vendor_id)
    if filters.date_from:
        query = query.filter(Invoice.invoice_date >= filters.date_from)
    if filters.date_to:
        query = query.filter(Invoice.invoice_date <= filters.date_to)
    if filters.min_amount is not None:
        query = query.filter(Invoice.amount >= filters.min_amount)
    if filters.max_amount is not None:
        query = query.filter(Invoice.amount <= filters.max_amount)
    query = query.order_by(Invoice.created_at.desc())
    if offset is not None:
        query = query.offset(offset)
    if limit is not None:
        query = query.limit(limit)
    return query.all()


def delete_invoice(db: Session, tenant_id: str, invoice_id: str) -> None:
    _require_tenant(db, tenant_id)
    invoice = (
        db.query(Invoice)
        .filter(Invoice.tenant_id == tenant_id, Invoice.id == invoice_id)
        .one_or_none()
    )
    if not invoice:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    db.delete(invoice)
    db.commit()


def import_bank_transactions(
    db: Session,
    tenant_id: str,
    items: list[BankTransactionImportItem],
    idempotency_key: str,
) -> ImportResult:
    _require_tenant(db, tenant_id)
    payload = [item.model_dump(mode="json") for item in items]
    existing = verify_or_create_record(db, tenant_id, idempotency_key, {"items": payload})
    if existing:
        return ImportResult(**existing.response_body)

    created = []
    skipped = 0
    for item in items:
        if item.external_id:
            prior = (
                db.query(BankTransaction)
                .filter(
                    BankTransaction.tenant_id == tenant_id,
                    BankTransaction.external_id == item.external_id,
                )
                .one_or_none()
            )
            if prior:
                skipped += 1
                continue
        transaction = BankTransaction(
            tenant_id=tenant_id,
            external_id=item.external_id,
            posted_at=item.posted_at,
            amount=item.amount,
            currency=item.currency.upper(),
            description=item.description,
        )
        db.add(transaction)
        created.append(transaction)
    db.commit()
    for transaction in created:
        db.refresh(transaction)

    result = ImportResult(
        created_count=len(created),
        skipped_count=skipped,
        transactions=created,
    )
    store_response(
        db,
        tenant_id,
        idempotency_key,
        result.model_dump(mode="json"),
        200,
    )
    return result


def list_bank_transactions(
    db: Session,
    tenant_id: str,
    limit: int | None = None,
    offset: int | None = None,
) -> list[BankTransaction]:
    _require_tenant(db, tenant_id)
    query = (
        db.query(BankTransaction)
        .filter(BankTransaction.tenant_id == tenant_id)
        .order_by(BankTransaction.posted_at.desc())
    )
    if offset is not None:
        query = query.offset(offset)
    if limit is not None:
        query = query.limit(limit)
    return query.all()


def reconcile(db: Session, tenant_id: str) -> list[Match]:
    _require_tenant(db, tenant_id)
    invoices = (
        db.query(Invoice)
        .filter(Invoice.tenant_id == tenant_id, Invoice.status == "open")
        .all()
    )
    confirmed_tx_ids = {
        match.bank_transaction_id
        for match in db.query(Match)
        .filter(Match.tenant_id == tenant_id, Match.status == "confirmed")
        .all()
    }
    transactions = (
        db.query(BankTransaction)
        .filter(BankTransaction.tenant_id == tenant_id)
        .all()
    )
    candidates = []
    for invoice in invoices:
        best_match = None
        best_score = -1
        for transaction in transactions:
            if transaction.id in confirmed_tx_ids:
                continue
            score, details = calculate_match_score(
                invoice.amount,
                transaction.amount,
                invoice.invoice_date,
                transaction.posted_at,
                invoice.description,
                transaction.description,
                invoice.vendor.name if invoice.vendor else None,
            )
            if score > best_score:
                best_score = score
                best_match = transaction
        if best_match and best_score > 0:
            existing = (
                db.query(Match)
                .filter(
                    Match.tenant_id == tenant_id,
                    Match.invoice_id == invoice.id,
                    Match.bank_transaction_id == best_match.id,
                )
                .one_or_none()
            )
            if existing:
                existing.score = best_score
                existing.status = "proposed"
                candidates.append(existing)
            else:
                candidates.append(
                    Match(
                        tenant_id=tenant_id,
                        invoice_id=invoice.id,
                        bank_transaction_id=best_match.id,
                        score=best_score,
                        status="proposed",
                    )
                )
    db.add_all([c for c in candidates if c.id is None])
    db.commit()
    for match in candidates:
        db.refresh(match)
    return candidates


def confirm_match(db: Session, tenant_id: str, match_id: str) -> Match:
    _require_tenant(db, tenant_id)
    match = (
        db.query(Match)
        .filter(Match.tenant_id == tenant_id, Match.id == match_id)
        .one_or_none()
    )
    if not match:
        raise HTTPException(status_code=404, detail="Match not found.")
    match.status = "confirmed"
    invoice = (
        db.query(Invoice)
        .filter(Invoice.tenant_id == tenant_id, Invoice.id == match.invoice_id)
        .one()
    )
    invoice.status = "matched"
    db.commit()
    db.refresh(match)
    return match


def list_matches(db: Session, tenant_id: str, status: str | None = None) -> list[Match]:
    _require_tenant(db, tenant_id)
    query = db.query(Match).filter(Match.tenant_id == tenant_id)
    if status:
        query = query.filter(Match.status == status)
    return query.order_by(Match.created_at.desc()).all()


def explain_match(
    db: Session,
    tenant_id: str,
    invoice_id: str,
    transaction_id: str,
) -> ExplainResponse:
    _require_tenant(db, tenant_id)
    invoice = (
        db.query(Invoice)
        .filter(Invoice.tenant_id == tenant_id, Invoice.id == invoice_id)
        .one_or_none()
    )
    transaction = (
        db.query(BankTransaction)
        .filter(BankTransaction.tenant_id == tenant_id, BankTransaction.id == transaction_id)
        .one_or_none()
    )
    if not invoice or not transaction:
        raise HTTPException(status_code=404, detail="Invoice or transaction not found.")

    score, details = calculate_match_score(
        invoice.amount,
        transaction.amount,
        invoice.invoice_date,
        transaction.posted_at,
        invoice.description,
        transaction.description,
        invoice.vendor.name if invoice.vendor else None,
    )
    context = {
        "invoice_amount": float(invoice.amount),
        "transaction_amount": float(transaction.amount),
        "invoice_date": invoice.invoice_date.isoformat() if invoice.invoice_date else None,
        "transaction_date": transaction.posted_at.isoformat(),
        "invoice_description": invoice.description,
        "transaction_description": transaction.description,
        "vendor_name": invoice.vendor.name if invoice.vendor else None,
        "score": score,
        **details,
    }

    try:
        client = get_ai_client()
        explanation, confidence = client.explain(context)
        return ExplainResponse(explanation=explanation, confidence=confidence)
    except AIClientError:
        return ExplainResponse(
            explanation=fallback_explanation(details),
            confidence="heuristic",
        )
