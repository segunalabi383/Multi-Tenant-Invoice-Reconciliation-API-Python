from datetime import datetime
from decimal import Decimal

from fastapi import Depends, FastAPI, Header, Query, Request
from sqlalchemy.orm import Session
from strawberry.fastapi import GraphQLRouter

from app.db import SessionLocal, engine, get_db
from app.graphql_schema import schema
from app.models import Base
from app.schemas import (
    BankTransactionImportItem,
    ExplainResponse,
    ImportResult,
    InvoiceCreate,
    InvoiceFilters,
    InvoiceOut,
    MatchOut,
    ReconcileResult,
    TenantCreate,
    TenantOut,
)
from app.services import (
    confirm_match,
    create_invoice,
    create_tenant,
    delete_invoice,
    explain_match,
    import_bank_transactions,
    list_invoices,
    list_tenants,
    reconcile,
)

app = FastAPI(title="Multi-Tenant Invoice Reconciliation API")


@app.on_event("startup")
def startup() -> None:
    Base.metadata.create_all(bind=engine)


@app.middleware("http")
async def db_session_middleware(request: Request, call_next):
    try:
        response = await call_next(request)
    finally:
        db = getattr(request.state, "db", None)
        if db is not None:
            db.close()
    return response


@app.post("/tenants", response_model=TenantOut, status_code=201)
def create_tenant_endpoint(payload: TenantCreate, db: Session = Depends(get_db)):
    tenant = create_tenant(db, payload.name)
    return TenantOut.model_validate(tenant)


@app.get("/tenants", response_model=list[TenantOut])
def list_tenants_endpoint(db: Session = Depends(get_db)):
    return [TenantOut.model_validate(tenant) for tenant in list_tenants(db)]


@app.post("/tenants/{tenant_id}/invoices", response_model=InvoiceOut, status_code=201)
def create_invoice_endpoint(
    tenant_id: str,
    payload: InvoiceCreate,
    db: Session = Depends(get_db),
):
    invoice = create_invoice(db, tenant_id, payload)
    return InvoiceOut.model_validate(invoice)


@app.get("/tenants/{tenant_id}/invoices", response_model=list[InvoiceOut])
def list_invoices_endpoint(
    tenant_id: str,
    db: Session = Depends(get_db),
    status: str | None = None,
    vendor_id: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    min_amount: Decimal | None = None,
    max_amount: Decimal | None = None,
    limit: int | None = Query(default=None, ge=1, le=200),
    offset: int | None = Query(default=None, ge=0),
):
    filters = InvoiceFilters(
        status=status,
        vendor_id=vendor_id,
        date_from=date_from,
        date_to=date_to,
        min_amount=min_amount,
        max_amount=max_amount,
    )
    invoices = list_invoices(db, tenant_id, filters, limit=limit, offset=offset)
    return [InvoiceOut.model_validate(invoice) for invoice in invoices]


@app.delete("/tenants/{tenant_id}/invoices/{invoice_id}", status_code=204)
def delete_invoice_endpoint(
    tenant_id: str,
    invoice_id: str,
    db: Session = Depends(get_db),
):
    delete_invoice(db, tenant_id, invoice_id)
    return None


@app.post(
    "/tenants/{tenant_id}/bank-transactions/import",
    response_model=ImportResult,
)
def import_bank_transactions_endpoint(
    tenant_id: str,
    payload: list[BankTransactionImportItem],
    db: Session = Depends(get_db),
    idempotency_key: str = Header(alias="Idempotency-Key"),
):
    return import_bank_transactions(db, tenant_id, payload, idempotency_key)


@app.post("/tenants/{tenant_id}/reconcile", response_model=ReconcileResult)
def reconcile_endpoint(tenant_id: str, db: Session = Depends(get_db)):
    matches = reconcile(db, tenant_id)
    return ReconcileResult(matches=[MatchOut.model_validate(match) for match in matches])


@app.post("/tenants/{tenant_id}/matches/{match_id}/confirm", response_model=MatchOut)
def confirm_match_endpoint(tenant_id: str, match_id: str, db: Session = Depends(get_db)):
    match = confirm_match(db, tenant_id, match_id)
    return MatchOut.model_validate(match)


@app.get("/tenants/{tenant_id}/reconcile/explain", response_model=ExplainResponse)
def explain_endpoint(
    tenant_id: str,
    invoice_id: str,
    transaction_id: str,
    db: Session = Depends(get_db),
):
    return explain_match(db, tenant_id, invoice_id, transaction_id)


async def graphql_context_getter(request: Request):
    db = SessionLocal()
    request.state.db = db
    return {"db": db}


graphql_router = GraphQLRouter(schema, context_getter=graphql_context_getter)
app.include_router(graphql_router, prefix="/graphql")
