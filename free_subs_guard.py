#!/usr/bin/env python3
"""
free_subs_guard.py (V1.9)
=========================
Destiny Hints — Google Cloud Console Managed Free Monthly Subscriptions.

Reads active free subscriptions from TWO Google Cloud Console sources (merged):
  1. Cloud Storage CSV (NO redeploy needed — upload/replace anytime in Console):
       gs://<GCS_DATA_BUCKET>/free_subscriptions.csv
     Columns:
       email,plan,start_date,end_date,max_life_report,max_match,max_instant,active,notes
  2. Cloud Run Console Environment Variable (inline text edit, NO CSV needed):
       DH_FREE_SUBS=friend@gmail.com:2027-01-31:1:3:10,other@gmail.com:2027-02-28:1:2:5
     Also accepts simplified forms:
       DH_FREE_SUBS=friend@gmail.com                     (defaults: no expiry, 1 life / 3 match / 10 instant per month)
       DH_FREE_SUBS=friend@gmail.com:2027-01-31          (defaults: 1 life / 3 match / 10 instant per month)
"""
from __future__ import annotations

import csv
import datetime as _dt
import io
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

_CACHE_LOCK = threading.Lock()
_CSV_CACHE_TS: float = 0.0
_CSV_CACHE_ROWS: Dict[str, Dict[str, Any]] = {}
_CSV_TTL_SEC: float = float(os.environ.get("DH_FREE_SUBS_TTL_SEC", "30") or "30")
_CSV_BLOB_NAME: str = (os.environ.get("DH_FREE_SUBS_CSV_PATH") or "free_subscriptions.csv").strip().lstrip("/")
_MEM_USAGE: Dict[str, Dict[str, Any]] = {}


def _today_ist() -> _dt.date:
    ist = _dt.timezone(_dt.timedelta(hours=5, minutes=30))
    return _dt.datetime.now(ist).date()


def _month_key() -> str:
    return _today_ist().strftime("%Y-%m")


def _resolve_bucket_name() -> str:
    for env_k in ("GCS_DATA_BUCKET", "ANTH_GCS_BUCKET", "GCS_BUCKET", "STORAGE_BUCKET", "BUCKET_NAME"):
        val = (os.environ.get(env_k) or "").strip()
        if val:
            return val[5:].split("/", 1)[0].strip() if val.startswith("gs://") else val
    return "antharyaami-web-data"


def _gcs_bucket():
    bname = _resolve_bucket_name()
    if not bname:
        return None
    try:
        from google.cloud import storage  # type: ignore
        return storage.Client().bucket(bname)
    except Exception:
        return None


def _local_data_dir() -> Path:
    try:
        import web_api
        base = Path(web_api.DATA_DIR)
    except Exception:
        base = Path(__file__).resolve().parent / "data"
    try:
        base.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    return base


def _parse_date_opt(val: str) -> Optional[_dt.date]:
    s = str(val or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return _dt.datetime.strptime(s[:10], fmt).date()
        except Exception:
            pass
    return None


def _to_int(val: Any, default: int = 0) -> int:
    try:
        return max(0, int(float(str(val).strip())))
    except Exception:
        return default


def _parse_csv_text(csv_text: str) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    if not csv_text or not csv_text.strip():
        return out
    reader = csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff")))
    for row in reader:
        if not isinstance(row, dict):
            continue
        norm = {str(k or "").strip().lower(): str(v or "").strip() for k, v in row.items()}
        email = norm.get("email", "").lower()
        if not email or "@" not in email:
            continue
        active_raw = norm.get("active", "yes").lower()
        active = active_raw not in ("0", "no", "false", "off", "disabled", "revoked")
        out[email] = {
            "email": email,
            "plan": norm.get("plan") or "monthly_free",
            "start_date": _parse_date_opt(norm.get("start_date", "")),
            "end_date": _parse_date_opt(norm.get("end_date", "")),
            "active": active,
            "limits": {
                "full_life_report": _to_int(norm.get("max_life_report", norm.get("life_report", "1")), 1),
                "match_making": _to_int(norm.get("max_match", norm.get("match_making", "3")), 3),
                "instant_answers": _to_int(norm.get("max_instant", norm.get("instant_answers", "10")), 10),
            },
            "notes": norm.get("notes", ""),
            "source": "gcs_csv",
        }
    return out


def _parse_env_subs() -> Dict[str, Dict[str, Any]]:
    """Parses Cloud Run env var DH_FREE_SUBS (or FREE_SUBS_EMAILS) flexibly."""
    raw = (os.environ.get("DH_FREE_SUBS") or os.environ.get("FREE_SUBS_EMAILS") or "").strip()
    out: Dict[str, Dict[str, Any]] = {}
    if not raw:
        return out
    for token in re.split(r"[,;\n]+", raw):
        t = token.strip().strip('"').strip("'")
        if not t or "@" not in t:
            continue
        parts = [p.strip() for p in t.split(":")]
        email = parts[0].lower()
        if not email or "@" not in email:
            continue
        end_dt = _parse_date_opt(parts[1]) if len(parts) >= 2 and parts[1] else None
        lim_life = _to_int(parts[2], 1) if len(parts) >= 3 and parts[2] else 1
        lim_match = _to_int(parts[3], 3) if len(parts) >= 4 and parts[3] else 3
        lim_inst = _to_int(parts[4], 10) if len(parts) >= 5 and parts[4] else 10
        out[email] = {
            "email": email,
            "plan": "env_monthly_free",
            "start_date": None,
            "end_date": end_dt,
            "active": True,
            "limits": {
                "full_life_report": lim_life,
                "match_making": lim_match,
                "instant_answers": lim_inst,
            },
            "notes": "Cloud Run Console DH_FREE_SUBS",
            "source": "env_var",
        }
    return out


def _load_all_subscriptions(force_refresh: bool = False) -> Dict[str, Dict[str, Any]]:
    global _CSV_CACHE_TS, _CSV_CACHE_ROWS
    now_t = time.time()
    with _CACHE_LOCK:
        if force_refresh or (now_t - _CSV_CACHE_TS) > _CSV_TTL_SEC:
            csv_txt = ""
            try:
                bkt = _gcs_bucket()
                if bkt is not None:
                    bl = bkt.blob(_CSV_BLOB_NAME)
                    if bl.exists():
                        csv_txt = bl.download_as_bytes().decode("utf-8", errors="replace")
            except Exception:
                csv_txt = ""
            if not csv_txt:
                for p in (Path(__file__).resolve().parent / _CSV_BLOB_NAME, _local_data_dir() / _CSV_BLOB_NAME):
                    if p.is_file():
                        try:
                            csv_txt = p.read_text(encoding="utf-8", errors="replace")
                            break
                        except Exception:
                            pass
            _CSV_CACHE_ROWS = _parse_csv_text(csv_txt)
            _CSV_CACHE_TS = now_t
        merged = dict(_CSV_CACHE_ROWS)
    # Env var entries merge cleanly (env works immediately without CSV; CSV overrides if same email is in CSV)
    for em, rec in _parse_env_subs().items():
        merged.setdefault(em, rec)
    return merged


def _load_monthly_usage(mkey: str) -> Tuple[Dict[str, Any], Optional[int]]:
    bkt = _gcs_bucket()
    if bkt is not None:
        try:
            bl = bkt.blob(f"free_usage/{mkey}.json")
            if bl.exists():
                bl.reload()
                gen = bl.generation
                data = json.loads(bl.download_as_bytes().decode("utf-8"))
                return (data if isinstance(data, dict) else {}), gen
            return dict(_MEM_USAGE.get(mkey) or {}), 0
        except Exception:
            pass
    fp = _local_data_dir() / "free_usage" / f"{mkey}.json"
    if fp.is_file():
        try:
            data = json.loads(fp.read_text(encoding="utf-8"))
            return (data if isinstance(data, dict) else {}), None
        except Exception:
            pass
    return dict(_MEM_USAGE.get(mkey) or {}), None


def _save_monthly_usage(mkey: str, data: Dict[str, Any], expected_gen: Optional[int] = None) -> bool:
    _MEM_USAGE[mkey] = json.loads(json.dumps(data))
    raw = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    try:
        udir = _local_data_dir() / "free_usage"
        udir.mkdir(parents=True, exist_ok=True)
        (udir / f"{mkey}.json").write_bytes(raw)
    except Exception:
        pass
    bkt = _gcs_bucket()
    if bkt is not None:
        try:
            bl = bkt.blob(f"free_usage/{mkey}.json")
            if expected_gen is not None:
                try:
                    bl.upload_from_string(raw, content_type="application/json", if_generation_match=expected_gen)
                    return True
                except Exception:
                    # Fallback to unconditional write so transient precondition issues never block a valid subscriber
                    bl.upload_from_string(raw, content_type="application/json")
                    return True
            else:
                bl.upload_from_string(raw, content_type="application/json")
                return True
        except Exception:
            # Already persisted to local disk + in-memory cache; never block user if GCS write fails
            return True
    return True


def check_free_subscription(email: str, feature: str) -> Dict[str, Any]:
    em = str(email or "").strip().lower()
    if not em or "@" not in em:
        return {"allowed": False, "remaining": 0, "limit": 0, "used": 0, "reason": "not_signed_in"}

    subs = _load_all_subscriptions()
    sub = subs.get(em)
    if not sub:
        return {"allowed": False, "remaining": 0, "limit": 0, "used": 0, "reason": "no_subscription"}
    if not sub.get("active", True):
        return {"allowed": False, "remaining": 0, "limit": 0, "used": 0, "reason": "disabled"}

    today = _today_ist()
    sd = sub.get("start_date")
    ed = sub.get("end_date")
    if sd and today < sd:
        return {"allowed": False, "remaining": 0, "limit": 0, "used": 0, "reason": "not_started"}
    if ed and today > ed:
        return {"allowed": False, "remaining": 0, "limit": 0, "used": 0, "reason": "expired", "end_date": ed.isoformat()}

    limit = int((sub.get("limits") or {}).get(feature, 0))
    if limit <= 0:
        return {"allowed": False, "remaining": 0, "limit": 0, "used": 0, "reason": "feature_not_included"}

    mkey = _month_key()
    usage_all, _ = _load_monthly_usage(mkey)
    u_rec = usage_all.get(em) or {}
    used = int(u_rec.get(feature, 0))
    rem = max(0, limit - used)
    return {
        "allowed": rem > 0,
        "remaining": rem,
        "limit": limit,
        "used": used,
        "month": mkey,
        "plan": sub.get("plan", "monthly_free"),
        "end_date": ed.isoformat() if ed else "",
        "source": sub.get("source", ""),
        "reason": "ok" if rem > 0 else "monthly_quota_exhausted",
    }


def consume_free_subscription(email: str, feature: str, order_id: str = "") -> Dict[str, Any]:
    em = str(email or "").strip().lower()
    chk = check_free_subscription(em, feature)
    if not chk.get("allowed"):
        return chk

    mkey = _month_key()
    usage_all, gen = _load_monthly_usage(mkey)
    u_rec = dict(usage_all.get(em) or {})
    used = int(u_rec.get(feature, 0))
    if used >= int(chk["limit"]):
        return {"allowed": False, "remaining": 0, "limit": chk["limit"], "used": used, "reason": "monthly_quota_exhausted"}
    u_rec[feature] = used + 1
    hist = list(u_rec.get("orders") or [])[-29:]
    hist.append({"order_id": order_id, "feature": feature, "ts": _dt.datetime.now(_dt.timezone.utc).isoformat()})
    u_rec["orders"] = hist
    usage_all[em] = u_rec
    _save_monthly_usage(mkey, usage_all, expected_gen=gen)
    return {
        "allowed": True,
        "remaining": max(0, int(chk["limit"]) - (used + 1)),
        "limit": int(chk["limit"]),
        "used": used + 1,
        "month": mkey,
        "plan": chk.get("plan", "monthly_free"),
        "end_date": chk.get("end_date", ""),
    }


def get_diagnostic_summary(email: str = "", include_all_emails: bool = False) -> Dict[str, Any]:
    """Live diagnostic payload for GET /api/free-sub/me."""
    env_subs = _parse_env_subs()
    all_subs = _load_all_subscriptions(force_refresh=True)
    csv_count = sum(1 for v in all_subs.values() if v.get("source") == "gcs_csv")
    em = str(email or "").strip().lower()
    out: Dict[str, Any] = {
        "ok": True,
        "version": "v1.9",
        "today_ist": _today_ist().isoformat(),
        "month_key": _month_key(),
        "env_var_present": bool((os.environ.get("DH_FREE_SUBS") or os.environ.get("FREE_SUBS_EMAILS") or "").strip()),
        "env_subscribers_count": len(env_subs),
        "csv_subscribers_count": csv_count,
        "signed_in_email": em,
        "is_signed_in": bool(em and "@" in em),
        "features": {
            "full_life_report": check_free_subscription(em, "full_life_report"),
            "match_making": check_free_subscription(em, "match_making"),
            "instant_answers": check_free_subscription(em, "instant_answers"),
        },
    }
    if include_all_emails:
        out["configured_subscribers"] = [
            {
                "email": k,
                "source": v.get("source"),
                "active": v.get("active"),
                "end_date": v["end_date"].isoformat() if v.get("end_date") else "",
                "limits": v.get("limits"),
            }
            for k, v in sorted(all_subs.items())
        ]
    return out



def _extract_email_from_obj(obj: Any) -> Tuple[str, bool, Optional[Dict[str, Any]]]:
    """Safely extracts (email, is_admin, user_dict) from a verified user payload."""
    if not isinstance(obj, dict):
        return "", False, None
    em = str(obj.get("email") or obj.get("user_email") or "").strip().lower()
    is_adm = bool(obj.get("is_admin")) or str(obj.get("role") or "").strip().lower() == "admin"
    nested = obj.get("user")
    if isinstance(nested, dict):
        if not em:
            em = str(nested.get("email") or nested.get("user_email") or "").strip().lower()
        if bool(nested.get("is_admin")) or str(nested.get("role") or "").strip().lower() == "admin":
            is_adm = True
    if em == "ravikishoreca@gmail.com":
        is_adm = True
    if em and "@" in em:
        u = dict(obj)
        u["email"] = em
        if is_adm:
            u["is_admin"] = True
        return em, is_adm, u
    return "", False, None


def extract_signed_in_user(request: Any) -> Tuple[Optional[Dict[str, Any]], bool, str]:
    """
    Universal verified session resolver across `web_api` AND `instant_answers_api`.
    Checks:
      1. `web_api.SESSION_COOKIE_NAME` via `web_api._verify_session_token`
      2. Any customer/public/instant session helper & cookie in `instant_answers_api`
         and `web_api` (e.g. Landing Page Google Sign-In cookie!)
      3. `request.state.user` or `request.session` if middleware populated it
    Returns: (user_dict_or_None, is_admin, auth_source_label)
    """
    cookies = getattr(request, "cookies", None) or {}

    # 1. Check modules in priority order: web_api, instant_answers_api
    mods = []
    for mname in ("web_api", "instant_answers_api"):
        try:
            m = __import__(mname)
            mods.append((mname, m))
        except Exception:
            pass

    # 1a. Primary web_api session cookie
    for mname, m in mods:
        ck_name = getattr(m, "SESSION_COOKIE_NAME", None)
        vfn = getattr(m, "_verify_session_token", None)
        if ck_name and callable(vfn) and cookies.get(ck_name):
            try:
                u = vfn(cookies.get(ck_name))
                em, is_adm, udict = _extract_email_from_obj(u)
                if em:
                    return udict, is_adm, f"{mname}:{ck_name}"
            except Exception:
                pass

    # 1b. Request-taking user/session getters in instant_answers_api & web_api
    req_fn_names = (
        "_get_public_user", "get_public_user", "_get_customer_user", "get_customer_user",
        "_get_current_public_user", "_get_instant_user", "_get_signed_in_user",
        "_get_user_from_request", "_current_user", "get_current_user", "_get_session_user",
        "_read_public_session", "_verify_public_session_request", "_get_google_user",
    )
    for mname, m in mods:
        for fn_name in req_fn_names:
            fn = getattr(m, fn_name, None)
            if callable(fn):
                try:
                    res = fn(request)
                    if isinstance(res, tuple) and len(res) >= 1:
                        res = res[0]
                    em, is_adm, udict = _extract_email_from_obj(res)
                    if em:
                        return udict, is_adm, f"{mname}.{fn_name}"
                except Exception:
                    pass

    # 1c. Dynamic scan of ALL *COOKIE* constants paired with ALL *verify*/*decode*/*parse* session helpers
    verifiers = []
    cookie_consts = []
    for mname, m in mods:
        for attr in dir(m):
            al = attr.lower()
            val = getattr(m, attr, None)
            if isinstance(val, str) and "cookie" in al and val and val in cookies:
                cookie_consts.append((mname, attr, val))
            elif callable(val) and any(k in al for k in ("verify_", "decode_", "parse_", "read_")) and any(k in al for k in ("session", "token", "cookie", "user", "auth", "public", "customer", "google")):
                verifiers.append((mname, attr, val))

    # Try each matching cookie constant against every verifier
    tried_vals = set()
    for _cm, _ca, ck_key in cookie_consts:
        ck_val = cookies.get(ck_key)
        if not ck_val or ck_key in tried_vals:
            continue
        tried_vals.add(ck_key)
        for vm, va, vfn in verifiers:
            try:
                res = vfn(ck_val)
                em, is_adm, udict = _extract_email_from_obj(res)
                if em:
                    return udict, is_adm, f"{vm}.{va}({ck_key})"
            except Exception:
                pass

    # Also try EVERY incoming browser cookie against every verifier (catches hardcoded cookie names!)
    for ck_key, ck_val in cookies.items():
        if not ck_val or ck_key in tried_vals or len(str(ck_val)) < 12:
            continue
        for vm, va, vfn in verifiers:
            try:
                res = vfn(ck_val)
                em, is_adm, udict = _extract_email_from_obj(res)
                if em:
                    return udict, is_adm, f"{vm}.{va}({ck_key})"
            except Exception:
                pass

    # 2. Check request.state.user if populated by auth middleware
    st = getattr(request, "state", None)
    if st is not None:
        for attr in ("user", "public_user", "customer", "current_user"):
            em, is_adm, udict = _extract_email_from_obj(getattr(st, attr, None))
            if em:
                return udict, is_adm, f"request.state.{attr}"

    return None, False, "none"
