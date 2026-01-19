import hashlib
import json
from typing import Any

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import IdempotencyRecord


def _stable_hash(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def verify_or_create_record(
    db: Session,
    tenant_id: str,
    key: str,
    payload: dict[str, Any],
) -> IdempotencyRecord | None:
    request_hash = _stable_hash(payload)
    existing = (
        db.query(IdempotencyRecord)
        .filter(
            IdempotencyRecord.tenant_id == tenant_id,
            IdempotencyRecord.key == key,
        )
        .one_or_none()
    )
    if existing:
        if existing.request_hash != request_hash:
            raise HTTPException(status_code=409, detail="Idempotency key reused with new payload.")
        if existing.response_body is None:
            raise HTTPException(status_code=409, detail="Idempotent request is still processing.")
        return existing

    record = IdempotencyRecord(
        tenant_id=tenant_id,
        key=key,
        request_hash=request_hash,
    )
    db.add(record)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return verify_or_create_record(db, tenant_id, key, payload)

    db.refresh(record)
    return None


def store_response(
    db: Session,
    tenant_id: str,
    key: str,
    response_body: dict[str, Any],
    status_code: int,
) -> None:
    record = (
        db.query(IdempotencyRecord)
        .filter(
            IdempotencyRecord.tenant_id == tenant_id,
            IdempotencyRecord.key == key,
        )
        .one_or_none()
    )
    if not record:
        raise HTTPException(status_code=500, detail="Idempotency record missing.")
    record.response_body = response_body
    record.status_code = status_code
    db.commit()
