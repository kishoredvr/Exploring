#!/usr/bin/env python3
"""
instant_answers_api.py — 5-System Multi-Method Instant Answers API Router
=========================================================================
Python 3.10+ / FastAPI / Pydantic v2 safe (NO `from __future__ import annotations`,
all Pydantic models and routes defined at module top-level).

Supports read-only paid/locked Instant Answers reports (test run today, ready
for Razorpay/Cashfree/Stripe checkout integration later):
  - GET  /api/instant/queries          : Public read-only dropdown catalog for landing.html
  - POST /api/instant/bundle           : Creates a locked order/session with Basic Details,
                                         D1/D9/D2 charts, and ALL selected 5-system answers
  - GET  /api/instant/order/{order_id} : Reloads a locked order (supports language/style toggle)
  - POST /api/instant/profile          : Single profile compute (backward compatible)
  - POST /api/instant/answer           : Single question compute (backward compatible)
  - POST /api/instant/reload-queries   : Admin hot-reload of `instant_queries.csv`
"""
import csv
import datetime as _dt
import hashlib
import hmac
import html
import json
import os
import re
from pathlib import Path
import threading
import uuid
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

import astro_engine
import instant_multi_engine
try:
    import ai_narrator
except Exception:
    ai_narrator = None
try:
    import kb_lookup_engine
except Exception:
    kb_lookup_engine = None

_ORDER_LOCK = threading.RLock()
_GCS_ORDER_CLIENT = None


def _web_mod():
    import web_api
    return web_api


def _instant_auth_dep(request: Request) -> Optional[Dict[str, Any]]:
    wm = _web_mod()
    dep = getattr(wm, "_require_instant_user", wm._require_authenticated_user)
    return dep(request)


def _admin_auth_dep(request: Request) -> Optional[Dict[str, Any]]:
    wm = _web_mod()
    dep = getattr(wm, "_require_admin_user", wm._require_authenticated_user)
    return dep(request)


def _is_payment_gateway_required() -> bool:
    return os.environ.get("PAYMENT_GATEWAY_ENABLED", "").strip().lower() in ("1", "true", "yes")


def _max_questions_per_order() -> int:
    try:
        return max(1, min(25, int(os.environ.get("MAX_QUESTIONS_PER_ORDER", "14"))))
    except ValueError:
        return 14


def _max_languages_per_order() -> int:
    """Cap AI re-narration language switches per paid order (prevents free translation abuse)."""
    try:
        return max(1, min(5, int(os.environ.get("MAX_ORDER_LANGUAGES", "2"))))
    except ValueError:
        return 2


def _default_question_price_paise() -> int:
    try:
        inr = float(os.environ.get("DEFAULT_QUESTION_PRICE_INR", "99"))
        return max(100, int(round(inr * 100)))
    except ValueError:
        return 9900


# === LAUNCH_PRICING_V1_START ===
def _env_price_paise(env_key: str, default_inr: float) -> int:
    try:
        val = float(os.environ.get(env_key, str(default_inr)).strip() or default_inr)
        return max(100, int(round(val * 100)))
    except ValueError:
        return int(round(default_inr * 100))


def _is_learner_tier_enabled() -> bool:
    raw = os.environ.get("ASTRO_LEARNER_ENABLED", "true").strip().lower()
    return raw not in ("0", "false", "no", "off", "disabled")


def get_public_pricing_config() -> Dict[str, Any]:
    """Single source of truth for Recommended Launch Prices (Razorpay + UI)."""
    drop_p = _env_price_paise("DROPDOWN_QUESTION_PRICE_INR", 49)
    cust_p = _env_price_paise("CUSTOM_QUESTION_PRICE_INR", 99)
    drop3_p = min(_env_price_paise("DROPDOWN_3PACK_PRICE_INR", 119), drop_p * 3)
    cust3_p = min(_env_price_paise("CUSTOM_3PACK_PRICE_INR", 249), cust_p * 3)

    pro_mo_p = _env_price_paise("ASTRO_PRO_MONTHLY_INR", 499)
    pro_yr_p = _env_price_paise("ASTRO_PRO_ANNUAL_INR", 4999)
    lrn_mo_p = _env_price_paise("ASTRO_LEARNER_MONTHLY_INR", 299)
    lrn_yr_p = _env_price_paise("ASTRO_LEARNER_ANNUAL_INR", 2499)

    gst_note = os.environ.get("PRICING_TAX_NOTE", "Introductory Launch Prices (INR)").strip()

    return {
        "currency": "INR",
        "symbol": "₹",
        "tax_note": gst_note,
        "payment_enabled": _is_payment_gateway_required(),
        "instant": {
            "dropdown_inr": round(drop_p / 100.0, 2),
            "dropdown_paise": drop_p,
            "custom_inr": round(cust_p / 100.0, 2),
            "custom_paise": cust_p,
            "dropdown_3pack_inr": round(drop3_p / 100.0, 2),
            "dropdown_3pack_paise": drop3_p,
            "dropdown_3pack_save_inr": round((drop_p * 3 - drop3_p) / 100.0, 2),
            "custom_3pack_inr": round(cust3_p / 100.0, 2),
            "custom_3pack_paise": cust3_p,
            "custom_3pack_save_inr": round((cust_p * 3 - cust3_p) / 100.0, 2),
        },
        "astrologer": {
            "learner_enabled": _is_learner_tier_enabled(),
            "plans": {
                "pro_monthly": {
                    "code": "pro_monthly",
                    "name": "Astrologer Pro (Monthly)",
                    "role": "astrologer",
                    "billing": "monthly",
                    "duration_days": 30,
                    "price_inr": round(pro_mo_p / 100.0, 2),
                    "price_paise": pro_mo_p,
                    "badge": "Launch Offer",
                },
                "pro_annual": {
                    "code": "pro_annual",
                    "name": "Astrologer Pro (Annual)",
                    "role": "astrologer",
                    "billing": "annual",
                    "duration_days": 365,
                    "price_inr": round(pro_yr_p / 100.0, 2),
                    "price_paise": pro_yr_p,
                    "save_inr": round(max(0, pro_mo_p * 12 - pro_yr_p) / 100.0, 2),
                    "badge": "Best Value · Save 2 Months",
                },
                "learner_monthly": {
                    "code": "learner_monthly",
                    "name": "Astrologer Learner (Monthly)",
                    "role": "astrologer",
                    "billing": "monthly",
                    "duration_days": 30,
                    "price_inr": round(lrn_mo_p / 100.0, 2),
                    "price_paise": lrn_mo_p,
                    "badge": "Study Tier",
                },
                "learner_annual": {
                    "code": "learner_annual",
                    "name": "Astrologer Learner (Annual)",
                    "role": "astrologer",
                    "billing": "annual",
                    "duration_days": 365,
                    "price_inr": round(lrn_yr_p / 100.0, 2),
                    "price_paise": lrn_yr_p,
                    "save_inr": round(max(0, lrn_mo_p * 12 - lrn_yr_p) / 100.0, 2),
                    "badge": "Study Annual",
                },
            },
        },
    }


def calculate_instant_cart_pricing(dropdown_count: int, custom_count: int) -> Dict[str, Any]:
    """Authoritative server-side cart total with automatic 3-pack discounts."""
    cfg = get_public_pricing_config()["instant"]
    dc = max(0, int(dropdown_count or 0))
    cc = max(0, int(custom_count or 0))

    d_packs, d_rem = divmod(dc, 3)
    c_packs, c_rem = divmod(cc, 3)

    d_reg = dc * cfg["dropdown_paise"]
    d_net = d_packs * cfg["dropdown_3pack_paise"] + d_rem * cfg["dropdown_paise"]

    c_reg = cc * cfg["custom_paise"]
    c_net = c_packs * cfg["custom_3pack_paise"] + c_rem * cfg["custom_paise"]

    subtotal_paise = d_reg + c_reg
    total_paise = d_net + c_net
    discount_paise = max(0, subtotal_paise - total_paise)

    line_items: List[Dict[str, Any]] = []
    if d_packs:
        line_items.append({"label": f"3-Dropdown Pack × {d_packs}", "qty": d_packs, "amount_paise": d_packs * cfg["dropdown_3pack_paise"], "amount_inr": round((d_packs * cfg["dropdown_3pack_paise"]) / 100.0, 2)})
    if d_rem:
        line_items.append({"label": f"Dropdown Question × {d_rem}", "qty": d_rem, "amount_paise": d_rem * cfg["dropdown_paise"], "amount_inr": round((d_rem * cfg["dropdown_paise"]) / 100.0, 2)})
    if c_packs:
        line_items.append({"label": f"3-Custom Pack × {c_packs}", "qty": c_packs, "amount_paise": c_packs * cfg["custom_3pack_paise"], "amount_inr": round((c_packs * cfg["custom_3pack_paise"]) / 100.0, 2)})
    if c_rem:
        line_items.append({"label": f"Custom Question × {c_rem}", "qty": c_rem, "amount_paise": c_rem * cfg["custom_paise"], "amount_inr": round((c_rem * cfg["custom_paise"]) / 100.0, 2)})

    return {
        "currency": "INR",
        "symbol": "₹",
        "dropdown_count": dc,
        "custom_count": cc,
        "total_questions": dc + cc,
        "subtotal_paise": subtotal_paise,
        "subtotal_inr": round(subtotal_paise / 100.0, 2),
        "discount_paise": discount_paise,
        "discount_inr": round(discount_paise / 100.0, 2),
        "total_paise": total_paise,
        "total_inr": round(total_paise / 100.0, 2),
        "line_items": line_items,
    }


def get_astrologer_plan_pricing(plan_code: str) -> Optional[Dict[str, Any]]:
    """Lookup authoritative Astrologer subscription plan price for Razorpay checkout."""
    plans = get_public_pricing_config()["astrologer"]["plans"]
    return plans.get(str(plan_code or "").strip().lower())
# === LAUNCH_PRICING_V1_END ===


def _order_signing_secret() -> bytes:
    secret = (
        os.environ.get("ORDER_SIGNING_SECRET", "").strip()
        or os.environ.get("SESSION_SECRET", "").strip()
        or "antharyaami-local-dev-order-seal"
    )
    return secret.encode("utf-8")


def _compute_order_seal(
    order_id: str,
    owner_email: str,
    birth_dict: Dict[str, Any],
    query_ids: List[str],
    paid_question_count: int,
    amount_paise: int,
    payment_id: str,
) -> str:
    """Cryptographic HMAC-SHA256 seal locking birth details, exact paid questions, count & payment_id."""
    canonical = json.dumps(
        {
            "order_id": str(order_id),
            "owner_email": str(owner_email).strip().lower(),
            "birth": birth_dict,
            "query_ids": list(query_ids),
            "paid_question_count": int(paid_question_count),
            "amount_paise": int(amount_paise),
            "payment_id": str(payment_id or ""),
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hmac.new(_order_signing_secret(), canonical, hashlib.sha256).hexdigest()


def _verify_order_seal(rec: Dict[str, Any]) -> bool:
    stored = str(rec.get("integrity_seal") or "")
    if not stored:
        # Backward compatibility for pre-seal test orders when payment gateway is disabled
        return not _is_payment_gateway_required()
    expected = _compute_order_seal(
        order_id=str(rec.get("order_id") or ""),
        owner_email=str(rec.get("owner_email") or ""),
        birth_dict=dict(rec.get("birth") or {}),
        query_ids=list(rec.get("query_ids") or []),
        paid_question_count=int(rec.get("paid_question_count") or len(rec.get("query_ids") or [])),
        amount_paise=int(rec.get("amount_paise") or 0),
        payment_id=str(rec.get("payment_id") or ""),
    )
    return hmac.compare_digest(stored, expected)

# === ANTH_GUEST_REPORT_TOKEN_V1 ===
def make_order_access_token(order_id: str, payment_id: str) -> str:
    oid = str(order_id or "").strip()
    pid = str(payment_id or "").strip()
    if not (oid and pid):
        return ""
    msg = f"instant_view_v1|{oid}|{pid}".encode("utf-8")
    return hmac.new(_order_signing_secret(), msg, hashlib.sha256).hexdigest()[:32]


def verify_order_access_token(rec: Optional[Dict[str, Any]], tok: str) -> bool:
    if not isinstance(rec, dict):
        return False
    t_clean = str(tok or "").strip()
    if len(t_clean) < 16:
        return False
    if str(rec.get("status") or "").strip().lower() != "paid":
        return False
    pid = str(rec.get("payment_id") or "").strip()
    oid = str(rec.get("order_id") or "").strip()
    if not (oid and pid):
        return False
    expected = make_order_access_token(oid, pid)
    return bool(expected) and hmac.compare_digest(expected, t_clean)


def verify_order_access_token_for_id(order_id: str, tok: str) -> bool:
    if not (_is_payment_gateway_required() and order_id and tok):
        return False
    rec = _load_order_record(order_id)
    return verify_order_access_token(rec, tok)



def _claim_gateway_payment_id(payment_id: str, order_id: str) -> bool:
    """
    Atomic anti-replay ledger stored in Auto-Rolling Pure CSV (`data_orders/used_payments_001.csv`):
    ensures one gateway payment_id can unlock AT MOST ONE order_id.
    """
    clean_pid = "".join(ch for ch in str(payment_id or "") if ch.isalnum() or ch in ("_", "-"))
    if not clean_pid:
        return False
    wm = _web_mod()
    with _ORDER_LOCK:
        try:
            import csv_data_store as _cds
            return _cds.claim_payment_csv(wm.DATA_DIR, clean_pid, str(order_id))
        except Exception:
            return False

class InstantBirthInput(BaseModel):
    name: str = "Native"
    date: str
    time: str = "12:00:00"
    place: str = "Guntur"
    country: str = "India"
    lat: float = 16.3067
    lon: float = 80.4365
    tz_hours: float = 5.5
    gender: str = "Male"


class InstantPrefsInput(BaseModel):
    ayanamsha: str = "Traditional Lahiri (Chitrapaksha)"
    node_mode: str = "True Nodes (Rahu & Ketu)"
    siddhanta: str = "Drik Siddhanta (JHora Default)"
    dasha_year: str = "Solar Year (365.2425 days)"
    chart_style: str = "South Indian"
    language: str = "English"


class InstantProfileRequest(BaseModel):
    birth: InstantBirthInput
    prefs: InstantPrefsInput = Field(default_factory=InstantPrefsInput)


class InstantAnswerRequest(BaseModel):
    birth: InstantBirthInput
    prefs: InstantPrefsInput = Field(default_factory=InstantPrefsInput)
    query_id: str = ""
    custom_question: str = ""
    extra: Dict[str, Any] = Field(default_factory=dict)


class InstantBundleRequest(BaseModel):
    birth: InstantBirthInput
    prefs: InstantPrefsInput = Field(default_factory=InstantPrefsInput)
    query_ids: List[str] = Field(default_factory=list)
    custom_questions: List[str] = Field(default_factory=list)


# =============================================================================
# LOCKED ORDER / SESSION PERSISTENCE (LOCAL DATA_DIR + OPTIONAL GCS BACKUP)
# =============================================================================

def _order_local_path(order_id: str) -> Path:
    wm = _web_mod()
    safe_id = "".join(ch for ch in str(order_id) if ch.isalnum() or ch in ("_", "-"))
    return wm.DATA_DIR / "instant_orders" / f"{safe_id}.json"


def _save_order_record(order_id: str, rec: Dict[str, Any]) -> None:
    """Persist order into Auto-Rolling Pure CSV (`data_orders/orders_001.csv` -> `_002.csv` ...) + GCS."""
    wm = _web_mod()
    with _ORDER_LOCK:
        import csv_data_store as _cds
        _cds.save_order_csv(wm.DATA_DIR, order_id, rec)


def _load_order_record(order_id: str) -> Optional[Dict[str, Any]]:
    """Load order from Auto-Rolling Pure CSV (with read-only fallback for legacy pre-migration .json orders)."""
    global _GCS_ORDER_CLIENT
    safe_id = "".join(ch for ch in str(order_id) if ch.isalnum() or ch in ("_", "-"))
    if not safe_id:
        return None
    wm = _web_mod()
    with _ORDER_LOCK:
        try:
            import csv_data_store as _cds
            hit = _cds.load_order_csv(wm.DATA_DIR, safe_id)
            if hit:
                return hit
        except Exception:
            pass

        lp = _order_local_path(safe_id)
        if lp.is_file():
            try:
                return json.loads(lp.read_text(encoding="utf-8"))
            except Exception:
                pass
        bucket_name = os.environ.get("GCS_USERS_BUCKET", "").strip()
        if bucket_name:
            try:
                if _GCS_ORDER_CLIENT is None:
                    from google.cloud import storage  # type: ignore
                    _GCS_ORDER_CLIENT = storage.Client()
                blob = _GCS_ORDER_CLIENT.bucket(bucket_name).blob(f"orders/{safe_id}.json")
                if blob.exists():
                    return json.loads(blob.download_as_text(encoding="utf-8"))
            except Exception:
                pass
    return None

def _discover_available_languages(base_dir: Path) -> List[Dict[str, str]]:
    # PURE_CSV_LANG_DISCOVERY_V2 — strictly English + languages_registry.csv + unregistered lang_*.csv
    langs: List[Dict[str, str]] = [{"name": "English", "display": "English"}]
    seen = {"english"}
    seen_codes = {"en", "english"}
    seen_files = set()
    lang_dir = base_dir / "languages"

    try:
        import csv_data_store as _cds
        for item in _cds.load_languages_registry_csv(base_dir):
            nm = str(item.get("name") or "").strip()
            disp = str(item.get("display") or nm).strip()
            code = str(item.get("code") or "").strip().lower()
            fname = str(item.get("file") or "").strip().lower()
            if code:
                seen_codes.add(code)
            if fname:
                seen_files.add(fname)
            if nm and nm.lower() not in seen:
                seen.add(nm.lower())
                langs.append({"name": nm, "display": disp})
    except Exception:
        pass

    # Fallback: only scan genuine UI pack files (`lang_*.csv`) not already registered in languages_registry.csv
    if lang_dir.is_dir():
        try:
            for csv_fp in sorted(lang_dir.glob("lang_*.csv")):
                code = csv_fp.stem[5:].strip().lower()
                if not code or code in seen_codes or csv_fp.name.lower() in seen_files:
                    continue
                if code in ("template", "sample"):
                    continue
                nm_title = code[:1].upper() + code[1:]
                if nm_title.lower() not in seen:
                    seen.add(nm_title.lower())
                    seen_codes.add(code)
                    langs.append({"name": nm_title, "display": nm_title})
        except Exception:
            pass

    return langs


def _load_csv_language_dict(base_dir: Path, language: str) -> Dict[str, str]:
    # PURE_CSV_LANG_DICT_V2 — load translations exclusively from languages_registry.csv / lang_*.csv
    req = str(language or "English").strip()
    if not req or req.lower() == "english":
        return {}
    lang_dir = base_dir / "languages"
    if not lang_dir.is_dir():
        return {}

    req_base = req.split("(")[0].strip().lower()
    if req_base.startswith("lang_"):
        req_base = req_base[5:].strip()

    target_csv: Optional[Path] = None

    try:
        import csv_data_store as _cds
        for item in _cds.load_languages_registry_csv(base_dir):
            nm = str(item.get("name") or "").strip().lower()
            disp = str(item.get("display") or "").strip().lower()
            code = str(item.get("code") or "").strip().lower()
            if req.lower() in (nm, disp, code) or req_base in (nm, code) or (nm and nm in req_base):
                fn = str(item.get("file") or "").strip()
                if fn and (lang_dir / fn).is_file():
                    target_csv = lang_dir / fn
                    break
    except Exception:
        pass

    if target_csv is None:
        try:
            for fp in sorted(lang_dir.glob("lang_*.csv")):
                st = fp.stem.strip().lower()
                st_clean = st[5:].strip()
                if st == req_base or st_clean == req_base or (st_clean and st_clean in req_base):
                    target_csv = fp
                    break
        except Exception:
            pass

    if target_csv is None or not target_csv.is_file():
        return {}

    terms: Dict[str, str] = {}
    try:
        with target_csv.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.reader(f)
            rows = list(reader)
        if not rows:
            return {}
        # Detect key & value columns flexibly (supports key,value / english,translation / section,key,value)
        header = [c.strip().lower() for c in rows[0]]
        key_idx, val_idx, start_row = 0, 1, 0
        if any(h in ("key", "english", "en", "term", "source", "label") for h in header):
            start_row = 1
            for pref_grp in (("english", "en"), ("term", "source", "label", "key")):
                hit_idx = next((idx for idx, h in enumerate(header) if h in pref_grp), None)
                if hit_idx is not None:
                    key_idx = hit_idx
                    break
            for idx, h in enumerate(header):
                if idx != key_idx and h in ("value", "translation", "translated", "text", "target", "display", req_base):
                    val_idx = idx
                    break
            else:
                val_idx = key_idx + 1 if key_idx + 1 < len(header) else 1

        for r in rows[start_row:]:
            if len(r) <= max(key_idx, val_idx):
                continue
            k = str(r[key_idx] or "").strip()
            v = str(r[val_idx] or "").strip()
            if k and v and k != v:
                terms[k] = v
                terms[k.lower()] = v
            if len(terms) >= 1200:
                break
    except Exception:
        return {}
    return terms


def _render_varga_svgs(chart: Dict[str, Any], style: str, lang: str, vargas=("D1", "D9", "D2")) -> Dict[str, str]:
    wm = _web_mod()
    svg_fn = (
        wm.print_manager.render_varga_south_indian_svg
        if (style or "South Indian") == "South Indian"
        else wm.print_manager.render_varga_north_indian_svg
    )
    name = getattr(chart.get("meta"), "name", "Native")
    out: Dict[str, str] = {}
    for v_code in vargas:
        try:
            out[v_code] = svg_fn(chart, v_code, size=270, lang=lang or "English", client_name=name)
        except Exception:
            try:
                out[v_code] = svg_fn(chart, v_code, size=270, lang="English", client_name=name)
            except Exception as exc:
                out[v_code] = f"<p style='color:#991b1b;font-size:12px;'>Chart {html.escape(v_code)} unavailable: {html.escape(str(exc))}</p>"
    return out


def _build_basic_profile_payload(
    birth: InstantBirthInput,
    prefs: InstantPrefsInput,
    chart: Dict[str, Any],
) -> Dict[str, Any]:
    planets = chart.get("planets") or {}
    asc = planets.get("Ascendant") or {}
    moon = planets.get("Moon") or {}
    sun = planets.get("Sun") or {}
    dasha = chart.get("dasha") or {}
    panch = dict(chart.get("panchanga") or {})
    rashis = astro_engine.RASHIS

    graha_summary = []
    for body in ("Ascendant", "Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"):
        p = planets.get(body)
        if not p:
            continue
        s_num = int(p.get("sign_num", 1) or 1)
        vargas = p.get("vargas") or {}
        d2_s = rashis[(int(vargas.get("D2", s_num)) - 1) % 12]
        d9_s = str(p.get("d9_sign") or rashis[(int(vargas.get("D9", s_num)) - 1) % 12])
        graha_summary.append({
            "body": body + (" (R)" if (p.get("retrograde") and body not in ("Ascendant", "Rahu", "Ketu")) else ""),
            "sign": str(p.get("sign", "-")),
            "dms": str(p.get("dms") or f"{float(p.get('deg_in_sign', 0.0)):.2f}°"),
            "house": f"H{p.get('house', '-')}",
            "nakshatra": f"{p.get('nakshatra', '-')} (P{p.get('pada', '-')})",
            "d2_sign": d2_s,
            "d9_sign": d9_s,
            "dignity": str(p.get("dignity", "-")),
        })

    active_dasha = (
        dasha.get("current_pratyantardasha")
        or dasha.get("current_antardasha")
        or dasha.get("current_mahadasha")
        or dasha.get("balance_at_birth")
        or "Calculated"
    )

    basic_details = {
        "name": birth.name.strip() or "Native",
        "gender": birth.gender or "Male",
        "date": birth.date,
        "time": birth.time,
        "place": f"{birth.place}, {birth.country}".strip(", "),
        "coords": f"Lat {birth.lat:.4f}°, Lon {birth.lon:.4f}°, UTC {birth.tz_hours:+g}",
        "ayanamsha": prefs.ayanamsha,
        "lagna": f"{asc.get('sign', '-')} ({asc.get('dms', '-')}) · {asc.get('nakshatra', '-')} P{asc.get('pada', '-')}",
        "moon": f"{moon.get('sign', '-')} ({moon.get('dms', '-')}) · {moon.get('nakshatra', '-')} P{moon.get('pada', '-')}",
        "sun": f"{sun.get('sign', '-')} ({sun.get('dms', '-')})",
        "active_dasha": active_dasha,
        "balance_at_birth": str(dasha.get("balance_at_birth") or "-"),
        "tithi": str(panch.get("tithi") or "-"),
        "vara": str(panch.get("vara") or panch.get("weekday") or "-"),
        "yoga": str(panch.get("yoga") or "-"),
        "karana": str(panch.get("karana") or "-"),
    }

    charts_svg = _render_varga_svgs(
        chart,
        style=prefs.chart_style or "South Indian",
        lang=prefs.language or "English",
        vargas=("D1", "D9", "D2"),
    )

    sb_planets = (chart.get("shadbala") or {}).get("planets") or {}
    req_defaults = {"Sun": 6.5, "Moon": 6.0, "Mars": 5.0, "Mercury": 7.0, "Jupiter": 6.5, "Venus": 5.5, "Saturn": 5.0}
    dignity_pct_map = {
        "exalted": 125.0,
        "moolatrikona": 115.0,
        "own sign": 112.0,
        "friendly": 100.0,
        "great friend": 108.0,
        "neutral": 90.0,
        "enemy": 78.0,
        "great enemy": 72.0,
        "debilitated": 62.0,
    }
    planetary_strengths: List[Dict[str, Any]] = []
    for body in ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"):
        p = planets.get(body) or {}
        if not p:
            continue
        sb = sb_planets.get(body) or {}
        dig = str(p.get("dignity") or "Neutral")
        retro = bool(p.get("retrograde")) and body not in ("Rahu", "Ketu")
        combust = bool(p.get("combust")) and body not in ("Sun", "Rahu", "Ketu")

        rupas_val = sb.get("rupas")
        if rupas_val is None and sb.get("virupas") is not None:
            rupas_val = float(sb.get("virupas")) / 60.0
        req_val = sb.get("req_rupas") or req_defaults.get(body)
        ratio_pct = sb.get("ratio_pct")
        if ratio_pct is None:
            if rupas_val is not None and req_val:
                ratio_pct = round((float(rupas_val) / float(req_val)) * 100.0, 1)
            else:
                ratio_pct = dignity_pct_map.get(dig.strip().lower(), 90.0)
        else:
            ratio_pct = round(float(ratio_pct), 1)

        if ratio_pct >= 115.0:
            st_lbl, st_band = "Very Strong", "Strong"
        elif ratio_pct >= 100.0:
            st_lbl, st_band = "Strong", "Strong"
        elif ratio_pct >= 85.0:
            st_lbl, st_band = "Moderate", "Moderate"
        else:
            st_lbl, st_band = "Needs Support", "Weak"

        flags: List[str] = []
        if retro:
            flags.append("R")
        if combust:
            flags.append("C")

        planetary_strengths.append({
            "planet": body,
            "flags": ", ".join(flags),
            "sign": str(p.get("sign") or "-"),
            "house": f"H{p.get('house', '-')}",
            "dignity": dig,
            "rupas": round(float(rupas_val), 2) if rupas_val is not None else None,
            "req_rupas": round(float(req_val), 1) if (req_val is not None and body in req_defaults) else None,
            "strength_pct": ratio_pct,
            "rank": sb.get("rank"),
            "status": st_lbl,
            "band": st_band,
        })

    return {
        "basic_details": basic_details,
        "charts_svg": charts_svg,
        "graha_summary": graha_summary,
        "planetary_strengths": planetary_strengths,
    }


# =============================================================================
# QUESTION-APPLICABLE YOGAS (POSITIVE & NEGATIVE) EXTRACTOR
# =============================================================================

_SIGN_LORDS = {
    1: "Mars", 2: "Venus", 3: "Mercury", 4: "Moon",
    5: "Sun", 6: "Mercury", 7: "Venus", 8: "Mars",
    9: "Jupiter", 10: "Saturn", 11: "Saturn", 12: "Jupiter",
}

_NEGATIVE_YOGA_KW = (
    "dosha", "kemadruma", "shakat", "daridra", "chandal", "grahan", "vish",
    "punarphoo", "angarak", "shrapit", "kaal sarp", "kalsarpa", "pitru",
    "arishta", "papakartari", "negativ", "malefic", "challenging", "afflict",
    "drain", "delay", "debilitat", "combust", "obstacle", "sade sati", "manglik",
    "kuja", "nadi dosh", "gandmool", "balarishta", "ava yoga", "duryoga",
)

_CATEGORY_KW_MAP: Dict[str, Tuple[str, ...]] = {
    "Career & Business": ("career", "job", "business", "profession", "authority", "leadership", "status", "raja", "amala", "bhadra", "ruchaka", "sasa", "hamsa", "budhaditya", "gajakesari", "vipareeta", "shrapit", "promotion", "work", "trade"),
    "Marriage & Relationships": ("marriage", "spouse", "partner", "love", "relationship", "malavya", "hamsa", "mangal", "manglik", "kuja", "vish", "punarphoo", "angarak", "grahan", "venus", "harmony", "kalatra"),
    "Wealth & Property": ("wealth", "money", "dhana", "lakshmi", "finance", "savings", "property", "land", "house", "vehicle", "asset", "malavya", "ruchaka", "chandra-mangala", "gajakesari", "daridra", "shakat", "kemadruma", "debt", "drain", "prosperity"),
    "Foreign & Relocation": ("foreign", "abroad", "travel", "overseas", "relocation", "visa", "rahu", "sasa", "vipareeta", "dharma", "shrapit", "settlement"),
    "Education & Learning": ("education", "study", "exam", "intellect", "wisdom", "saraswati", "vidya", "budhaditya", "bhadra", "hamsa", "gajakesari", "chandal", "research", "learning", "scholarship"),
    "Children & Family": ("child", "progeny", "family", "domestic", "parent", "home", "hamsa", "gajakesari", "malavya", "chandal", "grahan", "mangal", "pitru", "putra"),
    "Health & Vitality": ("health", "vitality", "stamina", "longevity", "recovery", "stress", "mental", "ruchaka", "sasa", "kemadruma", "vish", "grahan", "angarak", "arishta", "vipareeta", "peace"),
    "Year Ahead & Timing": ("raja", "dhana", "gajakesari", "dharma", "vipareeta", "neecha bhanga", "shakat", "shrapit", "vish", "timing", "momentum", "growth"),
    "Doshas & Remedies": ("dosha", "mangal", "manglik", "kuja", "chandal", "grahan", "vish", "angarak", "shrapit", "kaal sarp", "kemadruma", "shakat", "pitru", "neecha bhanga", "hamsa", "gajakesari", "spiritual", "remedy"),
    "Name & Numerology": ("luck", "fortune", "fame", "popularity", "budhaditya", "bhadra", "amala", "gajakesari", "dhana", "lakshmi", "saraswati", "chandal", "grahan"),
}


def _norm_yoga_key(name: str) -> str:
    s = re.sub(r"\([^)]*\)", "", str(name or "").lower())
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    s = re.sub(r"\b(yoga|dosha|dosh|pattern|tendency|pressure)\b", "", s).strip()
    return re.sub(r"\s+", " ", s) or str(name or "").strip().lower()


def _infer_yoga_polarity(name: str, desc: str = "", raw_pol: str = "") -> str:
    rp = str(raw_pol or "").strip().lower()
    if any(k in rp for k in ("neg", "malefic", "dosha", "challeng", "arishta", "bad", "weak", "caution")):
        return "Negative"
    if any(k in rp for k in ("pos", "benefic", "auspicious", "good", "favorable", "raja", "dhana")):
        return "Positive"
    blob = (str(name or "") + " " + str(desc or "")).lower()
    if any(k in blob for k in _NEGATIVE_YOGA_KW):
        return "Negative"
    return "Positive"


def _scan_classical_yogas_from_chart(chart: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Detect core classical positive & negative Vedic yogas directly from planet placements
    so every chart always receives accurate, layman-friendly yoga insights.
    """
    planets = chart.get("planets") or {}
    if not planets:
        return []

    asc = planets.get("Ascendant") or {}
    asc_sign = int(asc.get("sign_num") or 1)

    def _sign(body: str) -> Optional[int]:
        p = planets.get(body)
        if not p or not p.get("sign_num"):
            return None
        return ((int(p["sign_num"]) - 1) % 12) + 1

    def _house(body: str) -> Optional[int]:
        p = planets.get(body)
        if not p:
            return None
        if p.get("house"):
            return int(p["house"])
        s = _sign(body)
        return (((s - asc_sign) % 12) + 1) if s else None

    def _dig(body: str) -> str:
        return str((planets.get(body) or {}).get("dignity") or "Neutral").strip()

    def _house_lord(h_num: int) -> str:
        s_num = ((asc_sign - 1 + (h_num - 1)) % 12) + 1
        return _SIGN_LORDS[s_num]

    found: List[Dict[str, Any]] = []
    kendras = {1, 4, 7, 10}
    trikonas = {5, 9}
    dusthanas = {6, 8, 12}

    moon_s = _sign("Moon")
    sun_s = _sign("Sun")
    jup_s = _sign("Jupiter")
    mer_s = _sign("Mercury")
    ven_s = _sign("Venus")
    mar_s = _sign("Mars")
    sat_s = _sign("Saturn")
    rah_s = _sign("Rahu")
    ket_s = _sign("Ketu")

    moon_h = _house("Moon")
    jup_h = _house("Jupiter")
    mer_h = _house("Mercury")
    ven_h = _house("Venus")
    mar_h = _house("Mars")
    sat_h = _house("Saturn")

    # 1. Gajakesari Yoga (Jupiter in Kendra 1/4/7/10 from Moon)
    if moon_s and jup_s and ((jup_s - moon_s) % 12) in (0, 3, 6, 9):
        found.append({
            "name": "Gajakesari Yoga",
            "polarity": "Positive",
            "effect": "Supports respected reputation, sound judgment, steady growth, and protective guidance in key life choices.",
            "planets": ["Jupiter", "Moon"],
            "houses": [h for h in (jup_h, moon_h) if h],
            "topics": ["Career & Business", "Wealth & Property", "Education & Learning", "Children & Family", "Marriage & Relationships", "Year Ahead & Timing"],
        })

    # 2. Budhaditya Yoga (Sun + Mercury conjunct, Mercury not debilitated)
    if sun_s and mer_s and sun_s == mer_s and _dig("Mercury").lower() != "debilitated":
        found.append({
            "name": "Budhaditya Yoga",
            "polarity": "Positive",
            "effect": "Sharpens practical intelligence, clear communication, and problem-solving strength in studies, career, and commerce.",
            "planets": ["Sun", "Mercury"],
            "houses": [h for h in (_house("Sun"), mer_h) if h],
            "topics": ["Career & Business", "Education & Learning", "Wealth & Property", "Name & Numerology"],
        })

    # 3. Pancha Mahapurusha Yogas (Mars/Mercury/Jupiter/Venus/Saturn strong in Kendra)
    pm_defs = [
        ("Mars", "Ruchaka Yoga", "Gives strong initiative, courage, leadership drive, and supportive momentum for property and career authority.", ["Career & Business", "Wealth & Property", "Health & Vitality"]),
        ("Mercury", "Bhadra Yoga", "Enhances analytical skill, business sense, communication fluency, and strong exam or commercial performance.", ["Career & Business", "Education & Learning", "Wealth & Property", "Name & Numerology"]),
        ("Jupiter", "Hamsa Yoga", "Brings wisdom, ethical fortune, supportive mentors, and lasting harmony across family, career, and prosperity.", ["Career & Business", "Wealth & Property", "Marriage & Relationships", "Children & Family", "Education & Learning", "Doshas & Remedies"]),
        ("Venus", "Malavya Yoga", "Favors relationship warmth, home comforts, vehicles, creative charm, and steady financial enjoyment.", ["Marriage & Relationships", "Wealth & Property", "Children & Family", "Career & Business"]),
        ("Saturn", "Sasa Yoga", "Builds durable long-term career stature, disciplined organizational leadership, property stability, and overseas potential.", ["Career & Business", "Wealth & Property", "Foreign & Relocation", "Health & Vitality"]),
    ]
    for body, y_name, eff, topics in pm_defs:
        bh = _house(body)
        if bh in kendras and _dig(body) in ("Exalted", "Own Sign", "Moolatrikona"):
            found.append({
                "name": y_name,
                "polarity": "Positive",
                "effect": eff,
                "planets": [body],
                "houses": [bh],
                "topics": topics,
            })

    # 4. Dharma-Karmadhipati Yoga (9th & 10th lords conjunct, mutually exchanging, or opposite)
    l9, l10 = _house_lord(9), _house_lord(10)
    s9, s10 = _sign(l9), _sign(l10)
    h9, h10 = _house(l9), _house(l10)
    dk_active = False
    if l9 == l10 and h10 in (1, 4, 5, 7, 9, 10, 11):
        dk_active = True
    elif s9 and s10 and (s9 == s10 or (h9 == 10 and h10 == 9) or ((s9 - s10) % 12 == 6)):
        dk_active = True
    if dk_active:
        found.append({
            "name": "Dharma-Karmadhipati Raja Yoga",
            "polarity": "Positive",
            "effect": "Aligns luck with hard work, strongly favoring career breakthroughs, recognition, and timely opportunities.",
            "planets": list(dict.fromkeys([l9, l10])),
            "houses": [h for h in (h9, h10, 9, 10) if h],
            "topics": ["Career & Business", "Wealth & Property", "Foreign & Relocation", "Year Ahead & Timing"],
        })

    # 5. Dhana Yoga (2nd & 11th lords connected, or 2nd/11th with 5th/9th)
    l2, l11, l5 = _house_lord(2), _house_lord(11), _house_lord(5)
    s2, s11, s5 = _sign(l2), _sign(l11), _sign(l5)
    h2, h11 = _house(l2), _house(l11)
    if (s2 and s11 and (s2 == s11 or (h2 == 11 and h11 == 2))) or (s2 and s5 and s2 == s5) or (s11 and s9 and s11 == s9):
        found.append({
            "name": "Dhana (Wealth) Yoga",
            "polarity": "Positive",
            "effect": "Supports dependable earning capacity, growing savings, and building lasting financial security over time.",
            "planets": list(dict.fromkeys([l2, l11])),
            "houses": [2, 11],
            "topics": ["Wealth & Property", "Career & Business", "Name & Numerology", "Year Ahead & Timing"],
        })

    # 6. Kendra-Trikona Raja Yoga (general, if not already only Dharma-Karmadhipati)
    if not dk_active:
        raja_hit = None
        for kh in (1, 4, 7, 10):
            kl = _house_lord(kh)
            ks = _sign(kl)
            for th in (5, 9):
                tl = _house_lord(th)
                ts = _sign(tl)
                if kl != tl and ks and ts and (ks == ts or (_house(kl) == th and _house(tl) == kh)):
                    raja_hit = (kl, tl, kh, th)
                    break
            if raja_hit:
                break
        if raja_hit:
            found.append({
                "name": "Kendra-Trikona Raja Yoga",
                "polarity": "Positive",
                "effect": "Combines natural talent with fortunate support, helping steady efforts turn into visible progress and stature.",
                "planets": [raja_hit[0], raja_hit[1]],
                "houses": [raja_hit[2], raja_hit[3]],
                "topics": ["Career & Business", "Wealth & Property", "Year Ahead & Timing", "Education & Learning"],
            })

    # 7. Amala Yoga (natural benefic in 10th from Lagna)
    amala_p = [b for b in ("Jupiter", "Venus", "Mercury") if _house(b) == 10]
    if amala_p:
        found.append({
            "name": "Amala Yoga",
            "polarity": "Positive",
            "effect": "Promotes clean professional reputation, goodwill among peers, and lasting respect in your chosen line of work.",
            "planets": amala_p,
            "houses": [10],
            "topics": ["Career & Business", "Wealth & Property", "Name & Numerology"],
        })

    # 8. Chandra-Mangala Yoga (Moon + Mars conjunct)
    if moon_s and mar_s and moon_s == mar_s:
        found.append({
            "name": "Chandra-Mangala Yoga",
            "polarity": "Positive",
            "effect": "Drives strong commercial ambition, quick action, and practical money-making energy when impatience is kept in check.",
            "planets": ["Moon", "Mars"],
            "houses": [h for h in (moon_h, mar_h) if h],
            "topics": ["Wealth & Property", "Career & Business"],
        })

    # 9. Vipareeta Raja Yoga (6th, 8th, or 12th lord in 6/8/12)
    vry_hits = []
    for dh in (6, 8, 12):
        dl = _house_lord(dh)
        dh_pos = _house(dl)
        if dh_pos in dusthanas and dl not in ("Sun", "Moon"):
            vry_hits.append((dl, dh, dh_pos))
    if vry_hits:
        dl, dh, dh_pos = vry_hits[0]
        found.append({
            "name": "Vipareeta Raja Yoga",
            "polarity": "Positive",
            "effect": "Helps you turn unexpected hurdles, delays, or tough competition into surprise breakthroughs and resilience.",
            "planets": [dl],
            "houses": [dh, dh_pos],
            "topics": ["Career & Business", "Wealth & Property", "Foreign & Relocation", "Year Ahead & Timing", "Health & Vitality"],
        })

    # 10. Neecha Bhanga Raja Yoga (debilitated planet with cancellation)
    deb_cancelled = []
    deb_unbalanced = []
    for body in ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"):
        if _dig(body).lower() == "debilitated":
            bs = _sign(body)
            dispositor = _SIGN_LORDS.get(bs) if bs else None
            disp_h = _house(dispositor) if dispositor else None
            disp_dig = _dig(dispositor) if dispositor else ""
            if (disp_h in kendras) or (disp_dig in ("Exalted", "Own Sign")):
                deb_cancelled.append(body)
            else:
                deb_unbalanced.append(body)
    if deb_cancelled:
        found.append({
            "name": "Neecha Bhanga Raja Yoga",
            "polarity": "Positive",
            "effect": "Converts early setbacks or self-doubt into strong comeback success through persistence and experience.",
            "planets": deb_cancelled[:2],
            "houses": [h for h in (_house(deb_cancelled[0]),) if h],
            "topics": ["Career & Business", "Wealth & Property", "Year Ahead & Timing", "Doshas & Remedies"],
        })

    # 11. Saraswati / Vidya Yoga
    if all(_house(b) in (1, 2, 4, 5, 7, 9, 10, 11) for b in ("Jupiter", "Venus", "Mercury") if _house(b)):
        if any(_dig(b) in ("Exalted", "Own Sign", "Moolatrikona", "Friendly", "Great Friend") for b in ("Jupiter", "Mercury")):
            found.append({
                "name": "Saraswati / Vidya Yoga",
                "polarity": "Positive",
                "effect": "Strengthens learning ability, creative expression, exam clarity, and intellectual recognition.",
                "planets": ["Jupiter", "Mercury", "Venus"],
                "houses": [h for h in (jup_h, mer_h, ven_h) if h],
                "topics": ["Education & Learning", "Career & Business", "Name & Numerology"],
            })

    # -------------------- NEGATIVE / CHALLENGING YOGAS --------------------

    # 12. Kemadruma Yoga (strict: no planets in 2/12 or conjunct Moon, and Moon not in Kendra)
    if moon_s and moon_h not in kendras:
        adj_signs = {((moon_s - 2) % 12) + 1, moon_s, (moon_s % 12) + 1}
        has_support = any(_sign(b) in adj_signs for b in ("Mars", "Mercury", "Jupiter", "Venus", "Saturn"))
        if not has_support:
            found.append({
                "name": "Kemadruma Yoga",
                "polarity": "Negative",
                "effect": "Can create occasional emotional ups and downs or feeling unsupported; steady savings and calm daily routines balance it well.",
                "planets": ["Moon"],
                "houses": [moon_h] if moon_h else [],
                "topics": ["Wealth & Property", "Health & Vitality", "Marriage & Relationships", "Doshas & Remedies"],
            })

    # 13. Shakat Yoga (Jupiter in 6/8/12 from Moon, without Kendra cancellation)
    if moon_s and jup_s and ((jup_s - moon_s) % 12) in (5, 7, 11) and moon_h not in kendras:
        found.append({
            "name": "Shakat Yoga",
            "polarity": "Negative",
            "effect": "Can bring cyclical ups and downs in momentum or finances; keeping an emergency buffer and steady planning smooths the swings.",
            "planets": ["Jupiter", "Moon"],
            "houses": [h for h in (jup_h, moon_h) if h],
            "topics": ["Wealth & Property", "Career & Business", "Year Ahead & Timing", "Doshas & Remedies"],
        })

    # 14. Guru Chandal Yoga (Jupiter conjunct Rahu or Ketu)
    if jup_s and (jup_s == rah_s or jup_s == ket_s):
        node = "Rahu" if jup_s == rah_s else "Ketu"
        found.append({
            "name": "Guru Chandal Yoga",
            "polarity": "Negative",
            "effect": "Sparks unconventional thinking but can test patience with mentors or financial judgment; sticking to clear, ethical advice keeps results positive.",
            "planets": ["Jupiter", node],
            "houses": [jup_h] if jup_h else [],
            "topics": ["Education & Learning", "Wealth & Property", "Children & Family", "Career & Business", "Doshas & Remedies"],
        })

    # 15. Grahan Yoga (Sun or Moon conjunct Rahu or Ketu)
    if sun_s and (sun_s == rah_s or sun_s == ket_s):
        found.append({
            "name": "Surya Grahan Yoga",
            "polarity": "Negative",
            "effect": "Can create temporary self-doubt or friction with authority figures; staying calm, transparent, and well-prepared restores confidence.",
            "planets": ["Sun", "Rahu" if sun_s == rah_s else "Ketu"],
            "houses": [h for h in (_house("Sun"),) if h],
            "topics": ["Career & Business", "Health & Vitality", "Children & Family", "Doshas & Remedies"],
        })
    if moon_s and (moon_s == rah_s or moon_s == ket_s):
        found.append({
            "name": "Chandra Grahan Yoga",
            "polarity": "Negative",
            "effect": "Heightens emotional sensitivity and overthinking during stressful phases; restful sleep and grounded decisions help maintain clarity.",
            "planets": ["Moon", "Rahu" if moon_s == rah_s else "Ketu"],
            "houses": [moon_h] if moon_h else [],
            "topics": ["Health & Vitality", "Marriage & Relationships", "Children & Family", "Doshas & Remedies"],
        })

    # 16. Vish / Punarphoo Yoga (Saturn + Moon conjunct)
    if sat_s and moon_s and sat_s == moon_s:
        found.append({
            "name": "Vish / Punarphoo Yoga",
            "polarity": "Negative",
            "effect": "May cause cautious delays in marriage or big decisions and occasional heaviness; steady patience and simple calming habits ease pressure.",
            "planets": ["Saturn", "Moon"],
            "houses": [h for h in (sat_h, moon_h) if h],
            "topics": ["Marriage & Relationships", "Health & Vitality", "Year Ahead & Timing", "Doshas & Remedies"],
        })

    # 17. Angarak Yoga (Mars + Rahu conjunct)
    if mar_s and rah_s and mar_s == rah_s:
        found.append({
            "name": "Angarak Yoga",
            "polarity": "Negative",
            "effect": "Generates intense drive and restlessness; channeling energy into structured goals while avoiding impulsive reactions protects peace and safety.",
            "planets": ["Mars", "Rahu"],
            "houses": [mar_h] if mar_h else [],
            "topics": ["Marriage & Relationships", "Health & Vitality", "Wealth & Property", "Doshas & Remedies"],
        })

    # 18. Shrapit / Karmic Delay Yoga (Saturn + Rahu conjunct)
    if sat_s and rah_s and sat_s == rah_s:
        found.append({
            "name": "Shrapit (Karmic Delay) Yoga",
            "polarity": "Negative",
            "effect": "Can slow down initial progress and require extra persistence before rewards materialize; disciplined step-by-step effort overcomes delays.",
            "planets": ["Saturn", "Rahu"],
            "houses": [sat_h] if sat_h else [],
            "topics": ["Career & Business", "Wealth & Property", "Foreign & Relocation", "Year Ahead & Timing", "Doshas & Remedies"],
        })

    # 19. Mangal / Kuja Dosha (Mars in 1/2/4/7/8/12 without Own/Exalted cancellation)
    if mar_h in (1, 2, 4, 7, 8, 12) and _dig("Mars") not in ("Exalted", "Own Sign", "Moolatrikona"):
        found.append({
            "name": "Mangal (Kuja) Dosha",
            "polarity": "Negative",
            "effect": "Adds high passion and strong expectations in close partnerships; thoughtful compatibility and patient communication keep harmony strong.",
            "planets": ["Mars"],
            "houses": [mar_h, 7],
            "topics": ["Marriage & Relationships", "Children & Family", "Doshas & Remedies"],
        })

    # 20. Financial Drain (Daridra) Tendency (11th lord in 6/8/12)
    if h11 in dusthanas:
        found.append({
            "name": "Daridra (Expense Pressure) Yoga",
            "polarity": "Negative",
            "effect": "Indicates a tendency for unplanned expenses or delayed gains; disciplined budgeting and avoiding risky shortcuts safeguard wealth.",
            "planets": [l11],
            "houses": [11, h11],
            "topics": ["Wealth & Property", "Career & Business", "Doshas & Remedies"],
        })

    return found


def _extract_chart_yogas_pool(
    vedic_chart: Dict[str, Any],
    bundle: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Combine pre-computed Vedic/BNN yogas & doshas with classical chart yoga scans."""
    pool: List[Dict[str, Any]] = []
    seen_keys = set()

    def _add_item(name: str, polarity: str, effect: str, planets=None, houses=None, topics=None):
        nm = str(name or "").strip()
        if not nm or nm.lower() in ("none", "nil", "no dosha", "no major dosha"):
            return
        nk = _norm_yoga_key(nm)
        if not nk or nk in seen_keys:
            return
        seen_keys.add(nk)
        eff = re.sub(r"\s+", " ", str(effect or "")).strip()
        if len(eff) > 190:
            eff = eff[:187].rsplit(" ", 1)[0] + "..."
        pool.append({
            "name": nm,
            "polarity": "Negative" if polarity == "Negative" else "Positive",
            "effect": eff or ("Supportive pattern strengthening this area." if polarity != "Negative" else "Sensitive pattern calling for patience and balanced planning."),
            "planets": list(planets or []),
            "houses": [int(h) for h in (houses or []) if str(h).isdigit()],
            "topics": list(topics or []),
        })

    # 1. Pre-computed yogas from vedic_chart (if present)
    raw_yogas = vedic_chart.get("yogas")
    y_items: List[Any] = []
    if isinstance(raw_yogas, list):
        y_items = raw_yogas
    elif isinstance(raw_yogas, dict):
        for v in raw_yogas.values():
            if isinstance(v, list):
                y_items.extend(v)
    for y in y_items:
        if not isinstance(y, dict):
            continue
        if y.get("present") is False or y.get("active") is False:
            continue
        nm = str(y.get("name") or y.get("yoga") or y.get("title") or "").strip()
        desc = str(y.get("effect") or y.get("description") or y.get("summary") or y.get("meaning") or "").strip()
        pol = _infer_yoga_polarity(nm, desc, str(y.get("polarity") or y.get("nature") or y.get("type") or ""))
        _add_item(nm, pol, desc, planets=y.get("planets"), houses=y.get("houses"))

    # 2. Pre-computed doshas from vedic_chart (if present)
    raw_doshas = vedic_chart.get("doshas")
    d_items: List[Any] = []
    if isinstance(raw_doshas, list):
        d_items = raw_doshas
    elif isinstance(raw_doshas, dict):
        for k, v in raw_doshas.items():
            if isinstance(v, dict):
                v_copy = dict(v)
                v_copy.setdefault("name", k)
                d_items.append(v_copy)
            elif isinstance(v, list):
                d_items.extend(v)
    for d in d_items:
        if not isinstance(d, dict):
            continue
        if d.get("present") is False or str(d.get("status") or "").strip().lower() in ("absent", "none", "no"):
            continue
        nm = str(d.get("name") or d.get("dosha") or "").strip()
        desc = str(d.get("description") or d.get("effect") or d.get("reason") or d.get("remedy") or "").strip()
        _add_item(nm, "Negative", desc, planets=d.get("planets"), houses=d.get("houses"))

    # 3. Classical scanner ensures rich positive & negative yogas even if enriched dict omits them
    for cy in _scan_classical_yogas_from_chart(vedic_chart):
        _add_item(cy["name"], cy["polarity"], cy["effect"], cy.get("planets"), cy.get("houses"), cy.get("topics"))

    # 4. BNN special yogas from bundle (if present)
    if isinstance(bundle, dict):
        bnn_obj = bundle.get("bnn") or {}
        for by in (bnn_obj.get("yogas") or bnn_obj.get("special_yogas") or []):
            if isinstance(by, dict):
                nm = str(by.get("name") or by.get("yoga") or "").strip()
                desc = str(by.get("effect") or by.get("description") or by.get("meaning") or "").strip()
                pol = _infer_yoga_polarity(nm, desc, str(by.get("polarity") or by.get("type") or ""))
                _add_item(nm, pol, desc)

    return pool


def _select_question_yogas(
    yoga_pool: List[Dict[str, Any]],
    qdef: Dict[str, Any],
    ans: Dict[str, Any],
    max_items: int = 4,
) -> List[Dict[str, Any]]:
    """
    Pick up to `max_items` (default 4) most directly applicable positive & negative yogas
    for a specific question so they enrich the reading while fitting cleanly on 1 print page.
    """
    cat = str(qdef.get("category") or "")
    q_houses = set(int(h) for h in (qdef.get("vedic_houses") or []) if str(h).isdigit())
    q_neg_h = set(int(h) for h in (qdef.get("vedic_neg_houses") or []) if str(h).isdigit())
    q_karakas = set(str(k) for k in (qdef.get("vedic_karakas") or []))
    cat_kws = _CATEGORY_KW_MAP.get(cat, ())
    q_text_low = (str(qdef.get("label") or "") + " " + str(qdef.get("description") or "")).lower()

    # Merge any question-specific doshas already attached to `ans`
    candidates: List[Dict[str, Any]] = list(yoga_pool)
    seen_local = {_norm_yoga_key(c["name"]) for c in candidates}
    for d in (ans.get("doshas") or []):
        if not isinstance(d, dict):
            continue
        nm = str(d.get("name") or "").strip()
        nk = _norm_yoga_key(nm)
        if nm and nk not in seen_local:
            seen_local.add(nk)
            eff = str(d.get("description") or d.get("effect") or d.get("remedy") or "Active sensitivity point calling for balanced habits.").strip()
            candidates.append({
                "name": nm,
                "polarity": "Negative",
                "effect": eff[:185],
                "planets": [],
                "houses": [],
                "topics": [cat] if cat else [],
            })

    scored: List[Tuple[float, Dict[str, Any]]] = []
    for y in candidates:
        score = 0.0
        if cat and cat in (y.get("topics") or []):
            score += 5.0
        yh = set(y.get("houses") or [])
        yp = set(y.get("planets") or [])
        score += 2.0 * len(yh & q_houses)
        score += 1.5 * len(yh & q_neg_h)
        score += 2.0 * len(yp & q_karakas)
        y_blob = (y["name"] + " " + y["effect"]).lower()
        for kw in cat_kws:
            if kw in y_blob:
                score += 1.5
        if any(w in y_blob for w in re.findall(r"[a-z]{5,}", q_text_low)[:8]):
            score += 1.0
        # Keep yogas with direct relevance (or strong universal yogas)
        if score >= 1.5:
            scored.append((score, y))

    # If a very clean chart has fewer than 2 matched yogas, include top general chart yogas
    if len(scored) < 2 and candidates:
        scored = [(1.0, y) for y in candidates[:max_items]]

    scored.sort(key=lambda x: (-x[0], x[1]["name"]))

    # Balance Positive & Negative yogas so users see both strengths and watch-outs when applicable
    pos_list = [y for _, y in scored if y["polarity"] == "Positive"]
    neg_list = [y for _, y in scored if y["polarity"] == "Negative"]

    chosen: List[Dict[str, Any]] = []
    if pos_list and neg_list:
        pos_take = 2 if len(neg_list) >= 2 else 3
        chosen.extend(pos_list[:pos_take])
        chosen.extend(neg_list[: max_items - len(chosen)])
        # Fill remaining slot if any
        for y in pos_list[pos_take:] + neg_list[max_items - pos_take:]:
            if len(chosen) >= max_items:
                break
            if y not in chosen:
                chosen.append(y)
    else:
        chosen = [y for _, y in scored[:max_items]]

    return [
        {"name": y["name"], "polarity": y["polarity"], "effect": y["effect"]}
        for y in chosen[:max_items]
    ]


def _attach_ai_narration(
    answers: List[Dict[str, Any]],
    language: str,
    cached_ai_by_lang: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Attach cached or freshly narrated plain-language AI answers (strictly 1 batched call
    for up to 6 uncached questions; 0 calls on order reload, chart style switch, or cache hit).
    """
    lang_key = (language or "English").strip() or "English"
    if isinstance(cached_ai_by_lang, dict) and isinstance(cached_ai_by_lang.get(lang_key), dict):
        cached_entry = cached_ai_by_lang[lang_key]
        narrs = cached_entry.get("items") or {}
        meta = dict(cached_entry.get("meta") or {"used": bool(narrs), "provider": "cache"})
        # Negative cache: if a recent fallback was recorded within 10 mins, skip re-calling AI on F5/style toggle
        fallback_ts = float(cached_entry.get("fallback_ts") or 0.0)
        script_ok = (not narrs) or (ai_narrator is None) or ai_narrator._matches_target_script(narrs, lang_key)
        ver_ok = (not narrs) or all(int((v or {}).get("prompt_version") or 0) >= 14 for v in narrs.values() if isinstance(v, dict))
        if (narrs and script_ok and ver_ok) or ((not narrs) and fallback_ts > 0 and (_dt.datetime.now(_dt.timezone.utc).timestamp() - fallback_ts) < 600.0):
            meta["cached"] = True
            meta["api_calls"] = 0
            for ans in answers:
                qid = str(ans.get("query_id") or "")
                if qid in narrs:
                    ans["narrative"] = narrs[qid]
            return {"items": narrs, "meta": meta, "cache_hit": True, "lang_key": lang_key}

    if ai_narrator is None or not answers:
        return {"items": {}, "meta": {"used": False, "provider": "builtin", "model": "deterministic", "api_calls": 0}, "cache_hit": False, "lang_key": lang_key}

    wm = _web_mod()
    q_cache_dir = wm.DATA_DIR / "ai_question_cache"
    try:
        narrs, meta = ai_narrator.narrate_order_answers(answers, language=lang_key, cache_dir=q_cache_dir)
    except Exception as _ai_exc:
        import traceback as _tb
        print(f'[instant_ai_warning] narration fallback: {_ai_exc}\n{_tb.format_exc()}')
        narrs, meta = {}, {'used': False, 'provider': 'builtin_fallback', 'model': 'deterministic', 'reason': type(_ai_exc).__name__, 'api_calls': 0}
    for ans in answers:
        qid = str(ans.get("query_id") or "")
        if qid in narrs:
            ans["narrative"] = narrs[qid]
    meta["cached"] = bool(meta.get("api_calls", 0) == 0 and meta.get("used"))
    return {"items": narrs, "meta": meta, "cache_hit": False, "lang_key": lang_key}


def _compute_full_order_response(
    birth: InstantBirthInput,
    prefs: InstantPrefsInput,
    query_ids: List[str],
    order_id: str,
    order_status: str,
    created_at: str,
    cached_ai_by_lang: Optional[Dict[str, Any]] = None,
    custom_questions_map: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    wm = _web_mod()
    jhd = wm._build_jhd(birth)
    vedic_chart = wm._compute_enriched(jhd, prefs)

    dedup_qids: List[str] = []
    for qid in query_ids:
        q_clean = str(qid or "").strip()
        if q_clean and q_clean not in dedup_qids:
            dedup_qids.append(q_clean)

    answers: List[Dict[str, Any]] = []
    with wm._COMPUTE_LOCK:
        bundle = instant_multi_engine.compute_5system_bundle(birth, prefs, vedic_chart=vedic_chart)
        yoga_pool = _extract_chart_yogas_pool(vedic_chart, bundle=bundle)
        # ANTH_INSTANT_RESEARCH_ENRICH_V1
        _order_research_ctx = None
        try:
            import instant_research_timing_enricher as _irte
            _order_research_ctx = _irte.prepare_order_research_context(vedic_chart, bundle, wm.BASE_DIR, wm.DATA_DIR)
        except Exception:
            _order_research_ctx = None
        cmap = custom_questions_map or {}
        for qid in dedup_qids:
            qdef = instant_multi_engine.get_query_by_id(qid)
            _is_past_q = False
            if not qdef and qid in cmap:
                qdef = instant_multi_engine.build_custom_qdef(cmap[qid], custom_id=qid)
                try:
                    import custom_question_guard as _cqg2
                    _is_past_q = (_cqg2.validate_custom_question(cmap[qid]).get("tense") == "past")
                except Exception:
                    _is_past_q = False
            if not qdef:
                continue
            ans_item = instant_multi_engine.synthesize_answer(bundle, qdef)
            if _is_past_q:
                ans_item["is_past_question"] = True
            merged_pool = yoga_pool
            if kb_lookup_engine is not None:
                try:
                    kb_ins = kb_lookup_engine.get_question_kb_insights(vedic_chart, bundle, qdef)
                    ans_item["kb_insights"] = kb_ins
                    extra_y = (kb_ins.get("d10_yogas") or []) + (kb_ins.get("yogas_300") or [])
                    if extra_y:
                        merged_pool = list(yoga_pool) + extra_y
                except Exception:
                    pass
            ans_item["yogas"] = _select_question_yogas(merged_pool, qdef, ans_item, max_items=4)
            if _order_research_ctx is not None:
                try:
                    ans_item = _irte.enrich_question_answer(ans_item, qdef, _order_research_ctx)
                except Exception:
                    pass
            answers.append(ans_item)

    ai_res = _attach_ai_narration(answers, prefs.language or "English", cached_ai_by_lang=cached_ai_by_lang)
    prof = _build_basic_profile_payload(birth, prefs, vedic_chart)
    return {
        "order_id": order_id,
        "order_status": order_status,
        "created_at": created_at,
        "prefs": prefs.model_dump(),
        "basic_details": prof["basic_details"],
        "charts_svg": prof["charts_svg"],
        "graha_summary": prof["graha_summary"],
        "planetary_strengths": prof["planetary_strengths"],
        "answers": answers,
        "ui_terms": _load_csv_language_dict(wm.BASE_DIR, prefs.language or "English"),
        "_ai_cache_entry": ai_res,
        "languages": _discover_available_languages(wm.BASE_DIR),
    }


router = APIRouter(prefix="/api/instant", tags=["Instant Answers"])

# ANTH_CUSTOM_Q_GUARD_V1
class ValidateCustomQuestionReq(BaseModel):
    question: str = Field(..., min_length=1, max_length=220)

@router.post("/validate-custom")
def api_instant_validate_custom(req: ValidateCustomQuestionReq):
    import custom_question_guard as _cqg
    return _cqg.validate_custom_question(req.question)



@router.get("/queries")
def api_instant_queries():
    """Public read-only question catalog for landing.html dropdown & language list."""
    wm = _web_mod()
    rows = instant_multi_engine.load_instant_queries(force=False)
    public_queries = [
        {
            "id": q["id"],
            "category": q["category"],
            "label": q["label"],
            "description": q["description"],
            "weights_pct": q["weights_pct"],
        }
        for q in rows
    ]
    categories = list(dict.fromkeys(q["category"] for q in public_queries))
    return {
        "queries": public_queries,
        "categories": categories,
        "languages": _discover_available_languages(wm.BASE_DIR),
        "payment_enabled": _is_payment_gateway_required(),
        "pricing": get_public_pricing_config(),
    }


@router.get("/pricing")
def api_instant_pricing():
    """Public launch pricing catalog for landing page & checkout widgets."""
    return get_public_pricing_config()


@router.get("/ai-status")
def api_instant_ai_status(
    test: bool = Query(False, description="Set ?test=1 to run a live 1-call ping against your configured AI keys"),
    lang: str = Query("English", description="Optional target language for ?test=1 live verification"),
    _admin: Optional[Dict[str, Any]] = Depends(_admin_auth_dep),
):
    """Admin-only diagnostic endpoint to verify AI keys, active model chain, and live AI responses."""
    if ai_narrator is None:
        return {"ok": False, "error": "ai_narrator.py module is not installed"}
    if test:
        return ai_narrator.run_live_ai_ping(language=lang)
    st = ai_narrator.get_ai_config_status()
    return {"ok": st["enabled"], "status": st}


@router.post("/reload-queries")
def api_instant_reload_queries(_admin: Optional[Dict[str, Any]] = Depends(_admin_auth_dep)):
    rows = instant_multi_engine.load_instant_queries(force=True)
    return {
        "ok": True,
        "count": len(rows),
        "source": instant_multi_engine.get_queries_source_info(),
    }


@router.get("/kb-status")
def api_instant_kb_status(_admin: Optional[Dict[str, Any]] = Depends(_admin_auth_dep)):
    """Admin-only diagnostic endpoint showing loaded pure-CSV `data_kb/` stats & schema health."""
    if kb_lookup_engine is None:
        return {"ok": False, "error": "kb_lookup_engine.py module is not installed"}
    stats = kb_lookup_engine.get_kb_stats()
    schema = kb_lookup_engine.validate_csv_schemas()
    return {"ok": bool(schema.get("ok")), "stats": stats, "schema": schema}


@router.post("/reload-kb")
def api_instant_reload_kb(
    sync_gcs: bool = Query(False, description="Set ?sync_gcs=1 to pull latest CSVs from GCS_USERS_BUCKET/data_kb/ first"),
    _admin: Optional[Dict[str, Any]] = Depends(_admin_auth_dep),
):
    """Admin hot-reload of all pure-CSV `data_kb/*.csv` datasets without restarting Cloud Run."""
    if kb_lookup_engine is None:
        raise HTTPException(status_code=503, detail="kb_lookup_engine.py is not installed.")
    stats = kb_lookup_engine.reload_kb(sync_from_gcs=sync_gcs)
    schema = kb_lookup_engine.validate_csv_schemas()
    return {"ok": bool(schema.get("ok")), "stats": stats, "schema": schema}


@router.get("/csv-storage-status")
def api_instant_csv_storage_status(_admin: Optional[Dict[str, Any]] = Depends(_admin_auth_dep)):
    # Admin diagnostic: live shard counts & row totals for all Pure-CSV stores (including per-user charts)
    wm = _web_mod()
    try:
        import csv_data_store as _cds
        orders_st = _cds.get_rolling_store(wm.DATA_DIR / "data_orders", "orders", _cds.ORDER_CSV_HEADERS, "order_id", "data_orders").get_stats()
        pay_st = _cds.get_rolling_store(wm.DATA_DIR / "data_orders", "used_payments", _cds.PAYMENT_CSV_HEADERS, "payment_id", "data_orders").get_stats()
        cache_st = _cds.get_rolling_store(wm.DATA_DIR / "data_cache", "ai_cache", _cds.AI_CACHE_CSV_HEADERS, "fp_hash", "data_cache").get_stats()
        uc_root = wm.DATA_DIR / "data_user_charts"
        user_dirs = [p for p in uc_root.iterdir() if p.is_dir()] if uc_root.is_dir() else []
        user_csvs = [f for d in user_dirs for f in d.glob("charts_*.csv") if f.name != "charts_index.csv"]
        charts_st = {
            "format": "per_user_isolated_csv",
            "folder": str(uc_root),
            "user_libraries": len(user_dirs),
            "shard_count": len(user_csvs),
        }
        rules_cnt = len(_cds.load_research_rules_csv(wm.DATA_DIR))
        settings_cnt = len(_cds.load_app_settings_csv(wm.DATA_DIR)) if hasattr(_cds, "load_app_settings_csv") else 0
        return {
            "ok": True,
            "format": "pure_csv_rolling",
            "orders": orders_st,
            "used_payments": pay_st,
            "ai_cache": cache_st,
            "saved_charts": charts_st,
            "app_settings_keys": settings_cnt,
            "custom_research_rules_rows": rules_cnt,
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}

@router.post("/bundle")
def api_instant_bundle(
    req: InstantBundleRequest,
    user: Optional[Dict[str, Any]] = Depends(_instant_auth_dep),
):
    """
    Create a locked Instant Answers order/session and return Basic Details,
    D1/D9/D2 charts, and all selected 5-system answers in a single fast call.
    When PAYMENT_GATEWAY_ENABLED=true, non-admin users must pay via /api/payments/*.
    """
    is_admin = bool(user and user.get("is_admin"))
    if _is_payment_gateway_required() and not is_admin:
        raise HTTPException(
            status_code=402,
            detail="Payment is required before generating Instant Answers. Please complete checkout on the landing page.",
        )

    # Validate, deduplicate predefined + custom questions, and enforce limit server-side
    valid_qids: List[str] = []
    custom_q_map: Dict[str, str] = {}
    for q in req.query_ids:
        qc = str(q or "").strip()
        if qc and qc not in valid_qids and instant_multi_engine.get_query_by_id(qc) is not None:
            valid_qids.append(qc)
    import custom_question_guard as _cqg
    for raw_cq in (req.custom_questions or []):
        cq_clean = re.sub(r"\s+", " ", str(raw_cq or "").strip())[:180]
        if cq_clean:
            _chk = _cqg.validate_custom_question(cq_clean)
            if not _chk.get("allowed"):
                raise HTTPException(status_code=422, detail={
                    "message": _chk.get("reason") or "Please enter a valid astrology question.",
                    "code": _chk.get("code"),
                    "question": cq_clean,
                    "suggested_reframes": _chk.get("suggested_reframes") or [],
                })
        if len(cq_clean) < 5:
            continue
        cid = instant_multi_engine.make_custom_query_id(cq_clean)
        if cid not in valid_qids:
            valid_qids.append(cid)
            custom_q_map[cid] = cq_clean
    if not valid_qids:
        raise HTTPException(status_code=400, detail="Please select a predefined question or enter your own custom question.")
    if len(valid_qids) > _max_questions_per_order():
        raise HTTPException(status_code=400, detail=f"Maximum {_max_questions_per_order()} questions allowed per order.")

    try:
        order_id = "ORD_" + _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6].upper()
        created_at = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        status_lbl = "paid_test"
        owner_email = str((user or {}).get("email") or "public").strip().lower()
        birth_dump = req.birth.model_dump()
        _custom_cnt = len(locals().get("custom_q_map") or {})
        _dropdown_cnt = max(0, len(valid_qids) - _custom_cnt)
        pricing_summary = calculate_instant_cart_pricing(_dropdown_cnt, _custom_cnt)
        amount_paise = int(pricing_summary["total_paise"])

        response_payload = _compute_full_order_response(
            req.birth, req.prefs, valid_qids, order_id, status_lbl, created_at,
            custom_questions_map=custom_q_map,
        )

        locked_qids = [a["query_id"] for a in response_payload["answers"]]
        ai_cache_entry = response_payload.pop("_ai_cache_entry", None) or {}
        ai_narrations: Dict[str, Any] = {}
        if ai_cache_entry.get("lang_key"):
            if ai_cache_entry.get("items"):
                ai_narrations[ai_cache_entry["lang_key"]] = {
                    "items": ai_cache_entry["items"],
                    "meta": ai_cache_entry["meta"],
                }
            else:
                ai_narrations[ai_cache_entry["lang_key"]] = {
                    "items": {},
                    "meta": ai_cache_entry.get("meta") or {},
                    "fallback_ts": _dt.datetime.now(_dt.timezone.utc).timestamp(),
                }

        seal = _compute_order_seal(
            order_id=order_id,
            owner_email=owner_email,
            birth_dict=birth_dump,
            query_ids=locked_qids,
            paid_question_count=len(locked_qids),
            amount_paise=amount_paise,
            payment_id="",
        )

        # Persist tamper-sealed locked order + cached AI narration (0 extra AI calls on refresh/print)
        order_rec = {
            "order_id": order_id,
            "status": status_lbl,
            "owner_email": owner_email,
            "created_at": created_at,
            "birth": birth_dump,
            "prefs": req.prefs.model_dump(),
            "query_ids": locked_qids,
            "custom_questions": custom_q_map,
            "paid_question_count": len(locked_qids),
            "amount_paise": amount_paise,
            "pricing_breakdown": pricing_summary,
            "payment_id": "",
            "integrity_seal": seal,
            "terms_accepted": True,
            "terms_consent_mode": "action_wrap",
            "disclaimer_version": "option_b_v1",
            "terms_accepted_at": created_at,
            "ai_narrations": ai_narrations,
        }
        _save_order_record(order_id, order_rec)
        response_payload["paid_question_count"] = len(locked_qids)
        response_payload["amount_paise"] = amount_paise
        response_payload["amount_inr"] = pricing_summary["total_inr"]
        response_payload["pricing_breakdown"] = pricing_summary
        return response_payload
    except HTTPException:
        raise
    except Exception as exc:
        import traceback as _tb
        print(f"[instant_bundle_error] {exc}\n{_tb.format_exc()}")
        raise HTTPException(status_code=500, detail=f"Unable to generate your report right now ({type(exc).__name__}). Please tap Retry.") from exc



# === ANTH_MY_PAST_ORDERS_V1 ===
@router.get("/my-orders")
def api_instant_my_orders(request: Request):
    wm = _web_mod()
    cookie_val = request.cookies.get(wm.SESSION_COOKIE_NAME)
    user = wm._verify_session_token(cookie_val) if cookie_val else None
    if not user or not user.get("email"):
        raise HTTPException(status_code=401, detail="Please sign in with Google to view your past reports.")

    cur_email = str(user.get("email") or "").strip().lower()
    is_admin = bool(user.get("is_admin"))
    pay_req = _is_payment_gateway_required()

    items: List[Dict[str, Any]] = []
    try:
        import csv_data_store as _cds
        store = _cds.get_rolling_store(
            folder=wm.DATA_DIR / "data_orders",
            prefix="orders",
            headers=_cds.ORDER_CSV_HEADERS,
            key_col="order_id",
            gcs_prefix="data_orders",
        )
        with store._lock:
            store._ensure_loaded()
            shards = list(store._discover_shards())
        seen_ids = set()
        for shard in reversed(shards):
            for r in reversed(_cds._read_csv_dicts(shard)):
                oid = str(r.get("order_id") or "").strip()
                if not oid or oid in seen_ids:
                    continue
                owner = str(r.get("owner_email") or "").strip().lower()
                if owner != cur_email:
                    continue
                st = str(r.get("status") or "").strip().lower()
                pid = str(r.get("payment_id") or "").strip()
                if pay_req and not is_admin:
                    if st != "paid" or not pid:
                        continue
                seen_ids.add(oid)
                tok = make_order_access_token(oid, pid) if (st == "paid" and pid) else ""
                url = (f"/life-report?order={oid}" if oid.startswith("LIFE_") else f"/instant?order={oid}") + (f"&tok={tok}" if tok else "")
                q_cnt = int(float(r.get("paid_question_count") or 0))
                if q_cnt <= 0:
                    q_cnt = len([x for x in str(r.get("query_ids") or "").split(",") if x.strip()])
                amt_inr = round(float(r.get("amount_paise") or 0) / 100.0, 2)
                items.append({
                    "order_id": oid,
                    "created_at": str(r.get("created_at") or ""),
                    "name": str(r.get("name") or "Native"),
                    "question_count": q_cnt,
                    "amount_inr": amt_inr,
                    "language": str(r.get("language") or "English"),
                    "status": st or "paid",
                    "report_url": url,
                })
                if len(items) >= 40:
                    break
            if len(items) >= 40:
                break
    except Exception as exc:
        print(f"[instant_answers_api] my-orders scan warning: {exc}")

    items.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
    return {"ok": True, "email": cur_email, "orders": items}


@router.get("/order/{order_id}")
def api_instant_get_order(
    order_id: str,
    request: Request,
    language: Optional[str] = Query(None),
    chart_style: Optional[str] = Query(None),
    tok: Optional[str] = Query(None),
):
    """
    Load a previously created & authorized/paid Instant Answers order in read-only mode.
    Allows switching chart display language or South/North Indian chart style without
    changing the locked birth details or question list.
    """
    rec = _load_order_record(order_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Order not found or expired. Please start a new query from the landing page.")

    wm_a = _web_mod()
    _ck = request.cookies.get(wm_a.SESSION_COOKIE_NAME)
    user = wm_a._verify_session_token(_ck) if _ck else None
    _guest_tok_ok = bool(_is_payment_gateway_required() and tok and verify_order_access_token(rec, tok))
    if not _guest_tok_ok:
        if wm_a._is_auth_required():
            if not user:
                raise HTTPException(status_code=401, detail="Please sign in with Google or open your verified report link.")
            owner = str(rec.get("owner_email") or "").strip().lower()
            cur_email = str(user.get("email") or "").strip().lower()
            is_adm = bool(user.get("is_admin"))
            owns_paid = bool(_is_payment_gateway_required() and owner and owner == cur_email and str(rec.get("status") or "").lower() == "paid")
            if (not is_adm) and (not owns_paid) and (not user.get("can_instant")):
                raise HTTPException(status_code=403, detail="Instant Answers access required.")
    if user is not None and not user.get("is_admin") and not _guest_tok_ok:
        owner = str(rec.get("owner_email") or "").strip().lower()
        cur_email = str(user.get("email") or "").strip().lower()
        if owner and owner != "public" and owner != cur_email:
            raise HTTPException(status_code=403, detail="This report belongs to a different account.")

    if not _verify_order_seal(rec):
        raise HTTPException(status_code=403, detail="Order integrity verification failed. Please contact support.")

    status_val = str(rec.get("status") or "")
    is_admin = bool(user and user.get("is_admin"))
    if _is_payment_gateway_required() and not is_admin:
        if status_val != "paid" or not str(rec.get("payment_id") or "").strip():
            raise HTTPException(status_code=402, detail="Payment has not been verified for this order yet.")

    locked_qids = list(rec.get("query_ids") or [])
    paid_count = int(rec.get("paid_question_count") or len(locked_qids))
    if len(locked_qids) > paid_count:
        locked_qids = locked_qids[:paid_count]

    try:
        birth_obj = InstantBirthInput(**(rec.get("birth") or {}))
        prefs_dict = dict(rec.get("prefs") or {})
        cached_ai = dict(rec.get("ai_narrations") or {})
        # Language is locked to the uploaded CSV language chosen on landing.html;
        # ignore language changes on /instant (only chart_style toggle is allowed).
        _ = language
        if chart_style:
            prefs_dict["chart_style"] = chart_style
        prefs_obj = InstantPrefsInput(**prefs_dict)
        resp = _compute_full_order_response(
            birth_obj,
            prefs_obj,
            locked_qids,
            order_id=str(rec.get("order_id") or order_id),
            order_status=status_val or "paid_test",
            created_at=str(rec.get("created_at") or ""),
            cached_ai_by_lang=cached_ai,
            custom_questions_map=dict(rec.get("custom_questions") or {}),
        )
        ai_entry = resp.pop("_ai_cache_entry", None) or {}
        if (not ai_entry.get("cache_hit")) and ai_entry.get("lang_key"):
            if ai_entry.get("items"):
                cached_ai[ai_entry["lang_key"]] = {
                    "items": ai_entry["items"],
                    "meta": ai_entry["meta"],
                }
            else:
                cached_ai[ai_entry["lang_key"]] = {
                    "items": {},
                    "meta": ai_entry.get("meta") or {},
                    "fallback_ts": _dt.datetime.now(_dt.timezone.utc).timestamp(),
                }
            rec["ai_narrations"] = cached_ai
            _save_order_record(str(rec.get("order_id") or order_id), rec)
        _ord_paise = int(rec.get("amount_paise") or 0)
        resp["amount_paise"] = _ord_paise
        resp["amount_inr"] = round(_ord_paise / 100.0, 2)
        resp["pricing_breakdown"] = rec.get("pricing_breakdown") or {}
        return resp
    except HTTPException:
        raise
    except Exception as exc:
        import traceback as _tb
        print(f"[instant_order_error] {exc}\n{_tb.format_exc()}")
        raise HTTPException(status_code=500, detail=f"Unable to load your report right now ({type(exc).__name__}). Please try again.") from exc


@router.post("/profile")
def api_instant_profile(
    req: InstantProfileRequest,
    user: Optional[Dict[str, Any]] = Depends(_instant_auth_dep),
):
    if _is_payment_gateway_required() and not (user and user.get("is_admin")):
        raise HTTPException(status_code=402, detail="Direct chart calls require a verified paid order.")
    wm = _web_mod()
    try:
        jhd = wm._build_jhd(req.birth)
        vedic_chart = wm._compute_enriched(jhd, req.prefs)
        with wm._COMPUTE_LOCK:
            instant_multi_engine.compute_5system_bundle(req.birth, req.prefs, vedic_chart=vedic_chart)
        return _build_basic_profile_payload(req.birth, req.prefs, vedic_chart)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Birth chart error: {exc}") from exc


@router.post("/answer")
def api_instant_answer(
    req: InstantAnswerRequest,
    user: Optional[Dict[str, Any]] = Depends(_instant_auth_dep),
):
    if _is_payment_gateway_required() and not (user and user.get("is_admin")):
        raise HTTPException(status_code=402, detail="Direct answer calls require a verified paid order.")
    wm = _web_mod()
    qdef = instant_multi_engine.get_query_by_id(req.query_id) if req.query_id else None
    if not qdef and str(req.custom_question or "").strip():
        qdef = instant_multi_engine.build_custom_qdef(req.custom_question.strip())
    if not qdef:
        raise HTTPException(status_code=404, detail=f"Unknown query selection: {req.query_id}")

    try:
        jhd = wm._build_jhd(req.birth)
        vedic_chart = wm._compute_enriched(jhd, req.prefs)

        with wm._COMPUTE_LOCK:
            bundle = instant_multi_engine.compute_5system_bundle(req.birth, req.prefs, vedic_chart=vedic_chart)
            yoga_pool = _extract_chart_yogas_pool(vedic_chart, bundle=bundle)
            result = instant_multi_engine.synthesize_answer(bundle, qdef)
            merged_pool = yoga_pool
            if kb_lookup_engine is not None:
                try:
                    kb_ins = kb_lookup_engine.get_question_kb_insights(vedic_chart, bundle, qdef)
                    result["kb_insights"] = kb_ins
                    extra_y = (kb_ins.get("d10_yogas") or []) + (kb_ins.get("yogas_300") or [])
                    if extra_y:
                        merged_pool = list(yoga_pool) + extra_y
                except Exception:
                    pass
            result["yogas"] = _select_question_yogas(merged_pool, qdef, result, max_items=4)

        _attach_ai_narration([result], req.prefs.language or "English")
        prof_payload = _build_basic_profile_payload(req.birth, req.prefs, vedic_chart)
        result["basic_details"] = prof_payload["basic_details"]
        result["charts_svg"] = prof_payload["charts_svg"]
        result["graha_summary"] = prof_payload["graha_summary"]
        result["planetary_strengths"] = prof_payload["planetary_strengths"]
        return result
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Unable to process this question right now. Please try again.") from exc


def create_instant_answers_router() -> APIRouter:
    return router


# === ANTH_DUAL_CURRENCY_USD_V1 ===
def _is_usd_payments_enabled() -> bool:
    return os.environ.get("USD_PAYMENTS_ENABLED", "").strip().lower() in ("1", "true", "yes")


def _env_price_usd_cents(env_key: str, default_usd: int) -> int:
    raw = os.environ.get(env_key, "").strip()
    try:
        val = int(round(float(raw))) if raw else int(default_usd)
    except Exception:
        val = int(default_usd)
    return max(1, val) * 100


def get_usd_pricing_config() -> Dict[str, Any]:
    drop_c = _env_price_usd_cents("DROPDOWN_QUESTION_PRICE_USD", 3)
    cust_c = _env_price_usd_cents("CUSTOM_QUESTION_PRICE_USD", 5)
    drop3_c = min(_env_price_usd_cents("DROPDOWN_3PACK_PRICE_USD", 7), drop_c * 3)
    cust3_c = min(_env_price_usd_cents("CUSTOM_3PACK_PRICE_USD", 12), cust_c * 3)

    pro_mo_c = _env_price_usd_cents("ASTRO_PRO_MONTHLY_USD", 15)
    pro_yr_c = _env_price_usd_cents("ASTRO_PRO_ANNUAL_USD", 150)
    lrn_mo_c = _env_price_usd_cents("ASTRO_LEARNER_MONTHLY_USD", 9)
    lrn_yr_c = _env_price_usd_cents("ASTRO_LEARNER_ANNUAL_USD", 80)

    return {
        "currency": "USD",
        "symbol": "$",
        "instant": {
            "dropdown_usd": int(round(drop_c / 100.0)),
            "dropdown_cents": drop_c,
            "custom_usd": int(round(cust_c / 100.0)),
            "custom_cents": cust_c,
            "dropdown_3pack_usd": int(round(drop3_c / 100.0)),
            "dropdown_3pack_cents": drop3_c,
            "dropdown_3pack_save_usd": int(round((drop_c * 3 - drop3_c) / 100.0)),
            "custom_3pack_usd": int(round(cust3_c / 100.0)),
            "custom_3pack_cents": cust3_c,
            "custom_3pack_save_usd": int(round((cust_c * 3 - cust3_c) / 100.0)),
        },
        "astrologer": {
            "learner_enabled": _is_learner_tier_enabled(),
            "plans": {
                "pro_monthly": {
                    "code": "pro_monthly",
                    "name": "Astrologer Pro (Monthly)",
                    "role": "astrologer",
                    "billing": "monthly",
                    "duration_days": 30,
                    "price_usd": int(round(pro_mo_c / 100.0)),
                    "price_cents": pro_mo_c,
                    "badge": "International Launch",
                },
                "pro_annual": {
                    "code": "pro_annual",
                    "name": "Astrologer Pro (Annual)",
                    "role": "astrologer",
                    "billing": "annual",
                    "duration_days": 365,
                    "price_usd": int(round(pro_yr_c / 100.0)),
                    "price_cents": pro_yr_c,
                    "save_usd": max(0, int(round((pro_mo_c * 12 - pro_yr_c) / 100.0))),
                    "badge": "Best Value · Save 2 Months",
                },
                "learner_monthly": {
                    "code": "learner_monthly",
                    "name": "Astrologer Learner (Monthly)",
                    "role": "astrologer",
                    "billing": "monthly",
                    "duration_days": 30,
                    "price_usd": int(round(lrn_mo_c / 100.0)),
                    "price_cents": lrn_mo_c,
                    "badge": "Study Tier",
                },
                "learner_annual": {
                    "code": "learner_annual",
                    "name": "Astrologer Learner (Annual)",
                    "role": "astrologer",
                    "billing": "annual",
                    "duration_days": 365,
                    "price_usd": int(round(lrn_yr_c / 100.0)),
                    "price_cents": lrn_yr_c,
                    "save_usd": max(0, int(round((lrn_mo_c * 12 - lrn_yr_c) / 100.0))),
                    "badge": "Study Annual",
                },
            },
        },
    }


def calculate_instant_cart_pricing_for_currency(
    dropdown_count: int,
    custom_count: int,
    currency: str = "INR",
) -> Dict[str, Any]:
    cur = str(currency or "INR").strip().upper()
    d_cnt = max(0, int(dropdown_count or 0))
    c_cnt = max(0, int(custom_count or 0))
    if cur != "USD":
        base = calculate_instant_cart_pricing(d_cnt, c_cnt)
        tot_p = int(base.get("total_paise") or 0)
        return {
            **base,
            "currency": "INR",
            "symbol": "₹",
            "total_subunit": tot_p,
            "total_display": round(tot_p / 100.0, 2),
        }

    u = get_usd_pricing_config()["instant"]
    d_packs, d_rem = divmod(d_cnt, 3)
    c_packs, c_rem = divmod(c_cnt, 3)
    d_total_c = d_packs * u["dropdown_3pack_cents"] + d_rem * u["dropdown_cents"]
    c_total_c = c_packs * u["custom_3pack_cents"] + c_rem * u["custom_cents"]
    regular_c = d_cnt * u["dropdown_cents"] + c_cnt * u["custom_cents"]
    total_c = d_total_c + c_total_c
    save_c = max(0, regular_c - total_c)
    return {
        "currency": "USD",
        "symbol": "$",
        "dropdown_count": d_cnt,
        "custom_count": c_cnt,
        "dropdown_3packs": d_packs,
        "custom_3packs": c_packs,
        "total_subunit": total_c,
        "total_cents": total_c,
        "total_usd": int(round(total_c / 100.0)),
        "total_display": int(round(total_c / 100.0)),
        "savings_usd": int(round(save_c / 100.0)),
    }


_orig_get_public_pricing_config = get_public_pricing_config


def get_public_pricing_config() -> Dict[str, Any]:
    cfg = _orig_get_public_pricing_config()
    cfg["usd_enabled"] = _is_usd_payments_enabled()
    cfg["usd"] = get_usd_pricing_config()
    return cfg


# === ANTH_LIFE_REPORT_PRICING_V1 ===
def get_life_report_pricing_for_currency(currency: str = "INR") -> Dict[str, Any]:
    cur = str(currency or "INR").strip().upper()
    inr_p = _env_price_paise("FULL_LIFE_REPORT_PRICE_INR", 299)
    usd_raw = os.environ.get("FULL_LIFE_REPORT_PRICE_USD", "9").strip()
    try:
        usd_int = max(1, int(round(float(usd_raw)))) if usd_raw else 9
    except Exception:
        usd_int = 9
    usd_c = usd_int * 100
    if cur == "USD":
        return {
            "currency": "USD",
            "symbol": "$",
            "price_usd": usd_int,
            "price_cents": usd_c,
            "total_subunit": usd_c,
            "total_display": usd_int,
        }
    return {
        "currency": "INR",
        "symbol": "₹",
        "price_inr": round(inr_p / 100.0, 2),
        "price_paise": inr_p,
        "total_subunit": inr_p,
        "total_display": round(inr_p / 100.0, 2),
    }


_prev_get_pub_pricing_life = get_public_pricing_config


def get_public_pricing_config() -> Dict[str, Any]:
    cfg = _prev_get_pub_pricing_life()
    lr_inr = get_life_report_pricing_for_currency("INR")
    lr_usd = get_life_report_pricing_for_currency("USD")
    cfg["life_report"] = lr_inr
    if isinstance(cfg.get("usd"), dict):
        cfg["usd"]["life_report"] = lr_usd
    return cfg


# === ANTH_LIFE_REPORT_FLAG_V1 ===
# ANTH_LIFE_REPORT_LIVE_V1
def _is_life_report_enabled() -> bool:
    return os.environ.get("FULL_LIFE_REPORT_ENABLED", "true").strip().lower() not in ("0", "false", "no", "off")


_prev_get_pub_pricing_lr_flag = get_public_pricing_config


def get_public_pricing_config() -> Dict[str, Any]:
    cfg = _prev_get_pub_pricing_lr_flag()
    enabled = _is_life_report_enabled()
    cfg["life_report_enabled"] = enabled
    if isinstance(cfg.get("life_report"), dict):
        cfg["life_report"]["enabled"] = enabled
    if isinstance(cfg.get("usd"), dict) and isinstance(cfg["usd"].get("life_report"), dict):
        cfg["usd"]["life_report"]["enabled"] = enabled
    return cfg

# === ANTH_LEARNER_25CHARTS_V1 ===
def _learner_max_charts() -> int:
    raw = os.environ.get("ASTRO_LEARNER_MAX_CHARTS", "25").strip()
    try:
        return max(1, int(raw))
    except Exception:
        return 25


_prev_get_pub_pricing_lrn25 = get_public_pricing_config


def get_public_pricing_config() -> Dict[str, Any]:
    cfg = _prev_get_pub_pricing_lrn25()
    cap = _learner_max_charts()
    for root in (cfg, cfg.get("usd") if isinstance(cfg.get("usd"), dict) else None):
        if not isinstance(root, dict):
            continue
        astro = root.get("astrologer")
        if not isinstance(astro, dict):
            continue
        astro["learner_max_charts"] = cap
        plans = astro.get("plans")
        if isinstance(plans, dict):
            for pk, pv in plans.items():
                if not isinstance(pv, dict):
                    continue
                if "learner" in str(pk).lower():
                    pv["max_charts"] = cap
                else:
                    pv.setdefault("max_charts", None)
    return cfg
