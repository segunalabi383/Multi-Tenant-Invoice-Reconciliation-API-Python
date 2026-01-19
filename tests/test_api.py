import os

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client():
    os.environ["DATABASE_URL"] = "sqlite:///:memory:"
    os.environ["AI_PROVIDER"] = "mock"
    os.environ.pop("AI_API_KEY", None)
    from app.db import engine
    from app.main import app
    from app.models import Base

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with TestClient(app) as test_client:
        yield test_client


def _create_tenant(client: TestClient) -> str:
    response = client.post("/tenants", json={"name": "Tenant One"})
    assert response.status_code == 201
    return response.json()["id"]


def test_create_invoice(client: TestClient):
    tenant_id = _create_tenant(client)
    payload = {"invoice_number": "INV-100", "amount": 125.00, "currency": "USD"}
    response = client.post(f"/tenants/{tenant_id}/invoices", json=payload)
    assert response.status_code == 201
    assert response.json()["invoice_number"] == "INV-100"


def test_list_invoices_with_filter(client: TestClient):
    tenant_id = _create_tenant(client)
    client.post(
        f"/tenants/{tenant_id}/invoices",
        json={"invoice_number": "INV-1", "amount": 100, "currency": "USD"},
    )
    client.post(
        f"/tenants/{tenant_id}/invoices",
        json={"invoice_number": "INV-2", "amount": 250, "currency": "USD"},
    )
    response = client.get(f"/tenants/{tenant_id}/invoices?min_amount=200")
    assert response.status_code == 200
    assert len(response.json()) == 1


def test_delete_invoice(client: TestClient):
    tenant_id = _create_tenant(client)
    response = client.post(
        f"/tenants/{tenant_id}/invoices",
        json={"invoice_number": "INV-DEL", "amount": 90, "currency": "USD"},
    )
    invoice_id = response.json()["id"]
    delete_response = client.delete(f"/tenants/{tenant_id}/invoices/{invoice_id}")
    assert delete_response.status_code == 204


def test_import_bank_transactions_idempotency(client: TestClient):
    tenant_id = _create_tenant(client)
    payload = [
        {
            "external_id": "txn-1",
            "posted_at": "2024-01-01T00:00:00",
            "amount": 100.00,
            "currency": "USD",
            "description": "Payment A",
        }
    ]
    headers = {"Idempotency-Key": "import-1"}
    first = client.post(
        f"/tenants/{tenant_id}/bank-transactions/import", json=payload, headers=headers
    )
    assert first.status_code == 200
    second = client.post(
        f"/tenants/{tenant_id}/bank-transactions/import", json=payload, headers=headers
    )
    assert second.status_code == 200
    assert first.json()["created_count"] == second.json()["created_count"]

    conflict = client.post(
        f"/tenants/{tenant_id}/bank-transactions/import",
        json=[
            {
                "external_id": "txn-2",
                "posted_at": "2024-01-02T00:00:00",
                "amount": 120.00,
                "currency": "USD",
                "description": "Payment B",
            }
        ],
        headers=headers,
    )
    assert conflict.status_code == 409


def test_reconciliation_ranking(client: TestClient):
    tenant_id = _create_tenant(client)
    invoice = client.post(
        f"/tenants/{tenant_id}/invoices",
        json={
            "invoice_number": "INV-300",
            "amount": 300.00,
            "currency": "USD",
            "invoice_date": "2024-02-01T00:00:00",
            "description": "Acme Services",
        },
    ).json()
    client.post(
        f"/tenants/{tenant_id}/bank-transactions/import",
        headers={"Idempotency-Key": "import-2"},
        json=[
            {
                "external_id": "txn-good",
                "posted_at": "2024-02-02T00:00:00",
                "amount": 300.00,
                "currency": "USD",
                "description": "Acme Services Payment",
            },
            {
                "external_id": "txn-bad",
                "posted_at": "2024-03-10T00:00:00",
                "amount": 150.00,
                "currency": "USD",
                "description": "Other",
            },
        ],
    )
    reconcile_response = client.post(f"/tenants/{tenant_id}/reconcile")
    assert reconcile_response.status_code == 200
    matches = reconcile_response.json()["matches"]
    assert matches
    best = matches[0]
    assert best["invoice_id"] == invoice["id"]
    assert best["score"] >= 80


def test_confirm_match_updates_invoice(client: TestClient):
    tenant_id = _create_tenant(client)
    invoice = client.post(
        f"/tenants/{tenant_id}/invoices",
        json={"invoice_number": "INV-500", "amount": 500, "currency": "USD"},
    ).json()
    client.post(
        f"/tenants/{tenant_id}/bank-transactions/import",
        headers={"Idempotency-Key": "import-3"},
        json=[
            {
                "external_id": "txn-500",
                "posted_at": "2024-01-10T00:00:00",
                "amount": 500.00,
                "currency": "USD",
                "description": "INV-500",
            }
        ],
    )
    reconcile_response = client.post(f"/tenants/{tenant_id}/reconcile")
    match_id = reconcile_response.json()["matches"][0]["id"]
    confirm = client.post(f"/tenants/{tenant_id}/matches/{match_id}/confirm")
    assert confirm.status_code == 200
    invoices = client.get(
        f"/tenants/{tenant_id}/invoices?status=matched"
    ).json()
    assert any(item["id"] == invoice["id"] for item in invoices)


def test_ai_explanation_mock_and_fallback(client: TestClient):
    tenant_id = _create_tenant(client)
    invoice = client.post(
        f"/tenants/{tenant_id}/invoices",
        json={"invoice_number": "INV-700", "amount": 700, "currency": "USD"},
    ).json()
    import_response = client.post(
        f"/tenants/{tenant_id}/bank-transactions/import",
        headers={"Idempotency-Key": "import-4"},
        json=[
            {
                "external_id": "txn-700",
                "posted_at": "2024-01-11T00:00:00",
                "amount": 700.00,
                "currency": "USD",
                "description": "INV-700",
            }
        ],
    )
    transaction_id = import_response.json()["transactions"][0]["id"]

    os.environ["AI_PROVIDER"] = "mock"
    response = client.get(
        f"/tenants/{tenant_id}/reconcile/explain",
        params={"invoice_id": invoice["id"], "transaction_id": transaction_id},
    )
    assert response.status_code == 200
    assert response.json()["confidence"] == "medium"

    os.environ["AI_PROVIDER"] = "openai"
    os.environ.pop("AI_API_KEY", None)
    fallback = client.get(
        f"/tenants/{tenant_id}/reconcile/explain",
        params={"invoice_id": invoice["id"], "transaction_id": transaction_id},
    )
    assert fallback.status_code == 200
    assert fallback.json()["confidence"] == "heuristic"
