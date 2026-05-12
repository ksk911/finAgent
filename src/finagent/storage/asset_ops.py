"""Unified asset layer operations (sync)."""
import logging
from dataclasses import asdict
from datetime import date, datetime, timezone
from difflib import SequenceMatcher

from sqlalchemy import select, delete

from finagent.storage.database import get_session
from finagent.storage.models import UserAsset
from finagent.models.mf import MFHolding, MFTransaction

log = logging.getLogger("finagent.storage")


def _scheme_match(verified_name: str, declared_name: str) -> bool:
    """Fuzzy-match scheme names."""
    if not verified_name or not declared_name:
        return False
    v = verified_name.lower().split(" - ")[0].strip()
    d = declared_name.lower().split(" - ")[0].strip()
    if v.startswith(d) or d.startswith(v):
        return True
    return SequenceMatcher(None, v, d).ratio() > 0.75


def _holding_to_asset_data(h: MFHolding) -> dict:
    """Convert MFHolding to dict for storage."""
    data = asdict(h)
    for t in data.get("transactions", []):
        if hasattr(t.get("date"), "isoformat"):
            t["date"] = t["date"].isoformat()
    return data


def _asset_to_holding(d: dict) -> MFHolding:
    """Convert stored dict → MFHolding."""
    txns = [
        MFTransaction(
            date=date.fromisoformat(t["date"]) if isinstance(t.get("date"), str) else t.get("date", date.today()),
            description=t.get("description", ""),
            amount=float(t.get("amount", 0)),
            units=t.get("units"),
            nav=t.get("nav"),
            balance=t.get("balance"),
            type=t.get("type", ""),
        )
        for t in d.get("transactions", [])
    ]
    return MFHolding(
        scheme_name=d.get("scheme_name") or d.get("scheme", ""),
        folio=d.get("folio", ""),
        amc=d.get("amc", ""),
        isin=d.get("isin", ""),
        amfi_code=d.get("amfi_code", ""),
        plan=d.get("plan", ""),
        rta=d.get("rta", ""),
        units=float(d.get("units") or 0),
        nav=float(d.get("nav") or 0),
        current_value=float(d.get("current_value") or 0),
        invested_value=float(d.get("invested_value") or 0),
        expense_ratio=float(d.get("expense_ratio") or 0),
        annual_expense=float(d.get("annual_expense") or 0),
        category=d.get("category", ""),
        nav_date=d.get("nav_date", ""),
        day_change=float(d.get("day_change", 0)),
        day_change_pct=float(d.get("day_change_pct", 0)),
        morningstar=int(d.get("morningstar", 0)),
        aum=float(d.get("aum", 0)),
        risk_label=d.get("risk_label", ""),
        xirr=float(d.get("xirr", 0)),
        tax_section=d.get("tax_section", ""),
        transactions=txns,
    )


def reconcile_and_save(user_id: int, asset_type: str, verified_items: list,
                       source_detail: str = "cas_upload") -> dict:
    """Save verified assets, reconciling against existing declared entries."""
    now = datetime.now(timezone.utc)
    replaced, new = 0, 0

    with get_session() as db:
        declared_rows = db.execute(
            select(UserAsset).where(
                UserAsset.user_id == user_id,
                UserAsset.asset_type == asset_type,
                UserAsset.source == "declared"
            )
        ).scalars().all()

        declared = [(r.id, r.data or {}) for r in declared_rows]
        matched_ids = set()

        # Delete existing verified entries (full replace on re-upload)
        db.execute(
            delete(UserAsset).where(
                UserAsset.user_id == user_id,
                UserAsset.asset_type == asset_type,
                UserAsset.source == "verified"
            )
        )

        for item in verified_items:
            if isinstance(item, MFHolding):
                data = _holding_to_asset_data(item)
                match_name = item.scheme_name
            else:
                data = item
                match_name = item.get("scheme_name", item.get("scheme", ""))

            for did, dd in declared:
                if did in matched_ids:
                    continue
                d_name = dd.get("scheme_name") or dd.get("scheme", "")
                if asset_type == "mf" and _scheme_match(match_name, d_name):
                    matched_ids.add(did)
                    replaced += 1
                    break
            else:
                new += 1

            db.add(UserAsset(
                user_id=user_id,
                asset_type=asset_type,
                data=data,
                source="verified",
                source_detail=source_detail,
                verified_at=now
            ))

        for did in matched_ids:
            db.execute(delete(UserAsset).where(UserAsset.id == did))

        db.commit()

    total = len(verified_items)
    log.info(f"[reconcile] {asset_type}: saved {total} verified ({replaced} replaced declared, {new} new)")
    return {"saved": total, "replaced": replaced, "new": new}


def load_mf_assets(user_id: int) -> list[MFHolding]:
    """Load all MF assets as MFHolding objects."""
    with get_session() as db:
        rows = db.execute(
            select(UserAsset).where(
                UserAsset.user_id == user_id,
                UserAsset.asset_type == "mf"
            )
        ).scalars().all()

        holdings = []
        for row in rows:
            d = row.data or {}
            d["_source"] = row.source
            h = _asset_to_holding(d)
            if h.current_value > 0 or h.units > 0 or (h.scheme_name and row.source == "declared"):
                holdings.append(h)
        return holdings


def clear_mf_assets(user_id: int):
    """Clear all MF assets for a user."""
    with get_session() as db:
        db.execute(
            delete(UserAsset).where(
                UserAsset.user_id == user_id,
                UserAsset.asset_type.in_(["mf", "mf_declared", "mf_sips"])
            )
        )
        db.commit()


def save_assets(user_id: int, asset_type: str, items: list[dict], source: str = None) -> int:
    """Save assets, replacing existing entries of the same type."""
    with get_session() as db:
        if source:
            db.execute(delete(UserAsset).where(
                UserAsset.user_id == user_id,
                UserAsset.asset_type == asset_type,
                UserAsset.source == source
            ))
        else:
            db.execute(delete(UserAsset).where(
                UserAsset.user_id == user_id,
                UserAsset.asset_type == asset_type
            ))
        for item in items:
            db.add(UserAsset(
                user_id=user_id,
                asset_type=asset_type,
                data=item,
                source=source or "declared"
            ))
        db.commit()
    return len(items)


def load_assets(user_id: int, asset_type: str = None) -> list[dict]:
    """Load assets for a user, optionally filtered by type."""
    with get_session() as db:
        query = select(UserAsset).where(UserAsset.user_id == user_id)
        if asset_type:
            query = query.where(UserAsset.asset_type == asset_type)
        rows = db.execute(query).scalars().all()

        return [
            {
                "id": r.id,
                "asset_type": r.asset_type,
                **(r.data or {}),
                "updated_at": r.created_at.isoformat() if r.created_at else None
            }
            for r in rows
        ]


def clear_assets(user_id: int):
    """Clear all user assets."""
    with get_session() as db:
        db.execute(delete(UserAsset).where(UserAsset.user_id == user_id))
        db.commit()
