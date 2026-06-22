"""Tax filing CRUD operations (sync, SQLAlchemy ORM).

Persists TaxFiling and uploaded document metadata per user per assessment year.
"""
import dataclasses
import logging
from enum import Enum

from sqlalchemy import select, update

from finagent.models.tax import (
    TaxFiling,
    TaxRegime,
    ITRForm,
    SalaryIncome,
    CapitalGains,
    OtherIncome,
    InterestIncome,
    DividendIncome,
    WinningsIncome,
    CryptoIncome,
    FreelanceIncome,
    HouseProperty,
    Deductions,
    TaxComputation,
    PersonalInfo,
    SectionConfirmation,
    FieldJudgement,
)
from finagent.storage.database import get_session
from finagent.storage.models import TaxFilingRecord, TaxDocumentRecord

log = logging.getLogger("finagent.storage")


# ---------------------------------------------------------------------------
# Serialization helpers
# ---------------------------------------------------------------------------


def _serialize_filing(filing: TaxFiling) -> dict:
    """Convert a TaxFiling dataclass to a JSON-serializable dict."""

    def _to_dict(obj):
        if obj is None:
            return None
        if isinstance(obj, Enum):
            return obj.value
        if dataclasses.is_dataclass(obj):
            result = {}
            for f in dataclasses.fields(obj):
                val = getattr(obj, f.name)
                result[f.name] = _to_dict(val)
            return result
        if isinstance(obj, list):
            return [_to_dict(item) for item in obj]
        if isinstance(obj, dict):
            return {k: _to_dict(v) for k, v in obj.items()}
        return obj

    return _to_dict(filing)


def _deserialize_filing(data: dict) -> TaxFiling:
    """Reconstruct a TaxFiling dataclass from a persisted dict."""

    def _build_dataclass(cls, d):
        if d is None:
            return None
        kwargs = {}
        for f in dataclasses.fields(cls):
            val = d.get(f.name)
            if val is None:
                # Use default from the dataclass
                continue
            # Handle nested dataclasses
            if f.type in (SalaryIncome, CapitalGains, OtherIncome, Deductions, PersonalInfo,
                          InterestIncome, DividendIncome, WinningsIncome, CryptoIncome,
                          FreelanceIncome, HouseProperty):
                kwargs[f.name] = _build_dataclass(f.type, val)
            elif f.type == TaxComputation:
                kwargs[f.name] = _build_tax_computation(val)
            elif f.type == "TaxComputation | None":
                kwargs[f.name] = _build_tax_computation(val) if val else None
            else:
                kwargs[f.name] = val
        return cls(**kwargs)

    def _build_tax_computation(d: dict | None) -> TaxComputation | None:
        if d is None:
            return None
        kwargs = {}
        for f in dataclasses.fields(TaxComputation):
            val = d.get(f.name)
            if val is None:
                continue
            if f.name == "regime":
                kwargs[f.name] = TaxRegime(val)
            else:
                kwargs[f.name] = val
        return TaxComputation(**kwargs)

    # Top-level fields
    kwargs = {}
    for f in dataclasses.fields(TaxFiling):
        val = data.get(f.name)
        if val is None:
            continue
        if f.name == "personal_info":
            kwargs[f.name] = _build_dataclass(PersonalInfo, val)
        elif f.name == "salary":
            kwargs[f.name] = _build_dataclass(SalaryIncome, val)
        elif f.name == "capital_gains":
            kwargs[f.name] = _build_dataclass(CapitalGains, val)
        elif f.name == "other_income":
            kwargs[f.name] = _build_dataclass(OtherIncome, val)
        elif f.name == "interest_income":
            kwargs[f.name] = _build_dataclass(InterestIncome, val)
        elif f.name == "dividend_income":
            kwargs[f.name] = _build_dataclass(DividendIncome, val)
        elif f.name == "winnings_income":
            kwargs[f.name] = _build_dataclass(WinningsIncome, val)
        elif f.name == "crypto_income":
            kwargs[f.name] = _build_dataclass(CryptoIncome, val)
        elif f.name == "freelance_income":
            kwargs[f.name] = _build_dataclass(FreelanceIncome, val)
        elif f.name == "house_property":
            # Special handling: HouseProperty contains list of HousePropertyEntry
            if val and isinstance(val, dict):
                hp = HouseProperty()
                props = val.get("properties", [])
                if props:
                    from finagent.models.tax import HousePropertyEntry
                    hp.properties = [HousePropertyEntry(**p) if isinstance(p, dict) else p for p in props]
                kwargs[f.name] = hp
            else:
                kwargs[f.name] = HouseProperty()
        elif f.name == "deductions":
            kwargs[f.name] = _build_dataclass(Deductions, val)
        elif f.name == "old_regime":
            kwargs[f.name] = _build_tax_computation(val)
        elif f.name == "new_regime":
            kwargs[f.name] = _build_tax_computation(val)
        elif f.name == "recommended_regime":
            kwargs[f.name] = TaxRegime(val) if val else None
        elif f.name == "itr_form":
            kwargs[f.name] = ITRForm(val) if val else None
        elif f.name == "section_confirmations":
            # Reconstruct dict[str, SectionConfirmation] from serialized data
            if isinstance(val, dict):
                confirmations = {}
                for sec_id, sec_data in val.items():
                    if isinstance(sec_data, dict):
                        judgements = [
                            FieldJudgement(**j) if isinstance(j, dict) else j
                            for j in sec_data.get("judgements", [])
                        ]
                        confirmations[sec_id] = SectionConfirmation(
                            section=sec_data.get("section", sec_id),
                            confirmed_at=sec_data.get("confirmed_at", ""),
                            judgements=judgements,
                            summary=sec_data.get("summary", ""),
                        )
                kwargs[f.name] = confirmations
        else:
            kwargs[f.name] = val

    return TaxFiling(**kwargs)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def save_tax_filing(filing: TaxFiling) -> int:
    """Persist or update a TaxFiling. Returns the record id.

    Upserts on (user_id, assessment_year).
    """
    data = _serialize_filing(filing)

    with get_session() as db:
        existing = db.execute(
            select(TaxFilingRecord).where(
                TaxFilingRecord.user_id == filing.user_id,
                TaxFilingRecord.assessment_year == filing.assessment_year,
            )
        ).scalar_one_or_none()

        if existing:
            existing.status = filing.status
            existing.data = data
            db.commit()
            return existing.id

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
    """Load a TaxFiling for a user and assessment year. Returns None if not found."""
    with get_session() as db:
        record = db.execute(
            select(TaxFilingRecord).where(
                TaxFilingRecord.user_id == user_id,
                TaxFilingRecord.assessment_year == assessment_year,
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
    """List all uploaded tax documents for a user and assessment year.

    Returns a list of dicts with: id, filename, doc_type, confidence, extraction_json, uploaded_at.
    """
    with get_session() as db:
        rows = db.execute(
            select(TaxDocumentRecord).where(
                TaxDocumentRecord.user_id == user_id,
                TaxDocumentRecord.assessment_year == ay,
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
