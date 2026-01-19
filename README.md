# Multi-Tenant Invoice Reconciliation API

FastAPI + Strawberry + SQLAlchemy service that supports multi-tenant invoice creation, bank transaction imports, reconciliation, match confirmation, and AI explanations.

## Setup

```bash
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
```

Choose a database (SQLite by default) and run the API:

```bash
uvicorn app.main:app --reload
```

The API runs on `http://127.0.0.1:8000`.

## Database (Docker)

Start a local Postgres instance:

```bash
docker compose up -d
```

Run the API using Postgres:

```bash
set DATABASE_URL=postgresql+psycopg://invoice:invoice@localhost:5432/invoice_db
uvicorn app.main:app --reload
```

If you want SQLite instead:

```bash
set DATABASE_URL=sqlite:///./app.db
```

## Tests (local)

```bash
pytest
```

Tests run against an in-memory SQLite database.

## REST Endpoints

Tenant-scoped routes use `/tenants/{tenant_id}` (all required endpoints are implemented).

Create a tenant:

```bash
curl -X POST http://127.0.0.1:8000/tenants ^
  -H "Content-Type: application/json" ^
  -d "{\"name\":\"Acme\"}"
```

Create an invoice:

```bash
curl -X POST http://127.0.0.1:8000/tenants/{tenant_id}/invoices ^
  -H "Content-Type: application/json" ^
  -d "{\"invoice_number\":\"INV-001\",\"amount\":125.00,\"currency\":\"USD\"}"
```

Import bank transactions (idempotent):

```bash
curl -X POST http://127.0.0.1:8000/tenants/{tenant_id}/bank-transactions/import ^
  -H "Content-Type: application/json" ^
  -H "Idempotency-Key: import-001" ^
  -d "[{\"external_id\":\"txn-1\",\"posted_at\":\"2024-01-01T00:00:00\",\"amount\":125.00,\"currency\":\"USD\",\"description\":\"Payment\"}]"
```

Run reconciliation and confirm a match:

```bash
curl -X POST http://127.0.0.1:8000/tenants/{tenant_id}/reconcile
curl -X POST http://127.0.0.1:8000/tenants/{tenant_id}/matches/{match_id}/confirm
```

Explain a match decision:

```bash
curl "http://127.0.0.1:8000/tenants/{tenant_id}/reconcile/explain?invoice_id=...&transaction_id=..."
```

### API Requirements Coverage

- **Tenants**
  - `POST /tenants` – create tenant
  - `GET /tenants` – list tenants (optional)
- **Invoices**
  - `POST /tenants/{tenant_id}/invoices` – create invoice
  - `GET /tenants/{tenant_id}/invoices` – list invoices with filters (`status`, `vendor_id`, `date_from`, `date_to`, `min_amount`, `max_amount`)
  - `DELETE /tenants/{tenant_id}/invoices/{id}` – delete invoice
- **Bank Transactions**
  - `POST /tenants/{tenant_id}/bank-transactions/import` – bulk import list payload
  - Idempotency enforced via `Idempotency-Key` (same key + same payload returns stored response; different payload returns `409`)
- **Reconciliation**
  - `POST /tenants/{tenant_id}/reconcile` – returns best match candidate per invoice (top score)
  - `POST /tenants/{tenant_id}/matches/{match_id}/confirm` – confirm a proposed match
- **AI Explanation**
  - `GET /tenants/{tenant_id}/reconcile/explain?invoice_id=...&transaction_id=...` – AI explanation with deterministic fallback

## GraphQL

GraphQL endpoint: `http://127.0.0.1:8000/graphql`

Example query:

```graphql
query {
  invoices(tenantId: "tenant-id", filters: { minAmount: 100 }) {
    id
    invoiceNumber
    amount
    status
  }
}
```

## Key Design Decisions and Tradeoffs

1. **Multi-tenant isolation**: every table (except tenants) includes `tenant_id`, and all reads/writes filter by it. Tradeoff: there is no auth layer; callers must supply a valid tenant id.
2. **Idempotency**: bank-transaction imports require `Idempotency-Key`. The API hashes the payload and stores the response. Reusing the key with a different payload returns `409`. Tradeoff: idempotency records will need cleanup/TTL in production.
3. **Transaction boundaries**: each endpoint performs a single DB transaction. Reconciliation writes proposed matches in one commit. Tradeoff: this favors clarity over advanced concurrency handling.
4. **Reconciliation output**: the reconciliation endpoint returns the best candidate per invoice (top score). Tradeoff: this is simpler than returning a full ranked list, but it can be extended.

## Reconciliation Scoring and Idempotency Approach

- **Scoring**: `app/scoring.py` computes a score from deterministic heuristics:
  - Exact amount match (strong)
  - Amount within 2–5% tolerance
  - Date proximity (±3 or ±7 days)
  - Description keyword overlap
  - Optional vendor-name hint
- **Idempotency**: `app/idempotency.py` stores the request hash and response for the import endpoint. Same key + same payload returns the stored response.

## AI Explanation Layer

The explanation endpoint uses `app/ai.py`.
- Default provider is a mock client (`AI_PROVIDER=mock`).
- Set `AI_PROVIDER=openai` and `AI_API_KEY` to call OpenAI; `AI_BASE_URL` and `AI_MODEL` are configurable.
- If AI fails or is unavailable, a deterministic fallback explanation is returned.

## Tests Covered

- Creating invoices
- Listing invoices with filters
- Deleting invoices
- Importing bank transactions with idempotency
- Reconciliation ranking behavior
- Confirming matches updates invoice status
- AI explanation with mock and fallback paths
