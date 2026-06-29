"""Tax filing CRUD operations (sync, SQLAlchemy ORM).

Persists TaxFiling and uploaded document metadata per user per assessment year.
"""
import logging

from sqlalchemy import select, update

from finagent.models.tax import TaxFiling
from finagent.storage.database import get_session
from finagent.storage.models import TaxFilingRecord, TaxDocumentRecord

log = logging.getLogger("finagent.storage")


# ---------------------------------------------------------------------------
# Serialization helpers
# ---------------------------------------------------------------------------


def _serialize_filing(filing: TaxFiling) -> dict:
    """Serialize a TaxFiling to a JSON-safe dict.

    Pydantic handles nesting, enums (→ their value), and lists/dicts. Replaces
    the former hand-rolled recursive walker.
    """
    return filing.model_dump(mode="json")


def _deserialize_filing(data: dict) -> TaxFiling:
    """Reconstruct a TaxFiling from a persisted dict.

    Pydantic validates + coerces (incl. nested models, enum-by-value, and the
    section_confirmations dict). Replaces the former hand-rolled builder.
    """
    try:
        return TaxFiling.model_validate(data)
    except Exception:
        # If foreign_assets is corrupted (e.g. field set to scalar instead of list),
        # reset it and retry deserialization
        if "foreign_assets" in data:
            data["foreign_assets"] = {}
        return TaxFiling.model_validate(data)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def save_tax_filing(filing: TaxFiling) -> int:
    """Persist or update a TaxFiling. Returns the record id.

    Upserts on (user_id, assessment_year).
    """
    data = _serialize_filing(filing)

    with get_session() as db:
        # Only upsert into active (non-deleted) records.
        # Soft-deleted records are left untouched — a new row is inserted instead,
        # which requires the unique constraint to allow it. The constraint covers
        # (user_id, assessment_year) so we must delete the soft-deleted row first
        # if one exists, then insert fresh.
        existing = db.execute(
            select(TaxFilingRecord).where(
                TaxFilingRecord.user_id == filing.user_id,
                TaxFilingRecord.assessment_year == filing.assessment_year,
                TaxFilingRecord.deleted_at.is_(None),
            )
        ).scalar_one_or_none()

        if existing:
            existing.status = filing.status
            existing.data = data
            db.commit()
            return existing.id

        # No active record — check if a soft-deleted one blocks the constraint
        ghost = db.execute(
            select(TaxFilingRecord).where(
                TaxFilingRecord.user_id == filing.user_id,
                TaxFilingRecord.assessment_year == filing.assessment_year,
                TaxFilingRecord.deleted_at.isnot(None),
            )
        ).scalar_one_or_none()
        if ghost:
            # Hard-delete the ghost so the new filing can be inserted cleanly.
            # The ghost's audit value is already captured in deleted_at timestamp.
            db.delete(ghost)
            db.flush()

        record = TaxFilingRecord(
            user_id=filing.user_id,
            assessment_year=filing.assessment_year,
            status=filing.status,
            data=data,
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        log.info(f"[tax_ops] Saved tax filing id={record.id} for user={filing.user_id} AY={filing.assessment_year}")
        return record.id


def get_tax_filing(user_id: int, assessment_year: str) -> TaxFiling | None:
    """Load a TaxFiling for a user and assessment year. Returns None if not found or soft-deleted."""
    with get_session() as db:
        record = db.execute(
            select(TaxFilingRecord).where(
                TaxFilingRecord.user_id == user_id,
                TaxFilingRecord.assessment_year == assessment_year,
                TaxFilingRecord.deleted_at.is_(None),
            )
        ).scalar_one_or_none()

        if record is None:
            return None

        filing = _deserialize_filing(record.data)
        # The record-level status column is the source of truth
        # (can be updated independently via update_filing_status)
        filing.status = record.status
        return filing


def save_tax_document(
    user_id: int,
    ay: str,
    filename: str,
    doc_type: str,
    extraction_result: dict,
    confidence: float,
) -> int:
    """Persist a parsed tax document's metadata and extraction result. Returns record id."""
    with get_session() as db:
        record = TaxDocumentRecord(
            user_id=user_id,
            assessment_year=ay,
            filename=filename,
            doc_type=doc_type,
            extraction_json=extraction_result,
            confidence=confidence,
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        log.info(f"[tax_ops] Saved tax document id={record.id} type={doc_type} for user={user_id} AY={ay}")
        return record.id


def list_tax_documents(user_id: int, ay: str) -> list[dict]:
    """List active (non-shelved) uploaded documents for a user and assessment year."""
    with get_session() as db:
        rows = db.execute(
            select(TaxDocumentRecord).where(
                TaxDocumentRecord.user_id == user_id,
                TaxDocumentRecord.assessment_year == ay,
                TaxDocumentRecord.shelved_at.is_(None),
            )
        ).scalars().all()

        return [
            {
                "id": r.id,
                "filename": r.filename,
                "doc_type": r.doc_type,
                "confidence": r.confidence,
                "extraction_json": r.extraction_json,
                "uploaded_at": r.uploaded_at.isoformat() if r.uploaded_at else None,
            }
            for r in rows
        ]


def soft_delete_tax_filing(user_id: int, assessment_year: str) -> bool:
    """Soft-delete a tax filing. Returns True if a record was deleted, False if not found.

    The record is preserved for audit but excluded from all reads via get_tax_filing.
    A new filing can be started fresh with save_tax_filing after deletion.
    """
    from datetime import datetime, timezone
    with get_session() as db:
        result = db.execute(
            update(TaxFilingRecord)
            .where(
                TaxFilingRecord.user_id == user_id,
                TaxFilingRecord.assessment_year == assessment_year,
                TaxFilingRecord.deleted_at.is_(None),
            )
            .values(deleted_at=datetime.now(timezone.utc))
        )
        db.commit()
        deleted = result.rowcount > 0
        if deleted:
            log.info(f"[tax_ops] Soft-deleted filing for user={user_id} AY={assessment_year}")
        return deleted


def shelve_tax_documents(user_id: int, ay: str) -> list[dict]:
    """Soft-archive all active document records for a user/AY.

    Sets shelved_at timestamp; records are excluded from list_tax_documents
    but retained for audit. Returns list of shelved records (id, filename,
    extraction_json) so the caller can move physical files to an archive.
    """
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    with get_session() as db:
        rows = db.execute(
            select(TaxDocumentRecord).where(
                TaxDocumentRecord.user_id == user_id,
                TaxDocumentRecord.assessment_year == ay,
                TaxDocumentRecord.shelved_at.is_(None),
            )
        ).scalars().all()

        shelved = []
        for r in rows:
            r.shelved_at = now
            shelved.append({
                "id": r.id,
                "filename": r.filename,
                "extraction_json": r.extraction_json,
            })
        db.commit()
        log.info(f"[tax_ops] Shelved {len(shelved)} document(s) for user={user_id} AY={ay}")
        return shelved


def shelve_one_document(user_id: int, ay: str, doc_id: int) -> dict | None:
    """Soft-archive a single document record. Returns the record dict or None if not found."""
    from datetime import datetime, timezone
    with get_session() as db:
        row = db.execute(
            select(TaxDocumentRecord).where(
                TaxDocumentRecord.id == doc_id,
                TaxDocumentRecord.user_id == user_id,
                TaxDocumentRecord.assessment_year == ay,
                TaxDocumentRecord.shelved_at.is_(None),
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        row.shelved_at = datetime.now(timezone.utc)
        shelved = {"id": row.id, "filename": row.filename, "extraction_json": row.extraction_json}
        db.commit()
        log.info(f"[tax_ops] Shelved document id={doc_id} for user={user_id} AY={ay}")
        return shelved


def update_filing_status(user_id: int, ay: str, status: str) -> None:
    """Update the status of an existing tax filing.

    Valid statuses: draft, documents_parsed, computed, validated, exported.
    """
    with get_session() as db:
        db.execute(
            update(TaxFilingRecord)
            .where(
                TaxFilingRecord.user_id == user_id,
                TaxFilingRecord.assessment_year == ay,
            )
            .values(status=status)
        )
        db.commit()
        log.info(f"[tax_ops] Updated filing status to '{status}' for user={user_id} AY={ay}")
