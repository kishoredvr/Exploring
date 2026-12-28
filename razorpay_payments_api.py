#!/usr/bin/env python3
# razorpay_payments_api.py
# Native FastAPI Razorpay Checkout, Signature Verification & Idempotent Webhook
# router for Antharyaami / Destiny Hints (GCS + Local CSV backed).
from __future__ import annotations

import base64
import csv
import datetime as _dt
import hashlib
import hmac
import io
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

import instant_answers_api as ia
import instant_multi_engine

router = APIRouter(prefix="/api/payments", tags=["Razorpay Payments"])

APP_TAG = "destinyhints"
CHECKOUT_BLOB = "data_orders/razorpay_checkouts.csv"
CHECKOUT_HEADERS = [
    "razorpay_order_id",
    "internal_order_id",
    "product_type",
    "status",
    "owner_email",
    "customer_name",
    "amount_paise",
    "currency",
    "plan_code",
    "payment_id",
    "payload_b64",
    "created_at",
    "verified_at",
    "error_note",
]

_CHECKOUT_LOCK = threading.RLock()
_GCS_CLIENT = None


def _web_mod():
    import web_api
    return web_api


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _rzp_key_id() -> str:
    return (os.environ.get("RAZORPAY_KEY_ID") or "").strip()


def _rzp_key_secret() -> str:
    return (os.environ.get("RAZORPAY_KEY_SECRET") or "").strip()


def _rzp_webhook_secret() -> str:
    return (os.environ.get("RAZORPAY_WEBHOOK_SECRET") or "").strip()


def _is_gateway_configured() -> bool:
    return bool(_rzp_key_id() and _rzp_key_secret())


def _is_payment_enabled() -> bool:
    return ia._is_payment_gateway_required() and _is_gateway_configured()


def _b64_enc(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return base64.b64encode(raw).decode("ascii")


def _b64_dec(val: str, default: Any = None) -> Any:
    s = str(val or "").strip()
    if not s:
        return {} if default is None else default
    try:
        return json.loads(base64.b64decode(s.encode("ascii")).decode("utf-8"))
    except Exception:
        return {} if default is None else default


# =============================================================================
# 1. CONCURRENCY-SAFE CHECKOUT STORE (GCS if_generation_match + LOCAL FALLBACK)
# =============================================================================

def _get_gcs_bucket():
    global _GCS_CLIENT
    bname = (os.environ.get("GCS_USERS_BUCKET") or "").strip()
    if not bname:
        return None
    try:
        if _GCS_CLIENT is None:
            from google.cloud import storage  # type: ignore
            _GCS_CLIENT = storage.Client()
        return _GCS_CLIENT.bucket(bname)
    except Exception:
        return None


def _read_checkouts() -> Tuple[List[Dict[str, str]], Optional[int]]:
    bucket = _get_gcs_bucket()
    if bucket is not None:
        blob = bucket.blob(CHECKOUT_BLOB)
        if not blob.exists():
            return [], 0
        blob.reload()
        txt = blob.download_as_bytes().decode("utf-8-sig", errors="replace")
        rows = list(csv.DictReader(io.StringIO(txt)))
        return rows, int(blob.generation or 0)

    wm = _web_mod()
    fp = Path(wm.DATA_DIR) / CHECKOUT_BLOB
    if not fp.is_file():
        return [], None
    txt = fp.read_text(encoding="utf-8-sig", errors="replace")
    return list(csv.DictReader(io.StringIO(txt))), fp.stat().st_mtime_ns


def _write_checkouts(rows: List[Dict[str, str]], expected_gen: Optional[int]) -> None:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=CHECKOUT_HEADERS, lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    for r in rows[-5000:]:
        w.writerow({h: str(r.get(h, "") or "") for h in CHECKOUT_HEADERS})
    raw = buf.getvalue().encode("utf-8")

    bucket = _get_gcs_bucket()
    if bucket is not None:
        blob = bucket.blob(CHECKOUT_BLOB)
        kwargs: Dict[str, Any] = {"content_type": "text/csv; charset=utf-8"}
        if expected_gen is not None:
            kwargs["if_generation_match"] = int(expected_gen)
        blob.upload_from_string(raw, **kwargs)
        return

    wm = _web_mod()
    fp = Path(wm.DATA_DIR) / CHECKOUT_BLOB
    fp.parent.mkdir(parents=True, exist_ok=True)
    tmp = fp.with_suffix(".csv.tmp_rzp")
    tmp.write_bytes(raw)
    os.replace(tmp, fp)


def _upsert_checkout_row(rzp_order_id: str, updater) -> Dict[str, str]:
    with _CHECKOUT_LOCK:
        for attempt in range(5):
            rows, gen = _read_checkouts()
            found_idx = -1
            existing = None
            for i, r in enumerate(rows):
                if str(r.get("razorpay_order_id") or "").strip() == rzp_order_id:
                    found_idx = i
                    existing = dict(r)
                    break
            updated = updater(existing)
            updated["razorpay_order_id"] = rzp_order_id
            if found_idx >= 0:
                rows[found_idx] = updated
            else:
                rows.append(updated)
            try:
                _write_checkouts(rows, gen)
                return updated
            except Exception as exc:
                if ("412" in str(exc) or "Precondition" in str(exc)) and attempt < 4:
                    time.sleep(0.15 * (attempt + 1))
                    continue
                raise
    raise HTTPException(status_code=503, detail="Unable to persist checkout state; please retry.")


def _find_checkout_row(rzp_order_id: str) -> Optional[Dict[str, str]]:
    with _CHECKOUT_LOCK:
        rows, _gen = _read_checkouts()
        for r in reversed(rows):
            if str(r.get("razorpay_order_id") or "").strip() == rzp_order_id:
                return dict(r)
    return None


# =============================================================================
# 2. SIGNATURE VERIFICATION & RAZORPAY ORDERS API CLIENT
# =============================================================================

# ANTH_RZP_VERIFY_RECONCILE_V1
_RECONCILE_LOCK = threading.RLock()
_RECONCILE_LAST_TS: Dict[str, float] = {}
_RECONCILE_COOLDOWN_SEC = 3.0


def verify_checkout_signature(rzp_order_id: str, rzp_payment_id: str, rzp_signature: str) -> bool:
    secret = _rzp_key_secret()
    oid = str(rzp_order_id or "").strip()
    pid = str(rzp_payment_id or "").strip()
    sig = str(rzp_signature or "").strip().lower()
    if not (secret and oid and pid and sig):
        print(f"[razorpay] verify missing field: oid={bool(oid)} pid={bool(pid)} sig={bool(sig)} sec={bool(secret)}")
        return False
    expected = hmac.new(
        secret.encode("utf-8"),
        f"{oid}|{pid}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest().lower()
    ok = hmac.compare_digest(expected, sig)
    if not ok:
        kid_pfx = _rzp_key_id()[:12]
        print(f"[razorpay] verify sig mismatch: oid={oid} pid={pid} key_pfx={kid_pfx} sec_len={len(secret)} sig_len={len(sig)}")
    return ok


def _find_verified_captured_payment(
    rzp_order_id: str,
    expected_amount_subunit: int = 0,
    expected_currency: str = "INR",
    preferred_payment_id: str = "",
    bypass_cooldown: bool = False,
) -> str:
    """Direct server-to-server Razorpay API verification (zero trust in browser input)."""
    oid = str(rzp_order_id or "").strip()
    kid = _rzp_key_id()
    ksec = _rzp_key_secret()
    if not (oid and kid and ksec and oid.startswith("order_")):
        return ""
    now_t = time.time()
    if not bypass_cooldown:
        with _RECONCILE_LOCK:
            last_t = float(_RECONCILE_LAST_TS.get(oid, 0.0))
            if (now_t - last_t) < _RECONCILE_COOLDOWN_SEC:
                return ""
            _RECONCILE_LAST_TS[oid] = now_t
            if len(_RECONCILE_LAST_TS) > 2000:
                _RECONCILE_LAST_TS.clear()
    try:
        import urllib.request as _ureq
        tok = base64.b64encode(f"{kid}:{ksec}".encode("utf-8")).decode("ascii")
        req = _ureq.Request(
            f"https://api.razorpay.com/v1/orders/{oid}/payments",
            headers={"Authorization": f"Basic {tok}", "Accept": "application/json"},
        )
        with _ureq.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        items = data.get("items") if isinstance(data, dict) else []
        if not isinstance(items, list):
            return ""
        exp_cur = str(expected_currency or "").strip().upper()
        exp_amt = int(expected_amount_subunit or 0)
        pref = str(preferred_payment_id or "").strip()
        fallback_pid = ""
        for p in items:
            if not isinstance(p, dict):
                continue
            p_oid = str(p.get("order_id") or "").strip()
            p_id = str(p.get("id") or "").strip()
            p_st = str(p.get("status") or "").strip().lower()
            p_cur = str(p.get("currency") or "").strip().upper()
            p_amt = int(float(p.get("amount") or 0))
            if p_oid != oid or p_st != "captured" or not p_id:
                continue
            if exp_amt <= 0 or p_amt != exp_amt:
                print(f"[razorpay] reconcile amt mismatch: oid={oid} pid={p_id} got={p_amt} exp={exp_amt}")
                continue
            if exp_cur and p_cur and p_cur != exp_cur:
                print(f"[razorpay] reconcile cur mismatch: oid={oid} pid={p_id} got={p_cur} exp={exp_cur}")
                continue
            if pref and p_id == pref:
                return p_id
            if not fallback_pid:
                fallback_pid = p_id
        return fallback_pid
    except Exception as exc:
        print(f"[razorpay] reconcile API warning for {oid}: {type(exc).__name__}: {exc}")
        return ""


def verify_webhook_signature(raw_body: bytes, signature: str) -> bool:
    secret = _rzp_webhook_secret()
    if not (secret and signature):
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, str(signature).strip())



# === ANTH_RZP_DUAL_CURRENCY_V1 ===
def _is_usd_enabled() -> bool:
    return os.environ.get("USD_PAYMENTS_ENABLED", "").strip().lower() in ("1", "true", "yes")


def _allow_currency_switch() -> bool:
    return os.environ.get("ALLOW_CURRENCY_SWITCH", "false").strip().lower() in ("1", "true", "yes")


def _usd_to_inr_rate() -> float:
    raw = os.environ.get("USD_TO_INR_RATE", "86").strip()
    try:
        v = float(raw)
        return v if 40.0 <= v <= 200.0 else 86.0
    except Exception:
        return 86.0


def _detect_visitor_country(request: Request) -> str:
    for hdr in ("cf-ipcountry", "x-appengine-country", "x-client-country", "x-country-code", "x-vercel-ip-country"):
        val = (request.headers.get(hdr) or "").strip().upper()
        if len(val) == 2 and val.isalpha() and val not in ("XX", "T1"):
            return val
    return ""


def _resolve_order_currency(request: Request, requested_currency: str, client_timezone: str = "") -> str:
    if not _is_usd_enabled():
        return "INR"
    country = _detect_visitor_country(request)
    req_c = str(requested_currency or "").strip().upper()
    if not _allow_currency_switch():
        if country:
            return "INR" if country == "IN" else "USD"
        tz = str(client_timezone or "").strip()
        if tz:
            return "INR" if tz in ("Asia/Kolkata", "Asia/Calcutta") else "USD"
        return "INR"
    if req_c in ("INR", "USD"):
        return req_c
    if country:
        return "INR" if country == "IN" else "USD"
    tz = str(client_timezone or "").strip()
    if tz:
        return "INR" if tz in ("Asia/Kolkata", "Asia/Calcutta") else "USD"
    return "INR"


def _create_razorpay_order_remote(
    amount_paise: int,
    receipt: str,
    notes: Dict[str, str],
    currency: str = "INR",
) -> Dict[str, Any]:
    key_id = _rzp_key_id()
    key_secret = _rzp_key_secret()
    if not (key_id and key_secret):
        raise HTTPException(status_code=503, detail="Razorpay API keys are not configured on server.")
    cur = str(currency or "INR").strip().upper()
    if cur not in ("INR", "USD"):
        cur = "INR"
    payload = {
        "amount": int(amount_paise),
        "currency": cur,
        "receipt": str(receipt)[:40],
        "notes": {k: str(v)[:240] for k, v in (notes or {}).items()},
    }
    try:
        resp = requests.post(
            "https://api.razorpay.com/v1/orders",
            auth=(key_id, key_secret),
            json=payload,
            timeout=15,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not reach Razorpay: {type(exc).__name__}") from exc

    data = {}
    try:
        data = resp.json()
    except Exception:
        pass
    if resp.status_code not in (200, 201) or not data.get("id"):
        err_desc = ((data.get("error") or {}).get("description")) if isinstance(data, dict) else ""
        raise HTTPException(
            status_code=502,
            detail=f"Razorpay order creation failed: {err_desc or ('HTTP ' + str(resp.status_code))}",
        )
    return data


# =============================================================================
# 3. IDEMPOTENT FULFILLMENT (INSTANT ANSWERS + SUBSCRIPTIONS + FINANCE SYNC)
# =============================================================================

def _record_subscription_finance_entry(
    plan_code: str,
    amount_paise: int,
    owner_email: str,
    payment_id: str,
    internal_order_id: str,
    order_currency: str = "INR",
) -> None:
    try:
        import admin_console_api as aca
        wm = _web_mod()
        store = aca.CsvStorageBackend(data_dir=wm.DATA_DIR)
        stream_id = "sub_yearly" if ("year" in plan_code or "annual" in plan_code) else "sub_monthly"
        row = {
            "entry_id": f"RZP_{internal_order_id}",
            "date": _dt.datetime.now(aca.IST_TZ).date().isoformat(),
            "entry_type": "revenue",
            "income_stream": stream_id,
            "category": "Online Order / Gateway",
            "cost_behavior": "na",
            "amount_inr": f"{amount_paise / 100.0:.2f}",
            "gst_inr": "0.00",
            "payment_mode": "Razorpay",
            "recurring": "yearly" if stream_id == "sub_yearly" else "monthly",
            "notes": f"{owner_email} | plan={plan_code} | pay={payment_id} | cur={order_currency}",
            "created_at": _now_iso(),
        }
        store.append_row("data_finance/finance_ledger.csv", aca.FINANCE_LEDGER_HEADERS, row, max_rows=10000)
    except Exception as exc:
        print(f"[razorpay] finance ledger sync warning: {exc}")


def _activate_subscription_plan(owner_email: str, plan_info: Dict[str, Any], payment_id: str) -> str:
    wm = _web_mod()
    days = int(plan_info.get("duration_days") or 30)
    role = str(plan_info.get("role") or "astrologer")
    plan_code = str(plan_info.get("code") or "pro_monthly")
    today = _dt.date.today()

    try:
        import admin_console_api as aca
        users_blob = (os.environ.get("GCS_USERS_BLOB") or "auth/subscriptions.csv").strip()
        store = aca.CsvStorageBackend(data_dir=wm.DATA_DIR)
        for _attempt in range(4):
            try:
                headers, rows, gen, _upd = store.read_rows(users_blob)
                if not headers:
                    headers = list(aca.SUBSCRIPTION_DEFAULT_HEADERS)
            except HTTPException as he:
                if he.status_code == 404:
                    headers, rows, gen = list(aca.SUBSCRIPTION_DEFAULT_HEADERS), [], None
                else:
                    raise

            new_valid = (today + _dt.timedelta(days=days)).isoformat()
            updated = False
            for r in rows:
                if str(r.get("email") or "").strip().lower() == owner_email:
                    cur_v = str(r.get("valid_until") or "").strip()[:10]
                    try:
                        cur_d = _dt.date.fromisoformat(cur_v)
                        if cur_d > today:
                            new_valid = (cur_d + _dt.timedelta(days=days)).isoformat()
                    except Exception:
                        pass
                    cur_role = str(r.get("role") or "").strip().lower()
                    if cur_role != "admin":
                        r["role"] = "both" if cur_role == "instant" else role
                    r["status"] = "active"
                    r["plan"] = plan_code
                    r["valid_until"] = new_valid
                    r["notes"] = f"Razorpay paid ({payment_id})"
                    updated = True
                    break
            if not updated:
                rows.append({
                    "email": owner_email,
                    "name": owner_email.split("@")[0],
                    "role": role,
                    "status": "active",
                    "plan": plan_code,
                    "valid_until": new_valid,
                    "requested_portal": "astrologer",
                    "last_login_at": "",
                    "notes": f"Razorpay paid ({payment_id})",
                })
            try:
                store.write_rows(users_blob, headers, rows, expected_generation=gen)
                try:
                    import user_folder_store as _ufs_sub
                    _ufs_sub.mirror_user_profile(owner_email, role=role, status="active", plan=plan_code, valid_until=new_valid, payment_id=payment_id, async_write=True)
                    _ufs_sub.mirror_user_order(owner_email, {"order_id": f"SUB-{payment_id or plan_code}", "payment_id": payment_id, "product_type": "subscription", "status": "active", "plan_code": plan_code, "summary": f"{role} ({plan_code}) valid until {new_valid}"}, async_write=True)
                except Exception:
                    pass
                # ANTH_RZP_SUBSTORE_REFRESH_V1: Force immediate subscription_store reload (0s delay after payment)
                try:
                    import subscription_store as _sub_st
                    if hasattr(_sub_st, "_ensure_loaded"):
                        _sub_st._ensure_loaded(force=True)
                except Exception:
                    pass
                for fn_name in ("_clear_subscriptions_cache", "_invalidate_subscriptions_cache", "_reload_subscriptions"):
                    fn = getattr(wm, fn_name, None)
                    if callable(fn):
                        fn()
                        break
                return new_valid
            except HTTPException as he:
                if he.status_code == 409:
                    time.sleep(0.15)
                    continue
                raise
    except Exception as exc:
        print(f"[razorpay] subscription activation error: {exc}")
        raise
    return (today + _dt.timedelta(days=days)).isoformat()



# === ANTH_RZP_GUEST_EMAIL_TOK_V1 ===
def _fetch_razorpay_payment_email(payment_id: str) -> str:
    pid = str(payment_id or "").strip()
    key_id, key_sec = _rzp_key_id(), _rzp_key_secret()
    if not (pid and key_id and key_sec) or pid.startswith("wh_"):
        return ""
    try:
        resp = requests.get(
            f"https://api.razorpay.com/v1/payments/{pid}",
            auth=(key_id, key_sec),
            timeout=8,
        )
        if resp.status_code == 200:
            em = str((resp.json() or {}).get("email") or "").strip().lower()
            if "@" in em:
                return em
    except Exception:
        pass
    return ""


def _life_report_signed_redirect(internal_order_id: str, payment_id: str) -> str:
    # ANTH_RZP_LIFE_REPORT_V1
    tok = ia.make_order_access_token(internal_order_id, payment_id) if hasattr(ia, "make_order_access_token") else ""
    return f"/life-report?order={internal_order_id}" + (f"&tok={tok}" if tok else "")


def _instant_signed_redirect(internal_order_id: str, payment_id: str) -> str:
    tok = ia.make_order_access_token(internal_order_id, payment_id) if hasattr(ia, "make_order_access_token") else ""
    return f"/instant?order={internal_order_id}" + (f"&tok={tok}" if tok else "")


def _fulfill_paid_checkout(
    rzp_order_id: str,
    payment_id: str,
    source_tag: str = "verify",
) -> Dict[str, Any]:
    row = _find_checkout_row(rzp_order_id)
    if not row:
        raise HTTPException(status_code=404, detail="Checkout order not found.")

    internal_order_id = str(row.get("internal_order_id") or "")
    product_type = str(row.get("product_type") or "instant")
    owner_email = str(row.get("owner_email") or "public").strip().lower()
    if owner_email in ("", "public"):
        _rzp_em = _fetch_razorpay_payment_email(payment_id)
        if _rzp_em:
            owner_email = _rzp_em
    order_currency = str(row.get("currency") or "INR").strip().upper()
    raw_subunit = int(float(row.get("amount_paise") or 0))
    amount_paise = int(round((raw_subunit / 100.0) * _usd_to_inr_rate() * 100)) if order_currency == "USD" else raw_subunit
    plan_code = str(row.get("plan_code") or "")

    if str(row.get("status") or "").lower() == "fulfilled":
        redir = _life_report_signed_redirect(internal_order_id, str(row.get("payment_id") or payment_id)) if product_type == "life_report" else (_instant_signed_redirect(internal_order_id, str(row.get("payment_id") or payment_id)) if product_type == "instant" else "/astrologer")
        return {
            "ok": True,
            "already_fulfilled": True,
            "product_type": product_type,
            "order_id": internal_order_id,
            "payment_id": row.get("payment_id") or payment_id,
            "redirect_url": redir,
        }

    wm = _web_mod()
    import csv_data_store as _cds
    if not _cds.claim_payment_csv(wm.DATA_DIR, payment_id, internal_order_id):
        raise HTTPException(status_code=409, detail="This payment ID has already been claimed by another order.")

    payload = _b64_dec(row.get("payload_b64") or "", {})
    now_iso = _now_iso()

    if product_type == "life_report":
        existing_ord = ia._load_order_record(internal_order_id)
        if not existing_ord:
            birth = ia.InstantBirthInput(**(payload.get("birth") or {}))
            prefs = ia.InstantPrefsInput(**(payload.get("prefs") or {}))
            created_at = str(row.get("created_at") or now_iso)
            birth_dump = birth.model_dump()
            seal = ia._compute_order_seal(
                order_id=internal_order_id,
                owner_email=owner_email,
                birth_dict=birth_dump,
                query_ids=["LIFE_REPORT_FULL"],
                paid_question_count=1,
                amount_paise=amount_paise,
                payment_id=payment_id,
            )
            order_rec = {
                "order_id": internal_order_id,
                "owner_email": owner_email,
                "created_at": created_at,
                "status": "paid",
                "payment_id": payment_id,
                "amount_paise": amount_paise,
                "paid_question_count": 1,
                "query_ids": ["LIFE_REPORT_FULL"],
                "custom_questions": {},
                "birth": birth_dump,
                "prefs": prefs.model_dump(),
                "ai_narrations": {},
                "seal": seal,
            }
            ia._save_order_record(internal_order_id, order_rec)
            try:
                import user_folder_store as _ufs_lo
                _ufs_lo.mirror_user_order(owner_email, {"order_id": order_rec.get("order_id", ""), "razorpay_order_id": rzp_order_id, "payment_id": payment_id, "product_type": "full_life_report", "status": "fulfilled", "summary": str(order_rec.get("customer_name") or "Full Life Report")}, async_write=True)
            except Exception:
                pass
            try:
                import full_life_report_api as _flr_meta
                _flr_meta._save_life_order_meta(order_rec)
            except Exception:
                pass
        _upsert_checkout_row(
            rzp_order_id,
            lambda cur: {
                **cur,
                "status": "fulfilled",
                "owner_email": owner_email,
                "payment_id": payment_id,
                "verified_at": now_iso,
                "error_note": f"fulfilled_via_{source_tag}",
            },
        )
        return {
            "ok": True,
            "product_type": "life_report",
            "order_id": internal_order_id,
            "payment_id": payment_id,
            "redirect_url": _life_report_signed_redirect(internal_order_id, payment_id),
        }

    if product_type == "instant":
        existing_ord = ia._load_order_record(internal_order_id)
        if not existing_ord:
            birth = ia.InstantBirthInput(**(payload.get("birth") or {}))
            prefs = ia.InstantPrefsInput(**(payload.get("prefs") or {}))
            valid_qids = list(payload.get("valid_qids") or [])
            custom_q_map = dict(payload.get("custom_q_map") or {})
            pricing_summary = dict(payload.get("pricing_breakdown") or {})
            created_at = str(row.get("created_at") or now_iso)

            resp_payload = ia._compute_full_order_response(
                birth, prefs, valid_qids, internal_order_id, "paid", created_at,
                custom_questions_map=custom_q_map,
            )
            locked_qids = [a["query_id"] for a in resp_payload["answers"]]
            ai_cache_entry = resp_payload.pop("_ai_cache_entry", None) or {}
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

            birth_dump = birth.model_dump()
            seal = ia._compute_order_seal(
                order_id=internal_order_id,
                owner_email=owner_email,
                birth_dict=birth_dump,
                query_ids=locked_qids,
                paid_question_count=len(locked_qids),
                amount_paise=amount_paise,
                payment_id=payment_id,
            )
            order_rec = {
                "order_id": internal_order_id,
                "status": "paid",
                "owner_email": owner_email,
                "created_at": created_at,
                "birth": birth_dump,
                "prefs": prefs.model_dump(),
                "query_ids": locked_qids,
                "custom_questions": custom_q_map,
                "paid_question_count": len(locked_qids),
                "amount_paise": amount_paise,
                "pricing_breakdown": pricing_summary,
                "payment_id": payment_id,
                "razorpay_order_id": rzp_order_id,
                "integrity_seal": seal,
                "terms_accepted": True,
                "terms_consent_mode": "action_wrap",
                "disclaimer_version": "option_b_v1",
                "terms_accepted_at": created_at,
                "ai_narrations": ai_narrations,
            }
            ia._save_order_record(internal_order_id, order_rec)
            try:
                import user_folder_store as _ufs_io
                _ufs_io.mirror_user_order(owner_email, {"order_id": internal_order_id, "razorpay_order_id": rzp_order_id, "payment_id": payment_id, "product_type": "instant", "status": "fulfilled", "summary": str(order_rec.get("customer_name") or "Instant Answers")}, async_write=True)
            except Exception:
                pass

        _upsert_checkout_row(
            rzp_order_id,
            lambda cur: {
                **(cur or row),
                "status": "fulfilled",
                "owner_email": owner_email,
                "payment_id": payment_id,
                "verified_at": now_iso,
                "error_note": f"fulfilled_via_{source_tag}",
            },
        )
        return {
            "ok": True,
            "already_fulfilled": False,
            "product_type": "instant",
            "order_id": internal_order_id,
            "payment_id": payment_id,
            "redirect_url": _instant_signed_redirect(internal_order_id, payment_id),
        }

    if product_type == "subscription":
        plan_info = dict(payload.get("plan_info") or {})
        valid_until = _activate_subscription_plan(owner_email, plan_info, payment_id)
        _record_subscription_finance_entry(plan_code, amount_paise, owner_email, payment_id, internal_order_id, order_currency=order_currency)
        _upsert_checkout_row(
            rzp_order_id,
            lambda cur: {
                **(cur or row),
                "status": "fulfilled",
                "payment_id": payment_id,
                "verified_at": now_iso,
                "error_note": f"sub_active_until_{valid_until}_via_{source_tag}",
            },
        )
        return {
            "ok": True,
            "already_fulfilled": False,
            "product_type": "subscription",
            "order_id": internal_order_id,
            "payment_id": payment_id,
            "valid_until": valid_until,
            "redirect_url": "/astrologer",
        }

    raise HTTPException(status_code=400, detail=f"Unsupported product_type: {product_type}")


# =============================================================================
# 4. FASTAPI ROUTES (/api/payments/*)
# =============================================================================

class CreatePaymentOrderReq(BaseModel):
    product_type: str = "instant"
    birth: Optional[ia.InstantBirthInput] = None
    prefs: Optional[ia.InstantPrefsInput] = None
    query_ids: List[str] = Field(default_factory=list)
    custom_questions: List[str] = Field(default_factory=list)
    plan_code: str = ""
    currency: str = "INR"
    client_timezone: str = ""


class VerifyPaymentReq(BaseModel):
    razorpay_order_id: str = Field(..., min_length=6)
    razorpay_payment_id: str = Field(..., min_length=6)
    razorpay_signature: str = Field(..., min_length=16)
    server_order_id: str = ""


def _optional_auth_user(request: Request) -> Optional[Dict[str, Any]]:
    wm = _web_mod()
    try:
        ext_fn = getattr(wm, "_extract_session_token", None)
        ver_fn = getattr(wm, "_verify_session_token", None)
        tok = ext_fn(request) if callable(ext_fn) else request.cookies.get(getattr(wm, "SESSION_COOKIE_NAME", "anth_session"))
        if tok and callable(ver_fn):
            u = ver_fn(tok)
            if isinstance(u, dict) and u.get("email"):
                return u
    except Exception:
        pass
    for fn_name in ("_get_optional_user", "_current_user_from_request"):
        fn = getattr(wm, fn_name, None)
        if callable(fn):
            try:
                u = fn(request)
                if isinstance(u, dict) and u.get("email"):
                    return u
            except Exception:
                pass
    return None


@router.get("/config")
def api_payments_config(request: Request):
    key_id = _rzp_key_id()
    country = _detect_visitor_country(request)
    usd_on = _is_usd_enabled()
    default_cur = "USD" if (usd_on and country and country != "IN") else "INR"
    return {
        "ok": True,
        "enabled": _is_payment_enabled(),
        "gateway_configured": _is_gateway_configured(),
        "key_id": key_id if _is_gateway_configured() else "",
        "is_live": key_id.startswith("rzp_live_"),
        "currency": default_cur,
        "default_currency": default_cur,
        "detected_country": country,
        "usd_enabled": usd_on,
        "allow_currency_switch": _allow_currency_switch(),
        "brand_name": "Destiny Hints — Ganesh Solutions",
        "pricing": ia.get_public_pricing_config(),
    }


@router.post("/create-order")
def api_payments_create_order(req: CreatePaymentOrderReq, request: Request):
    if not _is_gateway_configured():
        raise HTTPException(status_code=503, detail="Razorpay payment gateway keys are not configured.")

    user = _optional_auth_user(request)
    ptype = str(req.product_type or "instant").strip().lower()
    if ptype == "subscription" and not (user and user.get("email")):
        raise HTTPException(status_code=401, detail="Please sign in with Google before purchasing a subscription.")

    owner_email = str((user or {}).get("email") or "public").strip().lower()
    owner_name = str((user or {}).get("name") or (req.birth.name if req.birth else "Customer")).strip()
    created_at = _now_iso()

    if ptype == "life_report":
        # ANTH_RZP_LR_FLAG_GUARD_V1
        _lr_on = ia._is_life_report_enabled() if hasattr(ia, "_is_life_report_enabled") else False
        if not _lr_on:  # ANTH_RZP_LR_STRICT_V2
            raise HTTPException(status_code=503, detail="Full Life Report will be available soon. Please check back shortly.")
        if req.birth is None:
            raise HTTPException(status_code=400, detail="Birth details are required before payment.")
        prefs_obj = req.prefs or ia.InstantPrefsInput()
        order_cur = _resolve_order_currency(request, req.currency, req.client_timezone)
        lr_price = ia.get_life_report_pricing_for_currency(order_cur)
        amount_paise = int(lr_price["total_subunit"])
        if amount_paise < 100:
            raise HTTPException(status_code=400, detail="Invalid Full Life Report price.")
        internal_order_id = "LIFE_" + _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6].upper()
        desc = "AI-Optimized Full Life Report (All Systems)"
        rzp_order = _create_razorpay_order_remote(
            amount_paise=amount_paise,
            receipt=internal_order_id,
            notes={
                "app": APP_TAG,
                "product_type": "life_report",
                "currency": order_cur,
                "internal_order_id": internal_order_id,
                "owner_email": owner_email,
            },
            currency=order_cur,
        )
        rzp_oid = str(rzp_order["id"])
        _upsert_checkout_row(
            rzp_oid,
            lambda _cur: {
                "razorpay_order_id": rzp_oid,
                "internal_order_id": internal_order_id,
                "product_type": "life_report",
                "status": "created",
                "owner_email": owner_email,
                "customer_name": owner_name,
                "amount_paise": str(amount_paise),
                "currency": order_cur,
                "plan_code": "life_report",
                "payment_id": "",
                "created_at": created_at,
                "fulfilled_at": "",
                "payload_b64": _b64_enc({
                    "birth": req.birth.model_dump(),
                    "prefs": prefs_obj.model_dump(),
                }),
                "notes": "life_report_full",
            },
        )
        return {
            "ok": True,
            "product_type": "life_report",
            "key_id": _rzp_key_id(),
            "razorpay_order_id": rzp_oid,
            "internal_order_id": internal_order_id,
            "amount_paise": amount_paise,
            "amount_subunit": amount_paise,
            "amount_display": round(amount_paise / 100.0, 2),
            "amount_inr": round(amount_paise / 100.0, 2) if order_cur == "INR" else round((amount_paise / 100.0) * _usd_to_inr_rate(), 2),
            "currency": order_cur,
            "symbol": "$" if order_cur == "USD" else "₹",
            "brand_name": "Destiny Hints — Ganesh Solutions",
            "description": desc,
            "prefill": {"name": owner_name, "email": "" if owner_email == "public" else owner_email},
        }

    if ptype == "instant":
        if req.birth is None:
            raise HTTPException(status_code=400, detail="Birth details are required before payment.")
        prefs_obj = req.prefs or ia.InstantPrefsInput()

        # Validate predefined + custom questions STRICTLY BEFORE creating any Razorpay order
        valid_qids: List[str] = []
        custom_q_map: Dict[str, str] = {}
        for q in (req.query_ids or []):
            qc = str(q or "").strip()
            if qc and qc not in valid_qids and instant_multi_engine.get_query_by_id(qc) is not None:
                valid_qids.append(qc)

        import custom_question_guard as _cqg
        for raw_cq in (req.custom_questions or []):
            cq_clean = re.sub(r"\s+", " ", str(raw_cq or "").strip())[:180]
            if not cq_clean:
                continue
            chk = _cqg.validate_custom_question(cq_clean)
            if not chk.get("allowed"):
                raise HTTPException(status_code=422, detail={
                    "message": chk.get("reason") or "Please enter a valid astrology question before checkout.",
                    "code": chk.get("code"),
                    "question": cq_clean,
                    "suggested_reframes": chk.get("suggested_reframes") or [],
                })
            cid = instant_multi_engine.make_custom_query_id(cq_clean)
            if cid not in valid_qids:
                valid_qids.append(cid)
                custom_q_map[cid] = cq_clean

        if not valid_qids:
            raise HTTPException(status_code=400, detail="Select at least one predefined or custom question.")
        if len(valid_qids) > ia._max_questions_per_order():
            raise HTTPException(status_code=400, detail=f"Maximum {ia._max_questions_per_order()} questions allowed per order.")

        # Authoritative server-side cart calculation (INR for India, Round USD for International)
        order_cur = _resolve_order_currency(request, req.currency, req.client_timezone)
        custom_cnt = len(custom_q_map)
        dropdown_cnt = max(0, len(valid_qids) - custom_cnt)
        pricing_summary = ia.calculate_instant_cart_pricing_for_currency(dropdown_cnt, custom_cnt, currency=order_cur)
        amount_paise = int(pricing_summary["total_subunit"])
        if amount_paise < 100:
            raise HTTPException(status_code=400, detail="Calculated order amount is invalid.")

        internal_order_id = "ORD_" + _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6].upper()
        desc = f"Instant Answers ({len(valid_qids)} {'Question' if len(valid_qids) == 1 else 'Questions'})"
        rzp_order = _create_razorpay_order_remote(
            amount_paise=amount_paise,
            receipt=internal_order_id,
            notes={
                "app": APP_TAG,
                "product_type": "instant",
                "currency": order_cur,
                "internal_order_id": internal_order_id,
                "owner_email": owner_email,
                "questions_count": str(len(valid_qids)),
            },
            currency=order_cur,
        )
        rzp_oid = str(rzp_order["id"])
        stored_payload = {
            "birth": req.birth.model_dump(),
            "prefs": prefs_obj.model_dump(),
            "valid_qids": valid_qids,
            "custom_q_map": custom_q_map,
            "pricing_breakdown": pricing_summary,
        }
        _upsert_checkout_row(
            rzp_oid,
            lambda _cur: {
                "razorpay_order_id": rzp_oid,
                "internal_order_id": internal_order_id,
                "product_type": "instant",
                "status": "created",
                "owner_email": owner_email,
                "customer_name": owner_name,
                "amount_paise": str(amount_paise),
                "currency": order_cur,
                "plan_code": "",
                "payment_id": "",
                "payload_b64": _b64_enc(stored_payload),
                "created_at": created_at,
                "verified_at": "",
                "error_note": "",
            },
        )
        return {
            "ok": True,
            "key_id": _rzp_key_id(),
            "razorpay_order_id": rzp_oid,
            "internal_order_id": internal_order_id,
            "amount_paise": amount_paise,
            "amount_subunit": amount_paise,
            "amount_display": round(amount_paise / 100.0, 2),
            "amount_inr": round(amount_paise / 100.0, 2) if order_cur == "INR" else round((amount_paise / 100.0) * _usd_to_inr_rate(), 2),
            "currency": order_cur,
            "symbol": "$" if order_cur == "USD" else "₹",
            "brand_name": "Destiny Hints — Ganesh Solutions",
            "description": desc,
            "pricing_breakdown": pricing_summary,
            "prefill": {"name": owner_name, "email": "" if owner_email == "public" else owner_email},
        }

    if ptype == "subscription":
        order_cur = _resolve_order_currency(request, req.currency, req.client_timezone)
        pub_p = ia.get_public_pricing_config()
        if order_cur == "USD":
            plans = ((pub_p.get("usd") or {}).get("astrologer") or {}).get("plans") or {}
            plan_info = plans.get(req.plan_code.strip())
            amount_paise = int((plan_info or {}).get("price_cents") or 0)
        else:
            plans = (pub_p.get("astrologer") or {}).get("plans") or {}
            plan_info = plans.get(req.plan_code.strip())
            amount_paise = int((plan_info or {}).get("price_paise") or 0)
        if not plan_info:
            raise HTTPException(status_code=400, detail=f"Unknown subscription plan: {req.plan_code}")
        if amount_paise < 100:
            raise HTTPException(status_code=400, detail="Invalid plan price.")

        internal_order_id = "SUB_" + _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6].upper()
        desc = str(plan_info.get("name") or req.plan_code)
        rzp_order = _create_razorpay_order_remote(
            amount_paise=amount_paise,
            receipt=internal_order_id,
            notes={
                "app": APP_TAG,
                "product_type": "subscription",
                "currency": order_cur,
                "internal_order_id": internal_order_id,
                "owner_email": owner_email,
                "plan_code": req.plan_code.strip(),
            },
            currency=order_cur,
        )
        rzp_oid = str(rzp_order["id"])
        _upsert_checkout_row(
            rzp_oid,
            lambda _cur: {
                "razorpay_order_id": rzp_oid,
                "internal_order_id": internal_order_id,
                "product_type": "subscription",
                "status": "created",
                "owner_email": owner_email,
                "customer_name": owner_name,
                "amount_paise": str(amount_paise),
                "currency": order_cur,
                "plan_code": req.plan_code.strip(),
                "payment_id": "",
                "payload_b64": _b64_enc({"plan_info": plan_info}),
                "created_at": created_at,
                "verified_at": "",
                "error_note": "",
            },
        )
        return {
            "ok": True,
            "key_id": _rzp_key_id(),
            "razorpay_order_id": rzp_oid,
            "internal_order_id": internal_order_id,
            "amount_paise": amount_paise,
            "amount_subunit": amount_paise,
            "amount_display": round(amount_paise / 100.0, 2),
            "amount_inr": round(amount_paise / 100.0, 2) if order_cur == "INR" else round((amount_paise / 100.0) * _usd_to_inr_rate(), 2),
            "currency": order_cur,
            "symbol": "$" if order_cur == "USD" else "₹",
            "brand_name": "Destiny Hints — Ganesh Solutions",
            "description": desc,
            "prefill": {"name": owner_name, "email": owner_email},
        }

    raise HTTPException(status_code=400, detail=f"Unsupported product_type: {ptype}")


@router.post("/verify")
def api_payments_verify(req: VerifyPaymentReq):
    req_oid = str(req.razorpay_order_id or "").strip()
    srv_oid = str(req.server_order_id or "").strip()
    pay_id = str(req.razorpay_payment_id or "").strip()
    sig = str(req.razorpay_signature or "").strip()
    auth_oid = srv_oid or req_oid
    if srv_oid and req_oid and srv_oid != req_oid:
        print(f"[razorpay] verify order_id mismatch: server={srv_oid} client={req_oid} pid={pay_id}")
    row = _find_checkout_row(auth_oid)
    if verify_checkout_signature(auth_oid, pay_id, sig):
        return _fulfill_paid_checkout(auth_oid, pay_id, source_tag="verify")
    if srv_oid and req_oid and srv_oid != req_oid and verify_checkout_signature(req_oid, pay_id, sig):
        target_oid = auth_oid if row else req_oid
        if row:
            cap_chk = _find_verified_captured_payment(
                auth_oid,
                int(float(row.get("amount_paise") or 0)),
                str(row.get("currency") or "INR").strip().upper(),
                preferred_payment_id=pay_id,
                bypass_cooldown=True,
            )
            if not cap_chk:
                raise HTTPException(status_code=400, detail="Order ID mismatch and payment not captured for this order.")
            return _fulfill_paid_checkout(auth_oid, cap_chk, source_tag="verify_api_reconcile")
        return _fulfill_paid_checkout(target_oid, pay_id, source_tag="verify")
    # Safe fallback: verify directly against Razorpay Orders/Payments API over HTTPS Basic Auth
    if row:
        exp_amt = int(float(row.get("amount_paise") or 0))
        exp_cur = str(row.get("currency") or "INR").strip().upper()
        cap_pid = _find_verified_captured_payment(
            auth_oid, exp_amt, exp_cur, preferred_payment_id=pay_id, bypass_cooldown=True
        )
        if cap_pid:
            print(f"[razorpay] verify recovered via direct Razorpay API: oid={auth_oid} pid={cap_pid}")
            return _fulfill_paid_checkout(auth_oid, cap_pid, source_tag="verify_api_reconcile")
    raise HTTPException(status_code=400, detail="Invalid Razorpay payment signature.")


@router.post("/webhook")
async def api_payments_webhook(request: Request):
    raw_body = await request.body()
    sig = request.headers.get("x-razorpay-signature") or ""
    if not verify_webhook_signature(raw_body, sig):
        raise HTTPException(status_code=400, detail="Invalid webhook signature.")

    try:
        event = json.loads(raw_body.decode("utf-8"))
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON payload.")

    ev_type = str(event.get("event") or "")
    if ev_type not in ("payment.captured", "order.paid", "payment.failed"):
        return {"ok": True, "ignored": True, "reason": "unhandled_event"}

    pay_entity = (((event.get("payload") or {}).get("payment") or {}).get("entity") or {})
    ord_entity = (((event.get("payload") or {}).get("order") or {}).get("entity") or {})
    rzp_order_id = str(pay_entity.get("order_id") or ord_entity.get("id") or "").strip()
    payment_id = str(pay_entity.get("id") or "").strip()
    notes = pay_entity.get("notes") or ord_entity.get("notes") or {}

    if isinstance(notes, dict) and notes.get("app") and str(notes.get("app")).lower() != APP_TAG:
        return {"ok": True, "ignored": True, "reason": "other_app"}
    if not rzp_order_id:
        return {"ok": True, "ignored": True, "reason": "missing_order_id"}

    row = _find_checkout_row(rzp_order_id)
    if not row:
        return {"ok": True, "ignored": True, "reason": "order_not_in_destinyhints"}

    if ev_type == "payment.failed":
        if str(row.get("status") or "").lower() != "fulfilled":
            err_msg = str(pay_entity.get("error_description") or "payment_failed")[:160]
            _upsert_checkout_row(
                rzp_order_id,
                lambda cur: {**(cur or row), "status": "failed", "payment_id": payment_id, "error_note": err_msg},
            )
        return {"ok": True, "status": "failed"}

    if not payment_id:
        payment_id = f"wh_{rzp_order_id}"
    res = _fulfill_paid_checkout(rzp_order_id, payment_id, source_tag="webhook")
    return {"ok": True, "fulfilled": True, "order_id": res.get("order_id")}


@router.get("/status")
def api_payments_status(razorpay_order_id: str = Query(..., min_length=6)):
    oid_q = razorpay_order_id.strip()
    row = _find_checkout_row(oid_q)
    if not row:
        raise HTTPException(status_code=404, detail="Checkout order not found.")
    st = str(row.get("status") or "created").lower()
    if st != "fulfilled":
        cap_pid = _find_verified_captured_payment(
            oid_q,
            int(float(row.get("amount_paise") or 0)),
            str(row.get("currency") or "INR").strip().upper(),
        )
        if cap_pid:
            try:
                print(f"[razorpay] status auto-reconciled captured payment: oid={oid_q} pid={cap_pid}")
                _fulfill_paid_checkout(oid_q, cap_pid, source_tag="status_reconcile")
                row = _find_checkout_row(oid_q) or row
                st = str(row.get("status") or "created").lower()
            except Exception as _rec_exc:
                print(f"[razorpay] status reconcile warning for {oid_q}: {_rec_exc}")
    ptype = str(row.get("product_type") or "instant")
    oid = str(row.get("internal_order_id") or "")
    return {
        "ok": True,
        "status": st,
        "order_id": oid,
        "product_type": ptype,
        "redirect_url": (_life_report_signed_redirect(oid, str(row.get("payment_id") or "")) if ptype == "life_report" else (_instant_signed_redirect(oid, str(row.get("payment_id") or "")) if ptype == "instant" else "/astrologer")) if st == "fulfilled" else "",
    }
