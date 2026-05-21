"""Profile extraction persistence — structural helpers for applying extracted data.

Moved from agents/onboarding.py::apply_extractions. These helpers take
already-structured data and persist it to the database via the asset and
profile storage layers. They do NOT call any LLM.

The LLM-based extraction function (extract_profile_data) has been removed
in Milestone D. Profile collection is now performed exclusively by the ACP
agent calling the profile_collect MCP tool.

Validates: Requirement 16.1, 16.5
"""

import logging
from typing import Any

from finagent.models.profile import UserProfile
from finagent.storage.asset_ops import save_assets, load_assets
from finagent.storage.profile_ops import load_profile, update_profile

log = logging.getLogger("finagent.storage.profile_extraction_ops")


def _strip_nulls(item: dict) -> dict:
    """Replace None values with safe defaults (0 for numbers, '' for strings)."""
    STR_KEYS = {"bank", "type", "location", "maturity", "tax_saver", "scheme"}
    out = {}
    for k, v in item.items():
        if v is None:
            out[k] = "" if k in STR_KEYS else 0
        else:
            out[k] = v
    return out


def apply_extractions(user_id: int, extractions: dict) -> bool:
    """Apply extracted/structured data to a user's profile and assets.

    This is the persistence logic that takes already-structured data and
    saves it to the database. It does NOT call any LLM.

    Parameters
    ----------
    user_id : int
        The authenticated user whose profile is being updated.
    extractions : dict
        A dictionary of structured fields to persist. Supports:
        - Scalar profile fields (name, age, income, etc.)
        - esop_* fields → saved to user_assets(esop)
        - epf_balance, ppf_balance, etc. → saved to user_assets(epf_ppf)
        - nps_balance, nps_contribution → saved to user_assets(nps)
        - mf_sips: list[dict] → saved to user_assets(mf)
        - fds: list[dict] → saved to user_assets(fd)
        - gold: list[dict] → saved to user_assets(gold)
        - real_estate: list[dict] → saved to user_assets(realestate)
        - loans: list[dict] → saved to profile.loans

    Returns
    -------
    bool
        True if any data was changed, False otherwise.
    """
    profile = load_profile(user_id)
    if profile is None:
        profile = UserProfile(user_id=user_id)

    changed = False

    # Handle ESOP/RSU fields → save to user_assets
    esop_keys = {k: v for k, v in extractions.items() if k.startswith("esop_") and v is not None}
    if esop_keys:
        changed |= _apply_esop(user_id, esop_keys)

    # Handle EPF/PPF fields → save to user_assets
    epf_ppf_keys = {
        k: v for k, v in extractions.items()
        if k in ("epf_balance", "ppf_balance", "epf_contribution", "ppf_contribution")
        and v is not None
    }
    if epf_ppf_keys:
        changed |= _apply_epf_ppf(user_id, epf_ppf_keys)

    # Handle NPS fields → save to user_assets
    nps_keys = {
        k: v for k, v in extractions.items()
        if k in ("nps_balance", "nps_contribution") and v is not None
    }
    if nps_keys:
        changed |= _apply_nps(user_id, nps_keys)

    # Handle declared MF SIPs → save to user_assets
    mf_sips = extractions.get("mf_sips")
    if isinstance(mf_sips, list) and mf_sips:
        changed |= _apply_mf_sips(user_id, mf_sips)

    # Handle FDs → save to user_assets
    fds = extractions.get("fds")
    if isinstance(fds, list) and fds:
        changed |= _apply_fds(user_id, fds)

    # Handle Gold → save to user_assets
    gold_items = extractions.get("gold")
    if isinstance(gold_items, list) and gold_items:
        changed |= _apply_gold(user_id, gold_items)

    # Handle Real Estate → save to user_assets
    re_items = extractions.get("real_estate")
    if isinstance(re_items, list) and re_items:
        changed |= _apply_real_estate(user_id, re_items)

    # Handle scalar profile fields
    changed |= _apply_profile_fields(profile, extractions)

    return changed


def _apply_esop(user_id: int, esop_keys: dict) -> bool:
    """Persist ESOP/RSU data to user_assets."""
    esop_data = {}
    key_map = {
        "esop_company": "company",
        "esop_vested": "vested",
        "esop_unvested": "unvested",
        "esop_next_vesting": "next_vesting",
    }
    for k, v in esop_keys.items():
        field = key_map.get(k)
        if field:
            esop_data[field] = v
    if not esop_data:
        return False

    existing = load_assets(user_id, "esop")
    # Match by company if updating existing
    matched = None
    if existing and "company" in esop_data:
        matched = next(
            (e for e in existing if str(e.get("company", "")).lower() == str(esop_data["company"]).lower()),
            None,
        )
    if matched:
        clean = {k: v for k, v in matched.items() if k not in ("id", "asset_type")}
        clean.update(esop_data)
        items = [{k: v for k, v in e.items() if k not in ("id", "asset_type")} for e in existing]
        idx = next(i for i, e in enumerate(existing) if e is matched)
        items[idx] = clean
    else:
        items = [{k: v for k, v in e.items() if k not in ("id", "asset_type")} for e in existing]
        items.append(esop_data)
    save_assets(user_id, "esop", items)
    log.info("[profile_extraction] saved esop data: %s", esop_data)
    return True


def _apply_epf_ppf(user_id: int, epf_ppf_keys: dict) -> bool:
    """Persist EPF/PPF data to user_assets."""
    existing = load_assets(user_id, "epf_ppf")
    current = {k: v for k, v in existing[0].items() if k not in ("id", "asset_type")} if existing else {}
    current.update(epf_ppf_keys)
    save_assets(user_id, "epf_ppf", [current])
    log.info("[profile_extraction] saved epf_ppf data: %s", epf_ppf_keys)
    return True


def _apply_nps(user_id: int, nps_keys: dict) -> bool:
    """Persist NPS data to user_assets."""
    existing = load_assets(user_id, "nps")
    current = {k: v for k, v in existing[0].items() if k not in ("id", "asset_type")} if existing else {}
    current.update(nps_keys)
    save_assets(user_id, "nps", [current])
    log.info("[profile_extraction] saved nps data: %s", nps_keys)
    return True


def _apply_mf_sips(user_id: int, mf_sips: list[dict]) -> bool:
    """Persist declared MF SIPs to user_assets."""
    existing = load_assets(user_id, "mf")
    existing_schemes = {
        (e.get("scheme") or e.get("scheme_name", "")).lower()
        for e in existing
        if e.get("source") == "declared"
    }
    new_items = [
        {k: v for k, v in e.items() if k not in ("id", "asset_type")}
        for e in existing
        if e.get("source") == "declared"
    ]
    for sip in mf_sips:
        if not isinstance(sip, dict) or not sip.get("scheme"):
            continue
        # Skip entries with only a scheme name — no actionable data.
        has_data = any(sip.get(k) for k in ("monthly_sip", "current_value", "units", "allocation_pct"))
        if not has_data and sip["scheme"].lower() not in existing_schemes:
            continue
        if sip["scheme"].lower() in existing_schemes:
            # Update existing
            for item in new_items:
                if (item.get("scheme") or "").lower() == sip["scheme"].lower():
                    item.update(sip)
                    break
        else:
            new_items.append(sip)
    save_assets(user_id, "mf", new_items, source="declared")
    log.info("[profile_extraction] saved %d declared MF SIPs", len(mf_sips))
    return True


def _apply_fds(user_id: int, fds: list[dict]) -> bool:
    """Persist FD data to user_assets."""
    existing = load_assets(user_id, "fd")
    existing_banks = {e.get("bank", "").lower() for e in existing}
    new_items = [{k: v for k, v in e.items() if k not in ("id", "asset_type")} for e in existing]
    for fd in fds:
        if not isinstance(fd, dict) or not fd.get("bank"):
            continue
        fd = _strip_nulls(fd)
        if fd["bank"].lower() in existing_banks:
            for item in new_items:
                if item.get("bank", "").lower() == fd["bank"].lower():
                    item.update(fd)
                    break
        else:
            new_items.append(fd)
    save_assets(user_id, "fd", new_items)
    log.info("[profile_extraction] saved %d FDs", len(fds))
    return True


def _apply_gold(user_id: int, gold_items: list[dict]) -> bool:
    """Persist gold data to user_assets."""
    existing = load_assets(user_id, "gold")
    new_items = [{k: v for k, v in e.items() if k not in ("id", "asset_type")} for e in existing]
    for g in gold_items:
        if not isinstance(g, dict):
            continue
        g = _strip_nulls(g)
        # Normalize: extraction may use current_value, storage uses value
        if "current_value" in g and "value" not in g:
            g["value"] = g.pop("current_value")
        g_type = str(g.get("type", "")).lower()
        matched = next(
            (i for i, e in enumerate(new_items) if str(e.get("type", "")).lower() == g_type),
            None,
        )
        if matched is not None:
            new_items[matched].update(g)
        else:
            new_items.append(g)
    save_assets(user_id, "gold", new_items)
    log.info("[profile_extraction] saved %d gold entries", len(gold_items))
    return True


def _apply_real_estate(user_id: int, re_items: list[dict]) -> bool:
    """Persist real estate data to user_assets."""
    existing = load_assets(user_id, "realestate")
    new_items = [{k: v for k, v in e.items() if k not in ("id", "asset_type")} for e in existing]
    for prop in re_items:
        if not isinstance(prop, dict):
            continue
        prop = _strip_nulls(prop)
        loc = str(prop.get("location", "")).lower()
        matched = (
            next(
                (i for i, e in enumerate(new_items) if str(e.get("location", "")).lower() == loc),
                None,
            )
            if loc
            else None
        )
        if matched is not None:
            new_items[matched].update(prop)
        else:
            new_items.append(prop)
    save_assets(user_id, "realestate", new_items)
    log.info("[profile_extraction] saved %d real estate entries", len(re_items))
    return True


def _apply_profile_fields(profile: UserProfile, extractions: dict) -> bool:
    """Apply scalar profile fields and loans to the profile."""
    FIELD_MAP = {
        "name", "age", "dependents", "occupation", "employer", "risk_tolerance",
        "location", "marital_status", "kids",
        "dependent_parents", "parents_health_insurance",
        "monthly_income", "annual_bonus", "spouse_income", "other_income",
        "annual_rsu", "monthly_sip",
        "total_monthly_expenses", "rent", "groceries", "utilities", "dining",
        "annual_big_ticket", "emis",
        "term_cover", "term_premium", "health_cover", "health_premium",
        "health_employer_only",
        "tax_regime", "section_80c_used",
    }
    STR_FIELDS = {
        "name", "occupation", "employer", "risk_tolerance", "tax_regime",
        "location", "marital_status", "dependent_parents", "parents_health_insurance",
    }

    changed = False
    updates = {}

    for key, value in extractions.items():
        if key == "loans" and isinstance(value, list):
            profile.loans = [_strip_nulls(l) if isinstance(l, dict) else l for l in value]
            # Loans are saved via save_assets
            loan_items = [_strip_nulls(l) if isinstance(l, dict) else l for l in value]
            save_assets(profile.user_id, "loan", loan_items)
            changed = True
        elif key in FIELD_MAP and value is not None:
            if isinstance(value, str) and key not in STR_FIELDS:
                try:
                    value = float(value.replace(",", ""))
                except ValueError:
                    continue
            old = getattr(profile, key, None)
            if old != value:
                updates[key] = value
                changed = True

    if updates:
        update_profile(profile.user_id, updates)

    return changed


def apply_card_data(user_id: int, card_type: str, prefill: dict) -> dict:
    """Apply structured card data for a specific asset type.

    This is the persistence logic from the legacy collect_profile_data action.
    It handles merging with existing data and saving new items.

    Parameters
    ----------
    user_id : int
        The authenticated user.
    card_type : str
        The asset type (fd, realestate, gold, esop, loan, epf_ppf, nps, stocks,
        insurance, tax, mf).
    prefill : dict
        The structured data to persist.

    Returns
    -------
    dict
        Result with keys: saved (bool), message (str), data (dict).
    """
    VALID_TYPES = {
        "fd", "realestate", "gold", "esop", "loan",
        "epf_ppf", "nps", "stocks", "insurance", "tax", "mf",
    }
    TYPE_ALIASES = {
        "provident_fund": "epf_ppf", "pf": "epf_ppf", "epf": "epf_ppf", "ppf": "epf_ppf",
        "stock": "stocks", "demat": "stocks", "equity": "stocks",
        "life_insurance": "insurance", "health_insurance": "insurance",
        "real_estate": "realestate", "property": "realestate",
        "fixed_deposit": "fd", "savings": "fd", "emergency_fund": "fd", "liquid_fund": "fd",
        "mutual_fund": "mf", "sip": "mf",
    }
    REQUIRED_FIELDS = {
        "fd": {"bank", "amount", "rate"},
        "realestate": {"type", "location", "current_value"},
        "gold": {"type", "value"},
        "esop": {"company", "vested"},
        "loan": {"loan_type", "principal", "emi"},
        "epf_ppf": {"epf_balance"},
        "nps": {"nps_balance"},
        "stocks": {"demat_value"},
        "insurance": {"type", "cover"},
        "tax": {"regime"},
        "mf": {"scheme"},
    }

    card_type = TYPE_ALIASES.get(card_type.lower(), card_type.lower())
    if card_type not in VALID_TYPES:
        return {"saved": False, "message": f"Unknown card type '{card_type}'."}

    if not prefill or not isinstance(prefill, dict):
        return {"saved": False, "message": "No data provided."}

    # Load existing data for this type
    existing = load_assets(user_id, card_type)
    required = REQUIRED_FIELDS.get(card_type, set())

    # If user has existing data and prefill is partial → merge update
    if existing and prefill and not required.issubset(prefill.keys()):
        target = existing[0]
        # Try to match by identifying field
        for key in ("loan_type", "bank", "company", "type"):
            if key in prefill:
                match = [e for e in existing if e.get(key) == prefill[key]]
                if match:
                    target = match[0]
                    break
        # Merge: existing fields + new fields overlay
        merged = {k: v for k, v in target.items() if k not in ("id", "asset_type")}
        merged.update(prefill)
        # Rebuild full list with the updated item
        all_items = []
        for e in existing:
            item = {k: v for k, v in e.items() if k not in ("id", "asset_type")}
            if e is target:
                item = merged
            all_items.append(item)
        save_assets(user_id, card_type, all_items)
        log.info("[profile_card] merge-updated %s for user %s", card_type, user_id)
        return {"saved": True, "message": f"Updated your {card_type} profile.", "data": merged}

    # Has all required fields → save as new item
    has_all = required and required.issubset(prefill.keys())
    if has_all:
        items = [{k: v for k, v in e.items() if k not in ("id", "asset_type")} for e in existing]
        items.append(prefill)
        save_assets(user_id, card_type, items)
        log.info("[profile_card] saved new %s for user %s", card_type, user_id)
        return {"saved": True, "message": "Saved to your profile.", "data": prefill}

    # Partial data — still save what we have (the agent has already extracted it)
    items = [{k: v for k, v in e.items() if k not in ("id", "asset_type")} for e in existing]
    items.append(prefill)
    save_assets(user_id, card_type, items)
    log.info("[profile_card] saved partial %s for user %s", card_type, user_id)
    return {"saved": True, "message": f"Saved {card_type} data to your profile.", "data": prefill}


# ---------------------------------------------------------------------------
# Convenience wrapper: accepts UserProfile object, mutates it in-place
# ---------------------------------------------------------------------------


def apply_extractions_to_profile(profile: UserProfile, extractions: dict) -> bool:
    """Apply extracted data to a UserProfile object, mutating it in-place.

    Delegates to apply_extractions(user_id, ...) for persistence, then
    refreshes the in-memory profile object so callers see the updates.

    Parameters
    ----------
    profile : UserProfile
        The profile object to update. Must have a valid user_id.
    extractions : dict
        Structured fields to persist (same format as apply_extractions).

    Returns
    -------
    bool
        True if any data was changed.
    """
    changed = apply_extractions(profile.user_id, extractions)
    if changed:
        refreshed = load_profile(profile.user_id)
        if refreshed:
            for attr in vars(refreshed):
                if not attr.startswith("_"):
                    setattr(profile, attr, getattr(refreshed, attr))
    return changed
