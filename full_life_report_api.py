#!/usr/bin/env python3
"""
full_life_report_api.py  (Commercial Unified V5 — Blended Chronological + PDF-First)
====================================================================================
Commercially optimized, single-pass Multi-System Full Life Report Engine for
Destiny Hints (powered by GSPari Labs).

Key V5 Upgrades:
  1. Guaranteed BCP 108-Yr & BNN 205-Rule Sync:
     - Loads `BNN.py` via `print_unified_systems._get_bnn_mod()` (under `_COMPUTE_LOCK`)
       + `bnn_kb_engine.py` (205 rules, zero redundancy) + `bcp_predictions_engine.py`
       (v3 layman-first predictions, favorable/challenging balance, milestones, swami trigger).
  2. Productive 2-Call Parallel AI Synthesis (Chronological Blending):
     - Call 1 (Part 1 — Blended Chronological Life Predictions): Merges Vedic Dasha,
       BCP 108-Yr, BNN 205-Rule & Progressions, KP System, Numerology & Western into
       strict chronological layman phases (Exact Dates · Age · Duration · Unified Guidance)
       with ZERO repetition across systems.
     - Call 2 (Part 2 — Core Life Pillars, Strengths & Practical Remedies): Harmonizes
       the 6 core life pillars with the Multi-System Confluence Scorecard.
  3. Predictions-First Commercial Book Order:
     - Cover (Royal Blue & Warm Gold, typography-only, zero logo/QR/owner details)
     - Part 1: Blended Chronological Life Predictions (Timeline SVG + AI-Blended Phases)
     - Part 2: Multi-System Confluence Scorecard & 6 Plain-Language Chapters + Remedies
     - Parts 3–5 (Placed AFTER Predictions): Visual Charts (D1/D9/D10/16 Vargas),
       BCP 108-Yr + 5-Yr Roadmap, Zero-Redundancy BNN 205-Rule Domains & Gochar,
       KP, Numerology, Western/ACG & Technical Appendix.
  4. PDF-Download-First Commercial Delivery (`/book-prepare` & `/order/{id}/summary`):
     - Returns lightweight JSON (<15 KB) with Confluence Scorecard, executive teaser,
       and direct signed A4 & Kindle B5 PDF download links instead of rendering a
       heavy 200-page HTML document directly on the web page.
  5. Strict Admin Free Testing vs Commercial Paid Gate:
     - Admin (`is_admin=True` or `role=="admin"`) tests completely free;
       everyone else must have a verified Razorpay payment (`HTTP 402` otherwise).
"""
from __future__ import annotations

import calendar
import datetime as _dt
import html as _html
import inspect
import json
import os
import re
import tempfile
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import requests
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

import instant_answers_api as ia

try:
    import ai_narrator
except Exception:
    ai_narrator = None

router = APIRouter(prefix="/api/life-report", tags=["full-life-report"])

_LIFE_LOCK = threading.RLock()
_LIFE_CACHE_VERSION = 5
_GCS_BUCKET_CACHE: Any = None
_GCS_BUCKET_INIT = False

OFFICIAL_DISCLAIMER_TEXT = (
    "All responses, scores, and date estimates are interpretive projections derived from "
    "traditional astrological belief systems and automated calculations. They are meant "
    "solely as a reference and guidance aid for astrologers and learners, and may not "
    "reflect exact real-world outcomes. Do not rely on these reports as definitive "
    "predictions or as a replacement for qualified professional advice."
)
OFFICIAL_AGREEMENT_TEXT = (
    "By signing in, clicking Proceed, or generating a report, you acknowledge this "
    "Disclaimer and agree to our Terms of Use, Privacy Policy & Refund Policy."
)

SIGN_NAMES = [
    "", "Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
    "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces",
]

_ALL_16_VARGAS = [
    "D1", "D2", "D3", "D4", "D7", "D9", "D10", "D12",
    "D16", "D20", "D24", "D27", "D30", "D40", "D45", "D60",
]
_ALL_16_VARGAS_V2 = list(_ALL_16_VARGAS)

_MONTH_MAP = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}

_DATE_TOKEN_RX = (
    r"(?:\d{4}-\d{1,2}-\d{1,2}"
    r"|\d{1,2}[-/]\d{1,2}[-/]\d{4}"
    r"|\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\s+\d{4}"
    r"|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4}"
    r"|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*[\s,-]+\d{4}"
    r"|(?:19|20|21)\d{2})"
)
_RANGE_RX = re.compile(rf"({_DATE_TOKEN_RX})\s*(?:to|–|—|-|through|until)\s*({_DATE_TOKEN_RX})", re.I)
_AGE_RANGE_RX = re.compile(r"\bAge\s*(\d{1,2})\s*(?:to|–|—|-)\s*(\d{1,2})\b", re.I)

_LAYMAN_PARTS_V5 = [
    (
        1,
        "part-1-timeline",
        "Part 1 · Blended Chronological Life Predictions (All Systems Unified)",
        "Start here — no astrology knowledge required. Every prediction from Vedic Dashas, Bhrigu Chakra Paddhati (BCP 108-Yr), Bhrigu Nandi Nadi (BNN 205-Rule KB), KP System, Numerology, and Western Astrology has been blended into one clear, chronological timeline written in everyday language.",
    ),
    (
        2,
        "part-2-executive",
        "Part 2 · Multi-System Confluence Scorecard, Core Life Pillars & Remedies",
        "See where independent traditions agree across 6 core life areas, followed by plain-language guidance on personality, career & wealth, relationships, health, major strengths, and grounded practical habits.",
    ),
    (
        3,
        "part-3-visual-charts",
        "Part 3 · Visual Birth Charts & Life-Area Strength Graphs",
        "Supporting visual horoscopes placed cleanly after your predictions: Main Birth Chart (D1), Marriage Chart (D9), Career Chart (D10), all 16 Divisional Charts, and strength bar graphs.",
    ),
    (
        4,
        "part-4-supporting",
        "Part 4 · Detailed Multi-System Indications (BCP, BNN, KP, Numerology & Western)",
        "Supporting system-by-system evidence behind the blended predictions above: BCP 108-Year Activation & 5-Year Roadmap, Zero-Redundancy BNN 205-Rule Life Domains & Gochar, KP cuspal rulings, Numerology, and Western/Astrocartography.",
    ),
    (
        5,
        "part-5-appendix",
        "Part 5 · Complete Technical & Reference Appendix (For Astrologers)",
        "Full planetary longitudes, house cusps, and multi-decade Dasha reference tables preserved for astrologer verification.",
    ),
]


# =============================================================================
# 1. INFRASTRUCTURE, ADMIN CHECK, GCS SINGLETON & ORDER METADATA
# =============================================================================

def _web_mod():
    import web_api
    return web_api


def _is_admin_user(user: Any) -> bool:
    if not isinstance(user, dict):
        return False
    if bool(user.get("is_admin")):
        return True
    if str(user.get("role") or "").strip().lower() == "admin":
        return True
    nested = user.get("user")
    if isinstance(nested, dict):
        if bool(nested.get("is_admin")) or str(nested.get("role") or "").strip().lower() == "admin":
            return True
    return False


def _get_gcs_bucket():
    global _GCS_BUCKET_CACHE, _GCS_BUCKET_INIT
    if _GCS_BUCKET_INIT:
        return _GCS_BUCKET_CACHE
    with _LIFE_LOCK:
        if _GCS_BUCKET_INIT:
            return _GCS_BUCKET_CACHE
        bkt_name = os.environ.get("GCS_DATA_BUCKET", "").strip()
        if bkt_name:
            try:
                from google.cloud import storage  # type: ignore
                _GCS_BUCKET_CACHE = storage.Client().bucket(bkt_name)
            except Exception:
                _GCS_BUCKET_CACHE = None
        _GCS_BUCKET_INIT = True
        return _GCS_BUCKET_CACHE


def _life_cache_dir() -> Path:
    wm = _web_mod()
    d = Path(wm.DATA_DIR) / "data_orders" / "life_reports"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe_oid(order_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "", str(order_id or ""))


def _gcs_read_text(blob_path: str) -> Optional[str]:
    bkt = _get_gcs_bucket()
    if bkt is None:
        return None
    try:
        blob = bkt.blob(blob_path)
        if blob.exists():
            return blob.download_as_text(encoding="utf-8")
    except Exception:
        pass
    return None


def _gcs_read_bytes(blob_path: str) -> Optional[bytes]:
    bkt = _get_gcs_bucket()
    if bkt is None:
        return None
    try:
        blob = bkt.blob(blob_path)
        if blob.exists():
            return blob.download_as_bytes()
    except Exception:
        pass
    return None


def _gcs_write(blob_path: str, data: Any, content_type: str) -> None:
    bkt = _get_gcs_bucket()
    if bkt is None:
        return
    try:
        bkt.blob(blob_path).upload_from_string(data, content_type=content_type)
    except Exception as exc:
        print(f"[life_report] GCS write warning ({blob_path}): {exc}")


def _life_meta_path(order_id: str) -> Path:
    return _life_cache_dir() / f"{_safe_oid(order_id)}_order_meta.json"


def _save_life_order_meta(order_rec: Dict[str, Any]) -> None:
    sid = _safe_oid(str(order_rec.get("order_id") or ""))
    if not sid:
        return
    fp = _life_meta_path(sid)
    payload_txt = json.dumps(order_rec, ensure_ascii=False)
    with _LIFE_LOCK:
        try:
            fp.write_text(payload_txt, encoding="utf-8")
        except Exception as exc:
            print(f"[life_report] local meta save warning ({sid}): {exc}")
        _gcs_write(f"data_orders/life_reports/{sid}_order_meta.json", payload_txt, "application/json")


def _load_life_order_meta(order_id: str) -> Optional[Dict[str, Any]]:
    sid = _safe_oid(order_id)
    if not sid:
        return None
    fp = _life_meta_path(sid)
    raw_txt = None
    if fp.is_file():
        try:
            raw_txt = fp.read_text(encoding="utf-8")
        except Exception:
            raw_txt = None
    if not raw_txt:
        raw_txt = _gcs_read_text(f"data_orders/life_reports/{sid}_order_meta.json")
        if raw_txt:
            try:
                fp.write_text(raw_txt, encoding="utf-8")
            except Exception:
                pass
    if not raw_txt:
        return None
    try:
        obj = json.loads(raw_txt)
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def _load_any_life_order_record(order_id: str) -> Optional[Dict[str, Any]]:
    rec = None
    try:
        rec = ia._load_order_record(order_id)
    except Exception:
        rec = None
    if not rec:
        rec = _load_life_order_meta(order_id)
    return rec


def _safe_save_ia_order_record(order_id: str, order_rec: Dict[str, Any]) -> None:
    fn = getattr(ia, "_save_order_record", None)
    if not callable(fn):
        return
    try:
        params = [
            p for p in inspect.signature(fn).parameters.values()
            if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        if len(params) >= 2:
            fn(order_id, order_rec)
        else:
            fn(order_rec)
    except Exception as exc:
        print(f"[life_report] orders_001.csv save note ({order_id}): {exc}")


def _load_cached_life_report(order_id: str, lang_key: str) -> Optional[Dict[str, Any]]:
    sid = _safe_oid(order_id)
    if not sid:
        return None
    fp = _life_cache_dir() / f"{sid}.json"
    blob_txt = None
    if fp.is_file():
        try:
            blob_txt = fp.read_text(encoding="utf-8")
        except Exception:
            blob_txt = None
    if not blob_txt:
        blob_txt = _gcs_read_text(f"data_orders/life_reports/{sid}.json")
        if blob_txt:
            try:
                fp.write_text(blob_txt, encoding="utf-8")
            except Exception:
                pass
    if not blob_txt:
        return None
    try:
        obj = json.loads(blob_txt)
        if not isinstance(obj, dict) or int(obj.get("cache_version") or 0) < _LIFE_CACHE_VERSION:
            return None
        entry = (obj.get("by_lang") or {}).get(lang_key)
        if isinstance(entry, dict) and entry.get("chapters"):
            return entry
    except Exception:
        return None
    return None


def _save_cached_life_report(order_id: str, lang_key: str, ai_book: Dict[str, Any]) -> None:
    sid = _safe_oid(order_id)
    if not sid or not isinstance(ai_book, dict) or not ai_book.get("chapters"):
        return
    fp = _life_cache_dir() / f"{sid}.json"
    with _LIFE_LOCK:
        root: Dict[str, Any] = {"order_id": sid, "cache_version": _LIFE_CACHE_VERSION, "by_lang": {}}
        if fp.is_file():
            try:
                loaded = json.loads(fp.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    root.update(loaded)
            except Exception:
                pass
        root["cache_version"] = _LIFE_CACHE_VERSION
        root.setdefault("by_lang", {})[lang_key] = ai_book
        root["updated_at"] = _dt.datetime.now(_dt.timezone.utc).isoformat()
        payload_txt = json.dumps(root, ensure_ascii=False)
        try:
            fp.write_text(payload_txt, encoding="utf-8")
        except Exception:
            pass
        _gcs_write(f"data_orders/life_reports/{sid}.json", payload_txt, "application/json")


def _authorize_life_order(order_id: str, request: Request, tok: Optional[str]) -> Dict[str, Any]:
    rec = _load_any_life_order_record(order_id)
    if not rec:
        raise HTTPException(
            status_code=404,
            detail=f"Full Life Report order '{order_id}' was not found. Please generate it again from the Landing Page.",
        )

    wm = _web_mod()
    ck = request.cookies.get(wm.SESSION_COOKIE_NAME)
    user = wm._verify_session_token(ck) if ck else None
    is_admin = _is_admin_user(user)
    guest_tok_ok = bool(ia._is_payment_gateway_required() and tok and ia.verify_order_access_token(rec, tok))

    if not guest_tok_ok:
        if wm._is_auth_required():
            if not user:
                raise HTTPException(status_code=401, detail="Please sign in with Google or open your verified report link.")
            owner = str(rec.get("owner_email") or "").strip().lower()
            cur_email = str(user.get("email") or "").strip().lower()
            owns_paid = bool(
                ia._is_payment_gateway_required()
                and owner
                and owner == cur_email
                and str(rec.get("status") or "").lower() == "paid"
            )
            if (not is_admin) and (not owns_paid) and (not user.get("can_instant")) and (not user.get("can_astrologer")):
                raise HTTPException(status_code=403, detail="Access required to view this report.")

    if user is not None and not is_admin and not guest_tok_ok:
        owner = str(rec.get("owner_email") or "").strip().lower()
        cur_email = str(user.get("email") or "").strip().lower()
        if owner and owner != "public" and owner != cur_email:
            raise HTTPException(status_code=403, detail="This report belongs to a different account.")

    if rec.get("seal") and hasattr(ia, "_verify_order_seal"):
        try:
            if not ia._verify_order_seal(rec):
                raise HTTPException(status_code=403, detail="Order integrity verification failed.")
        except HTTPException:
            raise
        except Exception:
            pass

    status_val = str(rec.get("status") or "")
    if ia._is_payment_gateway_required() and not is_admin:
        if status_val != "paid" or not str(rec.get("payment_id") or "").strip():
            raise HTTPException(status_code=402, detail="Payment has not been verified for this order yet.")
    return rec


_authorize_life_order_record = _authorize_life_order
_authorize_life_order_v2 = _authorize_life_order


# =============================================================================
# 2. TEXT, DATE & SEMANTIC DEDUPLICATION HELPERS
# =============================================================================

def _fmt_sign(val: Any) -> str:
    if isinstance(val, int) and 1 <= val <= 12:
        return SIGN_NAMES[val]
    s = str(val or "").strip()
    if s.isdigit() and 1 <= int(s) <= 12:
        return SIGN_NAMES[int(s)]
    return s


def _strip_html_to_text(html_str: str, max_chars: int = 2400) -> str:
    if not html_str:
        return ""
    s = re.sub(r"<(script|style|svg)\b[^>]*>[\s\S]*?</\1>", " ", str(html_str), flags=re.I)
    s = re.sub(r"<thead\b[^>]*>[\s\S]*?</thead>", " ", s, flags=re.I)
    s = re.sub(r"</?(?:tr|p|li|div|h[1-6]|br)\b[^>]*>", " | ", s, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = _html.unescape(s)
    s = re.sub(r"\s*\|\s*(?:\|\s*)+", " | ", s)
    s = re.sub(r"\s+", " ", s).strip(" |")
    return s[:max_chars]


def _content_tokens(text: str) -> Set[str]:
    words = re.sub(r"[^a-z0-9 ]+", " ", str(text or "").lower()).split()
    stop = {"this", "that", "with", "from", "your", "into", "over", "will", "have", "phase", "year", "period", "chart", "house", "sign", "planet"}
    return {w for w in words if len(w) > 3 and w not in stop}


def _texts_semantically_redundant(a: str, b: str, threshold: float = 0.62) -> bool:
    sa, sb = _content_tokens(a), _content_tokens(b)
    if not sa or not sb:
        return False
    return (len(sa & sb) / float(min(len(sa), len(sb)))) >= threshold


def _parse_any_date(raw: Any, end_of_unit: bool = False) -> Optional[_dt.date]:
    if isinstance(raw, _dt.datetime):
        return raw.date()
    if isinstance(raw, _dt.date):
        return raw
    s = str(raw or "").strip()
    if not s:
        return None
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        try:
            return _dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except Exception:
            pass
    m = re.match(r"^(\d{1,2})[-/](\d{1,2})[-/](\d{4})", s)
    if m:
        d1, m1, y1 = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            return _dt.date(y1, m1, d1) if m1 <= 12 else _dt.date(y1, d1, m1)
        except Exception:
            pass
    m = re.match(r"^(\d{1,2})\s+([A-Za-z]{3,9})[,\s]+(\d{4})$", s)
    if m and m.group(2).lower() in _MONTH_MAP:
        try:
            return _dt.date(int(m.group(3)), _MONTH_MAP[m.group(2).lower()], int(m.group(1)))
        except Exception:
            pass
    m = re.match(r"^([A-Za-z]{3,9})\s+(\d{1,2})[,\s]+(\d{4})$", s)
    if m and m.group(1).lower() in _MONTH_MAP:
        try:
            return _dt.date(int(m.group(3)), _MONTH_MAP[m.group(1).lower()], int(m.group(2)))
        except Exception:
            pass
    m = re.match(r"^([A-Za-z]{3,9})[\s,-]+(\d{4})$", s)
    if m and m.group(1).lower() in _MONTH_MAP:
        yr, mo = int(m.group(2)), _MONTH_MAP[m.group(1).lower()]
        return _dt.date(yr, mo, calendar.monthrange(yr, mo)[1] if end_of_unit else 1)
    m = re.match(r"^(19\d{2}|20\d{2}|21\d{2})$", s)
    if m:
        yr = int(m.group(1))
        return _dt.date(yr, 12, 31) if end_of_unit else _dt.date(yr, 1, 1)
    return None


def _fmt_duration(start_d: _dt.date, end_d: _dt.date) -> str:
    if end_d < start_d:
        start_d, end_d = end_d, start_d
    total_days = max(1, (end_d - start_d).days + 1)
    if total_days < 28:
        return f"{total_days} day" + ("s" if total_days != 1 else "")
    yrs = end_d.year - start_d.year
    mos = end_d.month - start_d.month
    days = end_d.day - start_d.day
    if days < 0:
        mos -= 1
        days += 30
    if mos < 0:
        yrs -= 1
        mos += 12
    if mos == 11 and days >= 27:
        yrs, mos, days = yrs + 1, 0, 0
    elif days >= 24:
        mos, days = mos + 1, 0
        if mos == 12:
            yrs, mos = yrs + 1, 0
    parts = []
    if yrs > 0:
        parts.append(f"{yrs} yr" + ("s" if yrs != 1 else ""))
    if mos > 0:
        parts.append(f"{mos} mo" + ("s" if mos != 1 else ""))
    if not parts:
        parts.append(f"{max(1, total_days)} days")
    elif yrs == 0 and days >= 7 and mos < 3:
        parts.append(f"{days}d")
    return " ".join(parts)


def _fmt_date_short(d: _dt.date) -> str:
    return d.strftime("%b %Y") if (d.day == 1 or d.day >= 28) else d.strftime("%d %b %Y")


def _running_age_year(birth_date: _dt.date, today: Optional[_dt.date] = None) -> int:
    td = today or _dt.date.today()
    comp = td.year - birth_date.year - (1 if (td.month, td.day) < (birth_date.month, birth_date.day) else 0)
    return max(1, min(108, comp + 1))


# =============================================================================
# 3. SINGLE-PASS COMPUTE & GUARANTEED BCP + BNN + ALL-SYSTEMS SIGNAL HUB
# =============================================================================

def _compute_chart_once(
    birth: ia.InstantBirthInput,
    prefs: ia.InstantPrefsInput,
) -> Tuple[Any, Dict[str, Any], Any, Any]:
    wm = _web_mod()
    lang = str(prefs.language or "English").strip() or "English"
    style = str(prefs.chart_style or "South Indian").strip() or "South Indian"
    web_birth = wm.BirthInput(
        name=birth.name or "Native",
        date=birth.date,
        time=birth.time,
        place=birth.place or "",
        lat=float(birth.lat),
        lon=float(birth.lon),
        tz_hours=float(birth.tz_hours),
        gender=birth.gender or "Male",
    )
    web_prefs = wm.PrefsInput(
        ayanamsa=getattr(prefs, "ayanamsa", "Lahiri") or "Lahiri",
        language=lang,
        chart_style=style,
    )
    with wm._COMPUTE_LOCK:
        jhd = wm._build_jhd(web_birth)
        chart = wm._compute_enriched(jhd, web_prefs)
    return jhd, chart, web_birth, web_prefs


def _build_bcp_ctx_fallback(chart: Dict[str, Any], age_yr: int, ref_body: str = "Ascendant") -> Optional[Dict[str, Any]]:
    """Build exact BCP activation context directly from `chart` if `2-Antharyaami.py` is unavailable."""
    planets = chart.get("planets") or {}
    ref_p = planets.get(ref_body) or planets.get("Ascendant")
    if not isinstance(ref_p, dict):
        return None
    ref_sign = int(ref_p.get("sign_num") or ref_p.get("sign") or 1)
    asc_sign = int((planets.get("Ascendant") or {}).get("sign_num") or ref_sign)
    bcp_h = ((age_yr - 1) % 12) + 1
    active_sign_num = ((ref_sign + bcp_h - 2) % 12) + 1
    natal_house = ((active_sign_num - asc_sign) % 12) + 1
    sign_lords = [
        "", "Mars", "Venus", "Mercury", "Moon", "Sun", "Mercury",
        "Venus", "Mars", "Jupiter", "Saturn", "Saturn", "Jupiter",
    ]
    lord = sign_lords[active_sign_num]
    posited = [
        pn for pn in ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu")
        if isinstance(planets.get(pn), dict) and int(planets[pn].get("sign_num") or planets[pn].get("sign") or 0) == active_sign_num
    ]
    return {
        "age_year": age_yr,
        "bcp_house_from_ref": bcp_h,
        "natal_house": natal_house,
        "active_sign_num": active_sign_num,
        "active_sign": SIGN_NAMES[active_sign_num],
        "bcp_lord": lord,
        "posited_planets": posited,
        "aspecting_planets": [],
    }


def _collect_bcp_structured_signals(
    chart: Dict[str, Any],
    birth_date: _dt.date,
    horizon_years: int = 10,
) -> Dict[str, Any]:
    """Pull rich v3 layman-first BCP 108-Year predictions (running + next 9 years) reliably."""
    cur_age = _running_age_year(birth_date)
    out: Dict[str, Any] = {"current_age": cur_age, "windows": []}
    try:
        import bcp_predictions_engine as bpe
    except Exception:
        return out

    p2 = None
    try:
        wm = _web_mod()
        p2 = wm._get_part2() if hasattr(wm, "_get_part2") else None
    except Exception:
        p2 = None

    for offset in range(horizon_years):
        age_yr = min(108, cur_age + offset)
        try:
            bcp = None
            if p2 and hasattr(p2, "compute_bcp_year_analysis"):
                try:
                    bcp = p2.compute_bcp_year_analysis(chart, age_yr, "Ascendant")
                except Exception:
                    bcp = None
            if bcp is None:
                bcp = _build_bcp_ctx_fallback(chart, age_yr, "Ascendant")
            pred = bpe.build_bcp_year_prediction(age_yr, chart=chart, bcp=bcp, ref_body="Ascendant")
            if not isinstance(pred, dict):
                continue
            ca = pred.get("chart_assessment") or {}
            sp = pred.get("swami_parallel") or {}
            start_yr = birth_date.year + age_yr - 1
            sd = _dt.date(start_yr, birth_date.month, min(28, birth_date.day))
            ed = _dt.date(start_yr + 1, birth_date.month, min(28, birth_date.day)) - _dt.timedelta(days=1)
            out["windows"].append({
                "age": age_yr,
                "start": sd.isoformat(),
                "end": ed.isoformat(),
                "house": pred.get("activated_house"),
                "chakra_swami": pred.get("chakra_swami") or "",
                "life_stage": pred.get("life_stage") or "",
                "theme": pred.get("house_theme") or "",
                "bias": ca.get("bias") or "mixed",
                "bias_label": ca.get("bias_label") or "Balanced",
                "sav_bindus": ca.get("sav_bindus"),
                "milestone": str(pred.get("traditional_milestone") or "").strip()[:160],
                "swami_trigger": str(sp.get("summary") or "").strip()[:160],
                "summary": str(pred.get("baseline_prediction") or "").strip()[:340],
                "favorable": str(pred.get("favorable_indicators") or "").strip()[:240],
                "challenging": str(pred.get("challenging_indicators") or "").strip()[:240],
            })
        except Exception:
            continue
    return out


def _collect_bnn_structured_signals(
    birth: ia.InstantBirthInput,
    prefs: ia.InstantPrefsInput,
    birth_date: _dt.date,
) -> Dict[str, Any]:
    """Pull deduplicated BNN 205-Rule KB Life Domains, Yogas, Element Balance & Progressions."""
    out: Dict[str, Any] = {
        "self_karaka": "",
        "marriage_summary": "",
        "active_planets": [],
        "hidden_planets": [],
        "dignity_zones": {},
        "yogas": [],
        "domains": [],
        "element_balance": [],
        "natal_baseline": [],
        "parivartana_notes": [],
        "progression_milestones": [],
    }
    bnn_mod = None
    try:
        import print_unified_systems as pus
        bnn_mod = pus._get_bnn_mod()
    except Exception:
        bnn_mod = None
    if bnn_mod is None:
        try:
            import BNN as _bnn_direct
            bnn_mod = _bnn_direct
        except Exception:
            return out

    try:
        wm = _web_mod()
        t_parts = [int(x) for x in re.findall(r"\d+", str(birth.time or "12:00:00"))[:3]]
        while len(t_parts) < 3:
            t_parts.append(0)
        with wm._COMPUTE_LOCK:
            bnn_chart = bnn_mod.calculate_chart(
                birth_date.year, birth_date.month, birth_date.day,
                t_parts[0], t_parts[1], t_parts[2],
                float(birth.lat), float(birth.lon), float(birth.tz_hours),
                ayanamsa_name=getattr(prefs, "ayanamsa", "Lahiri (Chitrapaksha)") or "Lahiri (Chitrapaksha)",
                use_true_node=True,
            )
        planets = bnn_chart["planets"]
        gender = str(birth.gender or "Male")
        ev = bnn_mod.evaluate_bnn_special_yogas(planets, gender=gender, include_vakri=True)
        out["self_karaka"] = ev.get("self_karaka") or "Jupiter"
        out["marriage_summary"] = ev.get("marriage_summary") or ""
        out["active_planets"] = ev.get("active_planets") or []
        out["hidden_planets"] = ev.get("hidden_planets") or []
        out["dignity_zones"] = {
            pn: {
                "hidden": bool(di.get("is_hidden")),
                "house": di.get("house_from_self"),
                "dignity": di.get("effective_dignity") or "",
            }
            for pn, di in (ev.get("dignity_audit") or {}).items()
        }
        out["yogas"] = [
            f"{y['name']} ({y.get('status','')}): {str(y.get('positive') or y.get('condition') or '')[:160]}"
            for y in (ev.get("yogas") or [])[:12]
        ]

        try:
            import bnn_kb_engine as bke
            doms = bke.build_deduped_life_domains(bnn_mod, bnn_chart, ev, include_vakri=True, gender=gender)
            out["domains"] = [
                {
                    "heading": d["heading"],
                    "zone": d["zone"],
                    "links": [f"{lk['planet']}: {str(lk['desc'])[:180]}" for lk in (d.get("links") or [])[:4]],
                }
                for d in doms
                if d.get("links")
            ]
            out["element_balance"] = [
                f"{e['element']} ({e['score']} pts): {e['prediction'][:150]}"
                for e in bke.evaluate_element_balance(bnn_chart)
            ]
            out["natal_baseline"] = [
                f"{c['title']}: {c['prediction'][:150]}"
                for c in bke.evaluate_natal_baseline_cards(bnn_chart)
            ]
            out["parivartana_notes"] = [
                f"{x['p1']} <-> {x['p2']}: {x['prediction'][:160]}"
                for x in bke.enrich_parivartana_exchanges(bnn_chart.get("parivartana") or [])
                if x.get("prediction")
            ]
        except Exception:
            pass

        cur_age = _running_age_year(birth_date)
        prog_rows = bnn_mod.generate_bnn_progression_table(planets, birth_date.year, max_age=min(84, cur_age + 12), gender=gender)
        for pr in prog_rows:
            ag = int(pr.get("age") or 0)
            th = str(pr.get("theme") or "")
            if cur_age - 2 <= ag <= cur_age + 10 and ("★" in th or "⚠" in th or ag in (cur_age, cur_age + 1)):
                yr = int(pr.get("year") or (birth_date.year + ag - 1))
                out["progression_milestones"].append({
                    "age": ag,
                    "start": _dt.date(yr, birth_date.month, min(28, birth_date.day)).isoformat(),
                    "end": (_dt.date(yr + 1, birth_date.month, min(28, birth_date.day)) - _dt.timedelta(days=1)).isoformat(),
                    "jup_sign": pr.get("jup_sign") or "",
                    "sat_sign": pr.get("sat_sign") or "",
                    "theme": th,
                    "critical": bool(pr.get("is_critical_rahu")),
                })
    except Exception as exc:
        print(f"[life_report] BNN structured collect warning: {exc}")
    return out


def _build_confluence_matrix(
    sav_points: Dict[str, int],
    asc_sign_idx: int,
    bnn_sig: Dict[str, Any],
    bcp_sig: Dict[str, Any],
    yogas: List[str],
    gender: str = "Male",
) -> Tuple[Dict[str, int], List[Dict[str, Any]]]:
    def _house_sav(h_idx: int) -> int:
        if not sav_points:
            return 28
        sign_num = ((asc_sign_idx - 1 + (h_idx - 1)) % 12) + 1
        return int(sav_points.get(SIGN_NAMES[sign_num], 28))

    def _clamp(raw: float) -> int:
        return max(42, min(96, int(round(raw))))

    is_fem = str(gender or "Male").strip().lower().startswith("f")
    self_k = "Venus" if is_fem else "Jupiter"
    spouse_k = "Mars" if is_fem else "Venus"
    zones = bnn_sig.get("dignity_zones") or {}
    cur_bcp = (bcp_sig.get("windows") or [None])[0]

    specs = [
        ("Identity & Vitality", (1,), self_k, (1,)),
        ("Career & Status", (10, 6), "Saturn", (10, 6)),
        ("Wealth & Assets", (2, 11), "Jupiter" if spouse_k == "Venus" else "Venus", (2, 11)),
        ("Love & Family", (7, 4), spouse_k, (7, 4)),
        ("Health & Resilience", (1, 8), "Sun", (6, 8, 12)),
        ("Fortune & Growth", (9, 5), "Jupiter", (5, 9)),
    ]

    pillar_scores: Dict[str, int] = {}
    matrix: List[Dict[str, Any]] = []

    for dom_name, sav_houses, bnn_k, bcp_houses in specs:
        avg_sav = sum(_house_sav(h) for h in sav_houses) / float(len(sav_houses))
        score = _clamp(48 + (avg_sav - 20.0) * 2.15)
        pos_votes, neg_votes = 0, 0
        signals: List[str] = []

        if avg_sav >= 30:
            pos_votes += 1
            signals.append(f"Vedic SAV strong ({avg_sav:.0f} pts)")
        elif avg_sav <= 24:
            neg_votes += 1
            signals.append(f"Vedic SAV modest ({avg_sav:.0f} pts — steady effort)")
        else:
            signals.append(f"Vedic SAV balanced ({avg_sav:.0f} pts)")

        zk = zones.get(bnn_k)
        if zk:
            if zk.get("hidden"):
                neg_votes += 1
                score = _clamp(score - 4)
                signals.append(f"BNN {bnn_k} Hidden (H{zk.get('house')} — patience unlocks)")
            else:
                pos_votes += 1
                score = _clamp(score + 3)
                signals.append(f"BNN {bnn_k} Active (H{zk.get('house')} — direct flow)")

        if isinstance(cur_bcp, dict) and cur_bcp.get("house") in bcp_houses:
            b_bias = str(cur_bcp.get("bias") or "mixed")
            if b_bias == "favorable":
                pos_votes += 1
                score = _clamp(score + 3)
            elif b_bias == "caution":
                neg_votes += 1
            signals.append(f"BCP Yr {cur_bcp.get('age')} activates H{cur_bcp.get('house')} ({cur_bcp.get('bias_label')})")

        kw_map = {
            "Career & Status": ("raj", "karma", "dharma", "gaja", "amala", "government", "career"),
            "Wealth & Assets": ("dhana", "lakshmi", "chandra-mangal", "wealth", "property", "kuber"),
            "Love & Family": ("marriage", "kalatra", "venus", "family", "partner"),
            "Fortune & Growth": ("bhagya", "trikona", "hamsa", "budhaditya", "vidya", "guru"),
        }
        dom_kws = kw_map.get(dom_name, ())
        if dom_kws and any(any(kw in y.lower() for kw in dom_kws) for y in yogas):
            pos_votes += 1
            signals.append("Reinforced by classical Yoga(s)")

        if pos_votes >= 2 and neg_votes == 0:
            agreement, tone = "Strong Multi-System Agreement", "favorable"
        elif neg_votes >= 2 and pos_votes == 0:
            agreement, tone = "Watch & Patience Advised", "caution"
        else:
            agreement, tone = "Balanced / Mixed Signals", "mixed"

        pillar_scores[dom_name] = score
        matrix.append({"domain": dom_name, "score": score, "agreement": agreement, "tone": tone, "signals": signals})

    return pillar_scores, matrix


def _build_chronological_phase_packets(
    birth_date: _dt.date,
    dasha_windows: List[Dict[str, Any]],
    vim_dashas: List[Dict[str, Any]],
    bcp_signals: Dict[str, Any],
    bnn_signals: Dict[str, Any],
    systems_excerpts: Dict[str, str],
) -> List[Dict[str, Any]]:
    """
    Pre-group ALL multi-system dated signals into 5 clean chronological time buckets
    so AI Call 1 productively BLENDS Vedic + BCP 108-Yr + BNN 205-Rule + KP + Numerology + Western
    in strict chronological order with zero repetition!
    """
    today = _dt.date.today()
    cur_age = _running_age_year(birth_date, today)
    cur_yr = today.year

    bcp_ws = (bcp_signals.get("windows") or [])
    bnn_ms = (bnn_signals.get("progression_milestones") or [])

    def _active_md_for_year(yr: int) -> str:
        d_mid = _dt.date(yr, 7, 1)
        for md in (vim_dashas or []):
            sd = _parse_any_date(md.get("start") or md.get("start_date"))
            ed = _parse_any_date(md.get("end") or md.get("end_date"), end_of_unit=True)
            if sd and ed and sd <= d_mid <= ed:
                return f"{md.get('lord') or md.get('planet') or ''} Mahadasha ({sd.year}-{ed.year})"
        return ""

    packets: List[Dict[str, Any]] = []

    # Phase 1: Foundational / Recent Past Context
    past_bio = [w for w in dasha_windows if w.get("summary")][:2]
    packets.append({
        "phase_id": "past_foundation",
        "period_label": f"Up to {cur_yr - 1} (Up to Age {max(1, cur_age - 1)})",
        "start_date": _dt.date(max(birth_date.year, cur_yr - 5), 1, 1).isoformat(),
        "end_date": _dt.date(max(birth_date.year, cur_yr - 1), 12, 31).isoformat(),
        "status": "PAST PHASE",
        "vedic_dasha": _active_md_for_year(max(birth_date.year, cur_yr - 2)),
        "biography_notes": [f"{w.get('span','')}: {w.get('summary','')}" for w in past_bio],
        "bnn_context": (bnn_signals.get("element_balance") or [])[:1] + (bnn_signals.get("parivartana_notes") or [])[:1],
        "bcp_windows": [],
        "bnn_milestones": [m for m in bnn_ms if int(m.get("age") or 0) < cur_age][:2],
    })

    # Phase 2: Present Running Year (Immediate 12 Months — HIGHEST DETAIL)
    p2_bcp = bcp_ws[:1]
    p2_sd = p2_bcp[0]["start"] if p2_bcp else today.isoformat()
    p2_ed = p2_bcp[0]["end"] if p2_bcp else (today + _dt.timedelta(days=365)).isoformat()
    packets.append({
        "phase_id": "present_running_year",
        "period_label": f"{p2_sd[:7]} to {p2_ed[:7]} (Running Life Year {cur_age})",
        "start_date": p2_sd,
        "end_date": p2_ed,
        "status": "ACTIVE NOW",
        "vedic_dasha": _active_md_for_year(cur_yr),
        "bcp_windows": p2_bcp,
        "bnn_milestones": [m for m in bnn_ms if int(m.get("age") or 0) == cur_age],
        "bnn_marriage": bnn_signals.get("marriage_summary") or "",
        "kp_and_num_notes": [
            systems_excerpts.get("KP_System", "")[:320],
            systems_excerpts.get("Numerology", "")[:260],
        ],
    })

    # Phase 3: Next 1–2 Years (Near-Term Horizon)
    p3_bcp = bcp_ws[1:3]
    p3_sd = p3_bcp[0]["start"] if p3_bcp else _dt.date(cur_yr + 1, 1, 1).isoformat()
    p3_ed = p3_bcp[-1]["end"] if p3_bcp else _dt.date(cur_yr + 2, 12, 31).isoformat()
    packets.append({
        "phase_id": "near_term_1_2y",
        "period_label": f"{p3_sd[:7]} to {p3_ed[:7]} (Ages {cur_age + 1}–{cur_age + 2})",
        "start_date": p3_sd,
        "end_date": p3_ed,
        "status": "UPCOMING",
        "vedic_dasha": _active_md_for_year(cur_yr + 1) or _active_md_for_year(cur_yr + 2),
        "bcp_windows": p3_bcp,
        "bnn_milestones": [m for m in bnn_ms if cur_age + 1 <= int(m.get("age") or 0) <= cur_age + 2],
        "western_note": systems_excerpts.get("Western_ACG", "")[:260],
    })

    # Phase 4: Medium-Term Growth (Years +3 to +5)
    p4_bcp = bcp_ws[3:6]
    p4_sd = p4_bcp[0]["start"] if p4_bcp else _dt.date(cur_yr + 3, 1, 1).isoformat()
    p4_ed = p4_bcp[-1]["end"] if p4_bcp else _dt.date(cur_yr + 5, 12, 31).isoformat()
    packets.append({
        "phase_id": "mid_term_3_5y",
        "period_label": f"{p4_sd[:7]} to {p4_ed[:7]} (Ages {cur_age + 3}–{cur_age + 5})",
        "start_date": p4_sd,
        "end_date": p4_ed,
        "status": "UPCOMING",
        "vedic_dasha": _active_md_for_year(cur_yr + 4),
        "bcp_windows": p4_bcp,
        "bnn_milestones": [m for m in bnn_ms if cur_age + 3 <= int(m.get("age") or 0) <= cur_age + 5],
        "dasha_bio": [f"{w.get('span','')}: {w.get('summary','')}" for w in dasha_windows[2:5]],
    })

    # Phase 5: Long-Term Horizon (Years +6 to +10)
    p5_bcp = bcp_ws[6:10]
    p5_sd = p5_bcp[0]["start"] if p5_bcp else _dt.date(cur_yr + 6, 1, 1).isoformat()
    p5_ed = p5_bcp[-1]["end"] if p5_bcp else _dt.date(cur_yr + 10, 12, 31).isoformat()
    packets.append({
        "phase_id": "long_term_6_10y",
        "period_label": f"{p5_sd[:7]} to {p5_ed[:7]} (Ages {cur_age + 6}–{cur_age + 10})",
        "start_date": p5_sd,
        "end_date": p5_ed,
        "status": "UPCOMING",
        "vedic_dasha": _active_md_for_year(cur_yr + 7) or _active_md_for_year(cur_yr + 9),
        "bcp_windows": p5_bcp,
        "bnn_milestones": [m for m in bnn_ms if cur_age + 6 <= int(m.get("age") or 0) <= cur_age + 10],
        "dasha_bio": [f"{w.get('span','')}: {w.get('summary','')}" for w in dasha_windows[5:8]],
    })

    return packets


def _collect_all_systems_dossier(
    birth: ia.InstantBirthInput,
    prefs: ia.InstantPrefsInput,
    chart: Optional[Dict[str, Any]] = None,
    include_svgs: bool = True,
) -> Tuple[Dict[str, Any], Dict[str, str], Dict[str, Any]]:
    wm = _web_mod()
    lang = str(prefs.language or "English").strip() or "English"
    style = str(prefs.chart_style or "South Indian").strip() or "South Indian"

    if chart is None:
        _, chart, _, _ = _compute_chart_once(birth, prefs)

    birth_date = _parse_any_date(birth.date) or _dt.date(1990, 1, 1)
    panch = chart.get("panchang") or {}
    planets_raw = chart.get("planets") or {}
    asc_deg = float(chart.get("ascendant") or chart.get("lagna_deg") or 0.0)
    asc_sign_idx = int((asc_deg % 360.0) // 30) + 1
    lagna_sign = _fmt_sign(chart.get("lagna_sign") or asc_sign_idx)

    planet_rows: List[Dict[str, Any]] = []
    for pname in ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"):
        p = planets_raw.get(pname)
        if not isinstance(p, dict):
            continue
        vargas = p.get("vargas") or {}
        planet_rows.append({
            "planet": pname,
            "sign": _fmt_sign(p.get("sign_name") or p.get("rashi") or p.get("sign")),
            "house": p.get("house") or p.get("bhava") or "",
            "deg": round(float(p.get("deg_in_sign") or p.get("degree") or 0.0), 2),
            "nakshatra": str(p.get("nakshatra") or ""),
            "pada": p.get("pada") or p.get("nakshatra_pada") or "",
            "retro": bool(p.get("retrograde") or p.get("is_retro")),
            "combust": bool(p.get("combust") or p.get("is_combust")),
            "dignity": str(p.get("dignity") or p.get("state") or ""),
            "d9_sign": _fmt_sign(vargas.get("D9") or p.get("navamsha_sign") or ""),
            "d10_sign": _fmt_sign(vargas.get("D10") or ""),
        })

    moon_info = planets_raw.get("Moon") or {}
    sun_info = planets_raw.get("Sun") or {}

    shadbala_summary: List[str] = []
    sb = chart.get("shadbala") or {}
    if isinstance(sb, dict):
        for pn, pv in sb.items():
            if isinstance(pv, dict):
                tot = pv.get("total_rupas") or pv.get("rupas") or pv.get("total")
                if tot is not None:
                    shadbala_summary.append(f"{pn}: {round(float(tot), 2)} rupas")
            elif isinstance(pv, (int, float)):
                shadbala_summary.append(f"{pn}: {round(float(pv), 2)}")

    sav_points: Dict[str, int] = {}
    av = chart.get("ashtakavarga") or {}
    sav = av.get("sav") or av.get("SARVASHTAKAVARGA") or av.get("sarvashtakavarga")
    if isinstance(sav, list) and len(sav) >= 12:
        for i in range(12):
            sav_points[SIGN_NAMES[i + 1]] = int(sav[i])
    elif isinstance(sav, dict):
        for k, v in sav.items():
            try:
                sav_points[_fmt_sign(k)] = int(v)
            except Exception:
                pass

    yoga_names: List[str] = []
    seen_y_keys: Set[str] = set()
    for yk in ("bphs_yogas", "yogas", "special_yogas"):
        yl = chart.get(yk) or []
        if isinstance(yl, list):
            for it in yl:
                if isinstance(it, dict):
                    nm = str(it.get("name") or it.get("yoga") or it.get("title") or "").strip()
                    det = str(it.get("description") or it.get("effect") or it.get("result") or "").strip()
                    yk_norm = re.sub(r"[^a-z0-9]+", "", nm.lower())
                    if nm and yk_norm not in seen_y_keys:
                        seen_y_keys.add(yk_norm)
                        yoga_names.append(f"{nm}: {det[:120]}" if det else nm)
                elif isinstance(it, str) and it.strip():
                    yk_norm = re.sub(r"[^a-z0-9]+", "", it.lower())[:40]
                    if yk_norm not in seen_y_keys:
                        seen_y_keys.add(yk_norm)
                        yoga_names.append(it.strip()[:140])
        if len(yoga_names) >= 18:
            break

    dasha_windows: List[Dict[str, Any]] = []
    biographical_highlights: List[str] = []
    try:
        import life_timeline_report as ltr
        sig = inspect.signature(ltr.build_chronological_life_report)
        kw: Dict[str, Any] = {}
        if "chart" in sig.parameters:
            kw["chart"] = chart
        if "lang" in sig.parameters:
            kw["lang"] = "English"
        rep_obj = ltr.build_chronological_life_report(**kw) if kw else ltr.build_chronological_life_report(chart)
        if isinstance(rep_obj, dict):
            for w in (rep_obj.get("windows") or rep_obj.get("milestones") or [])[:16]:
                if isinstance(w, dict):
                    dasha_windows.append({
                        "span": str(w.get("span") or w.get("period") or f"{w.get('start_date','')} to {w.get('end_date','')}"),
                        "age": str(w.get("age_range") or w.get("age") or ""),
                        "domain": str(w.get("domain") or w.get("theme") or ""),
                        "dasha": str(w.get("dasha_label") or w.get("dasha") or ""),
                        "summary": str(w.get("summary") or w.get("headline") or w.get("text") or "")[:220],
                    })
            for k_bio in ("executive_summary", "life_themes", "personality_summary"):
                val = rep_obj.get(k_bio)
                if isinstance(val, str) and val.strip():
                    biographical_highlights.append(val.strip()[:320])
                elif isinstance(val, list):
                    biographical_highlights.extend([str(x)[:180] for x in val[:6] if x])
    except Exception:
        pass

    vim_dashas = list(chart.get("vimshottari_dasha") or chart.get("dashas") or [])
    if not dasha_windows:
        for md in vim_dashas[:10]:
            if isinstance(md, dict):
                dasha_windows.append({
                    "span": f"{md.get('start', md.get('start_date',''))} to {md.get('end', md.get('end_date',''))}",
                    "dasha": str(md.get("lord") or md.get("planet") or md.get("name") or ""),
                    "domain": "Mahadasha",
                    "summary": "",
                })

    # Guaranteed Direct Engines: BCP 108-Yr (v3) + BNN 205-Rule KB
    bcp_signals = _collect_bcp_structured_signals(chart, birth_date, horizon_years=10)
    bnn_signals = _collect_bnn_structured_signals(birth, prefs, birth_date)

    # Granular print_unified_systems excerpts (KP, Western, Numerology, Doshas, Ashtakavarga)
    systems_excerpts: Dict[str, str] = {}
    try:
        import print_unified_systems as pus
        opts_all = {
            "client_name": birth.name or "Native",
            "language": "English",
            "chart_style": style,
            "bnn_gender": birth.gender or "Male",
            "inc_kp_system": True, "inc_kp_charts_profile": True, "inc_kp_significators_rp": True,
            "inc_kp_events_scan": True, "inc_kp_cusp_rulings": True, "inc_kp_planet_strong": True,
            "inc_kp_running_dba": True, "kp_strong_only": True,
            "inc_west_natal": True, "inc_west_cusps_temp": True, "inc_west_aspects": True, "inc_west_acg": True,
            "inc_num_profile": True, "inc_num_loshu": True, "inc_num_pythagorean": True, "inc_num_timing": True,
            "inc_vedic_dosha_remedies": True,
            "inc_ashtakavarga_interp": True,
        }
        noop_hdr = lambda *_a, **_k: None
        for skey, fn_name in (
            ("KP_System", "render_kp_extra_strong_sections_html"),
            ("Western_ACG", "render_western_sections_html"),
            ("Numerology", "render_numerology_sections_html"),
            ("Doshas_Remedies", "render_vedic_dosha_remedies_html"),
            ("Ashtakavarga_Notes", "render_ashtakavarga_interp_html"),
        ):
            fn = getattr(pus, fn_name, None)
            if callable(fn):
                try:
                    parts = fn(chart, opts_all, "English", noop_hdr)
                    joined = "\n".join(parts) if isinstance(parts, list) else str(parts or "")
                    txt = _strip_html_to_text(joined, max_chars=1250)
                    if txt:
                        systems_excerpts[skey] = txt
                except Exception:
                    pass
    except Exception:
        pass

    svgs: Dict[str, str] = {}
    if include_svgs:
        try:
            import print_manager as pm
            varga_fn = pm.render_varga_north_indian_svg if style.lower().startswith("north") else pm.render_varga_south_indian_svg
            with wm._COMPUTE_LOCK:
                for vcode in ("D1", "D9", "D10"):
                    try:
                        sig_v = inspect.signature(varga_fn)
                        vkw: Dict[str, Any] = {"lang": lang} if "lang" in sig_v.parameters else {}
                        svg_out = varga_fn(chart, vcode, **vkw)
                        if isinstance(svg_out, str) and "<svg" in svg_out:
                            svgs[vcode] = svg_out
                    except Exception:
                        pass
                for skey, fn_name in (
                    ("shadbala", "render_shadbala_bar_svg"),
                    ("ashtakavarga", "render_ashtakavarga_sav_bar_svg"),
                    ("dasha_timeline", "render_dasha_timeline_svg"),
                ):
                    fn = getattr(pm, fn_name, None)
                    if callable(fn):
                        try:
                            svg_out = fn(chart, lang=lang)
                            if isinstance(svg_out, str) and "<svg" in svg_out:
                                svgs[skey] = svg_out
                        except Exception:
                            pass
        except Exception:
            pass

    pillar_scores, confluence_matrix = _build_confluence_matrix(
        sav_points, asc_sign_idx, bnn_signals, bcp_signals, yoga_names, gender=birth.gender or "Male"
    )
    phase_packets = _build_chronological_phase_packets(
        birth_date, dasha_windows, vim_dashas, bcp_signals, bnn_signals, systems_excerpts
    )

    display_meta = {
        "name": birth.name or "Native",
        "gender": birth.gender or "Male",
        "date": birth.date,
        "time": birth.time,
        "place": birth.place or "",
        "lat": round(float(birth.lat), 4),
        "lon": round(float(birth.lon), 4),
        "tz_hours": float(birth.tz_hours),
        "language": lang,
        "chart_style": style,
        "lagna": lagna_sign,
        "moon_sign": _fmt_sign(moon_info.get("sign_name") or moon_info.get("rashi") or moon_info.get("sign")),
        "sun_sign": _fmt_sign(sun_info.get("sign_name") or sun_info.get("rashi") or sun_info.get("sign")),
        "nakshatra": str(moon_info.get("nakshatra") or ""),
        "pada": str(moon_info.get("pada") or moon_info.get("nakshatra_pada") or ""),
        "running_bcp_year": bcp_signals.get("current_age"),
        "tithi": str(panch.get("tithi") or panch.get("Tithi") or ""),
        "vara": str(panch.get("vara") or panch.get("Vara") or panch.get("weekday") or ""),
        "yoga": str(panch.get("yoga") or panch.get("Yoga") or ""),
        "karana": str(panch.get("karana") or panch.get("Karana") or ""),
        "planets": planet_rows,
        "pillar_scores": pillar_scores,
        "confluence_matrix": confluence_matrix,
        "systems_included": [
            "Vedic Parashari (16 Charts)", "BCP 108-Yr Activation (v3)", "BNN / Nadi (205-Rule KB)",
            "KP System", "Shadbala & Ashtakavarga", "Numerology (Lo Shu)",
            "Western / ACG", "Vimshottari Dasha & Remedies",
        ],
    }

    facts_for_ai = {
        "gender": birth.gender or "Male",
        "birth_year": str(birth.date or "")[:4],
        "running_age": bcp_signals.get("current_age"),
        "lagna": display_meta["lagna"],
        "moon_sign": display_meta["moon_sign"],
        "nakshatra": f"{display_meta['nakshatra']} Pada {display_meta['pada']}".strip(),
        "panchang": {k: display_meta[k] for k in ("tithi", "vara", "yoga", "karana") if display_meta[k]},
        "planets": planet_rows,
        "shadbala": shadbala_summary[:9],
        "ashtakavarga_sav": sav_points,
        "yogas": yoga_names[:16],
        "dasha_timeline": dasha_windows[:14],
        "biographical_highlights": biographical_highlights[:8],
        "bcp_signals": bcp_signals,
        "bnn_signals": bnn_signals,
        "phase_packets": phase_packets,
        "confluence_matrix": confluence_matrix,
        "systems_excerpts": systems_excerpts,
        "pillar_scores": pillar_scores,
    }
    return facts_for_ai, svgs, display_meta


# =============================================================================
# 4. PRODUCTIVE 2-CALL PARALLEL AI SYNTHESIS (BLENDED CHRONOLOGICAL + PILLARS)
# =============================================================================

def _call_ai_json_prompt(
    system_prompt: str,
    user_prompt: str,
    language: str,
    max_tokens: int = 4096,
) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any]]:
    if ai_narrator is None or not ai_narrator.is_narrator_enabled():
        return None, {"used": False, "provider": "builtin", "model": "deterministic"}

    canon_lang, _, script_range = ai_narrator.resolve_language_spec(language)
    chain = ai_narrator._build_provider_chain(canon_lang)
    eff_tokens = max(max_tokens, 6144 if script_range else 4096)

    in_cd = getattr(ai_narrator, "_in_cooldown", None)
    set_cd = getattr(ai_narrator, "_set_cooldown", None)

    for prov, model, api_key in chain:
        if not api_key:
            continue
        slot = f"{prov}:{model}"
        if callable(in_cd) and in_cd(slot):
            continue
        try:
            raw_text = ""
            status_code = 0
            if prov in ("google", "google_ai_studio"):
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
                is_gemma = "gemma" in model.lower()
                gen_cfg: Dict[str, Any] = {"temperature": 0.42, "maxOutputTokens": eff_tokens}
                if not is_gemma:
                    gen_cfg["responseMimeType"] = "application/json"
                body: Dict[str, Any] = {
                    "contents": [{"role": "user", "parts": [{"text": (system_prompt + "\n\n" + user_prompt) if is_gemma else user_prompt}]}],
                    "generationConfig": gen_cfg,
                }
                if not is_gemma:
                    body["systemInstruction"] = {"parts": [{"text": system_prompt}]}
                resp = requests.post(url, json=body, timeout=50)
                status_code = resp.status_code
                if status_code == 200:
                    j = resp.json() or {}
                    cands = j.get("candidates") or []
                    parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
                    raw_text = "\n".join(
                        str(p.get("text") or "") for p in parts if isinstance(p, dict) and not p.get("thought") and p.get("text")
                    ).strip()
            else:
                base_urls = {
                    "mistral": "https://api.mistral.ai/v1/chat/completions",
                    "groq": "https://api.groq.com/openai/v1/chat/completions",
                    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
                }
                ep = base_urls.get(prov)
                if not ep:
                    continue
                resp = requests.post(
                    ep,
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json={
                        "model": model,
                        "temperature": 0.42,
                        "max_tokens": eff_tokens,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                    },
                    timeout=50,
                )
                status_code = resp.status_code
                if status_code == 200:
                    choices = (resp.json() or {}).get("choices") or []
                    raw_text = str(((choices[0].get("message") or {}).get("content") or "")) if choices else ""

            if status_code in (400, 404):
                if callable(set_cd):
                    set_cd(slot, 3600.0)
                continue
            if status_code in (429, 500, 502, 503, 504):
                if callable(set_cd):
                    set_cd(slot, 60.0)
                continue
            if status_code != 200 or not raw_text:
                continue

            parsed = ai_narrator._extract_json_object(raw_text)
            if not isinstance(parsed, dict):
                continue

            if script_range:
                sample_blob = json.dumps(parsed, ensure_ascii=False)
                if not ai_narrator._has_native_script(sample_blob, script_range[0], script_range[1], min_chars=25):
                    continue

            return parsed, {"used": True, "provider": prov, "model": model}
        except Exception:
            continue

    return None, {"used": False, "provider": "builtin_fallback", "model": "deterministic"}


def _build_deterministic_fallback_book(facts: Dict[str, Any], display_meta: Dict[str, Any]) -> Dict[str, Any]:
    lagna = display_meta.get("lagna") or "Ascendant"
    moon = display_meta.get("moon_sign") or "Moon Sign"
    nak = display_meta.get("nakshatra") or "Birth Star"
    yogas = facts.get("yogas") or []
    ex = facts.get("systems_excerpts") or {}
    bnn = facts.get("bnn_signals") or {}
    bcp_ws = (facts.get("bcp_signals") or {}).get("windows") or []
    packets = facts.get("phase_packets") or []
    bnn_doms = {d.get("heading", "").lower(): d for d in (bnn.get("domains") or [])}

    def _bnn_line(kw: str, default_txt: str) -> str:
        for h, d in bnn_doms.items():
            if kw in h and d.get("links"):
                return "; ".join(d["links"][:2])
        return default_txt

    # Build clean blended chronological phases even without AI!
    blended_phases: List[Dict[str, Any]] = []
    for pkt in packets:
        bcp_list = pkt.get("bcp_windows") or []
        bnn_m = pkt.get("bnn_milestones") or []
        sys_used = ["Vedic Dasha"]
        bits = []
        if pkt.get("vedic_dasha"):
            bits.append(f"Under your {pkt['vedic_dasha']}, overarching life priorities center on steady building and practical choices.")
        if bcp_list:
            sys_used.append("BCP 108-Yr")
            b0 = bcp_list[0]
            bits.append(f"Your annual life-year cycle (Age {b0['age']}, {b0['bias_label']}) highlights {b0['theme'].lower()}: {b0['summary']}")
            if b0.get("favorable"):
                bits.append(f"Supportive areas: {b0['favorable']}")
        if bnn_m:
            sys_used.append("BNN / Nadi")
            bits.append("Nadi milestone highlights: " + "; ".join(f"Age {m['age']} ({m['theme']})" for m in bnn_m[:2]) + ".")
        if pkt.get("biography_notes"):
            bits.append(pkt["biography_notes"][0][:220])
        if not bits:
            bits.append("A steady consolidation phase rewarding consistent effort, financial discipline, and calm relationship communication.")

        sd = _parse_any_date(pkt.get("start_date"))
        ed = _parse_any_date(pkt.get("end_date"), end_of_unit=True)
        dur = _fmt_duration(sd, ed) if (sd and ed) else "Multi-Year"
        action_tips = []
        if bcp_list and bcp_list[0].get("favorable"):
            action_tips.append(bcp_list[0]["favorable"][:150])
        if bcp_list and bcp_list[0].get("challenging"):
            action_tips.append("Watch closely: " + bcp_list[0]["challenging"][:140])
        if not action_tips:
            action_tips = ["Focus on steady progress aligned with this phase's primary opportunity window."]

        blended_phases.append({
            "phase_id": pkt.get("phase_id") or "phase",
            "period_label": pkt.get("period_label") or "",
            "start_date": pkt.get("start_date") or "",
            "end_date": pkt.get("end_date") or "",
            "duration": dur,
            "status": pkt.get("status") or "UPCOMING",
            "headline": f"{pkt.get('period_label', 'Life Phase')} — Unified Multi-System Outlook",
            "focus_domain": (bcp_list[0]["theme"][:42] if bcp_list else "Overall Life Direction"),
            "systems_blended": sys_used,
            "narrative": " ".join(bits)[:680],
            "action_tips": action_tips[:3],
        })

    chapters = [
        {
            "id": "blueprint", "number": 1,
            "title": "Your Personality, Mindset & Core Strengths",
            "tagline": f"{lagna} Rising · {moon} Emotional Nature · {nak}",
            "systems": ["Vedic", "BNN", "Numerology", "Western"],
            "summary": f"Your core temperament blends {lagna} drive with {moon} emotional intuition, cross-verified across Nadi, Numerology, and Western elements.",
            "paragraphs": [
                f"Across Vedic, Bhrigu Nandi Nadi, and Numerology perspectives, your natural rhythm balances steady self-direction with thoughtful intuition.",
                ("; ".join(bnn.get("element_balance") or []) or ex.get("Numerology") or "Elemental and numerological patterns support disciplined, self-directed growth.")[:420],
            ],
            "highlights": [
                f"Rising Profile: {lagna} · Emotional Anchor: {moon} ({nak})",
                (bnn.get("element_balance") or ["Cross-system synthesis across Vedic, BCP, BNN, KP, Numerology & Western."])[0][:145],
            ],
        },
        {
            "id": "career_wealth", "number": 2,
            "title": "Career, Business, Wealth & Financial Growth",
            "tagline": "Work Direction · Earning Strength · Long-Term Assets",
            "systems": ["Vedic", "KP", "BNN", "BCP"],
            "summary": "Professional rise and wealth building unified across your career chart, KP significators, BNN Nadi career/wealth linkages, and BCP annual cycles.",
            "paragraphs": [
                _bnn_line("career", (ex.get("KP_System") or "Steady career growth comes from specialized skill and reliable execution.")[:420]),
                _bnn_line("wealth", (bcp_ws[0]["summary"] if bcp_ws else "Wealth compounds steadily through disciplined savings and aligned timing.")[:420]),
            ],
            "highlights": [
                "Review the Confluence Scorecard above for Career & Wealth agreement.",
                "Align major job changes or investments with supportive chronological phases in Part 1.",
            ],
        },
        {
            "id": "relationships", "number": 3,
            "title": "Love, Marriage & Family Harmony",
            "tagline": "Partnership Compatibility · Mutual Trust · Home Peace",
            "systems": ["Vedic", "BNN", "KP", "Western"],
            "summary": bnn.get("marriage_summary") or "Partnership promise and family warmth synthesized from Vedic D9, BNN indicators, and Western emotional balance.",
            "paragraphs": [
                _bnn_line("marriage", "Long-term partnership thrives on honest communication, shared goals, and patience during major transition phases."),
                (ex.get("Western_ACG") or "Emotional temperament indicators emphasize mutual respect and steady domestic harmony.")[:380],
            ],
            "highlights": [
                "Inspect your Marriage Chart (D9) and BNN Marriage Diagnostic in Parts 3–4.",
                "Prioritize calm dialogue during Saturn or Nodal transit shifts.",
            ],
        },
        {
            "id": "health_vitality", "number": 4,
            "title": "Health, Vitality & Daily Stress Balance",
            "tagline": "Stamina · Sleep Rhythm · Preventive Wellness",
            "systems": ["Vedic", "BNN", "Western"],
            "summary": "Practical wellness tendencies and stress-recovery habits to sustain physical and mental energy across demanding periods.",
            "paragraphs": [
                "Protect consistent sleep, hydration, and light daily movement—especially during high-pressure work cycles.",
                "Astrology is strictly an educational wellness reference; always consult qualified medical professionals for any health concerns.",
            ],
            "highlights": [
                "Maintain regular sleep and recovery buffers during intense work stretches.",
                "Balance heavy mental focus with grounding physical routines.",
            ],
        },
        {
            "id": "yogas_karma", "number": 5,
            "title": "Key Chart Strengths, Yogas & Life Milestones",
            "tagline": "Hidden Advantages · Recurring Themes · Maturity Peaks",
            "systems": ["Vedic", "BNN", "BCP", "Ashtakavarga"],
            "summary": "Most influential classical Yogas, BNN Special Yogas, and BCP life-stage milestones synthesized without repetition.",
            "paragraphs": [
                ("Notable chart combinations across Vedic & Nadi traditions: " + "; ".join((yogas[:4] + (bnn.get("yogas") or [])[:3])[:6])) if (yogas or bnn.get("yogas")) else "Steady planetary balance rewards long-term consistency and calm planning.",
                (ex.get("Ashtakavarga_Notes") or "Life areas with higher support scores flow smoothly with less friction.")[:380],
            ],
            "highlights": [y[:135] for y in (yogas[:3] + (bnn.get("yogas") or [])[:2])[:4]] or ["See Parts 3–4 for full visual charts and supporting yoga breakdowns."],
        },
        {
            "id": "remedies", "number": 6,
            "title": "Practical Remedies, Everyday Habits & Alignment",
            "tagline": "Simple Conduct · Charitable Service · Calm Focus",
            "systems": ["Vedic", "Lal Kitab", "Numerology"],
            "summary": "Grounded, non-superstitious habits, charitable actions, and mindful routines aligned with your chart.",
            "paragraphs": [
                (ex.get("Doshas_Remedies") or "Focus on simple, sustainable habits: gratitude, charitable service aligned with supportive planets, and disciplined routines during demanding periods.")[:460],
            ],
            "highlights": [
                "Choose practical ethical habits and sincere charity over costly rituals.",
                "Revisit your Part 1 chronological timeline each birthday to align priorities.",
            ],
        },
    ]

    return {
        "executive_headline": f"Blended Multi-System Full Life Blueprint ({lagna} Rising · {moon} Moon)",
        "executive_summary": (
            "This Full Life Report blends Vedic Dashas, BCP 108-Year Activation, BNN 205-Rule Nadi insights, KP System, "
            "Numerology, and Western Astrology into one clear chronological guide, followed by all supporting charts and technical tables."
        ),
        "blended_phases": blended_phases,
        "chapters": chapters,
        "meta": {"used": False, "provider": "builtin_fallback", "model": "deterministic", "api_calls": 0},
    }


def _synthesize_ai_life_book(facts: Dict[str, Any], display_meta: Dict[str, Any], language: str) -> Dict[str, Any]:
    """
    PRODUCTIVE 2-CALL PARALLEL AI SYNTHESIS:
      - Call 1: Blends ALL astrology systems (Vedic Dasha + BCP 108-Yr + BNN 205-Rule + KP +
                Numerology + Western) into 5 strict chronological layman phases (Part 1).
      - Call 2: Synthesizes 6 non-repetitive Core Life Pillar chapters + Remedies (Part 2).
    """
    canon_lang = language or "English"
    lang_prompt = "natural everyday English"
    if ai_narrator is not None:
        canon_lang, lang_prompt, _ = ai_narrator.resolve_language_spec(language)

    sys_prompt = (
        "You are a senior, warm life-guidance editor for Destiny Hints who blends MULTIPLE astrology systems "
        "(Vedic Dasha, BCP 108-Year Activation, Bhrigu Nandi Nadi 205-Rule KB, KP System, Numerology, Western) "
        f"into crystal-clear everyday language for readers with ZERO astrology knowledge. Write ALL output strictly in {lang_prompt}.\n"
        "PRODUCTIVE SYNTHESIS RULES:\n"
        "1. BLEND, DO NOT LIST SEPARATELY: Weave overlapping signals from Vedic, BCP, BNN, KP, Numerology, and Western into ONE coherent, "
        "easy-to-read story per time window or life area. Highlight when multiple traditions agree, and explain mixed signals calmly.\n"
        "2. ZERO JARGON & ZERO REPETITION: Translate technical terms (Shadbala, Ashtakavarga, SAV, Cuspal Sublord, Chakra-Swami, D9/D10, Bhava) "
        "into plain real-world meaning (career momentum, cash flow, relationship harmony, stress balance). Never repeat the same advice twice.\n"
        "3. VERIFIED FACTS ONLY: Ground every date, age, score, and milestone strictly in the provided JSON facts. Never invent dates.\n"
        "4. RESPONSIBLE TONE: No medical diagnoses, legal guarantees, or fatalistic claims; offer constructive, empowering guidance.\n"
        "5. Return STRICT VALID JSON only (no markdown fences, no commentary outside JSON)."
    )

    # AI Call 1: Blended Chronological Predictions (Part 1 — high-value productive use of AI!)
    chrono_input = {
        "gender": facts.get("gender"),
        "running_age": facts.get("running_age"),
        "lagna": facts.get("lagna"),
        "moon_sign": facts.get("moon_sign"),
        "confluence_matrix": facts.get("confluence_matrix"),
        "chronological_phase_packets": facts.get("phase_packets"),
    }
    prompt_chrono = (
        f"Create the Executive Overview and Part 1 Blended Chronological Life Predictions in {lang_prompt} from these verified multi-system packets:\n"
        + json.dumps(chrono_input, ensure_ascii=False)
        + '\n\nReturn STRICT JSON with this exact schema:\n'
        '{\n'
        '  "executive_headline": "1 compelling plain-language title line",\n'
        '  "executive_summary": "3-4 sentence holistic life synthesis highlighting strongest multi-system agreement",\n'
        '  "blended_phases": [\n'
        '    {\n'
        '      "phase_id": "past_foundation | present_running_year | near_term_1_2y | mid_term_3_5y | long_term_6_10y",\n'
        '      "period_label": "exact dates & age range from packet",\n'
        '      "start_date": "YYYY-MM-DD from packet",\n'
        '      "end_date": "YYYY-MM-DD from packet",\n'
        '      "status": "PAST PHASE | ACTIVE NOW | UPCOMING",\n'
        '      "headline": "clear 6-10 word theme title for layman",\n'
        '      "focus_domain": "Career & Growth | Wealth & Finance | Relationships & Family | Health & Balance | Overall Life Phase",\n'
        '      "systems_blended": ["Vedic Dasha", "BCP 108-Yr", "BNN / Nadi", "KP System"],\n'
        '      "narrative": "4-6 sentences blending all active systems for this window into one clear everyday story (what to expect, where systems agree, what to watch)",\n'
        '      "action_tips": ["concrete practical step 1", "concrete practical step 2", "caution/balance tip 3"]\n'
        '    }\n'
        '  ]\n'
        '}'
    )

    # AI Call 2: Core Life Pillars, Strengths & Remedies (Part 2)
    bnn = facts.get("bnn_signals") or {}
    ex = facts.get("systems_excerpts") or {}
    pillars_input = {
        "gender": facts.get("gender"),
        "lagna": facts.get("lagna"),
        "moon_sign": facts.get("moon_sign"),
        "nakshatra": facts.get("nakshatra"),
        "confluence_matrix": facts.get("confluence_matrix"),
        "yogas": (facts.get("yogas") or [])[:10],
        "bnn_marriage": bnn.get("marriage_summary"),
        "bnn_elements": bnn.get("element_balance"),
        "bnn_natal_baseline": bnn.get("natal_baseline"),
        "bnn_yogas": (bnn.get("yogas") or [])[:8],
        "bnn_domains": (bnn.get("domains") or [])[:6],
        "bcp_current": ((facts.get("bcp_signals") or {}).get("windows") or [])[:2],
        "kp_excerpt": ex.get("KP_System", "")[:900],
        "numerology_excerpt": ex.get("Numerology", "")[:700],
        "western_excerpt": ex.get("Western_ACG", "")[:700],
        "doshas_remedies_excerpt": ex.get("Doshas_Remedies", "")[:950],
    }
    prompt_pillars = (
        f"Create Part 2 (6 Core Life Pillar Chapters) in {lang_prompt} from these verified multi-system facts "
        "(do NOT repeat year-by-year timeline already covered in Part 1):\n"
        + json.dumps(pillars_input, ensure_ascii=False)
        + '\n\nReturn STRICT JSON with this exact schema:\n'
        '{\n'
        '  "chapters": [\n'
        '    {"id":"blueprint","number":1,"title":"...","tagline":"...","systems":["Vedic","BNN","Numerology","Western"],"summary":"2 sentences","paragraphs":["para 1 (3-4 sentences)","para 2 (3-4 sentences)"],"highlights":["bullet 1","bullet 2","bullet 3"]},\n'
        '    {"id":"career_wealth","number":2,"title":"...","tagline":"...","systems":["Vedic","KP","BNN","BCP"],"summary":"...","paragraphs":["...","..."],"highlights":["...","...","..."]},\n'
        '    {"id":"relationships","number":3,"title":"...","tagline":"...","systems":["Vedic","BNN","KP","Western"],"summary":"...","paragraphs":["...","..."],"highlights":["...","...","..."]},\n'
        '    {"id":"health_vitality","number":4,"title":"...","tagline":"...","systems":["Vedic","BNN","Western"],"summary":"...","paragraphs":["...","..."],"highlights":["...","...","..."]},\n'
        '    {"id":"yogas_karma","number":5,"title":"...","tagline":"...","systems":["Vedic","BNN","BCP","Ashtakavarga"],"summary":"...","paragraphs":["...","..."],"highlights":["...","...","..."]},\n'
        '    {"id":"remedies","number":6,"title":"...","tagline":"...","systems":["Vedic","Lal Kitab","Numerology"],"summary":"...","paragraphs":["...","..."],"highlights":["...","...","..."]}\n'
        '  ]\n'
        '}'
    )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_call_ai_json_prompt, sys_prompt, prompt_chrono, canon_lang, 4096)
        f2 = pool.submit(_call_ai_json_prompt, sys_prompt, prompt_pillars, canon_lang, 4096)
        res_1, meta_1 = f1.result()
        res_2, meta_2 = f2.result()

    fallback = _build_deterministic_fallback_book(facts, display_meta)
    raw_phases = (res_1.get("blended_phases") if isinstance(res_1, dict) else None) or []
    valid_phases = [p for p in raw_phases if isinstance(p, dict) and p.get("narrative") and p.get("period_label")]

    raw_ch = (res_2.get("chapters") if isinstance(res_2, dict) else None) or []
    valid_ch = [c for c in raw_ch if isinstance(c, dict) and c.get("title") and (c.get("paragraphs") or c.get("summary"))]

    clean_phases: List[Dict[str, Any]] = []
    src_phases = valid_phases if len(valid_phases) >= 3 else fallback["blended_phases"]
    for ph in src_phases:
        sd = _parse_any_date(ph.get("start_date"))
        ed = _parse_any_date(ph.get("end_date"), end_of_unit=True)
        dur = ph.get("duration") or (_fmt_duration(sd, ed) if (sd and ed) else "Multi-Year")
        clean_phases.append({
            "phase_id": str(ph.get("phase_id") or "phase"),
            "period_label": str(ph.get("period_label") or "").strip(),
            "start_date": str(ph.get("start_date") or ""),
            "end_date": str(ph.get("end_date") or ""),
            "duration": str(dur),
            "status": str(ph.get("status") or "UPCOMING").strip().upper(),
            "headline": str(ph.get("headline") or ph.get("period_label") or "Life Phase").strip(),
            "focus_domain": str(ph.get("focus_domain") or "Overall Life Phase").strip(),
            "systems_blended": [str(s) for s in (ph.get("systems_blended") or ["Vedic", "BCP 108-Yr", "BNN / Nadi"]) if s][:6],
            "narrative": str(ph.get("narrative") or "").strip(),
            "action_tips": [str(t).strip() for t in (ph.get("action_tips") or []) if str(t).strip()][:4],
        })

    clean_chapters: List[Dict[str, Any]] = []
    src_ch = valid_ch if len(valid_ch) >= 4 else fallback["chapters"]
    for idx, ch in enumerate(src_ch, 1):
        clean_chapters.append({
            "id": str(ch.get("id") or f"ch_{idx}"),
            "number": idx,
            "title": str(ch.get("title") or f"Chapter {idx}").strip(),
            "tagline": str(ch.get("tagline") or "").strip(),
            "systems": [str(s) for s in (ch.get("systems") or []) if s][:5],
            "summary": str(ch.get("summary") or "").strip(),
            "paragraphs": [str(p).strip() for p in (ch.get("paragraphs") or []) if str(p).strip()],
            "highlights": [str(h).strip() for h in (ch.get("highlights") or []) if str(h).strip()],
        })

    api_calls = (1 if meta_1.get("used") else 0) + (1 if meta_2.get("used") else 0)
    return {
        "executive_headline": str((res_1 or {}).get("executive_headline") or fallback["executive_headline"]).strip(),
        "executive_summary": str((res_1 or {}).get("executive_summary") or fallback["executive_summary"]).strip(),
        "blended_phases": clean_phases,
        "chapters": clean_chapters,
        "meta": {
            "used": api_calls > 0,
            "provider": meta_1.get("provider") or meta_2.get("provider") or "builtin",
            "model": meta_1.get("model") or meta_2.get("model") or "deterministic",
            "api_calls": api_calls,
            "language": canon_lang,
        },
    }


def _build_full_life_response(
    birth: ia.InstantBirthInput,
    prefs: ia.InstantPrefsInput,
    order_id: str,
    order_status: str,
    created_at: str,
    chart: Optional[Dict[str, Any]] = None,
    include_svgs: bool = True,
) -> Dict[str, Any]:
    lang_key = str(prefs.language or "English").strip() or "English"
    facts, svgs, display_meta = _collect_all_systems_dossier(birth, prefs, chart=chart, include_svgs=include_svgs)

    cached = _load_cached_life_report(order_id, lang_key) if order_id else None
    if cached:
        ai_book = dict(cached)
        ai_book["meta"] = {**(ai_book.get("meta") or {}), "cached": True, "api_calls": 0}
    else:
        ai_book = _synthesize_ai_life_book(facts, display_meta, lang_key)
        if order_id and ai_book.get("meta", {}).get("used"):
            _save_cached_life_report(order_id, lang_key, ai_book)

    return {
        "ok": True,
        "product_type": "life_report",
        "order_id": order_id,
        "order_status": order_status,
        "created_at": created_at,
        "basic_details": display_meta,
        "prefs": prefs.model_dump(),
        "executive_headline": ai_book["executive_headline"],
        "executive_summary": ai_book["executive_summary"],
        "blended_phases": ai_book.get("blended_phases") or [],
        "chapters": ai_book["chapters"],
        "confluence_matrix": facts.get("confluence_matrix") or [],
        "bcp_signals": facts.get("bcp_signals") or {},
        "bnn_signals": facts.get("bnn_signals") or {},
        "svgs": svgs,
        "yogas": facts.get("yogas") or [],
        "dasha_timeline": facts.get("dasha_timeline") or [],
        "ai_meta": ai_book.get("meta") or {},
        "disclaimer": {
            "text": OFFICIAL_DISCLAIMER_TEXT,
            "agreement": OFFICIAL_AGREEMENT_TEXT,
        },
    }


# =============================================================================
# 5. COMMERCIAL BLUE/GOLD BOOK RENDERER (PREDICTIONS FIRST, INDICATIONS AFTER)
# =============================================================================

def _domain_color(domain: str) -> Tuple[str, str]:
    low = (domain or "").lower()
    if any(k in low for k in ("career", "work", "job", "business", "profession", "status")):
        return ("#1d4ed8", "#dbeafe")
    if any(k in low for k in ("wealth", "money", "finance", "income", "asset", "property")):
        return ("#047857", "#d1fae5")
    if any(k in low for k in ("love", "marriage", "partner", "family", "relationship", "child")):
        return ("#be185d", "#fce7f3")
    if any(k in low for k in ("health", "vitality", "stress", "wellness", "body")):
        return ("#b45309", "#fef3c7")
    if any(k in low for k in ("spiritual", "travel", "foreign", "education", "study", "wisdom")):
        return ("#6d28d9", "#ede9fe")
    return ("#102a4c", "#e0f2fe")


def _render_blended_timeline_svg(phases: List[Dict[str, Any]]) -> str:
    dated = []
    for ph in (phases or []):
        sd = _parse_any_date(ph.get("start_date"))
        ed = _parse_any_date(ph.get("end_date"), end_of_unit=True)
        if sd and ed:
            dated.append((sd, ed, ph))
    if not dated:
        return ""

    today = _dt.date.today()
    min_d = min(x[0] for x in dated)
    max_d = max(x[1] for x in dated)
    span_days = max(365, (max_d - min_d).days)

    W, left_pad, right_pad, row_h, top_pad, bot_pad = 760, 185, 86, 32, 36, 24
    plot_w = W - left_pad - right_pad
    H = top_pad + len(dated) * row_h + bot_pad

    def x_pos(d: _dt.date) -> float:
        return left_pad + max(0.0, min(1.0, (d - min_d).days / float(span_days))) * plot_w

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="100%" style="max-width:760px;height:auto;display:block;margin:8px auto;font-family:Segoe UI,Arial,sans-serif;background:#fff;border:1px solid #cbd5e1;border-radius:10px;">',
        f'<rect x="0" y="0" width="{W}" height="{H}" fill="#ffffff" rx="10"/>',
        f'<text x="{left_pad}" y="20" font-size="11" font-weight="800" fill="#102a4c">Chronological Multi-System Life Timeline (All Traditions Blended)</text>',
    ]
    for t_i in range(6):
        frac = t_i / 5.0
        tx = left_pad + frac * plot_w
        yr_d = min_d + _dt.timedelta(days=int(span_days * frac))
        lines.append(f'<line x1="{tx:.1f}" y1="{top_pad - 6}" x2="{tx:.1f}" y2="{H - bot_pad}" stroke="#e2e8f0" stroke-dasharray="3,3" stroke-width="1"/>')
        lines.append(f'<text x="{tx:.1f}" y="{H - 8}" font-size="9.5" fill="#476282" text-anchor="middle">{yr_d.year}</text>')

    for idx, (sd, ed, ph) in enumerate(dated):
        y = top_pad + idx * row_h
        fg, _bg = _domain_color(ph.get("focus_domain") or "")
        is_now = (ph.get("status") == "ACTIVE NOW") or (sd <= today <= ed)
        x1, x2 = x_pos(sd), x_pos(ed)
        bw = max(12.0, x2 - x1)
        if idx % 2 == 1:
            lines.append(f'<rect x="6" y="{y}" width="{W - 12}" height="{row_h}" fill="#f8fafc" rx="4"/>')
        if is_now:
            lines.append(f'<rect x="6" y="{y}" width="{W - 12}" height="{row_h}" fill="#eff6ff" stroke="#1d4ed8" stroke-width="1.2" rx="4"/>')
        lbl = str(ph.get("period_label") or f"{sd.year}-{ed.year}")[:28]
        lines.append(f'<text x="12" y="{y + 19}" font-size="9.5" font-weight="{"800" if is_now else "600"}" fill="#0f294a">{_html.escape(lbl)}</text>')
        lines.append(f'<rect x="{x1:.1f}" y="{y + 8}" width="{bw:.1f}" height="16" rx="4" fill="{fg}" opacity="0.9"/>')
        lines.append(f'<text x="{min(W - 8, x1 + bw + 5):.1f}" y="{y + 19}" font-size="9" font-weight="700" fill="{fg}">{_html.escape(str(ph.get("duration") or ""))}</text>')

    if min_d <= today <= max_d:
        tx_now = x_pos(today)
        lines.append(f'<line x1="{tx_now:.1f}" y1="{top_pad - 8}" x2="{tx_now:.1f}" y2="{H - bot_pad}" stroke="#dc2626" stroke-width="1.8"/>')
        lines.append(f'<rect x="{tx_now - 22:.1f}" y="{top_pad - 18}" width="44" height="13" rx="6" fill="#dc2626"/>')
        lines.append(f'<text x="{tx_now:.1f}" y="{top_pad - 8.5}" font-size="8.5" font-weight="800" fill="#ffffff" text-anchor="middle">TODAY</text>')

    lines.append("</svg>")
    return "".join(lines)


def _render_part1_blended_chronological_html(ai_resp: Dict[str, Any]) -> str:
    h = _html.escape
    phases = ai_resp.get("blended_phases") or []
    svg_html = _render_blended_timeline_svg(phases)

    cards: List[str] = []
    for idx, ph in enumerate(phases, 1):
        st = str(ph.get("status") or "UPCOMING").upper()
        is_now = st == "ACTIVE NOW"
        fg, bg = _domain_color(ph.get("focus_domain") or "")
        st_badge = (
            '<span style="background:#dc2626;color:#fff;padding:2px 9px;border-radius:99px;font-size:10px;font-weight:800;">ACTIVE NOW</span>'
            if is_now else (
                '<span style="background:#e2e8f0;color:#334155;padding:2px 9px;border-radius:99px;font-size:10px;font-weight:700;">PAST PHASE</span>'
                if "PAST" in st else
                '<span style="background:#d1fae5;color:#065f46;padding:2px 9px;border-radius:99px;font-size:10px;font-weight:800;">UPCOMING</span>'
            )
        )
        sys_pills = "".join(
            f'<span style="display:inline-block;padding:1px 7px;margin:2px 4px 2px 0;border-radius:99px;background:#eff6ff;color:#1e3a8a;border:1px solid #bfdbfe;font-size:10px;font-weight:700;">{h(s)}</span>'
            for s in (ph.get("systems_blended") or [])
        )
        tips = "".join(f'<li style="margin-bottom:3px;">{h(t)}</li>' for t in (ph.get("action_tips") or []))
        tips_box = (
            f'<ul style="margin:7px 0 0;padding:8px 12px 8px 24px;background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;font-size:12px;color:#1e3a5f;">{tips}</ul>'
            if tips else ""
        )
        cards.append(
            f'<div id="dh-phase-{idx}" style="page-break-inside:avoid;border:1.5px solid {"#1d4ed8" if is_now else "#cbd5e1"};border-left:5px solid {fg};'
            f'border-radius:10px;padding:13px 15px;margin-bottom:12px;background:{"#eff6ff" if is_now else "#ffffff"};">'
            f'<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:4px;">'
            f'<div style="font-size:12px;font-weight:800;color:#102a4c;">Phase {idx} &middot; {h(str(ph.get("period_label","")))}</div>'
            f'<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">'
            f'<span style="background:{bg};color:{fg};padding:2px 9px;border-radius:99px;font-size:10.5px;font-weight:800;">Duration: {h(str(ph.get("duration","")))}</span>'
            f'{st_badge}</div></div>'
            f'<h3 style="margin:3px 0 6px;font-size:15.5px;color:#0f294a;">{h(str(ph.get("headline","")))}</h3>'
            f'<div style="margin-bottom:7px;">{sys_pills}</div>'
            f'<p style="margin:0;font-size:13px;line-height:1.62;color:#1e3a5f;">{h(str(ph.get("narrative","")))}</p>'
            f'{tips_box}</div>'
        )

    return (
        '<section id="dh-blended-chronology" style="page-break-after:always;padding:4px 0 12px;">'
        f'<div style="background:#fffbeb;border:1.5px solid #d97706;border-radius:10px;padding:13px 16px;margin-bottom:14px;">'
        f'<div style="font-size:16px;font-weight:800;color:#102a4c;margin-bottom:5px;">{h(str(ai_resp.get("executive_headline", "Personal Life Blueprint")))}</div>'
        f'<div style="font-size:13.5px;color:#1e3a5f;line-height:1.58;">{h(str(ai_resp.get("executive_summary", "")))}</div>'
        '</div>'
        + svg_html
        + '<div style="margin-top:12px;">' + "".join(cards) + '</div>'
        + '</section>'
    )


def _render_ai_part1_book_fragment(ai_resp: Dict[str, Any]) -> str:
    b = ai_resp.get("basic_details") or {}
    pillars = b.get("pillar_scores") or {}
    conf_mat = ai_resp.get("confluence_matrix") or b.get("confluence_matrix") or []
    chapters = ai_resp.get("chapters") or []
    h_esc = _html.escape

    pillar_html = "".join(
        f'<div style="border:1px solid #cbd5e1;border-radius:8px;padding:8px 10px;background:#f8fafc;">'
        f'<div style="display:flex;justify-content:space-between;font-weight:700;font-size:12px;color:#0f294a;margin-bottom:4px;">'
        f'<span>{h_esc(str(k))}</span><span>{h_esc(str(v))}%</span></div>'
        f'<div style="height:7px;background:#e2e8f0;border-radius:99px;overflow:hidden;">'
        f'<div style="height:100%;width:{min(100, int(v or 50))}%;background:#1d4ed8;"></div></div></div>'
        for k, v in pillars.items()
    )

    conf_html = ""
    if conf_mat:
        c_rows = []
        for cm in conf_mat:
            tone = cm.get("tone") or "mixed"
            bg = "#dcfce7" if tone == "favorable" else ("#fee2e2" if tone == "caution" else "#fef3c7")
            fg = "#166534" if tone == "favorable" else ("#991b1b" if tone == "caution" else "#92400e")
            sigs = " &middot; ".join(h_esc(s) for s in (cm.get("signals") or []))
            c_rows.append(
                f'<tr><td style="padding:6px 8px;border-bottom:1px solid #e2e8f0;font-weight:700;color:#0f294a;">{h_esc(str(cm.get("domain","")))}</td>'
                f'<td style="padding:6px 8px;border-bottom:1px solid #e2e8f0;text-align:center;font-weight:800;color:#1d4ed8;">{h_esc(str(cm.get("score","")))}%</td>'
                f'<td style="padding:6px 8px;border-bottom:1px solid #e2e8f0;"><span style="background:{bg};color:{fg};padding:2px 8px;border-radius:99px;font-size:10.5px;font-weight:700;">{h_esc(str(cm.get("agreement","")))}</span></td>'
                f'<td style="padding:6px 8px;border-bottom:1px solid #e2e8f0;font-size:11.5px;color:#334155;">{sigs}</td></tr>'
            )
        conf_html = (
            '<div style="page-break-inside:avoid;border:1px solid #cbd5e1;border-radius:10px;padding:10px 12px;margin-bottom:14px;background:#ffffff;">'
            '<div style="font-weight:800;font-size:13px;color:#102a4c;margin-bottom:6px;">Multi-System Confluence Scorecard (Vedic SAV · BNN Zones · BCP 108-Yr · Yogas)</div>'
            '<table style="width:100%;border-collapse:collapse;font-size:12px;">'
            '<thead><tr style="background:#eff6ff;color:#102a4c;"><th style="text-align:left;padding:6px 8px;">Life Domain</th>'
            '<th style="padding:6px 8px;">Score</th><th style="text-align:left;padding:6px 8px;">Agreement</th>'
            '<th style="text-align:left;padding:6px 8px;">Cross-System Evidence</th></tr></thead>'
            f'<tbody>{"".join(c_rows)}</tbody></table></div>'
        )

    ch_blocks: List[str] = []
    for ch in chapters:
        paras = "".join(f'<p style="margin:0 0 8px;line-height:1.6;color:#1e3a5f;">{h_esc(str(p))}</p>' for p in (ch.get("paragraphs") or []))
        bullets = "".join(f'<li style="margin-bottom:4px;color:#1e3a5f;">{h_esc(str(x))}</li>' for x in (ch.get("highlights") or []))
        ul_html = f'<ul style="margin:8px 0 0;padding:10px 14px 10px 26px;background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;">{bullets}</ul>' if bullets else ""
        ch_num = h_esc(str(ch.get("number", "")))
        ch_blocks.append(
            f'<div id="dh-ai-ch-{ch_num}" style="page-break-inside:avoid;border:1px solid #cbd5e1;border-top:3px solid #102a4c;border-radius:10px;padding:14px 16px;margin-bottom:14px;background:#ffffff;">'
            f'<div style="font-size:11px;font-weight:800;text-transform:uppercase;color:#b45309;letter-spacing:.6px;">Part 2 &middot; Chapter {ch_num}</div>'
            f'<h3 style="margin:3px 0 4px;font-size:16.5px;color:#0f294a;">{h_esc(str(ch.get("title", "")))}</h3>'
            f'<div style="font-size:12px;color:#476282;margin-bottom:9px;font-weight:600;">{h_esc(str(ch.get("tagline", "")))}</div>'
            f'<div style="padding:9px 12px;border-left:4px solid #d97706;background:#fffbeb;font-weight:600;color:#102a4c;margin-bottom:10px;">{h_esc(str(ch.get("summary", "")))}</div>'
            f'{paras}{ul_html}</div>'
        )

    return (
        '<section id="dh-ai-executive-part1" style="page-break-after:always;padding:4px 0 12px;">'
        f'<div style="display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-bottom:14px;">{pillar_html}</div>'
        + conf_html
        + "".join(ch_blocks)
        + '<div style="margin-top:14px;padding:11px 14px;border-radius:9px;background:#eff6ff;border:1px solid #bfdbfe;font-size:12.5px;color:#1e3a5f;">'
        '<strong>Parts 3–5 Follow Below (Supporting Indications &amp; Full Compendium):</strong> Visual Charts (D1–D60), '
        'BCP 108-Year Activation &amp; 5-Year Roadmap, Zero-Redundancy BNN 205-Rule Life Domains &amp; Gochar, '
        'KP System, Numerology (Lo Shu), Western/ACG, and Complete Technical Dasha Reference Tables.'
        '</div></section>'
    )


def _render_verbatim_disclaimer_html() -> str:
    return (
        '<div style="page-break-inside:avoid;margin:22px 0 8px;padding:14px 16px;border:1.5px solid #d97706;'
        'border-radius:10px;background:#fffbeb;color:#102a4c;font-size:12px;line-height:1.55;">'
        f'<div><strong>Disclaimer:</strong> {_html.escape(OFFICIAL_DISCLAIMER_TEXT)}</div>'
        '<div style="margin-top:8px;padding-top:8px;border-top:1px dashed #fcd34d;font-weight:600;">'
        'By signing in, clicking Proceed, or generating a report, you acknowledge this Disclaimer and agree to our '
        '<a href="https://destinyhints.com/terms" style="color:#1d4ed8;">Terms of Use</a>, '
        '<a href="https://destinyhints.com/privacy" style="color:#1d4ed8;">Privacy Policy</a> &amp; '
        '<a href="https://destinyhints.com/refund" style="color:#1d4ed8;">Refund Policy</a>.'
        '</div></div>'
    )


def _inject_part1_and_disclaimer(full_html: str, part1_html: str) -> str:
    doc = full_html or ""
    m_h2 = re.search(r"<h2\b", doc, flags=re.I)
    if m_h2:
        doc = doc[: m_h2.start()] + part1_html + doc[m_h2.start() :]
    elif "<body" in doc.lower():
        doc = re.sub(r"(<body[^>]*>)", r"\1" + part1_html, doc, count=1, flags=re.I)
    else:
        doc = part1_html + doc
    disc = _render_verbatim_disclaimer_html()
    return doc.replace("</body>", disc + "</body>", 1) if "</body>" in doc else (doc + disc)


def _render_clean_cover_page(birth_obj: Any, display_meta: Dict[str, Any], order_id: str) -> str:
    """Typography-only Royal Blue & Warm Gold cover: ZERO logo, ZERO QR, ZERO owner personal details."""
    h = _html.escape
    b_name = str(getattr(birth_obj, "name", None) or display_meta.get("name") or "Native")
    b_date = str(getattr(birth_obj, "date", None) or display_meta.get("date") or "")
    b_time = str(getattr(birth_obj, "time", None) or display_meta.get("time") or "")
    b_place = str(getattr(birth_obj, "place", None) or display_meta.get("place") or "")
    lagna = str(display_meta.get("lagna") or "-")
    moon = str(display_meta.get("moon_sign") or "-")
    nak = str(display_meta.get("nakshatra") or "")
    pada = str(display_meta.get("pada") or "")
    lang = str(display_meta.get("language") or "English")
    gen_date = _dt.date.today().strftime("%d %B %Y")

    return (
        '<section id="dh-clean-cover" style="page-break-after:always;min-height:92vh;display:flex;flex-direction:column;'
        'justify-content:space-between;padding:42px 34px;border:2px solid #1d4ed8;border-radius:14px;'
        'background:linear-gradient(160deg,#ffffff 0%,#f0f6ff 55%,#fffbeb 100%);color:#0f294a;'
        '-webkit-print-color-adjust:exact;print-color-adjust:exact;">'
        '<div>'
        '<div style="text-align:center;padding-top:26px;padding-bottom:26px;border-bottom:2px solid #d97706;">'
        '<div style="font-size:12px;font-weight:800;letter-spacing:2.4px;text-transform:uppercase;color:#1d4ed8;margin-bottom:14px;">'
        'PERSONALIZED MULTI-SYSTEM LIFE COMPENDIUM</div>'
        '<h1 style="margin:0 0 12px;font-size:40px;font-weight:900;letter-spacing:-0.5px;color:#102a4c;line-height:1.12;">Full Life Report</h1>'
        '<div style="font-size:20px;font-weight:700;color:#9e4714;margin-bottom:6px;">from Destiny Hints</div>'
        '<div style="font-size:13.5px;font-weight:700;letter-spacing:0.9px;text-transform:uppercase;color:#1e3a5f;">powered by GSPari Labs</div>'
        '</div>'
        '<div style="margin:30px auto 0;max-width:620px;background:#ffffff;border:1px solid #cbd5e1;border-radius:12px;padding:22px 24px;">'
        '<div style="font-size:11px;font-weight:800;letter-spacing:1.2px;text-transform:uppercase;color:#1d4ed8;margin-bottom:12px;">Prepared For</div>'
        f'<div style="font-size:24px;font-weight:900;color:#0f294a;margin-bottom:14px;">{h(b_name)}</div>'
        '<table style="width:100%;border-collapse:collapse;font-size:13.5px;color:#0f294a;">'
        f'<tr><td style="padding:6px 0;color:#476282;width:38%;border-bottom:1px solid #e2e8f0;">Date &amp; Time of Birth</td><td style="padding:6px 0;font-weight:700;border-bottom:1px solid #e2e8f0;">{h(b_date)} &middot; {h(b_time)}</td></tr>'
        f'<tr><td style="padding:6px 0;color:#476282;border-bottom:1px solid #e2e8f0;">Place of Birth</td><td style="padding:6px 0;font-weight:700;border-bottom:1px solid #e2e8f0;">{h(b_place)}</td></tr>'
        f'<tr><td style="padding:6px 0;color:#476282;border-bottom:1px solid #e2e8f0;">Rising Sign (Ascendant)</td><td style="padding:6px 0;font-weight:700;border-bottom:1px solid #e2e8f0;">{h(lagna)}</td></tr>'
        f'<tr><td style="padding:6px 0;color:#476282;border-bottom:1px solid #e2e8f0;">Moon Sign &amp; Birth Star</td><td style="padding:6px 0;font-weight:700;border-bottom:1px solid #e2e8f0;">{h(moon)}' + (f' &middot; {h(nak)}' + (f' (Pada {h(pada)})' if pada else '') if nak else '') + '</td></tr>'
        f'<tr><td style="padding:6px 0;color:#476282;">Report Language &amp; Reference</td><td style="padding:6px 0;font-weight:700;">{h(lang)} &middot; {h(order_id)}</td></tr>'
        '</table></div>'
        '<div style="margin:22px auto 0;max-width:620px;text-align:center;font-size:12.5px;color:#1e3a5f;line-height:1.6;">'
        'Blending Vedic Dashas, BCP 108-Year Activation, BNN 205-Rule Nadi Insights, KP System, Numerology, and Western Perspectives — '
        'presented first in plain chronological order, followed by complete charts and supporting system indications.'
        '</div></div>'
        f'<div style="text-align:center;padding-top:18px;border-top:1px solid #cbd5e1;font-size:11.5px;color:#476282;">'
        f'Full Life Report from Destiny Hints powered by GSPari Labs &middot; Generated on {h(gen_date)}</div></section>'
    )


def _strip_owner_branding_opts(opts: Dict[str, Any]) -> Dict[str, Any]:
    clean = dict(opts or {})
    clean["inc_cover_page"] = False
    clean["cover_settings"] = {
        "show_logo": False, "logo_path": "", "show_qr": False, "qr_path": "",
        "business_name": "Destiny Hints", "tagline": "powered by GSPari Labs",
        "report_title": "Full Life Report", "invocation": "", "astrologer_name": "",
        "contact": "", "phone": "", "email": "", "address": "", "website": "destinyhints.com",
    }
    clean["footer_brand_text"] = "Full Life Report · Destiny Hints powered by GSPari Labs"
    clean["brand_text"] = "Destiny Hints powered by GSPari Labs"
    return clean


def _classify_section_for_layman(title_text: str) -> Tuple[int, int, str]:
    """Place Visual Charts in Part 3, Supporting Indications (BCP/BNN/KP/Num/Western) in Part 4, Technical Appendix in Part 5."""
    t = re.sub(r"\s+", " ", (title_text or "")).strip().lower()
    if any(k in t for k in ("basic", "birth detail", "panchang", "అవకహడ", "పంచాంగ", "पंचांग", "जन्म")):
        return (3, 10, "Core birth profile, Rising Sign, Moon Sign, Birth Star, and birth-day Panchang.")
    if any(k in t for k in ("divisional", "varga", "వర్గ", "वर्ग", "rashi", "navamsha")) and "heatmap" not in t and "shodasha" not in t:
        return (3, 20, "Main horoscope (D1) and specialized charts (D9 Marriage, D10 Career, and all 16 Vargas).")
    if any(k in t for k in ("chart", "heatmap", "sudarshana", "bar", "graph")) and any(k in t for k in ("shadbala", "bhavabala", "ashtakavarga", "varga", "sudarshana", "bcp")):
        return (3, 30, "Visual strength charts — taller bars or brighter scores reflect stronger natural support.")

    if any(k in t for k in ("bcp", "bhrigu chakra")):
        return (4, 10, "Detailed Bhrigu Chakra Paddhati (BCP 108-Year) house activation, Chakra-Swami cycle & 5-year roadmap.")
    if any(k in t for k in ("bnn", "nadi", "నాడీ", "नाड़ी")):
        return (4, 20, "Zero-redundancy Bhrigu Nandi Nadi (205-Rule KB) planetary linkages, life domains, yogas & slow-mover transits.")
    if any(k in t for k in ("chronological", "biography", "life report", "life timeline", "జీవిత", "जीवन")):
        return (4, 30, "Extended life biography narrative supporting the Part 1 blended chronological timeline.")
    if any(k in t for k in ("general prediction", "life prediction", "ఫలిత", "भविष्य")):
        return (4, 35, "Classical planetary-placement indications supporting Part 2.")
    if any(k in t for k in ("kp", "krishnamurti", "cusp", "dba", "significator", "events scan")):
        return (4, 40, "Krishnamurti Paddhati (KP) star-level cuspal rulings and event timing indications.")
    if any(k in t for k in ("numerology", "lo shu", "pythagorean", "సంఖ్యా", "अंक")):
        return (4, 50, "Vedic, Chaldean, Lo Shu Grid, and Pythagorean Numerology profiles.")
    if any(k in t for k in ("remed", "dosha", "lal kitab", "పరిహార", "దోష", "उपाय", "दोष")):
        return (4, 60, "Detailed dosha checks and classical/Lal Kitab balancing remedies.")
    if any(k in t for k in ("yoga", "bphs", "యోగ", "योग")) and "yogini" not in t:
        return (4, 65, "Full catalog of classical BPHS and research yogas detected in your chart.")
    if any(k in t for k in ("varshaphal", "tajaka", "tithi pravesha", "annual", "gochar", "transit", "ashtakavarga")):
        return (4, 70, "Annual solar-return forecasts and Ashtakavarga support scores.")
    if any(k in t for k in ("western", "tropical", "astrocartography", "acg", "temperament")):
        return (4, 80, "Western Tropical temperament, aspects, progressions, and Astrocartography zones.")

    if any(k in t for k in ("dasha", "vimshottari", "yogini", "chara", "ashtottari", "5-level", "దశ", "दशा")):
        return (5, 40, "Complete multi-decade planetary period reference tables.")
    if any(k in t for k in ("graha", "sphuta", "shadbala", "bhavabala", "bhava chalit", "arudha", "shodashavarga", "navatara", "nakshatra cycle")):
        return (5, 20, "Detailed mathematical longitudes and strength calculations for astrologer verification.")

    return (4, 95, "")


def _optimize_200p_book_for_layman(
    full_html: str,
    ai_resp: Dict[str, Any],
    lang: str = "English",
    birth_obj: Any = None,
    chart: Optional[Dict[str, Any]] = None,
) -> str:
    doc = full_html or ""
    m_open = re.search(r"<body[^>]*>", doc, flags=re.I)
    m_close = re.search(r"</body>", doc, flags=re.I)
    head_part = doc[: m_open.end()] if m_open else "<!doctype html><html><head><meta charset='utf-8'></head><body>"
    body_inner = doc[m_open.end() : m_close.start()] if (m_open and m_close) else doc
    tail_part = doc[m_close.start() :] if m_close else "</body></html>"

    display_meta = ai_resp.get("basic_details") or {}
    order_id = str(ai_resp.get("order_id") or "")

    cover_html = _render_clean_cover_page(birth_obj, display_meta, order_id)
    part1_html = _render_part1_blended_chronological_html(ai_resp)
    part2_html = _render_ai_part1_book_fragment(ai_resp)

    h2_matches = list(re.finditer(r"<h2\b[^>]*>([\s\S]*?)</h2>", body_inner, flags=re.I))
    buckets: Dict[int, List[Tuple[int, int, str, str, str]]] = {3: [], 4: [], 5: []}
    for idx, hm in enumerate(h2_matches):
        seg_start = hm.start()
        seg_end = h2_matches[idx + 1].start() if idx + 1 < len(h2_matches) else len(body_inner)
        seg_html = body_inner[seg_start:seg_end]
        clean_title = _html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", hm.group(1) or ""))).strip()
        low_t = clean_title.lower()
        if any(k in low_t for k in ("table of contents", "contents", "index", "విషయ సూచిక", "विषय सूची")) and len(seg_html) < 45000:
            continue
        p_no, prio, tip = _classify_section_for_layman(clean_title)
        buckets[p_no].append((prio, idx, clean_title, seg_html, tip))

    toc_rows: List[str] = []
    part_chunks: List[str] = []

    p1 = _LAYMAN_PARTS_V5[0]
    toc_rows.append(f'<div class="dh-toc-part"><a href="#{p1[1]}"><strong>{_html.escape(p1[2])}</strong></a></div>')
    for idx_p, ph in enumerate(ai_resp.get("blended_phases") or [], 1):
        toc_rows.append(f'<div class="dh-toc-item"><a href="#dh-phase-{idx_p}">Phase {idx_p}: {_html.escape(str(ph.get("headline","")[:65]))}</a></div>')
    part_chunks.append(
        f'<div id="{p1[1]}" class="dh-part-banner" style="page-break-before:always;">'
        f'<div class="dh-part-kicker">PART 1 OF 5 &middot; BLENDED CHRONOLOGICAL PREDICTIONS</div>'
        f'<h2>{_html.escape(p1[2])}</h2><p>{_html.escape(p1[3])}</p></div>'
        + part1_html
    )

    p2 = _LAYMAN_PARTS_V5[1]
    toc_rows.append(f'<div class="dh-toc-part"><a href="#{p2[1]}"><strong>{_html.escape(p2[2])}</strong></a></div>')
    for ch in (ai_resp.get("chapters") or []):
        toc_rows.append(
            f'<div class="dh-toc-item"><a href="#dh-ai-ch-{_html.escape(str(ch.get("number","")))}">'
            f'Ch. {_html.escape(str(ch.get("number","")))}: {_html.escape(str(ch.get("title","")))}</a></div>'
        )
    part_chunks.append(
        f'<div id="{p2[1]}" class="dh-part-banner" style="page-break-before:always;">'
        f'<div class="dh-part-kicker">PART 2 OF 5 &middot; CONFLUENCE SCORECARD &amp; LIFE PILLARS</div>'
        f'<h2>{_html.escape(p2[2])}</h2><p>{_html.escape(p2[3])}</p></div>'
        + part2_html
    )

    sec_counter = 0
    for part_no, part_id, part_title, part_desc in _LAYMAN_PARTS_V5[2:]:
        items = sorted(buckets.get(part_no) or [], key=lambda x: (x[0], x[1]))
        if not items:
            continue
        toc_rows.append(
            f'<div class="dh-toc-part"><a href="#{part_id}"><strong>{_html.escape(part_title)}</strong> '
            f'<span style="color:#476282;font-weight:600;">({len(items)} sections)</span></a></div>'
        )
        part_chunks.append(
            f'<div id="{part_id}" class="dh-part-banner" style="page-break-before:always;">'
            f'<div class="dh-part-kicker">PART {part_no} OF 5</div>'
            f'<h2>{_html.escape(part_title)}</h2><p>{_html.escape(part_desc)}</p></div>'
        )
        for _prio, _orig_i, title_txt, seg_html, tip in items:
            sec_counter += 1
            sec_anchor = f"dh-sec-{sec_counter}"
            toc_rows.append(f'<div class="dh-toc-item"><a href="#{sec_anchor}">{sec_counter}. {_html.escape(title_txt)}</a></div>')
            tip_box = f'<div class="dh-layman-tip"><strong>Reader Guide:</strong> {_html.escape(tip)}</div>' if tip else ""
            seg_anchored = re.sub(
                r"(<h2\b[^>]*>[\s\S]*?</h2>)",
                lambda m: f'<a id="{sec_anchor}"></a>' + m.group(1) + tip_box,
                seg_html,
                count=1,
                flags=re.I,
            )
            part_chunks.append(seg_anchored)

    toc_html = (
        '<section id="dh-layman-toc" class="dh-toc-page" style="page-break-before:always;page-break-after:always;">'
        '<h2 style="color:#102a4c;border-bottom:2px solid #d97706;padding-bottom:6px;margin-top:0;">'
        'Full Life Report Index — Predictions First, Supporting Indications After</h2>'
        '<p style="font-size:12.5px;color:#476282;margin:0 0 12px;">'
        'Begins with Blended Chronological Life Predictions (Part 1) and your Multi-System Confluence Scorecard &amp; Life Chapters (Part 2), '
        'followed by Visual Charts (Part 3), Detailed Multi-System Indications including BCP 108-Yr &amp; BNN 205-Rule KB (Part 4), and Technical Reference Tables (Part 5).</p>'
        f'<div class="dh-toc-grid">{"".join(toc_rows)}</div></section>'
    )

    layman_css = (
        '<style id="dh-layman-v5-css">'
        '.dh-part-banner{background:linear-gradient(135deg,#0f294a 0%,#1d4ed8 100%);color:#ffffff;'
        'padding:18px 20px;border-radius:12px;margin:20px 0 14px;border-left:6px solid #f59e0b;'
        '-webkit-print-color-adjust:exact;print-color-adjust:exact;page-break-after:avoid;}'
        '.dh-part-banner h2{margin:4px 0 6px !important;color:#ffffff !important;border:0 !important;padding:0 !important;font-size:19px !important;}'
        '.dh-part-banner p{margin:0;font-size:13px;color:#dbeafe;line-height:1.5;}'
        '.dh-part-kicker{font-size:11px;font-weight:800;letter-spacing:.8px;color:#fde68a;text-transform:uppercase;}'
        '.dh-layman-tip{margin:6px 0 12px;padding:8px 12px;border-left:4px solid #1d4ed8;background:#eff6ff;'
        'color:#102a4c;border-radius:0 8px 8px 0;font-size:12.5px;line-height:1.5;}'
        '.dh-toc-page{padding:8px 4px;}'
        '.dh-toc-grid{column-count:2;column-gap:22px;font-size:12px;}'
        '@media (max-width:720px){.dh-toc-grid{column-count:1;}}'
        '.dh-toc-part{margin:10px 0 4px;padding-bottom:3px;border-bottom:1px solid #cbd5e1;break-inside:avoid;}'
        '.dh-toc-part a{color:#102a4c;text-decoration:none;}'
        '.dh-toc-item{padding:2px 0 2px 10px;break-inside:avoid;}'
        '.dh-toc-item a{color:#1e3a5f;text-decoration:none;}'
        '.dh-toc-item a:hover{text-decoration:underline;color:#1d4ed8;}'
        '</style>'
    )
    head_part = head_part.replace("</head>", layman_css + "</head>", 1) if "</head>" in head_part else (layman_css + head_part)
    return head_part + cover_html + toc_html + "".join(part_chunks) + _render_verbatim_disclaimer_html() + tail_part


def _build_all_systems_200p_opts(
    jhd: Any,
    birth: ia.InstantBirthInput,
    prefs: ia.InstantPrefsInput,
    page_size: str = "A4",
) -> Dict[str, Any]:
    lang = str(prefs.language or "English").strip() or "English"
    style = str(prefs.chart_style or "South Indian").strip() or "South Indian"
    eff_paper = "B5" if str(page_size or "A4").strip().upper() == "B5" else "A4"

    sections: Dict[str, Any] = {}
    vargas = list(_ALL_16_VARGAS)
    try:
        import print_unified_systems as pus
        mdl = pus.get_builtin_unified_model("All Systems (Vedic + BNN + KP + Western)", _ALL_16_VARGAS, has_notes=False)
        if isinstance(mdl, dict):
            sections.update(mdl.get("sections") or {})
            if mdl.get("vargas"):
                vargas = list(mdl["vargas"])
    except Exception:
        pass

    must_on = (
        "inc_cover_page", "inc_toc_page", "inc_basic", "inc_graha", "inc_graha_sphuta",
        "inc_bcp", "inc_shadbala", "inc_bhavabala", "inc_ashtakavarga", "inc_ashtakavarga_interp",
        "inc_dasha", "inc_dasha_5level", "inc_dasha_full_vimshottari", "inc_dasha_full_yogini",
        "inc_dasha_full_chara", "inc_dasha_full_ashtottari",
        "inc_shodashavarga", "inc_arudha", "inc_bphs", "inc_bphs_yogas", "inc_general_predictions",
        "inc_chronological_life_report", "inc_vedic_dosha_remedies", "inc_bhava_chalit",
        "inc_sudarshana_chakra", "inc_uniform_30_running", "inc_tajaka_analysis",
        "inc_research_yogas", "inc_research_remedies",
        "inc_shadbala_chart", "inc_bhavabala_chart", "inc_ashtakavarga_chart",
        "inc_bcp_chart", "inc_dasha_timeline", "inc_varga_heatmap",
        "inc_kp_system", "inc_kp_charts_profile", "inc_kp_planets_cusps",
        "inc_kp_significators_rp", "inc_kp_dasa", "inc_kp_events_scan",
        "inc_kp_cusp_rulings", "inc_kp_planet_strong", "inc_kp_running_dba",
        "inc_bnn_positions", "inc_bnn_yogas_audit", "inc_bnn_linkages",
        "inc_bnn_life_domains", "inc_bnn_gochar", "inc_bnn_progressions",
        "inc_west_natal", "inc_west_cusps_temp", "inc_west_aspects",
        "inc_west_progressions", "inc_west_acg",
        "inc_num_profile", "inc_num_loshu", "inc_num_pythagorean", "inc_num_timing",
        "inc_varshaphal", "inc_tithi_pravesha", "inc_navatara",
        "inc_running_chart", "inc_nakshatra_cycle",
    )
    for k in must_on:
        sections[k] = True
    for k_off in ("inc_notes", "inc_panchang_daily", "inc_panchang_monthly_cal", "inc_panchang_muhurta"):
        sections[k_off] = False
    sections["kp_strong_only"] = False

    b_dt = _parse_any_date(birth.date) or _dt.date(1990, 1, 1)
    cur_bcp_age = _running_age_year(b_dt)
    return {
        **sections,
        "client_name": getattr(jhd, "name", None) or birth.name or "Native",
        "language": lang,
        "chart_style": style,
        "bnn_gender": birth.gender or "Male",
        "bcp_age": cur_bcp_age,
        "bcp_ref": "Ascendant",
        "running_years": cur_bcp_age,
        "vargas": vargas,
        "page_size": eff_paper,
        "page_orientation": "Portrait",
    }


def _prepare_unified_book_bundle(
    rec: Dict[str, Any],
    chart_style: Optional[str] = None,
    page_size: str = "A4",
) -> Tuple[Any, Dict[str, Any], Dict[str, Any], str, ia.InstantBirthInput, ia.InstantPrefsInput]:
    wm = _web_mod()
    birth_obj = ia.InstantBirthInput(**(rec.get("birth") or {}))
    prefs_dict = dict(rec.get("prefs") or {})
    if chart_style:
        prefs_dict["chart_style"] = chart_style
    prefs_obj = ia.InstantPrefsInput(**prefs_dict)

    jhd, chart, _, _ = _compute_chart_once(birth_obj, prefs_obj)
    ai_resp = _build_full_life_response(
        birth_obj,
        prefs_obj,
        order_id=str(rec.get("order_id") or ""),
        order_status=str(rec.get("status") or "paid"),
        created_at=str(rec.get("created_at") or ""),
        chart=chart,
        include_svgs=False,
    )
    opts = _strip_owner_branding_opts(_build_all_systems_200p_opts(jhd, birth_obj, prefs_obj, page_size=page_size))
    extra_rules = ""
    if hasattr(wm, "_render_web_research_rules_html"):
        try:
            extra_rules = wm._render_web_research_rules_html(chart, want_yogas=True, want_remedies=True) or ""
        except Exception:
            extra_rules = ""
    return chart, opts, ai_resp, extra_rules, birth_obj, prefs_obj


def _generate_unified_200p_book_html(
    rec: Dict[str, Any],
    chart_style: Optional[str] = None,
    page_size: str = "A4",
) -> str:
    wm = _web_mod()
    import print_manager as pm

    chart, opts, ai_resp, extra_rules, birth_obj, prefs_obj = _prepare_unified_book_bundle(rec, chart_style, page_size)
    with wm._COMPUTE_LOCK:
        if hasattr(pm, "_anth_pm_set_global_prefs"):
            pm._anth_pm_set_global_prefs(opts["page_size"], opts["page_orientation"])
        doc = pm.generate_printable_html_document(chart, opts, auto_trigger_print=False)
    if hasattr(wm, "_clean_raw_remedy_dicts_in_html"):
        doc = wm._clean_raw_remedy_dicts_in_html(doc)
    if extra_rules:
        doc = doc.replace("</body>", extra_rules + "</body>", 1) if "</body>" in doc else (doc + extra_rules)
    return _optimize_200p_book_for_layman(doc, ai_resp, lang=str(prefs_obj.language or "English"), birth_obj=birth_obj, chart=chart)


def _render_or_load_cached_pdf(
    rec: Dict[str, Any],
    order_id: str,
    chart_style: Optional[str],
    page_size: str,
) -> Response:
    wm = _web_mod()
    import print_manager as pm

    eff_paper = "B5" if str(page_size or "A4").strip().upper() == "B5" else "A4"
    prefs_dict = dict(rec.get("prefs") or {})
    eff_style = str(chart_style or prefs_dict.get("chart_style") or "South Indian")
    eff_lang = str(prefs_dict.get("language") or "English")
    sid = _safe_oid(str(rec.get("order_id") or order_id))
    cache_tag = re.sub(r"[^A-Za-z0-9_-]", "", f"{sid}_{eff_lang}_{eff_style}_{eff_paper}_v{_LIFE_CACHE_VERSION}")
    pdf_cache_fp = _life_cache_dir() / f"{cache_tag}.pdf"

    pdf_bytes: Optional[bytes] = None
    if pdf_cache_fp.is_file() and pdf_cache_fp.stat().st_size > 20000:
        try:
            pdf_bytes = pdf_cache_fp.read_bytes()
        except Exception:
            pdf_bytes = None
    if pdf_bytes is None:
        pdf_bytes = _gcs_read_bytes(f"data_orders/life_reports/{cache_tag}.pdf")
        if pdf_bytes:
            try:
                pdf_cache_fp.write_bytes(pdf_bytes)
            except Exception:
                pass

    if pdf_bytes is None:
        chart, opts, ai_resp, extra_rules, birth_obj, _prefs_obj = _prepare_unified_book_bundle(rec, chart_style, eff_paper)
        tmp_pdf = Path(tempfile.gettempdir()) / f"anth_life_v5_{uuid.uuid4().hex[:10]}.pdf"
        try:
            with wm._COMPUTE_LOCK:
                if hasattr(pm, "_anth_pm_set_global_prefs"):
                    pm._anth_pm_set_global_prefs(opts["page_size"], opts["page_orientation"])
                _orig_gen = pm.generate_printable_html_document
                _orig_brand = getattr(pm, "_resolve_footer_brand_text", None)

                def _patched_gen(_c, _o, *args, **kwargs):
                    _doc = _orig_gen(_c, _o, *args, **kwargs)
                    if hasattr(wm, "_clean_raw_remedy_dicts_in_html"):
                        _doc = wm._clean_raw_remedy_dicts_in_html(_doc)
                    if extra_rules:
                        _doc = _doc.replace("</body>", extra_rules + "</body>", 1) if "</body>" in _doc else (_doc + extra_rules)
                    return _optimize_200p_book_for_layman(_doc, ai_resp, lang=eff_lang, birth_obj=birth_obj, chart=chart)

                pm.generate_printable_html_document = _patched_gen
                if _orig_brand is not None:
                    pm._resolve_footer_brand_text = lambda _options=None: "Destiny Hints powered by GSPari Labs"
                try:
                    out_path = pm.generate_horoscope_pdf_file(chart, opts, output_pdf_path=tmp_pdf)
                finally:
                    pm.generate_printable_html_document = _orig_gen
                    if _orig_brand is not None:
                        pm._resolve_footer_brand_text = _orig_brand

            pdf_bytes = Path(out_path).read_bytes()
            if hasattr(wm, "_anth_finalize_pdf_bytes"):
                pdf_bytes = wm._anth_finalize_pdf_bytes(pdf_bytes, page_size=opts["page_size"], page_orientation=opts["page_orientation"])
        finally:
            tmp_pdf.unlink(missing_ok=True)

        try:
            pdf_cache_fp.write_bytes(pdf_bytes)
        except Exception:
            pass
        if pdf_bytes:
            _gcs_write(f"data_orders/life_reports/{cache_tag}.pdf", pdf_bytes, "application/pdf")

    b_name = str((rec.get("birth") or {}).get("name") or "Horoscope")
    safe_nm = re.sub(r"[^\w\-]+", "_", b_name).strip("_") or "Horoscope"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_nm}_Full_Life_Report_Destiny_Hints_{eff_paper}.pdf"'},
    )


def _build_lightweight_delivery_summary(
    rec: Dict[str, Any],
    order_id: str,
    chart_style: Optional[str] = None,
    tok: Optional[str] = None,
) -> Dict[str, Any]:
    """Commercial PDF-first delivery payload (<15 KB JSON, zero 200-page DOM lag)."""
    birth_obj = ia.InstantBirthInput(**(rec.get("birth") or {}))
    prefs_dict = dict(rec.get("prefs") or {})
    if chart_style:
        prefs_dict["chart_style"] = chart_style
    prefs_obj = ia.InstantPrefsInput(**prefs_dict)

    ai_resp = _build_full_life_response(
        birth_obj, prefs_obj,
        order_id=str(rec.get("order_id") or order_id),
        order_status=str(rec.get("status") or "paid"),
        created_at=str(rec.get("created_at") or ""),
        include_svgs=False,
    )
    oid = str(rec.get("order_id") or order_id)
    eff_style = str(prefs_obj.chart_style or "South Indian")
    tok_q = f"&tok={tok}" if tok else ""
    base = f"/api/life-report/order/{oid}"
    b = ai_resp.get("basic_details") or {}

    return {
        "ok": True,
        "order_id": oid,
        "status": str(rec.get("status") or "paid"),
        "name": b.get("name") or birth_obj.name or "Native",
        "date": b.get("date") or birth_obj.date,
        "time": b.get("time") or birth_obj.time,
        "place": b.get("place") or birth_obj.place or "",
        "language": b.get("language") or "English",
        "chart_style": eff_style,
        "lagna": b.get("lagna") or "",
        "moon_sign": b.get("moon_sign") or "",
        "nakshatra": b.get("nakshatra") or "",
        "running_bcp_year": b.get("running_bcp_year"),
        "systems_included": b.get("systems_included") or [],
        "executive_headline": ai_resp.get("executive_headline") or "",
        "executive_summary": ai_resp.get("executive_summary") or "",
        "confluence_matrix": ai_resp.get("confluence_matrix") or [],
        "phase_previews": [
            {
                "period_label": ph.get("period_label"),
                "duration": ph.get("duration"),
                "status": ph.get("status"),
                "headline": ph.get("headline"),
                "systems_blended": ph.get("systems_blended") or [],
                "excerpt": str(ph.get("narrative") or "")[:240],
            }
            for ph in (ai_resp.get("blended_phases") or [])[:5]
        ],
        "download_urls": {
            "pdf_a4": f"{base}/book-pdf-v3?chart_style={eff_style}&page_size=A4{tok_q}",
            "pdf_b5": f"{base}/book-pdf-v3?chart_style={eff_style}&page_size=B5{tok_q}",
            "html_view": f"{base}/compendium-html?chart_style={eff_style}&page_size=A4{tok_q}",
        },
        "ai_meta": ai_resp.get("ai_meta") or {},
        "disclaimer": ai_resp.get("disclaimer") or {"text": OFFICIAL_DISCLAIMER_TEXT, "agreement": OFFICIAL_AGREEMENT_TEXT},
    }


# =============================================================================
# 6. FASTAPI ROUTES (100% BACKWARD COMPATIBLE + NEW COMMERCIAL PDF-FIRST ROUTES)
# =============================================================================

class LifeReportGenerateReq(BaseModel):
    birth: ia.InstantBirthInput
    prefs: ia.InstantPrefsInput = Field(default_factory=ia.InstantPrefsInput)


def _check_generate_permissions(request: Request) -> Tuple[Optional[Dict[str, Any]], bool]:
    wm = _web_mod()
    ck = request.cookies.get(wm.SESSION_COOKIE_NAME)
    user = wm._verify_session_token(ck) if ck else None
    is_admin = _is_admin_user(user)

    if wm._is_auth_required():
        if not user:
            raise HTTPException(status_code=401, detail="Please sign in with Google to generate a Full Life Report.")
        if not (is_admin or user.get("can_instant") or user.get("can_astrologer")):
            raise HTTPException(status_code=403, detail="Access not enabled for this account.")
    if hasattr(ia, "_is_life_report_enabled") and (not ia._is_life_report_enabled()) and (not is_admin):
        raise HTTPException(status_code=503, detail="Full Life Report will be available soon. Please check back shortly.")
    if ia._is_payment_gateway_required() and not is_admin:
        raise HTTPException(status_code=402, detail="Payment is required before generating a Full Life Report.")
    return user, is_admin


def _create_test_life_order_record(req: LifeReportGenerateReq, user: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    owner_email = str((user or {}).get("email") or "public").strip().lower()
    now_iso = _dt.datetime.now(_dt.timezone.utc).isoformat()
    oid = "LIFE_" + _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6].upper()
    birth_dump = req.birth.model_dump()
    prefs_dump = req.prefs.model_dump()
    seal = ""
    try:
        seal = ia._compute_order_seal(
            order_id=oid, owner_email=owner_email, birth_dict=birth_dump,
            query_ids=["LIFE_REPORT_FULL"], paid_question_count=1, amount_paise=0, payment_id="",
        )
    except Exception:
        seal = ""
    order_rec = {
        "order_id": oid, "owner_email": owner_email, "created_at": now_iso,
        "status": "paid_test", "payment_id": "", "amount_paise": 0,
        "paid_question_count": 1, "query_ids": ["LIFE_REPORT_FULL"],
        "custom_questions": {}, "birth": birth_dump, "prefs": prefs_dump,
        "ai_narrations": {}, "seal": seal,
    }
    _save_life_order_meta(order_rec)
    _safe_save_ia_order_record(oid, order_rec)
    return order_rec


@router.post("/book-prepare")
def api_life_report_book_prepare(req: LifeReportGenerateReq, request: Request):
    """Admin/Test PDF-first order preparation: creates order & returns lightweight summary + PDF links."""
    user, _is_admin = _check_generate_permissions(request)
    order_rec = _create_test_life_order_record(req, user)
    return _build_lightweight_delivery_summary(order_rec, order_rec["order_id"], chart_style=req.prefs.chart_style)


@router.get("/order/{order_id}/summary")
def api_life_report_order_summary(
    order_id: str,
    request: Request,
    chart_style: Optional[str] = Query(None),
    tok: Optional[str] = Query(None),
):
    """Lightweight PDF-first delivery hub summary for any paid or admin order."""
    rec = _authorize_life_order(order_id, request, tok)
    return _build_lightweight_delivery_summary(rec, order_id, chart_style=chart_style, tok=tok)


@router.post("/generate")
def api_life_report_generate(req: LifeReportGenerateReq, request: Request):
    user, _is_admin = _check_generate_permissions(request)
    order_rec = _create_test_life_order_record(req, user)
    return _build_full_life_response(
        req.birth, req.prefs,
        order_id=order_rec["order_id"],
        order_status="paid_test",
        created_at=order_rec["created_at"],
    )


@router.get("/order/{order_id}")
def api_life_report_get_order(
    order_id: str,
    request: Request,
    chart_style: Optional[str] = Query(None),
    tok: Optional[str] = Query(None),
):
    rec = _authorize_life_order(order_id, request, tok)
    birth_obj = ia.InstantBirthInput(**(rec.get("birth") or {}))
    prefs_dict = dict(rec.get("prefs") or {})
    if chart_style:
        prefs_dict["chart_style"] = chart_style
    prefs_obj = ia.InstantPrefsInput(**prefs_dict)
    return _build_full_life_response(
        birth_obj, prefs_obj,
        order_id=str(rec.get("order_id") or order_id),
        order_status=str(rec.get("status") or "paid"),
        created_at=str(rec.get("created_at") or ""),
    )


@router.post("/book-generate")
def api_life_report_book_generate(
    req: LifeReportGenerateReq,
    request: Request,
    page_size: str = Query("A4"),
):
    user, _is_admin = _check_generate_permissions(request)
    order_rec = _create_test_life_order_record(req, user)
    birth_dump = order_rec["birth"]
    prefs_dump = order_rec["prefs"]
    book_html = _generate_unified_200p_book_html(order_rec, chart_style=prefs_dump.get("chart_style"), page_size=page_size)
    return {
        "ok": True,
        "order_id": order_rec["order_id"],
        "name": birth_dump.get("name") or "Native",
        "language": prefs_dump.get("language") or "English",
        "chart_style": prefs_dump.get("chart_style") or "South Indian",
        "html": book_html,
    }


@router.get("/order/{order_id}/book-html")
def api_life_report_book_html(
    order_id: str,
    request: Request,
    chart_style: Optional[str] = Query(None),
    page_size: str = Query("A4"),
    tok: Optional[str] = Query(None),
):
    rec = _authorize_life_order(order_id, request, tok)
    birth_dump = rec.get("birth") or {}
    prefs_dump = dict(rec.get("prefs") or {})
    if chart_style:
        prefs_dump["chart_style"] = chart_style
    book_html = _generate_unified_200p_book_html(rec, chart_style=prefs_dump.get("chart_style"), page_size=page_size)
    return {
        "ok": True,
        "order_id": str(rec.get("order_id") or order_id),
        "name": birth_dump.get("name") or "Native",
        "language": prefs_dump.get("language") or "English",
        "chart_style": prefs_dump.get("chart_style") or "South Indian",
        "html": book_html,
    }


@router.get("/order/{order_id}/compendium-html", response_class=HTMLResponse)
def api_life_report_compendium_html(
    order_id: str,
    request: Request,
    chart_style: Optional[str] = Query(None),
    page_size: str = Query("A4"),
    tok: Optional[str] = Query(None),
):
    rec = _authorize_life_order(order_id, request, tok)
    return HTMLResponse(content=_generate_unified_200p_book_html(rec, chart_style=chart_style, page_size=page_size))


@router.get("/order/{order_id}/pdf")
def api_life_report_pdf(
    order_id: str,
    request: Request,
    chart_style: Optional[str] = Query(None),
    page_size: str = Query("A4"),
    tok: Optional[str] = Query(None),
):
    rec = _authorize_life_order(order_id, request, tok)
    return _render_or_load_cached_pdf(rec, order_id, chart_style, page_size)


@router.get("/order/{order_id}/book-pdf")
def api_life_report_book_pdf(
    order_id: str,
    request: Request,
    chart_style: Optional[str] = Query(None),
    page_size: str = Query("A4"),
    tok: Optional[str] = Query(None),
):
    rec = _authorize_life_order(order_id, request, tok)
    return _render_or_load_cached_pdf(rec, order_id, chart_style, page_size)


@router.get("/order/{order_id}/book-pdf-v3")
def api_life_report_book_pdf_v3(
    order_id: str,
    request: Request,
    chart_style: Optional[str] = Query(None),
    page_size: str = Query("A4"),
    tok: Optional[str] = Query(None),
):
    rec = _authorize_life_order(order_id, request, tok)
    return _render_or_load_cached_pdf(rec, order_id, chart_style, page_size)
