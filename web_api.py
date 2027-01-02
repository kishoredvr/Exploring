#!/usr/bin/env python3
"""
web_api.py — FastAPI Cloud Bridge for Antharyaami Segregated Python Core
========================================================================
Connects `web_ui/index.html` to segregated headless Python engines on
Google Cloud Run (Python 3.10+) and local Windows testing.
"""
from __future__ import annotations

import ast
import base64
import csv
import hashlib
import hmac
import html
import importlib
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import sys
import tempfile
import threading
import time
import uuid
from typing import Any

# Force headless Web mode BEFORE importing any Antharyaami module
os.environ.setdefault("ANTHARYAAMI_WEB_MODE", "1")
BASE_DIR = Path(__file__).resolve().parent
os.environ.setdefault("ANTHARYAAMI_EPHE_DIR", str(BASE_DIR / "ephe"))
_TMP_FALLBACK_DIR = Path(tempfile.gettempdir()) / "antharyaami"


def _init_persistent_data_dir() -> tuple[Path, bool]:
    raw = os.environ.get("ANTHARYAAMI_DATA_DIR", "").strip()
    cand = Path(raw) if raw else _TMP_FALLBACK_DIR
    try:
        cand.mkdir(parents=True, exist_ok=True)
        probe = cand / f".probe_{os.getpid()}_{secrets.token_hex(3)}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        tmp_resolved = str(Path(tempfile.gettempdir()).resolve())
        cand_resolved = str(cand.resolve())
        is_persistent = bool(raw) and (not cand_resolved.startswith(tmp_resolved))
        os.environ["ANTHARYAAMI_DATA_DIR"] = str(cand)
        return cand, is_persistent
    except Exception:
        _TMP_FALLBACK_DIR.mkdir(parents=True, exist_ok=True)
        os.environ["ANTHARYAAMI_DATA_DIR"] = str(_TMP_FALLBACK_DIR)
        return _TMP_FALLBACK_DIR, False


DATA_DIR, _STORAGE_PERSISTENT = _init_persistent_data_dir()

if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field

import astro_engine
import print_manager
import skyfield_ephem
import subscription_store

try:
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token as google_id_token
except Exception:
    google_requests = None
    google_id_token = None

_PART2_MOD = None
_PART2_LOCK = threading.RLock()
_COMPUTE_LOCK = threading.RLock()
_FALLBACK_SESSION_SECRET = secrets.token_hex(32)
SESSION_COOKIE_NAME = "__session"


def _get_part2():
    global _PART2_MOD
    if _PART2_MOD is not None:
        return _PART2_MOD
    with _PART2_LOCK:
        if _PART2_MOD is not None:
            return _PART2_MOD
        fp = BASE_DIR / "2-Antharyaami.py"
        if not fp.is_file():
            raise RuntimeError(f"2-Antharyaami.py not found in {BASE_DIR}")
        spec = importlib.util.spec_from_file_location("antharyaami_part2", str(fp))
        mod = importlib.util.module_from_spec(spec)
        sys.modules["antharyaami_part2"] = mod
        spec.loader.exec_module(mod)
        _PART2_MOD = mod
        return mod


app = FastAPI(
    title="Destiny Hints",
    version="1.2.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

_default_cors_origins = [
    "https://destinyhints.com",
    "https://www.destinyhints.com",
    "https://localhost",
    "http://localhost",
    "capacitor://localhost",
]
_env_cors_origins = [
    o.strip()
    for o in os.environ.get("CORS_ALLOW_ORIGINS", "").split(",")
    if o.strip()
]
_cors_origins = list(dict.fromkeys(_default_cors_origins + _env_cors_origins))

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# =============================================================================
# GOOGLE SIGN-IN & EMAIL ALLOWLIST SECURITY LAYER
# =============================================================================

def _get_access_mode() -> str:
    raw = os.environ.get("ACCESS_MODE", "allowlist").strip().lower()
    if raw in ("public", "open", "none", "off"):
        return "public"
    if raw in ("any_gmail", "any", "all_gmail", "all_google"):
        return "any_gmail"
    return "allowlist"


def _get_google_client_id() -> str:
    return os.environ.get("GOOGLE_CLIENT_ID", "").strip()


def _is_auth_required() -> bool:
    return _get_access_mode() != "public"


def _get_allowed_emails() -> set[str]:
    raw = os.environ.get("ALLOWED_EMAILS", "")
    parts = re.split(r"[,;\n\r]+", raw)
    return {p.strip().lower() for p in parts if p.strip()}


def _is_email_authorized(email: str) -> bool:
    mode = _get_access_mode()
    if mode == "public":
        return True
    e = (email or "").strip().lower()
    if not e:
        return False
    if mode == "any_gmail":
        return True
    allowed = _get_allowed_emails()
    return bool(allowed) and (e in allowed)


def _get_session_secret() -> bytes:
    secret = os.environ.get("SESSION_SECRET", "").strip() or _FALLBACK_SESSION_SECRET
    return secret.encode("utf-8")


def _get_session_max_age_seconds() -> int:
    try:
        days = int(os.environ.get("SESSION_MAX_AGE_DAYS", "7").strip())
        return max(3600, min(days, 90) * 86400)
    except ValueError:
        return 7 * 86400


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(val: str) -> bytes:
    pad = "=" * (-len(val) % 4)
    return base64.urlsafe_b64decode(val + pad)


def _sign_session(payload: dict[str, Any]) -> str:
    body = _b64url_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    sig = hmac.new(_get_session_secret(), body.encode("ascii"), hashlib.sha256).digest()
    return f"{body}.{_b64url_encode(sig)}"


# GCS_CSV_RBAC_V1
def _verify_session_token(token: str | None) -> dict[str, Any] | None:
    if not token or "." not in token:
        return None
    try:
        body, sig_b64 = token.split(".", 1)
        expected = hmac.new(_get_session_secret(), body.encode("ascii"), hashlib.sha256).digest()
        provided = _b64url_decode(sig_b64)
        if not hmac.compare_digest(expected, provided):
            return None
        data = json.loads(_b64url_decode(body).decode("utf-8"))
        if not isinstance(data, dict) or float(data.get("exp", 0)) < time.time():
            return None
        email = str(data.get("email", "")).strip().lower()
        acc = subscription_store.resolve_user_access(email)
        if not (acc["can_astrologer"] or acc["can_instant"] or acc["is_admin"]):
            return None
        # ANTH_FORCE_LOGOUT_CHECK_V1_START
        if not acc.get("is_admin"):
            try:
                import support_and_maint_api as _sma_chk
                _issued_at = float(data.get("iat") or (float(data.get("exp", 0)) - _get_session_max_age_seconds()))
                if _sma_chk.is_session_force_logged_out(_issued_at):
                    return None
            except Exception:
                pass
        # ANTH_FORCE_LOGOUT_CHECK_V1_END
        mode_raw = str(data.get("mode", "astrologer")).strip().lower()
        if mode_raw == "instant" and acc["can_instant"]:
            mode_val = "instant"
        elif mode_raw == "astrologer" and acc["can_astrologer"]:
            mode_val = "astrologer"
        else:
            mode_val = "astrologer" if acc["can_astrologer"] else "instant"
        return {
            "email": email,
            "name": str(data.get("name", "")).strip() or acc.get("name") or email,
            "picture": str(data.get("picture", "")).strip(),
            "mode": mode_val,
            "role": acc["role"],
            "status": acc["status"],
            "plan": acc["plan"],
            "valid_until": acc["valid_until"],
            "can_astrologer": acc["can_astrologer"],
            "can_instant": acc["can_instant"],
            "is_admin": acc["is_admin"],
            "allowed_modes": acc["allowed_modes"],
        }
    except Exception:
        return None


def _is_https_request(request: Request) -> bool:
    proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return proto == "https" or request.url.scheme == "https"


def _extract_session_token(request: Request) -> str | None:
    auth_hdr = (request.headers.get("authorization") or "").strip()
    if auth_hdr.lower().startswith("bearer "):
        tok = auth_hdr[7:].strip()
        if tok:
            return tok
    return request.cookies.get(SESSION_COOKIE_NAME)


def _require_any_authenticated_user(request: Request) -> dict[str, Any] | None:
    if not _is_auth_required():
        return None
    if not _get_google_client_id():
        raise HTTPException(status_code=503, detail="Private access is enabled, but sign-in is not configured yet.")
    user = _verify_session_token(_extract_session_token(request))
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required. Please sign in with Google.")
    return user


def _require_astrologer_user(request: Request) -> dict[str, Any] | None:
    user = _require_any_authenticated_user(request)
    if user is None:
        return None
    if not user.get("can_astrologer"):
        raise HTTPException(status_code=403, detail="Astrologer Workspace subscription required for this endpoint.")
    return user


def _require_instant_user(request: Request) -> dict[str, Any] | None:
    user = _require_any_authenticated_user(request)
    if user is None:
        return None
    if not user.get("can_instant"):
        raise HTTPException(status_code=403, detail="Instant Answers subscription required for this endpoint.")
    return user


def _require_admin_user(request: Request) -> dict[str, Any] | None:
    user = _require_any_authenticated_user(request)
    if user is None:
        return None
    if not user.get("is_admin"):
        raise HTTPException(status_code=403, detail="Administrator privileges required.")
    return user


# Fail-closed default: all existing Pro endpoints require Astrologer role
_require_authenticated_user = _require_astrologer_user


def _render_standalone_login_html() -> str:
    mode = _get_access_mode()
    client_id = _get_google_client_id()
    subtitle = (
        "Private access only. Please sign in with your approved <strong>Gmail</strong> account to enter."
        if mode == "allowlist"
        else "Please sign in with your <strong>Gmail</strong> account to continue."
    )
    not_cfg_note = (
        ""
        if client_id
        else '<div class="msg err">Sign-in is being configured by the administrator. Please check back shortly.</div>'
    )
    cid_js = json.dumps(client_id)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Sign In — Destiny Hints</title>
  <style>
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center;
      padding: 16px; font-family: "Segoe UI", system-ui, -apple-system, Roboto, sans-serif;
      background: linear-gradient(160deg, #f9f3eb 0%, #eedec9 100%); color: #1c1410;
    }}
    .card {{
      width: min(430px, 95vw); background: #ffffff; border: 2px solid #9e4714;
      border-radius: 10px; box-shadow: 0 20px 48px rgba(60, 30, 10, 0.22); overflow: hidden; text-align: center;
    }}
    .hdr {{ background: #9e4714; color: #ffffff; padding: 18px 20px; }}
    .hdr h1 {{ margin: 0; font-size: 1.32rem; letter-spacing: 0.3px; }}
    .hdr p {{ margin: 5px 0 0 0; font-size: 0.85rem; opacity: 0.92; }}
    .body {{
      padding: 22px 24px 24px 24px; background: #fcf8f3;
      display: flex; flex-direction: column; align-items: center; gap: 14px;
    }}
    .sub {{ margin: 0; font-size: 0.92rem; color: #3b2a1f; line-height: 1.48; }}
    #gsi-slot {{ min-height: 44px; display: flex; align-items: center; justify-content: center; }}
    .msg {{ width: 100%; padding: 9px 11px; border-radius: 5px; font-size: 0.85rem; font-weight: 600; line-height: 1.4; }}
    .msg.err {{ background: #fee2e2; color: #991b1b; border: 1px solid #991b1b; }}
    .msg.info {{ background: #fff9f2; color: #7c2d12; border: 1px solid #9e4714; }}
    .msg[hidden] {{ display: none; }}
    .note {{ margin: 0; font-size: 0.78rem; color: #6b5647; }}
  </style>
</head>
<body>
  <main class="card" role="main" aria-labelledby="login-title">
    <div class="hdr">
      <h1 id="login-title">Destiny Hints — GSPari Labs</h1>
      <p>Vedic, BNN, KP, Western, Numerology, Panchang &amp; Vaastu</p>
    </div>
    <div class="body">
      <p class="sub">{subtitle}</p>
      <div id="gsi-slot" aria-label="Sign in with Google"></div>
      {not_cfg_note}
      <div id="status-msg" class="msg info" role="alert" hidden></div>
      <p class="note">Need access? Share your Gmail address with the administrator.</p>
    </div>
  </main>
  <script>
    (function () {{
      "use strict";
      var CLIENT_ID = {cid_js};
      var msgEl = document.getElementById("status-msg");
      function showMsg(txt, isErr) {{
        msgEl.textContent = txt;
        msgEl.className = "msg " + (isErr ? "err" : "info");
        msgEl.hidden = !txt;
      }}
      if (!CLIENT_ID) return;
      async function onCredential(res) {{
        if (!res || !res.credential) {{ showMsg("Sign-in cancelled. Please try again.", true); return; }}
        showMsg("Verifying your Gmail access...", false);
        try {{
          var r = await fetch("/api/auth/google", {{
            method: "POST", credentials: "same-origin",
            headers: {{ "Content-Type": "application/json" }},
            body: JSON.stringify({{ credential: res.credential }})
          }});
          var data = await r.json().catch(function () {{ return {{}}; }});
          if (!r.ok) {{ showMsg(data.detail || "This Gmail account is not authorized.", true); return; }}
          showMsg("Access approved. Opening Destiny Hints...", false);
          window.location.replace("/");
        }} catch (_) {{ showMsg("Unable to complete sign-in. Please try again.", true); }}
      }}
      var sc = document.createElement("script");
      sc.src = "https://accounts.google.com/gsi/client";
      sc.async = true; sc.defer = true;
      sc.onload = function () {{
        window.google.accounts.id.initialize({{ client_id: CLIENT_ID, callback: onCredential, auto_select: false }});
        window.google.accounts.id.renderButton(document.getElementById("gsi-slot"), {{
          theme: "outline", size: "large", text: "signin_with", shape: "rectangular", width: 280
        }});
      }};
      sc.onerror = function () {{ showMsg("Unable to load Google Sign-In. Please refresh.", true); }};
      document.head.appendChild(sc);
    }})();
  </script>
</body>
</html>"""


# =============================================================================
# REQUEST SCHEMAS
# =============================================================================

class GoogleLoginRequest(BaseModel):
    credential: str = Field(..., min_length=20)
    mode: str = Field("astrologer", description="Login workspace: astrologer or instant")


class WorkspaceModeRequest(BaseModel):
    mode: str = Field("astrologer", description="Target workspace: astrologer or instant")


class BirthInput(BaseModel):
    name: str = "Native"
    date: str = Field(..., description="YYYY-MM-DD")
    time: str = Field("12:00:00", description="HH:MM or HH:MM:SS (24h)")
    place: str = "Guntur"
    country: str = "India"
    lat: float = 16.3067
    lon: float = 80.4365
    tz_hours: float = 5.5
    gender: str = "Male"
    notes: str = ""


class PrefsInput(BaseModel):
    ayanamsha: str = "Traditional Lahiri (Chitrapaksha)"
    node_mode: str = "True Nodes (Rahu & Ketu)"
    siddhanta: str = "Drik Siddhanta (JHora Default)"
    dasha_year: str = "Solar Year (365.2425 days)"
    chart_style: str = "South Indian"
    language: str = "English"


class ChartRequest(BaseModel):
    birth: BirthInput
    prefs: PrefsInput = Field(default_factory=PrefsInput)
    module_options: dict[str, Any] = Field(default_factory=dict)
    print_options: dict[str, Any] = Field(default_factory=dict)
    page_size: str = "A4"
    page_orientation: str = "Portrait"


# =============================================================================
# CORE HELPERS & HTML CLEANUP
# =============================================================================

def _build_jhd(b: BirthInput) -> astro_engine.JHDData:
    y, m, d = (int(x) for x in b.date.strip().split("-"))
    t_parts = b.time.strip().split(":")
    hh = int(t_parts[0]) if len(t_parts) >= 1 and t_parts[0] else 12
    mm = int(t_parts[1]) if len(t_parts) >= 2 and t_parts[1] else 0
    ss = float(t_parts[2]) if len(t_parts) >= 3 and t_parts[2] else 0.0
    return astro_engine.JHDData(
        name=b.name.strip() or "Native",
        month=m, day=d, year=y,
        hour=hh, minute=mm, second=ss,
        tz_hours=float(b.tz_hours),
        lon_deg=float(b.lon), lat_deg=float(b.lat),
        altitude=0.0,
        place=b.place.strip() or "Unknown",
        country=b.country.strip() or "India",
        filepath="",
        gender=b.gender or "Male",
    )


def _compute_enriched(jhd: astro_engine.JHDData, prefs: PrefsInput) -> dict[str, Any]:
    part2 = _get_part2()
    with _COMPUTE_LOCK:
        _anth_apply_runtime_settings_locked()
        chart = astro_engine.compute_chart(
            jhd,
            ayanamsha_name=prefs.ayanamsha,
            node_mode=prefs.node_mode,
            siddhanta=prefs.siddhanta,
            dasha_year=prefs.dasha_year,
        )
        chart = part2.enrich_chart_data(chart)
    return chart


def _render_basic_payload(chart: dict[str, Any], prefs: PrefsInput) -> dict[str, Any]:
    style = prefs.chart_style or "South Indian"
    lang = prefs.language or "English"
    svg_fn = (
        print_manager.render_varga_south_indian_svg
        if style == "South Indian"
        else print_manager.render_varga_north_indian_svg
    )
    name = chart["meta"].name
    charts_svg = {}
    for v_code in ("D1", "D9"):
        try:
            charts_svg[v_code] = svg_fn(chart, v_code, size=280, lang=lang, client_name=name)
        except Exception as exc:
            charts_svg[v_code] = f"<p>Chart rendering issue ({v_code}): {html.escape(str(exc))}</p>"

    planets = chart.get("planets", {})
    rashis = getattr(print_manager, "RASHIS", [
        "Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
        "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces",
    ])
    rows = []
    planets_summary = {}
    trines = {"east": [], "south": [], "west": [], "north": []}
    trine_keys = ("east", "south", "west", "north")
    short_map = {
        "Sun": "Su", "Moon": "Mo", "Mars": "Ma", "Mercury": "Me",
        "Jupiter": "Ju", "Venus": "Ve", "Saturn": "Sa", "Rahu": "Ra", "Ketu": "Ke",
    }

    for body in ("Ascendant", "Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"):
        p = planets.get(body)
        if not p:
            continue
        retro = " (R)" if (p.get("retrograde") and body not in ("Ascendant", "Rahu", "Ketu")) else ""
        sign_num = int(p.get("sign_num", 1) or 1)
        deg_in = float(p.get("deg_in_sign", 0.0) or 0.0)
        dms_str = str(p.get("dms") or f"{deg_in:.2f}°")
        lords = ",".join(str(x) for x in (p.get("lord_of") or [])) or "-"
        vargas = p.get("vargas") or {}
        d9_s = str(p.get("d9_sign") or rashis[(int(vargas.get("D9", sign_num)) - 1) % 12])
        d10_s = str(p.get("d10_sign") or rashis[(int(vargas.get("D10", sign_num)) - 1) % 12])
        d60_s = rashis[(int(vargas.get("D60", sign_num)) - 1) % 12]
        dig = str(p.get("dignity", "-"))
        row_cls = " class='strong-dignity'" if dig in ("Exalted", "Own Sign", "Moolatrikona") else ""
        sign_txt = html.escape(str(p.get("sign", "-")))
        house_txt = p.get("house", "-")
        nak_txt = html.escape(str(p.get("nakshatra", "-")))
        pada_txt = p.get("pada", "-")
        nak_lord_txt = html.escape(str(p.get("nak_lord", "-")))
        rows.append(
            f"<tr{row_cls}>"
            f"<td><strong>{html.escape(body)}{retro}</strong></td>"
            f"<td>{sign_txt}</td>"
            f"<td>{html.escape(dms_str)}</td>"
            f"<td>H{house_txt}</td>"
            f"<td>{html.escape(lords)}</td>"
            f"<td>{nak_txt} (P{pada_txt})</td>"
            f"<td>{nak_lord_txt}</td>"
            f"<td>{html.escape(d9_s)}</td>"
            f"<td>{html.escape(d10_s)}</td>"
            f"<td>{html.escape(d60_s)}</td>"
            f"<td>{html.escape(dig)}</td>"
            "</tr>"
        )
        planets_summary[body] = {
            "sign": str(p.get("sign", "")),
            "sign_num": sign_num,
            "deg_in_sign": round(deg_in, 4),
            "nakshatra": str(p.get("nakshatra", "")),
            "pada": int(p.get("pada", 1) or 1),
            "house": int(p.get("house", 1) or 1),
        }
        if body in short_map:
            t_key = trine_keys[(sign_num - 1) % 4]
            trines[t_key].append(f"{short_map[body]}({int(deg_in):02d}°)")

    panch = dict(chart.get("panchanga") or {})
    asc_p = planets.get("Ascendant", {})
    moon_p = planets.get("Moon", {})
    if asc_p and moon_p:
        asc_sign_t = asc_p.get("sign", "-")
        asc_dms_t = asc_p.get("dms", "-")
        moon_sign_t = moon_p.get("sign", "-")
        moon_dms_t = moon_p.get("dms", "-")
        panch["lagna_moon"] = f"Lagna: {asc_sign_t} ({asc_dms_t}) | Moon: {moon_sign_t} ({moon_dms_t})"
    dasha = chart.get("dasha") or {}
    if dasha:
        bal = dasha.get("balance_at_birth", "")
        cur_pd = dasha.get("current_pratyantardasha") or dasha.get("current_antardasha") or ""
        panch["active_dasha"] = " | ".join(x for x in (bal, cur_pd) if x)

    graha_html = (
        "<table class='data-table'><thead><tr>"
        "<th>Planet / Point</th><th>D1 Rashi</th><th>DMS</th><th>House</th><th>Lord Of</th>"
        "<th>Nakshatra (Pada)</th><th>Nak Lord</th><th>D9 Rashi</th><th>D10 Rashi</th><th>D60 Rashi</th><th>Dignity</th>"
        "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
    )
    return {
        "chart_id": uuid.uuid4().hex[:12],
        "summary": {"name": name, "ayanamsha": prefs.ayanamsha, "style": style, "language": lang},
        "charts_svg": charts_svg,
        "graha_table_html": graha_html,
        "panchanga": panch,
        "bnn_trines": {k: (", ".join(v) if v else "Empty") for k, v in trines.items()},
        "planets_summary": planets_summary,
    }


def _scope_embedded_css(raw_css: str) -> str:
    if not raw_css:
        return ""
    css = re.sub(r"@page\s*[^{]*\{[^}]*\}", "", raw_css, flags=re.IGNORECASE | re.DOTALL)
    css = re.sub(r"@media\s+print[^{]*\{(?:[^{}]|\{[^}]*\})*\}", "", css, flags=re.IGNORECASE | re.DOTALL)
    scoped_rules = []
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        sel_raw = m.group(1).strip()
        body_css = m.group(2).strip()
        if not sel_raw or not body_css or sel_raw.startswith("@"):
            continue
        sels = []
        for s in sel_raw.split(","):
            s_clean = s.strip()
            if not s_clean:
                continue
            low = s_clean.lower()
            if low in ("body", "html", "*") or low.startswith("body ") or ".no-print-bar" in low or ".print-footer-brand" in low:
                continue
            sels.append(f".anth-embedded-report {s_clean}")
        if sels:
            joined_sels = ", ".join(sels)
            scoped_rules.append(f"{joined_sels} {{ {body_css} }}")
    return "\n".join(scoped_rules)


_ALL_DEFAULT_ON_INC_KEYS = (
    "inc_cover_page",
    "inc_toc_page",
    "inc_basic",
    "inc_graha_sphuta",
    "inc_dasha",
    "inc_kp_system",
    "inc_kp_charts_profile",
    "inc_kp_planets_cusps",
    "inc_kp_significators_rp",
    "inc_kp_dasa",
    "inc_kp_events_scan",
    "inc_research_yogas",
)


def _strip_auto_vargas_block(body: str) -> str:
    m = re.search(
        r"<h2[^>]*>[^<]*(?:Divisional Charts|వర్గ చక్రములు|वर्ग कुंडलियाँ|D1,\s*D9)[^<]*</h2>\s*<div[^>]*class=['\"]charts-grid['\"][^>]*>",
        body,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if not m:
        return body
    start = m.start()
    grid_open_end = m.end()
    depth = 1
    for tok in re.finditer(r"<div\b[^>]*>|</div>", body[grid_open_end:], flags=re.IGNORECASE):
        depth += -1 if tok.group(0).lower().startswith("</div") else 1
        if depth == 0:
            return body[:start] + body[grid_open_end + tok.end():]
    return body


def _format_remedy_dict_html(rem: dict[str, Any]) -> str:
    r_type = html.escape(str(rem.get("type", "")).strip())
    title = html.escape(str(rem.get("remedy") or rem.get("title") or rem.get("name") or "").strip())
    head = f"<strong>[{r_type}]</strong> {title}" if (r_type and title) else (title or r_type)
    fields = [
        ("Mantra", rem.get("mantra")),
        ("Deity", rem.get("deity")),
        ("Day", rem.get("day")),
        ("Gem", rem.get("gem")),
        ("Daan", rem.get("daan")),
        ("Count", rem.get("count")),
        ("Notes", rem.get("notes")),
    ]
    details = [
        f"<strong>{lbl}:</strong> {html.escape(str(val).strip())}"
        for lbl, val in fields
        if val is not None and str(val).strip() not in ("", "-", "None", "N/A")
    ]
    joined = " | ".join(details)
    return f"{head} \u2014 {joined}" if details else head


def _clean_raw_remedy_dicts_in_html(doc: str) -> str:
    """Unpack stringified Dosha/Lal Kitab remedy dicts even when HTML-escaped (&#x27;)."""
    if not doc or ("remedy" not in doc and "&#x27;type&#x27;" not in doc and "'type'" not in doc):
        return doc

    def _try_parse_dict(raw_fragment: str) -> dict[str, Any] | None:
        txt = html.unescape(raw_fragment).strip()
        if not (txt.startswith("{") and txt.endswith("}")):
            return None
        try:
            obj = ast.literal_eval(txt)
            return obj if isinstance(obj, dict) and ("remedy" in obj or "type" in obj) else None
        except Exception:
            return None

    def _repl_li(m: re.Match) -> str:
        open_tag, inner = m.group(1), m.group(2)
        rem = _try_parse_dict(inner)
        if rem is None:
            return m.group(0)
        return f"{open_tag}{_format_remedy_dict_html(rem)}</li>"

    def _repl_td(m: re.Match) -> str:
        open_tag, cell_inner = m.group(1), m.group(2)
        unesc = html.unescape(cell_inner)
        if "{" not in unesc or "remedy" not in unesc:
            return m.group(0)
        parts = [p.strip() for p in re.split(r";\s*(?=\{)", unesc) if p.strip()]
        formatted_parts = []
        changed = False
        for part in parts:
            rem = _try_parse_dict(part)
            if rem is not None:
                formatted_parts.append(_format_remedy_dict_html(rem))
                changed = True
            else:
                formatted_parts.append(html.escape(part))
        if not changed:
            return m.group(0)
        joined = "<br/>".join(formatted_parts)
        return f"{open_tag}{joined}</td>"

    doc = re.sub(r"(<li\b[^>]*>)(.*?)</li>", _repl_li, doc, flags=re.DOTALL | re.IGNORECASE)
    doc = re.sub(r"(<td\b[^>]*>)(.*?)</td>", _repl_td, doc, flags=re.DOTALL | re.IGNORECASE)
    return doc


def _extract_body_html(full_html: str, strip_vargas: bool = False) -> str:
    m_st = re.search(r"<style[^>]*>(.*?)</style>", full_html, flags=re.IGNORECASE | re.DOTALL)
    m_bd = re.search(r"<body[^>]*>(.*)</body>", full_html, flags=re.IGNORECASE | re.DOTALL)
    scoped_css = _scope_embedded_css(m_st.group(1)) if m_st else ""
    css = f"<style>{scoped_css}</style>" if scoped_css else ""
    body = m_bd.group(1) if m_bd else full_html
    body = re.sub(r"<script[^>]*>.*?</script>", "", body, flags=re.IGNORECASE | re.DOTALL)
    m_npb = re.search(r"<div[^>]*class=['\"]no-print-bar['\"][^>]*>", body, flags=re.IGNORECASE)
    if m_npb:
        depth = 1
        end_pos = m_npb.end()
        for tok in re.finditer(r"<div\b[^>]*>|</div>", body[m_npb.end():], flags=re.IGNORECASE):
            depth += -1 if tok.group(0).lower().startswith("</div") else 1
            if depth == 0:
                end_pos = m_npb.end() + tok.end()
                break
        body = body[:m_npb.start()] + body[end_pos:]
    body = re.sub(r"<div[^>]*class=['\"]print-footer-brand['\"][^>]*>.*?</div>", "", body, flags=re.IGNORECASE | re.DOTALL)
    body = re.sub(r"<h1>.*?</h1>", "", body, count=1, flags=re.IGNORECASE | re.DOTALL)
    if strip_vargas:
        body = _strip_auto_vargas_block(body)
    body = re.sub(r'((?:href|xlink:href)=["\'])[^"\']*world_map\.png(["\'])', r'\1/static/world_map.png\2', body, flags=re.IGNORECASE)
    return f"<div class='anth-embedded-report'>{css}{body}</div>"


# =============================================================================
# PUBLIC & AUTHENTICATION ROUTES
# =============================================================================

def _serve_html_candidates(candidates: tuple[Path, ...], fallback_html: str):
    for cand in candidates:
        if cand.is_file():
            return FileResponse(
                str(cand),
                media_type="text/html; charset=utf-8",
                headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
            )
    return HTMLResponse(
        content=fallback_html,
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


@app.get("/", response_class=HTMLResponse)
def serve_index(request: Request):
    if _is_auth_required():
        user = _verify_session_token(request.cookies.get(SESSION_COOKIE_NAME))
        if not user:
            return _serve_html_candidates(
                (BASE_DIR / "web_ui" / "landing.html", BASE_DIR / "landing.html"),
                _render_standalone_login_html(),
            )
        if (not user.get("can_astrologer")) or (user.get("mode") == "instant" and user.get("can_instant")):
            return RedirectResponse(url="/instant", status_code=302)
    return _serve_html_candidates(
        (BASE_DIR / "web_ui" / "index.html", BASE_DIR / "index.html"),
        "<h1>Destiny Hints</h1><p>Application interface is unavailable.</p>",
    )


@app.get("/landing", response_class=HTMLResponse)
def serve_landing():
    return _serve_html_candidates(
        (BASE_DIR / "web_ui" / "landing.html", BASE_DIR / "landing.html"),
        _render_standalone_login_html(),
    )


@app.get("/astrologer", response_class=HTMLResponse)
def serve_astrologer(request: Request):
    if _is_auth_required():
        user = _verify_session_token(request.cookies.get(SESSION_COOKIE_NAME))
        if not user:
            return RedirectResponse(url="/?mode=astrologer#signin-box", status_code=302)
        if not user.get("can_astrologer"):
            return RedirectResponse(url="/instant?denied=astrologer", status_code=302)
    return _serve_html_candidates(
        (BASE_DIR / "web_ui" / "index.html", BASE_DIR / "index.html"),
        "<h1>Destiny Hints</h1><p>Application interface is unavailable.</p>",
    )


@app.get("/instant", response_class=HTMLResponse)
def serve_instant_answers(request: Request):
    # ANTH_GUEST_INSTANT_SERVE_V1: allow verified paid ?order=&tok= links ONLY when PAYMENT_GATEWAY_ENABLED=true
    _guest_ok = False
    _q_oid = (request.query_params.get("order") or "").strip()
    _q_tok = (request.query_params.get("tok") or "").strip()
    if _q_oid and _q_tok:
        try:
            import instant_answers_api as _ia_srv
            _guest_ok = bool(_ia_srv.verify_order_access_token_for_id(_q_oid, _q_tok))
        except Exception:
            _guest_ok = False
    if _is_auth_required() and not _guest_ok:
        user = _verify_session_token(request.cookies.get(SESSION_COOKIE_NAME))
        if not user:
            return RedirectResponse(url="/?mode=instant#signin-box", status_code=302)
        if not user.get("can_instant"):
            return RedirectResponse(url="/astrologer?denied=instant", status_code=302)
    return _serve_html_candidates(
        (BASE_DIR / "web_ui" / "instant.html", BASE_DIR / "instant.html"),
        "<h1>Destiny Hints Instant Answers</h1><p>instant.html not found.</p>",
    )


@app.get("/admin", response_class=HTMLResponse)
def serve_admin_portal(request: Request):
    if _is_auth_required():
        user = _verify_session_token(request.cookies.get(SESSION_COOKIE_NAME))
        if not user:
            return RedirectResponse(url="/?mode=astrologer#signin-box", status_code=302)
        if not user.get("is_admin"):
            dest = "/astrologer" if user.get("can_astrologer") else "/instant"
            return RedirectResponse(url=dest, status_code=302)
    return _serve_html_candidates(
        (BASE_DIR / "web_ui" / "admin.html", BASE_DIR / "admin.html"),
        "<h1>Destiny Hints Admin</h1><p>admin.html not found.</p>",
    )


@app.get("/privacy", response_class=HTMLResponse)
def serve_privacy():
    return HTMLResponse(
        """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Privacy Policy — Destiny Hints</title>
  <style>
    body { margin:0; font-family:"Segoe UI",system-ui,sans-serif; background:#f9f3eb; color:#1c1410; line-height:1.6; }
    .wrap { max-width:780px; margin:32px auto; padding:26px 28px; background:#ffffff; border:1px solid #dfcfbc; border-radius:8px; }
    h1 { margin-top:0; color:#7c2d12; }
    h2 { color:#9e4714; font-size:1.08rem; margin-top:22px; }
    a { color:#7c2d12; font-weight:600; }
  </style>
</head>
<body>
  <main class="wrap">
    <h1>Privacy Policy — Destiny Hints (GSPari Labs)</h1>
    <p><strong>Effective Date:</strong> December 2026</p>
    <p>Destiny Hints (operated by GSPari Labs) respects your privacy. This policy explains what information is used when you sign in and generate horoscope, numerology, Panchang, or Vaastu reports.</p>
    <h2>1. Google Sign-In Information</h2>
    <p>When you sign in with Google, we verify your basic account identity (name and verified Gmail address) solely to confirm authorized access, associate your paid orders/subscriptions, and keep your session active. We do not access your Gmail inbox, contacts, Drive, or Calendar.</p>
    <h2>2. Birth &amp; Chart Details</h2>
    <p>Birth date, time, place, questions, and optional notes you enter are used exclusively to calculate your requested charts and generate reports. When AI-assisted narration is used, only anonymized chart findings (never your name, email, birth date, or coordinates) are processed.</p>
    <h2>3. Cookies &amp; Session Storage</h2>
    <p>We use a single essential, secure sign-in session cookie to keep you authenticated while using Destiny Hints. We do not use advertising or third-party tracking cookies.</p>
    <h2>4. Data Sharing &amp; Contact</h2>
    <p>We do not sell or rent your personal details to third parties. Payment processing is handled securely by authorized payment gateways (such as Razorpay); we do not store card or UPI credentials on our servers.</p>
    <p style="margin-top:24px;"><a href="/">&larr; Back to Destiny Hints</a> &middot; <a href="/terms">Terms of Use</a> &middot; <a href="/refund">Refund Policy</a></p>
  </main>
</body>
</html>"""
    )


@app.get("/terms", response_class=HTMLResponse)
def serve_terms():
    return HTMLResponse(
        """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Terms of Use — Destiny Hints</title>
  <style>
    body { margin:0; font-family:"Segoe UI",system-ui,sans-serif; background:#f9f3eb; color:#1c1410; line-height:1.6; }
    .wrap { max-width:780px; margin:32px auto; padding:26px 28px; background:#ffffff; border:1px solid #dfcfbc; border-radius:8px; }
    h1 { margin-top:0; color:#7c2d12; }
    h2 { color:#9e4714; font-size:1.08rem; margin-top:22px; }
    .notice { background:#fffaf3; border:1px solid #dec7ae; border-left:4px solid #9e4714; padding:12px 14px; border-radius:6px; margin:14px 0; }
    a { color:#7c2d12; font-weight:600; }
  </style>
</head>
<body>
  <main class="wrap">
    <h1>Terms of Use — Destiny Hints (GSPari Labs)</h1>
    <p><strong>Acceptance of Terms:</strong> By signing in, accessing, purchasing, or generating any Instant Answers report or using the Astrologer Workspace on Destiny Hints (GSPari Labs), you acknowledge the Disclaimer below and agree to be bound by these Terms of Use, our Privacy Policy, and our Refund Policy.</p>
    <div class="notice">
      <strong>Important Disclaimer:</strong> All responses, scores, and date estimates are interpretive projections derived from traditional astrological belief systems and automated calculations. They are meant solely as a reference and guidance aid for astrologers and learners, and may not reflect exact real-world outcomes. Do not rely on these reports as definitive predictions or as a replacement for qualified professional advice.
    </div>
    <h2>1. Interpretive &amp; Automated Nature of Outputs</h2>
    <p>Reports combine traditional Vedic, BNN, KP, Western, and Numerology calculation software with optional AI-assisted language synthesis. Outputs are highly sensitive to exact birth date, time, and location entered by the user. Destiny Hints / GSPari Labs makes no warranty of accuracy, completeness, or future outcomes.</p>
    <h2>2. No Professional Advice &amp; Limitation of Liability</h2>
    <p>Content provided by Destiny Hints must never be treated as medical, legal, financial, investment, psychological, or relationship counseling advice. You remain solely responsible for your decisions and actions. To the maximum extent permitted by law, GSPari Labs shall not be liable for any direct, indirect, or consequential loss arising from reliance on any report or calculation.</p>
    <h2>3. Authorized Access &amp; Fair Use</h2>
    <p>Accounts and paid subscriptions are personal and non-transferable. Automated scraping, credential sharing, or tampering with locked orders is prohibited.</p>
    <h2>4. Pricing &amp; Refunds</h2>
    <p>Instant Answers reports are billed per selected Dropdown/Custom question or pack, and Astrologer Workspace access is billed per chosen subscription plan. Please review our <a href="/refund">Refund &amp; Cancellation Policy</a> before completing payment.</p>
    <p style="margin-top:24px;"><a href="/">&larr; Back to Destiny Hints</a> &middot; <a href="/privacy">Privacy Policy</a> &middot; <a href="/refund">Refund Policy</a></p>
  </main>
</body>
</html>"""
    )


@app.get("/refund", response_class=HTMLResponse)
def serve_refund():
    return HTMLResponse(
        """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Refund &amp; Cancellation Policy — Destiny Hints</title>
  <style>
    body { margin:0; font-family:"Segoe UI",system-ui,sans-serif; background:#f9f3eb; color:#1c1410; line-height:1.6; }
    .wrap { max-width:780px; margin:32px auto; padding:26px 28px; background:#ffffff; border:1px solid #dfcfbc; border-radius:8px; }
    h1 { margin-top:0; color:#7c2d12; }
    h2 { color:#9e4714; font-size:1.08rem; margin-top:22px; }
    a { color:#7c2d12; font-weight:600; }
  </style>
</head>
<body>
  <main class="wrap">
    <h1>Refund &amp; Cancellation Policy — Destiny Hints (GSPari Labs)</h1>
    <p><strong>Effective Date:</strong> December 2026</p>
    <h2>1. Instant Answers Digital Reports</h2>
    <p>Instant Answers reports are custom-calculated digital deliverables generated immediately upon order confirmation. Because computation and delivery occur instantaneously, completed orders are <strong>non-refundable</strong> once the report has been generated, including for errors in birth date, time, or place entered by the user.</p>
    <h2>2. Failed, Duplicate, or Undelivered Payments</h2>
    <p>If your account is debited due to a technical interruption and no report is generated, or if a duplicate payment occurs for the same order, please contact GSPari Labs support with your Order Reference ID and payment receipt within 7 days. Verified duplicate or undelivered charges are refunded to the original payment method within 5&ndash;7 business days.</p>
    <h2>3. Astrologer Workspace Subscriptions</h2>
    <p>Monthly and annual Astrologer Workspace subscriptions provide immediate access to the full cloud suite. You may cancel future renewals at any time before your next billing date; active billing periods remain accessible until their expiry date and are not prorated or refunded once activated.</p>
    <p style="margin-top:24px;"><a href="/">&larr; Back to Destiny Hints</a> &middot; <a href="/terms">Terms of Use</a> &middot; <a href="/privacy">Privacy Policy</a></p>
  </main>
</body>
</html>"""
    )


@app.get("/favicon.ico")
def serve_favicon():
    for cand in (BASE_DIR / "GS-Logo.ico", BASE_DIR / "web_ui" / "favicon.ico"):
        if cand.is_file():
            return FileResponse(str(cand), media_type="image/x-icon")
    return Response(status_code=204)


@app.get("/api/health")
def api_health():
    return {"status": "ok"}


@app.get("/api/auth/config")
def api_auth_config():
    return {
        "auth_enabled": _is_auth_required(),
        "access_mode": _get_access_mode(),
        "google_client_id": _get_google_client_id(),
    }


@app.get("/api/auth/me")
def api_auth_me(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    enabled = _is_auth_required()
    if not enabled:
        return {
            "auth_enabled": False,
            "authenticated": True,
            "mode": "astrologer",
            "role": "admin",
            "can_astrologer": True,
            "can_instant": True,
            "is_admin": True,
            "allowed_modes": ["instant", "astrologer"],
            "user": None,
        }
    user = _verify_session_token(_extract_session_token(request))
    return {
        "auth_enabled": True,
        "authenticated": bool(user),
        "mode": (user.get("mode", "astrologer") if user else "astrologer"),
        "role": (user.get("role", "none") if user else "none"),
        "can_astrologer": bool(user and user.get("can_astrologer")),
        "can_instant": bool(user and user.get("can_instant")),
        "is_admin": bool(user and user.get("is_admin")),
        "allowed_modes": (user.get("allowed_modes", []) if user else []),
        "plan": (user.get("plan", "") if user else ""),
        "max_charts": (_get_user_chart_limit(user) if "_get_user_chart_limit" in globals() else None),
        "user": user,
    }


# === ANTH_ASTRO_SELFSERVE_WEBAPI_V1 ===
ASTRO_SIGNUP_COOKIE_NAME = "anth_astro_signup"
ASTRO_SIGNUP_MAX_AGE_SECONDS = 1800


def _is_payment_gw_on_for_signup() -> bool:
    return os.environ.get("PAYMENT_GATEWAY_ENABLED", "").strip().lower() in ("1", "true", "yes", "on")


def _sign_astro_signup_token(payload: dict[str, Any]) -> str:
    import base64 as _b64_s
    import hashlib as _hl_s
    import hmac as _hm_s
    body = dict(payload or {})
    body["purpose"] = "astro_checkout"
    raw = json.dumps(body, separators=(",", ":"), sort_keys=True).encode("utf-8")
    enc = _b64_s.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    sig = _hm_s.new(_get_session_secret(), f"astro_checkout:{enc}".encode("utf-8"), _hl_s.sha256).hexdigest()
    return f"{enc}.{sig}"


def _verify_astro_signup_token(token: str | None) -> dict[str, Any] | None:
    import base64 as _b64_s
    import hashlib as _hl_s
    import hmac as _hm_s
    if not token or "." not in token:
        return None
    try:
        enc, sig = token.split(".", 1)
        expected = _hm_s.new(_get_session_secret(), f"astro_checkout:{enc}".encode("utf-8"), _hl_s.sha256).hexdigest()
        if not _hm_s.compare_digest(expected, sig.strip()):
            return None
        pad = "=" * (-len(enc) % 4)
        data = json.loads(_b64_s.urlsafe_b64decode((enc + pad).encode("ascii")).decode("utf-8"))
        if not isinstance(data, dict) or data.get("purpose") != "astro_checkout":
            return None
        if int(data.get("exp") or 0) <= int(time.time()):
            return None
        em = str(data.get("email") or "").strip().lower()
        if not em or "@" not in em:
            return None
        return {
            "email": em,
            "name": str(data.get("name") or "").strip(),
            "picture": str(data.get("picture") or "").strip(),
            "purpose": "astro_checkout",
        }
    except Exception:
        return None


def _set_astro_session_cookie_after_payment(
    request: Request,
    response: Response,
    email: str,
    name: str = "",
    picture: str = "",
) -> str:
    em = str(email or "").strip().lower()
    max_age = _get_session_max_age_seconds()
    user_payload = {
        "email": em,
        "name": str(name or "").strip() or em.split("@")[0],
        "picture": str(picture or "").strip(),
        "mode": "astrologer",
        "exp": int(time.time()) + max_age,
    }
    session_token = _sign_session(user_payload)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session_token,
        max_age=max_age,
        httponly=True,
        secure=_is_https_request(request),
        samesite="lax",
        path="/",
    )
    response.delete_cookie(
        key=ASTRO_SIGNUP_COOKIE_NAME,
        path="/",
        httponly=True,
        secure=_is_https_request(request),
        samesite="lax",
    )
    return session_token


@app.post("/api/auth/astro-signup/clear")
def api_auth_astro_signup_clear(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    response.delete_cookie(
        key=ASTRO_SIGNUP_COOKIE_NAME,
        path="/",
        httponly=True,
        secure=_is_https_request(request),
        samesite="lax",
    )
    return {"ok": True}


@app.post("/api/auth/google")
def api_auth_google(req: GoogleLoginRequest, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    client_id = _get_google_client_id()
    if not client_id:
        raise HTTPException(status_code=503, detail="Sign-in is not configured yet. Please contact the administrator.")
    if google_id_token is None or google_requests is None:
        raise HTTPException(status_code=503, detail="Authentication service is unavailable.")
    try:
        idinfo = google_id_token.verify_oauth2_token(req.credential, google_requests.Request(), client_id)
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired Google sign-in token. Please try again.")
    if not idinfo.get("email_verified"):
        raise HTTPException(status_code=403, detail="Your Google email address must be verified to sign in.")

    email = str(idinfo.get("email", "")).strip().lower()
    display_name = str(idinfo.get("name", "")).strip() or email
    picture = str(idinfo.get("picture", "")).strip()
    login_mode = "instant" if str(req.mode or "").strip().lower() == "instant" else "astrologer"

    # Self-serve Astrologer signup: skip creating junk `pending` rows when live Razorpay is ON
    if login_mode == "astrologer" and _is_payment_gw_on_for_signup():
        if hasattr(subscription_store, "_ensure_loaded"):
            subscription_store._ensure_loaded(force=True)
        pre_acc = subscription_store.resolve_user_access(email)
        if pre_acc.get("status") == "suspended":
            raise HTTPException(status_code=403, detail="This account is currently suspended. Please contact the administrator.")
        if not pre_acc.get("can_astrologer"):
            signup_tok = _sign_astro_signup_token({
                "email": email,
                "name": display_name,
                "picture": picture,
                "exp": int(time.time()) + ASTRO_SIGNUP_MAX_AGE_SECONDS,
            })
            response.set_cookie(
                key=ASTRO_SIGNUP_COOKIE_NAME,
                value=signup_tok,
                max_age=ASTRO_SIGNUP_MAX_AGE_SECONDS,
                httponly=True,
                secure=_is_https_request(request),
                samesite="lax",
                path="/",
            )
            return {
                "authenticated": False,
                "needs_subscription": True,
                "mode": "astrologer",
                "email": email,
                "name": display_name,
                "picture": picture,
                "previous_status": str(pre_acc.get("status") or "unlisted"),
                "previous_role": str(pre_acc.get("role") or "none"),
                "valid_until": str(pre_acc.get("valid_until") or ""),
                "can_instant": bool(pre_acc.get("can_instant")),
                "can_astrologer": False,
                "is_admin": False,
                "user": {"email": email, "name": display_name, "picture": picture},
            }

    allowed, err_msg, acc = subscription_store.evaluate_login_attempt(email, display_name, login_mode)
    if not allowed:
        raise HTTPException(status_code=403, detail=err_msg)

    max_age = _get_session_max_age_seconds()
    user_payload = {
        "email": email,
        "name": display_name,
        "picture": str(idinfo.get("picture", "")).strip(),
        "mode": login_mode,
        "exp": int(time.time()) + max_age,
    }
    session_token = _sign_session(user_payload)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session_token,
        max_age=max_age,
        httponly=True,
        secure=_is_https_request(request),
        samesite="lax",
        path="/",
    )
    return {
        "authenticated": True,
        "access_token": session_token,
        "mode": login_mode,
        "role": acc["role"],
        "can_astrologer": acc["can_astrologer"],
        "can_instant": acc["can_instant"],
        "is_admin": acc["is_admin"],
        "redirect": "/instant" if login_mode == "instant" else "/",
        "user": {
            "email": user_payload["email"],
            "name": user_payload["name"],
            "picture": user_payload["picture"],
            "mode": login_mode,
            "role": acc["role"],
        },
    }


@app.post("/api/auth/logout")
def api_auth_logout(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        secure=_is_https_request(request),
        samesite="lax",
    )
    return {"ok": True}


@app.post("/api/auth/mode")
def api_auth_switch_mode(
    req: WorkspaceModeRequest,
    request: Request,
    response: Response,
    user: dict[str, Any] | None = Depends(_require_any_authenticated_user),
):
    response.headers["Cache-Control"] = "no-store"
    target_mode = "instant" if str(req.mode or "").strip().lower() == "instant" else "astrologer"
    new_token = ""
    if user is not None:
        if target_mode == "astrologer" and not user.get("can_astrologer"):
            raise HTTPException(status_code=403, detail="Your subscription does not include Astrologer Workspace access.")
        if target_mode == "instant" and not user.get("can_instant"):
            raise HTTPException(status_code=403, detail="Your subscription does not include Instant Answers access.")
        max_age = _get_session_max_age_seconds()
        updated = {
            "email": user["email"],
            "name": user["name"],
            "picture": user.get("picture", ""),
            "mode": target_mode,
            "exp": int(time.time()) + max_age,
        }
        new_token = _sign_session(updated)
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=new_token,
            max_age=max_age,
            httponly=True,
            secure=_is_https_request(request),
            samesite="lax",
            path="/",
        )
    return {
        "ok": True,
        "access_token": new_token,
        "mode": target_mode,
        "redirect": "/instant" if target_mode == "instant" else "/",
    }


# =============================================================================
# PLACES SEARCH & CORE CHART ROUTES
# =============================================================================

_BUILTIN_CITIES = [
    ("Guntur", "Andhra Pradesh", "India", 16.3067, 80.4365, 5.5),
    ("Gurazala", "Andhra Pradesh", "India", 16.5542, 79.6400, 5.5),
    ("Vijayawada", "Andhra Pradesh", "India", 16.5062, 80.6480, 5.5),
    ("Visakhapatnam", "Andhra Pradesh", "India", 17.6868, 83.2185, 5.5),
    ("Tirupati", "Andhra Pradesh", "India", 13.6288, 79.4192, 5.5),
    ("Rajahmundry", "Andhra Pradesh", "India", 17.0005, 81.8040, 5.5),
    ("Kakinada", "Andhra Pradesh", "India", 16.9891, 82.2475, 5.5),
    ("Nellore", "Andhra Pradesh", "India", 14.4426, 79.9865, 5.5),
    ("Kurnool", "Andhra Pradesh", "India", 15.8281, 78.0373, 5.5),
    ("Kadapa", "Andhra Pradesh", "India", 14.4673, 78.8242, 5.5),
    ("Anantapur", "Andhra Pradesh", "India", 14.6819, 77.6006, 5.5),
    ("Ongole", "Andhra Pradesh", "India", 15.5057, 80.0499, 5.5),
    ("Eluru", "Andhra Pradesh", "India", 16.7107, 81.0952, 5.5),
    ("Tenali", "Andhra Pradesh", "India", 16.2428, 80.6400, 5.5),
    ("Narasaraopet", "Andhra Pradesh", "India", 16.2349, 80.0490, 5.5),
    ("Machilipatnam", "Andhra Pradesh", "India", 16.1875, 81.1389, 5.5),
    ("Hyderabad", "Telangana", "India", 17.3850, 78.4867, 5.5),
    ("Warangal", "Telangana", "India", 17.9689, 79.5941, 5.5),
    ("Nizamabad", "Telangana", "India", 18.6725, 78.0941, 5.5),
    ("Karimnagar", "Telangana", "India", 18.4386, 79.1288, 5.5),
    ("Khammam", "Telangana", "India", 17.2473, 80.1514, 5.5),
    ("Chennai", "Tamil Nadu", "India", 13.0827, 80.2707, 5.5),
    ("Coimbatore", "Tamil Nadu", "India", 11.0168, 76.9558, 5.5),
    ("Madurai", "Tamil Nadu", "India", 9.9252, 78.1198, 5.5),
    ("Bengaluru", "Karnataka", "India", 12.9716, 77.5946, 5.5),
    ("Mysuru", "Karnataka", "India", 12.2958, 76.6394, 5.5),
    ("Mangaluru", "Karnataka", "India", 12.9141, 74.8560, 5.5),
    ("Kochi", "Kerala", "India", 9.9312, 76.2673, 5.5),
    ("Thiruvananthapuram", "Kerala", "India", 8.5241, 76.9366, 5.5),
    ("Mumbai", "Maharashtra", "India", 19.0760, 72.8777, 5.5),
    ("Pune", "Maharashtra", "India", 18.5204, 73.8567, 5.5),
    ("Nagpur", "Maharashtra", "India", 21.1458, 79.0882, 5.5),
    ("New Delhi", "Delhi", "India", 28.6139, 77.2090, 5.5),
    ("Kolkata", "West Bengal", "India", 22.5726, 88.3639, 5.5),
    ("Ahmedabad", "Gujarat", "India", 23.0225, 72.5714, 5.5),
    ("Surat", "Gujarat", "India", 21.1702, 72.8311, 5.5),
    ("Jaipur", "Rajasthan", "India", 26.9124, 75.7873, 5.5),
    ("Lucknow", "Uttar Pradesh", "India", 26.8467, 80.9462, 5.5),
    ("Varanasi", "Uttar Pradesh", "India", 25.3176, 82.9739, 5.5),
    ("Bhopal", "Madhya Pradesh", "India", 23.2599, 77.4126, 5.5),
    ("Ujjain", "Madhya Pradesh", "India", 23.1765, 75.7885, 5.5),
    ("Indore", "Madhya Pradesh", "India", 22.7196, 75.8577, 5.5),
    ("Patna", "Bihar", "India", 25.5941, 85.1376, 5.5),
    ("Bhubaneswar", "Odisha", "India", 20.2961, 85.8245, 5.5),
    ("Chandigarh", "Chandigarh", "India", 30.7333, 76.7794, 5.5),
    ("Guwahati", "Assam", "India", 26.1445, 91.7362, 5.5),
    ("New York", "New York", "United States", 40.7128, -74.0060, -5.0),
    ("Los Angeles", "California", "United States", 34.0522, -118.2437, -8.0),
    ("Chicago", "Illinois", "United States", 41.8781, -87.6298, -6.0),
    ("Houston", "Texas", "United States", 29.7604, -95.3698, -6.0),
    ("Dallas", "Texas", "United States", 32.7767, -96.7970, -6.0),
    ("San Francisco", "California", "United States", 37.7749, -122.4194, -8.0),
    ("Seattle", "Washington", "United States", 47.6062, -122.3321, -8.0),
    ("London", "England", "United Kingdom", 51.5074, -0.1278, 0.0),
    ("Toronto", "Ontario", "Canada", 43.6532, -79.3832, -5.0),
    ("Sydney", "New South Wales", "Australia", -33.8688, 151.2093, 10.0),
    ("Melbourne", "Victoria", "Australia", -37.8136, 144.9631, 10.0),
    ("Dubai", "Dubai", "United Arab Emirates", 25.2048, 55.2708, 4.0),
    ("Singapore", "Singapore", "Singapore", 1.3521, 103.8198, 8.0),
    ("Tokyo", "Tokyo", "Japan", 35.6762, 139.6503, 9.0),
    ("Berlin", "Berlin", "Germany", 52.5200, 13.4050, 1.0),
    ("Paris", "Ile-de-France", "France", 48.8566, 2.3522, 1.0),
]


def _iana_to_tz_hours(tz_name: str | None, lon_fallback: float = 0.0) -> float:
    if tz_name:
        try:
            import datetime as _dt
            from zoneinfo import ZoneInfo
            zi = ZoneInfo(str(tz_name).strip())
            ref_dt = _dt.datetime(2025, 1, 15, 12, 0, tzinfo=zi)
            off = ref_dt.utcoffset()
            if off is not None:
                return round(off.total_seconds() / 3600.0, 2)
        except Exception:
            pass
    return round(round((float(lon_fallback) / 15.0) * 2.0) / 2.0, 2)


def _search_open_meteo_places(query: str, limit: int = 15) -> list[dict[str, Any]]:
    import urllib.parse
    import urllib.request
    url = (
        "https://geocoding-api.open-meteo.com/v1/search?"
        + urllib.parse.urlencode({"name": query, "count": limit, "language": "en", "format": "json"})
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Antharyaami-Web/1.2"})
    with urllib.request.urlopen(req, timeout=5.0) as resp:
        payload = json.loads(resp.read().decode("utf-8", errors="ignore"))
    out = []
    for item in payload.get("results") or []:
        try:
            lat = float(item.get("latitude", 0.0))
            lon = float(item.get("longitude", 0.0))
        except (TypeError, ValueError):
            continue
        out.append({
            "place": str(item.get("name") or "").strip(),
            "state": str(item.get("admin1") or "").strip(),
            "country": str(item.get("country") or "").strip(),
            "latitude": round(lat, 4),
            "longitude": round(lon, 4),
            "tz_hours": _iana_to_tz_hours(item.get("timezone"), lon),
            "source": "online",
        })
    return out


@app.get("/api/places/search")
def api_places_search(
    q: str = Query(..., min_length=2),
):
    q_clean = q.strip()
    ql = q_clean.lower()
    results: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    def _add_rec(place: str, state: str, country: str, lat: float, lon: float, tz_val: float | None):
        k = (place.lower(), country.lower())
        if not place or k in seen:
            return
        seen.add(k)
        results.append({
            "place": place,
            "state": state,
            "country": country,
            "latitude": round(float(lat), 4),
            "longitude": round(float(lon), 4),
            "tz_hours": tz_val if tz_val is not None else _iana_to_tz_hours(None, lon),
        })

    for csv_cand in (BASE_DIR / "places_reference.csv", BASE_DIR / "data" / "places_reference.csv"):
        if not csv_cand.is_file():
            continue
        with csv_cand.open("r", encoding="utf-8-sig", errors="ignore", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                place = (row.get("place") or row.get("name") or row.get("city") or "").strip()
                country = (row.get("country") or "").strip()
                state = (row.get("state") or row.get("admin1") or "").strip()
                if ql in f"{place} {state} {country}".lower():
                    try:
                        lat = float(row.get("latitude") or row.get("latitude_north") or row.get("lat") or 0.0)
                        lon = float(row.get("longitude") or row.get("longitude_east") or row.get("lon") or 0.0)
                    except ValueError:
                        continue
                    tz_raw = (
                        row.get("tz_hours") or row.get("timezone_hours_east")
                        or row.get("timezone_offset") or row.get("utc_offset")
                    )
                    tz_val = None
                    if tz_raw not in (None, ""):
                        try:
                            tz_val = float(tz_raw)
                        except ValueError:
                            tz_val = None
                    _add_rec(place, state, country, lat, lon, tz_val)
                    if len(results) >= 20:
                        break
        if results:
            break

    if len(results) < 10:
        for pl, st, co, la, lo, tz_h in _BUILTIN_CITIES:
            if ql in f"{pl} {st} {co}".lower():
                _add_rec(pl, st, co, la, lo, tz_h)

    if len(results) < 10:
        try:
            for item in _search_open_meteo_places(q_clean, limit=15):
                _add_rec(
                    item["place"], item["state"], item["country"],
                    item["latitude"], item["longitude"], item["tz_hours"],
                )
        except Exception:
            pass

    return {"results": results[:20]}


@app.post("/api/chart/compute")
def api_chart_compute(
    req: ChartRequest,
    _user: dict[str, Any] | None = Depends(_require_authenticated_user),
):
    try:
        jhd = _build_jhd(req.birth)
        chart = _compute_enriched(jhd, req.prefs)
        out = _render_basic_payload(chart, req.prefs)
        b_dict = {
            "name": jhd.name,
            "date": f"{jhd.year:04d}-{jhd.month:02d}-{jhd.day:02d}",
            "time": f"{jhd.hour:02d}:{jhd.minute:02d}:{int(jhd.second):02d}",
            "place": jhd.place,
            "country": jhd.country,
            "lat": round(float(jhd.lat_deg), 4),
            "lon": round(float(jhd.lon_deg), 4),
            "tz_hours": float(jhd.tz_hours),
            "gender": getattr(jhd, "gender", req.birth.gender or "Male"),
        }
        inc_notes = str((req.module_options or {}).get("notes") or getattr(req.birth, "notes", "") or "")
        saved = _auto_save_user_chart(
            _user,
            b_dict,
            notes=inc_notes,
            source_type="computed",
            overwrite_notes=bool(inc_notes.strip()),
        )
        if saved:
            out["saved_chart_key"] = saved.get("key", "")
            out["saved_chart"] = saved
            out["notes"] = saved.get("notes", "")
        return out
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/chart/upload-jhd")
async def api_upload_jhd(
    file: UploadFile = File(...),
    notes_file: UploadFile | None = File(None),
    notes: str = Form(""),
    prefs: str = Form("{}"),
    _user: dict[str, Any] | None = Depends(_require_any_authenticated_user),
):
    try:
        prefs_obj = PrefsInput(**(json.loads(prefs) if prefs else {}))
        raw = await file.read()
        jhd_fn = Path(file.filename or "UploadedChart.jhd").name
        txt_fn = ""
        notes_text = str(notes or "")
        if notes_file is not None and (notes_file.filename or "").strip():
            txt_fn = Path(notes_file.filename).name
            txt_bytes = await notes_file.read()
            notes_text = _decode_notes_bytes(txt_bytes)

        with tempfile.NamedTemporaryFile(suffix=".jhd", delete=False) as tmp:
            tmp.write(raw)
            tmp_path = Path(tmp.name)
        try:
            jhd = astro_engine.parse_jhd_file(tmp_path)
            if not jhd.name or jhd.name == tmp_path.stem:
                jhd.name = Path(jhd_fn).stem
            chart = _compute_enriched(jhd, prefs_obj)
        finally:
            tmp_path.unlink(missing_ok=True)

        out = _render_basic_payload(chart, prefs_obj)
        birth_dict = {
            "name": jhd.name,
            "date": f"{jhd.year:04d}-{jhd.month:02d}-{jhd.day:02d}",
            "time": f"{jhd.hour:02d}:{jhd.minute:02d}:{int(jhd.second):02d}",
            "place": jhd.place,
            "country": jhd.country,
            "lat": round(float(jhd.lat_deg), 4),
            "lon": round(float(jhd.lon_deg), 4),
            "tz_hours": float(jhd.tz_hours),
            "gender": getattr(jhd, "gender", "Male"),
        }
        out["birth"] = birth_dict
        saved = _auto_save_user_chart(
            _user,
            birth_dict,
            notes=notes_text,
            jhd_filename=jhd_fn,
            txt_filename=txt_fn,
            jhd_raw_bytes=raw,
            source_type="jhd_upload",
            overwrite_notes=bool(txt_fn or notes_text.strip()),
        )
        if saved:
            out["saved_chart_key"] = saved.get("key", "")
            out["saved_chart"] = saved
            out["notes"] = saved.get("notes", "")
            out["jhd_filename"] = saved.get("jhd_filename", jhd_fn)
            out["txt_filename"] = saved.get("txt_filename", txt_fn)
        return out
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Chart parse error: {exc}") from exc


@app.post("/api/chart/upload-batch")
async def api_upload_batch_jhd_txt(
    files: list[UploadFile] = File(...),
    prefs: str = Form("{}"),
    _user: dict[str, Any] | None = Depends(_require_any_authenticated_user),
):
    # Upload one or more .jhd charts paired with matching .txt notes files into the user's CSV.
    try:
        prefs_obj = PrefsInput(**(json.loads(prefs) if prefs else {}))
        jhd_items: list[tuple[str, str, bytes]] = []
        txt_by_stem: dict[str, tuple[str, str]] = {}

        for uf in files:
            fname = Path(uf.filename or "").name
            ext = Path(fname).suffix.lower()
            stem = Path(fname).stem.strip().lower()
            raw = await uf.read()
            if ext == ".jhd":
                jhd_items.append((fname, stem, raw))
            elif ext == ".txt":
                txt_by_stem[stem] = (fname, _decode_notes_bytes(raw))

        uploaded: list[dict[str, Any]] = []
        errors: list[str] = []
        active_chart_payload: dict[str, Any] | None = None
        paired_txt_stems: set[str] = set()

        for fname, stem, raw in jhd_items:
            with tempfile.NamedTemporaryFile(suffix=".jhd", delete=False) as tmp:
                tmp.write(raw)
                tmp_path = Path(tmp.name)
            try:
                jhd = astro_engine.parse_jhd_file(tmp_path)
                if not jhd.name or jhd.name == tmp_path.stem:
                    jhd.name = Path(fname).stem
                birth_dict = {
                    "name": jhd.name,
                    "date": f"{jhd.year:04d}-{jhd.month:02d}-{jhd.day:02d}",
                    "time": f"{jhd.hour:02d}:{jhd.minute:02d}:{int(jhd.second):02d}",
                    "place": jhd.place,
                    "country": jhd.country,
                    "lat": round(float(jhd.lat_deg), 4),
                    "lon": round(float(jhd.lon_deg), 4),
                    "tz_hours": float(jhd.tz_hours),
                    "gender": getattr(jhd, "gender", "Male"),
                }
                txt_pair = txt_by_stem.get(stem) or txt_by_stem.get(jhd.name.strip().lower())
                txt_fn = txt_pair[0] if txt_pair else ""
                notes_txt = txt_pair[1] if txt_pair else ""
                if txt_pair:
                    paired_txt_stems.add(stem)
                    paired_txt_stems.add(jhd.name.strip().lower())

                saved = _auto_save_user_chart(
                    _user,
                    birth_dict,
                    notes=notes_txt,
                    jhd_filename=fname,
                    txt_filename=txt_fn,
                    jhd_raw_bytes=raw,
                    source_type="jhd_upload",
                    overwrite_notes=bool(txt_fn),
                )
                if saved:
                    uploaded.append(saved)

                if active_chart_payload is None:
                    chart = _compute_enriched(jhd, prefs_obj)
                    active_chart_payload = _render_basic_payload(chart, prefs_obj)
                    active_chart_payload["birth"] = birth_dict
                    if saved:
                        active_chart_payload["saved_chart_key"] = saved.get("key", "")
                        active_chart_payload["saved_chart"] = saved
                        active_chart_payload["notes"] = saved.get("notes", "")
            except Exception as exc:
                errors.append(f"{fname}: {exc}")
            finally:
                tmp_path.unlink(missing_ok=True)

        notes_only_updated = 0
        email = str((_user or {}).get("email") or "public").strip().lower()
        if _csv_store is not None and txt_by_stem:
            existing_charts = _csv_store.load_saved_charts_csv(DATA_DIR, email)
            for stem, (tfn, tcontent) in txt_by_stem.items():
                if stem in paired_txt_stems:
                    continue
                for ec in existing_charts:
                    ec_stem = Path(ec.get("jhd_filename") or "").stem.strip().lower()
                    ec_name = str(ec.get("name") or "").strip().lower()
                    if stem and (stem == ec_stem or stem == ec_name):
                        _csv_store.update_saved_chart_notes_csv(DATA_DIR, email, ec["key"], tcontent, txt_filename=tfn)
                        notes_only_updated += 1
                        break

        return {
            "ok": True,
            "uploaded_count": len(uploaded),
            "notes_only_updated": notes_only_updated,
            "uploaded": uploaded,
            "errors": errors,
            "active_chart": active_chart_payload,
            "charts": _load_user_charts(_user),
        }
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Batch upload error: {exc}") from exc


@app.post("/api/module/{module_key}")
def api_module(
    module_key: str,
    req: ChartRequest,
    _user: dict[str, Any] | None = Depends(_require_authenticated_user),
):
    try:
        jhd = _build_jhd(req.birth)
        chart = _compute_enriched(jhd, req.prefs)
        lang = req.prefs.language or "English"
        style = req.prefs.chart_style or "South Indian"
        mopts = req.module_options or {}

        base_opts: dict[str, Any] = {
            **{k: False for k in _ALL_DEFAULT_ON_INC_KEYS},
            "client_name": jhd.name,
            "vargas": [],
            "language": lang,
            "chart_style": style,
            "bnn_gender": req.birth.gender or "Male",
            "kp_strong_only": bool(mopts.get("kp_strong_only", True)),
            "west_house_system": mopts.get("west_house_system", "Placidus"),
            "panchang_muhurta_event": mopts.get("panchang_muhurta_event", "Vivaha (Marriage / Wedding)"),
        }

        if module_key == "biography":
            import life_timeline_report as ltr
            voice = "third" if "3rd" in str(mopts.get("bio_voice", "")) else "second"
            show_fn = "Astrologer" in str(mopts.get("bio_style", ""))
            bio_html = ltr.render_chronological_life_report_print_html(
                chart,
                options={"voice": voice, "show_footnotes": show_fn},
                lang=lang,
            )
            return {"title": "Astrological Life Biography", "html": bio_html}

        if module_key == "other_analysis":
            import other_analysis_suite as oas
            oa_html = oas.load_submodule("other_analysis_print_html")
            if hasattr(oa_html, "render_other_analysis_summary_html"):
                res_html = oa_html.render_other_analysis_summary_html(chart, lang=lang)
            else:
                res_html = "<p>Other Analysis summary is ready.</p>"
            return {"title": "32 Conditional Dasha Systems", "html": res_html}

        module_flags: dict[str, tuple[str, dict[str, bool]]] = {
            "bnn": ("Bhrigu Nandi Nadi (BNN 1\u20136)", {
                "inc_bnn_positions": True, "inc_bnn_yogas_audit": True, "inc_bnn_linkages": True,
                "inc_bnn_life_domains": True, "inc_bnn_gochar": True, "inc_bnn_progressions": True,
            }),
            "vedic": ("Vedic Predictions, Yogas, Doshas & Strengths", {
                "inc_general_predictions": True, "inc_bphs_yogas": True, "inc_research_yogas": True,
                "inc_vedic_dosha_remedies": True, "inc_arudha": True, "inc_dasha_5level": True,
                "inc_shadbala": True, "inc_ashtakavarga_interp": True,
            }),
            "kp": ("KP System (Placidus Cusps, Significators & DBAS)", {
                "inc_kp_charts_profile": True, "inc_kp_planets_cusps": True, "inc_kp_significators_rp": True,
                "inc_kp_dasa": True, "inc_kp_events_scan": True, "inc_kp_cusp_rulings": True,
                "inc_kp_planet_strong": True, "inc_kp_running_dba": True,
            }),
            "western": ("Western Astrology & Astrocartography", {
                "inc_west_natal": True, "inc_west_cusps_temp": True, "inc_west_aspects": True,
                "inc_west_progressions": True, "inc_west_acg": True,
            }),
            "numerology": ("Numerology (Vedic, Chaldean, Lo Shu & Pythagorean)", {
                "inc_num_profile": True, "inc_num_loshu": True,
                "inc_num_pythagorean": True, "inc_num_timing": True,
            }),
            "panchang": ("Panchang & Automated Muhurta", {
                "inc_panchang_daily": True, "inc_panchang_monthly_cal": True, "inc_panchang_muhurta": True,
            }),
        }
        if module_key not in module_flags:
            raise HTTPException(status_code=404, detail=f"Unknown section: {module_key}")

        title, flags = module_flags[module_key]
        opts = {**base_opts, **flags}
        with _COMPUTE_LOCK:
            full_html = print_manager.generate_printable_html_document(chart, opts, auto_trigger_print=False)
        full_html = _clean_raw_remedy_dicts_in_html(full_html)
        return {"title": title, "html": _extract_body_html(full_html, strip_vargas=True)}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Calculation error: {exc}") from exc


def _is_embedded_fragment_request(raw_opts: dict[str, Any]) -> bool:
    if raw_opts.get("_single_view"):
        return True
    if (
        raw_opts.get("inc_cover_page") is False
        and raw_opts.get("inc_toc_page") is False
        and raw_opts.get("inc_basic") is False
        and len([k for k in raw_opts if k.startswith("inc_")]) <= 12
    ):
        return True
    return False


def _build_report_options(jhd: astro_engine.JHDData, req: ChartRequest) -> dict[str, Any]:
    raw = dict(req.print_options or {})
    is_frag = _is_embedded_fragment_request(raw)
    opts = dict(raw)
    opts.pop("_single_view", None)
    opts.setdefault("client_name", jhd.name)
    opts.setdefault("language", req.prefs.language or "English")
    opts.setdefault("chart_style", req.prefs.chart_style or "South Indian")
    opts.setdefault("bnn_gender", req.birth.gender or "Male")
    _s_cfg = _anth_settings_load_all()
    if _s_cfg.get("print_color_theme"):
        opts.setdefault("color_theme", _s_cfg["print_color_theme"])
    if _s_cfg.get("print_font_color"):
        opts.setdefault("font_color", _s_cfg["print_font_color"])
    if _s_cfg.get("print_font_family"):
        opts.setdefault("font_family", _s_cfg["print_font_family"])
    if _s_cfg.get("print_font_size"):
        opts.setdefault("font_size", _s_cfg["print_font_size"])
    if isinstance(_s_cfg.get("cover_page"), dict):
        opts.setdefault("cover_settings", dict(_s_cfg["cover_page"]))
    opts.pop("_exact_date_done", None)

    for k in _ALL_DEFAULT_ON_INC_KEYS:
        opts[k] = bool(opts.get(k, False))

    req_vargas = opts.get("vargas")
    if req_vargas is None:
        opts["vargas"] = [] if is_frag else ["D1", "D9"]
    opts["_strip_vargas_if_empty"] = (len(opts.get("vargas") or []) == 0)
    opts["_is_fragment_view"] = is_frag
    return opts


@app.post("/api/report/html")
def api_report_html(
    req: ChartRequest,
    _user: dict[str, Any] | None = Depends(_require_authenticated_user),
):
    try:
        birth_obj = req.birth
        raw_po = dict(req.print_options or {})
        if any(raw_po.get(k) for k in ("inc_panchang_daily", "inc_panchang_monthly_cal", "inc_panchang_muhurta")):
            if raw_po.get("panchang_date") and not raw_po.get("transit_date"):
                raw_po["transit_date"] = str(raw_po["panchang_date"])
            if raw_po.get("panchang_lat") is not None and raw_po.get("panchang_lon") is not None:
                birth_obj = birth_obj.model_copy(update={
                    "place": str(raw_po.get("panchang_city") or birth_obj.place),
                    "lat": float(raw_po["panchang_lat"]),
                    "lon": float(raw_po["panchang_lon"]),
                    "tz_hours": float(raw_po.get("panchang_tz", birth_obj.tz_hours)),
                })
                req = req.model_copy(update={"print_options": raw_po})

        jhd = _build_jhd(birth_obj)
        chart = _compute_enriched(jhd, req.prefs)
        opts = _build_report_options(jhd, req)
        # ANTH_E2E_HTML_PAPER_V1
        _po_sz_h = dict(req.print_options or {})
        _eff_sz_h = str(_po_sz_h.get('page_size') or _po_sz_h.get('paper_size') or getattr(req, 'page_size', '') or 'A4').strip() or 'A4'
        _eff_ori_h = str(_po_sz_h.get('page_orientation') or _po_sz_h.get('orientation') or getattr(req, 'page_orientation', '') or 'Portrait').strip() or 'Portrait'
        opts['page_size'] = _eff_sz_h
        opts['page_orientation'] = 'Landscape' if _eff_ori_h.lower() == 'landscape' else 'Portrait'
        strip_v = bool(opts.pop("_strip_vargas_if_empty", False))
        is_frag = bool(opts.pop("_is_fragment_view", False))
        with _COMPUTE_LOCK:
            doc = print_manager.generate_printable_html_document(chart, opts, auto_trigger_print=False)
        doc = _clean_raw_remedy_dicts_in_html(doc)

        extra_web_rules_html = _render_web_research_rules_html(
            chart,
            want_yogas=bool(opts.get("inc_research_yogas")),
            want_remedies=bool(opts.get("inc_research_remedies")),
        )
        if extra_web_rules_html:
            if "</body>" in doc:
                doc = doc.replace("</body>", extra_web_rules_html + "</body>", 1)
            else:
                doc = doc + extra_web_rules_html

        if is_frag:
            return {"html": _extract_body_html(doc, strip_vargas=strip_v)}
        if strip_v:
            doc = _strip_auto_vargas_block(doc)
        return {"html": doc}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Report preview error: {exc}") from exc


@app.post("/api/report/pdf")
def api_report_pdf(
    req: ChartRequest,
    _user: dict[str, Any] | None = Depends(_require_authenticated_user),
):
    try:
        jhd = _build_jhd(req.birth)
        chart = _compute_enriched(jhd, req.prefs)
        opts = _build_report_options(jhd, req)
        # ANTH_E2E_PDF_PAPER_V1
        _po_sz_p = dict(req.print_options or {})
        _eff_sz_p = str(_po_sz_p.get('page_size') or _po_sz_p.get('paper_size') or getattr(req, 'page_size', '') or 'A4').strip() or 'A4'
        _eff_ori_p = str(_po_sz_p.get('page_orientation') or _po_sz_p.get('orientation') or getattr(req, 'page_orientation', '') or 'Portrait').strip() or 'Portrait'
        opts['page_size'] = _eff_sz_p
        opts['page_orientation'] = 'Landscape' if _eff_ori_p.lower() == 'landscape' else 'Portrait'
        if hasattr(print_manager, '_anth_pm_set_global_prefs'):
            print_manager._anth_pm_set_global_prefs(opts['page_size'], opts['page_orientation'])
        opts.pop("_strip_vargas_if_empty", None)
        opts.pop("_is_fragment_view", None)
        tmp_pdf = Path(tempfile.gettempdir()) / f"anth_web_{uuid.uuid4().hex[:10]}.pdf"
        try:
            extra_web_rules_html = _render_web_research_rules_html(
                chart,
                want_yogas=bool(opts.get("inc_research_yogas")),
                want_remedies=bool(opts.get("inc_research_remedies")),
            )
            with _COMPUTE_LOCK:
                _orig_gen_html = print_manager.generate_printable_html_document

                def _patched_gen_html(_c, _o, *args, **kwargs):
                    _doc = _clean_raw_remedy_dicts_in_html(_orig_gen_html(_c, _o, *args, **kwargs))
                    if extra_web_rules_html:
                        if "</body>" in _doc:
                            return _doc.replace("</body>", extra_web_rules_html + "</body>", 1)
                        return _doc + extra_web_rules_html
                    return _doc

                print_manager.generate_printable_html_document = _patched_gen_html
                try:
                    out_path = print_manager.generate_horoscope_pdf_file(chart, opts, output_pdf_path=tmp_pdf)
                finally:
                    print_manager.generate_printable_html_document = _orig_gen_html
            pdf_bytes = Path(out_path).read_bytes()
            # ANTH_E2E_PDF_FINALIZE_V1
            if '_anth_finalize_pdf_bytes' in globals():
                pdf_bytes = _anth_finalize_pdf_bytes(pdf_bytes, page_size=opts['page_size'], page_orientation=opts['page_orientation'])
        finally:
            tmp_pdf.unlink(missing_ok=True)
        safe = re.sub(r"[^\w\-]+", "_", jhd.name).strip("_") or "Horoscope"
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{safe}_Destiny_Hints_Report.pdf"'},
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"PDF generation error: {exc}") from exc


# =============================================================================
# SUITE ENDPOINTS (MATCHMAKING, PLANETARY RANGE, GLOBAL KOORMA/SBC/CD)
# =============================================================================

class MatchmakingRequest(BaseModel):
    boy: BirthInput
    girl: BirthInput
    prefs: PrefsInput = Field(default_factory=PrefsInput)


class PlanetaryRule(BaseModel):
    planet: str
    rashi: str
    deg_from: float = 0.0
    deg_to: float = 30.0


class PlanetaryRangeRequest(BaseModel):
    start_year: int = 2020
    end_year: int = 2030
    buffer_deg: float = 0.0
    rules: list[PlanetaryRule] = Field(default_factory=list)
    prefs: PrefsInput = Field(default_factory=PrefsInput)


class GlobalRequest(BaseModel):
    birth: BirthInput
    prefs: PrefsInput = Field(default_factory=PrefsInput)
    source: str = "Transit"
    transit_dt: str = ""
    center_label: str = "India - Ujjain"
    center_lat: float = 23.1765
    center_lon: float = 75.7885


@app.post("/api/matchmaking/compute")
def api_matchmaking_compute(
    req: MatchmakingRequest,
    _user: dict[str, Any] | None = Depends(_require_authenticated_user),
):
    try:
        import matchmaking as mm
        jhd_b = _build_jhd(req.boy)
        jhd_g = _build_jhd(req.girl)
        c_b = _compute_enriched(jhd_b, req.prefs)
        c_g = _compute_enriched(jhd_g, req.prefs)
        p1 = mm.build_match_profile(c_b, f"{jhd_b.name}.jhd")
        p2 = mm.build_match_profile(c_g, f"{jhd_g.name}.jhd")
        grid, final_score, assessment = mm.compute_comprehensive_match(p1, p2)
        rows = [
            {"category": cat, "parameter": param, "score": str(sc), "interpretation": str(interp)}
            for cat, param, sc, interp in grid
        ]
        return {
            "boy_name": jhd_b.name,
            "girl_name": jhd_g.name,
            "final_score": round(float(final_score), 1),
            "assessment": assessment,
            "rows": rows,
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Matchmaking error: {exc}") from exc


# === PLANETARY_POSITIONS_DESKTOP_PARITY_V1_START ===
class PlanetaryPreviewRequest(BaseModel):
    date: str = Field(..., description="YYYY-MM-DD (UTC)")
    time_utc: str = "00:00"
    prefs: PrefsInput = Field(default_factory=PrefsInput)


@app.post("/api/planetary/search")
def api_planetary_search(
    req: PlanetaryRangeRequest,
    _user: dict[str, Any] | None = Depends(_require_authenticated_user),
):
    try:
        if not req.rules:
            return {"matches": []}
        y1 = max(1550, min(2650, int(req.start_year)))
        y2 = max(y1, min(y1 + 60, int(req.end_year)))
        buf = max(0.0, min(15.0, float(req.buffer_deg)))
        rashi_names = [
            "aries", "taurus", "gemini", "cancer", "leo", "virgo",
            "libra", "scorpio", "sagittarius", "capricorn", "aquarius", "pisces",
        ]
        node_pid = skyfield_ephem.TRUE_NODE if "True" in req.prefs.node_mode else skyfield_ephem.MEAN_NODE
        pid_map = {
            "sun": skyfield_ephem.SUN, "moon": skyfield_ephem.MOON,
            "mercury": skyfield_ephem.MERCURY, "venus": skyfield_ephem.VENUS,
            "mars": skyfield_ephem.MARS, "jupiter": skyfield_ephem.JUPITER,
            "saturn": skyfield_ephem.SATURN,
            "rahu": node_pid, "ketu": node_pid,
        }
        parsed_rules = []
        for r in req.rules:
            pkey = r.planet.split("(")[0].strip().lower()
            rkey = r.rashi.split("(")[0].strip().lower()
            if pkey not in pid_map or rkey not in rashi_names:
                continue
            s_idx = rashi_names.index(rkey)
            d_from = max(0.0, min(30.0, float(r.deg_from)))
            d_to = max(0.0, min(30.0, float(r.deg_to)))
            if d_to < d_from:
                d_from, d_to = d_to, d_from
            lo = (s_idx * 30.0 + d_from - buf) % 360.0
            span = min(360.0, (d_to - d_from) + 2.0 * buf)
            mid = (s_idx * 30.0 + (d_from + d_to) / 2.0) % 360.0
            parsed_rules.append((pkey, r.planet.split("(")[0].strip(), pid_map[pkey], lo, span, mid))
        if not parsed_rules:
            return {"matches": []}

        pkeys_set = {x[0] for x in parsed_rules}
        if "moon" in pkeys_set:
            step_days = 0.5
        elif pkeys_set & {"sun", "mercury", "venus", "mars"}:
            step_days = 1.0
        else:
            step_days = 2.0

        sid_id = astro_engine.AYANAMSHA_OPTIONS.get(req.prefs.ayanamsha, 1)
        flags = skyfield_ephem.FLG_SWIEPH | skyfield_ephem.FLG_SIDEREAL
        jd_cur = skyfield_ephem.julday(y1, 1, 1, 0.0)
        jd_end = skyfield_ephem.julday(y2, 12, 31, 23.99)
        matches: list[dict[str, str]] = []
        best_in_win: tuple[float, float, list[str]] | None = None
        DEG = "\u00b0"

        def _flush_window(win_rec: tuple[float, float, list[str]] | None) -> None:
            if win_rec is None:
                return
            w_dist, w_jd, w_log = win_rec
            yy, mm_i, dd_i, hr_f = skyfield_ephem.revjul(w_jd, skyfield_ephem.GREG_CAL)
            hh_i = int(hr_f)
            mn_i = int(round((hr_f - hh_i) * 60.0))
            if mn_i >= 60:
                mn_i -= 60
                hh_i = (hh_i + 1) % 24
            matches.append({
                "date": f"{int(yy):04d}-{int(mm_i):02d}-{int(dd_i):02d}",
                "time_utc": f"{hh_i:02d}:{mn_i:02d}",
                "max_dist": f"{w_dist:.2f}{DEG}",
                "summary": " | ".join(w_log),
            })

        with _COMPUTE_LOCK:
            skyfield_ephem.set_sid_mode(sid_id)
            while jd_cur <= jd_end and len(matches) < 120:
                ok = True
                max_dist = 0.0
                logged: list[str] = []
                for pkey, plbl, pid, lo, span, mid in parsed_rules:
                    lon = float(skyfield_ephem.calc_ut(jd_cur, pid, flags)[0][0]) % 360.0
                    if pkey == "ketu":
                        lon = (lon + 180.0) % 360.0
                    dist_lo = (lon - lo) % 360.0
                    if dist_lo > span + 1e-6:
                        ok = False
                        break
                    d_mid = abs(((lon - mid + 180.0) % 360.0) - 180.0)
                    if d_mid > max_dist:
                        max_dist = d_mid
                    s_nm = astro_engine.RASHIS[int(lon // 30.0) % 12]
                    logged.append(f"{plbl}: {s_nm[:3]} {lon % 30.0:.2f}{DEG}")
                if ok:
                    if best_in_win is None or max_dist < best_in_win[0]:
                        best_in_win = (max_dist, jd_cur, logged)
                else:
                    if best_in_win is not None:
                        _flush_window(best_in_win)
                        best_in_win = None
                jd_cur += step_days

            if best_in_win is not None and len(matches) < 120:
                _flush_window(best_in_win)

        return {"matches": matches, "count": len(matches)}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Planetary search error: {exc}") from exc


@app.post("/api/planetary/preview")
def api_planetary_preview(
    req: PlanetaryPreviewRequest,
    _user: dict[str, Any] | None = Depends(_require_authenticated_user),
):
    """Read-only UTC chart & 9-planet table preview for Tab 8 (never modifies saved charts)."""
    try:
        m_d = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", str(req.date or ""))
        if not m_d:
            raise ValueError("Invalid date format (expected YYYY-MM-DD).")
        yy, mm_i, dd_i = int(m_d.group(1)), int(m_d.group(2)), int(m_d.group(3))
        m_t = re.search(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", str(req.time_utc or "00:00"))
        hh = max(0, min(23, int(m_t.group(1)))) if m_t else 0
        mn = max(0, min(59, int(m_t.group(2)))) if m_t else 0
        ss = float(m_t.group(3)) if (m_t and m_t.group(3)) else 0.0

        jhd_u = astro_engine.JHDData(
            name=f"{yy:04d}-{mm_i:02d}-{dd_i:02d} {hh:02d}:{mn:02d} UTC",
            month=mm_i, day=dd_i, year=yy,
            hour=hh, minute=mn, second=ss,
            tz_hours=0.0, lon_deg=0.0, lat_deg=51.4769,
            altitude=0.0, place="UTC", country="Greenwich",
            filepath="", gender="Male",
        )
        with _COMPUTE_LOCK:
            _anth_apply_runtime_settings_locked()
            chart = astro_engine.compute_chart(
                jhd_u,
                ayanamsha_name=req.prefs.ayanamsha,
                node_mode=req.prefs.node_mode,
                siddhanta=req.prefs.siddhanta,
                dasha_year=req.prefs.dasha_year,
            )

        style = req.prefs.chart_style or "South Indian"
        lang = req.prefs.language or "English"
        svg_fn = (
            print_manager.render_varga_south_indian_svg
            if style == "South Indian"
            else print_manager.render_varga_north_indian_svg
        )
        chart_svg = svg_fn(chart, "D1", size=280, lang=lang, client_name=jhd_u.name)

        DEG = "\u00b0"
        planets = chart.get("planets") or {}
        rows = []
        for body in ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"):
            pd = planets.get(body) or {}
            if not pd:
                continue
            deg_v = float(pd.get("deg_in_sign", 0.0) or 0.0)
            is_retro = bool(pd.get("retrograde", False))
            if body in ("Sun", "Moon"):
                motion = "Direct"
            elif body in ("Rahu", "Ketu"):
                motion = "Retrograde (R)"
            else:
                motion = "Retrograde (R)" if is_retro else "Direct"
            rows.append({
                "planet": body,
                "sign": str(pd.get("sign") or "-"),
                "degree": f"{deg_v:05.2f}{DEG}",
                "nakshatra": f"{pd.get('nakshatra', '-')} (P{pd.get('pada', '-')})",
                "motion": motion,
                "retrograde": is_retro,
            })

        return {
            "date": f"{yy:04d}-{mm_i:02d}-{dd_i:02d}",
            "time_utc": f"{hh:02d}:{mn:02d}",
            "chart_svg": chart_svg,
            "planets": rows,
        }
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Planetary preview error: {exc}") from exc
# === PLANETARY_POSITIONS_DESKTOP_PARITY_V1_END ===

# === KOORMA_CENTER_CIRCLE_10PCT_V1_START ===
def _shrink_koorma_center_circle_svg(
    svg_text: str,
    pct: float = 10.00,
    mode: str = "area",
) -> str:
    """Surgically shrink ONLY the white CENTER circle in Koorma Chakra SVG."""
    import math as _m
    import re as _re

    if not svg_text or "<svg" not in svg_text or 'data-kc-center-scaled="1"' in svg_text:
        return svg_text

    frac = max(0.01, min(1.0, float(pct) / 100.0))
    scale = _m.sqrt(frac) if str(mode).lower() != "radius" else frac

    def _get_attr(attrs: str, name: str) -> str | None:
        m = _re.search(rf'(?:^|\s){_re.escape(name)}\s*=\s*(["\'])(.*?)\1', attrs, flags=_re.IGNORECASE | _re.DOTALL)
        return m.group(2).strip() if m else None

    def _get_style_prop(attrs: str, prop: str) -> str | None:
        st = _get_attr(attrs, "style") or ""
        m = _re.search(rf'(?:^|;)\s*{_re.escape(prop)}\s*:\s*([^;]+)', st, flags=_re.IGNORECASE)
        return m.group(1).strip() if m else None

    def _set_attr(attrs: str, name: str, val: str) -> str:
        pat = _re.compile(rf'((?:^|\s){_re.escape(name)}\s*=\s*)(["\']).*?\2', flags=_re.IGNORECASE | _re.DOTALL)
        if pat.search(attrs):
            return pat.sub(lambda m: f"{m.group(1)}{m.group(2)}{val}{m.group(2)}", attrs, count=1)
        return f'{attrs} {name}="{val}"'

    def _set_style_or_attr_num(attrs: str, name: str, val_str: str) -> str:
        st = _get_attr(attrs, "style")
        if st and _re.search(rf'(?:^|;)\s*{_re.escape(name)}\s*:', st, flags=_re.IGNORECASE):
            new_st = _re.sub(
                rf'((?:^|;)\s*{_re.escape(name)}\s*:\s*)[^;]+',
                lambda m: f"{m.group(1)}{val_str}",
                st,
                count=1,
                flags=_re.IGNORECASE,
            )
            return _set_attr(attrs, "style", new_st)
        return _set_attr(attrs, name, val_str)

    def _parse_float(val: str | None) -> float | None:
        if not val:
            return None
        m = _re.search(r'[-+]?\d+(?:\.\d+)?', str(val))
        return float(m.group(0)) if m else None

    def _is_light_fill(attrs: str) -> bool:
        fill = (_get_style_prop(attrs, "fill") or _get_attr(attrs, "fill") or "").strip().lower()
        if fill in ("none", "transparent"):
            return False
        if fill in ("white", "#fff", "#ffffff", "#f8fafc", "#f9fafb", "#fdfdfd", "#fefefe", "#fcfcfc", "#fffdf9", "#f5f5f5"):
            return True
        m_hex = _re.fullmatch(r'#([0-9a-f]{6})', fill)
        if m_hex:
            hx = m_hex.group(1)
            r, g, b = int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)
            return r >= 232 and g >= 232 and b >= 232
        m_rgb = _re.fullmatch(r'rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)', fill)
        if m_rgb:
            r, g, b = int(m_rgb.group(1)), int(m_rgb.group(2)), int(m_rgb.group(3))
            return r >= 232 and g >= 232 and b >= 232
        return False

    # 1. Locate the CENTER <text> label to anchor exact (cx, cy)
    center_text_match = None
    center_tx = center_ty = None
    center_label = "CENTER"
    for tm in _re.finditer(r'<text\b([^>]*)>(.*?)</text>', svg_text, flags=_re.IGNORECASE | _re.DOTALL):
        plain = _re.sub(r'<[^>]+>', '', tm.group(2)).strip()
        if plain.upper() == "CENTER":
            tx = _parse_float(_get_attr(tm.group(1), "x"))
            ty = _parse_float(_get_attr(tm.group(1), "y"))
            if tx is not None and ty is not None:
                center_text_match = tm
                center_tx, center_ty = tx, ty
                center_label = plain
                break

    # 2. Collect all <circle> elements
    circles = []
    for cm in _re.finditer(r'<circle\b([^>]*?)(\s*/?)>', svg_text, flags=_re.IGNORECASE | _re.DOTALL):
        attrs = cm.group(1)
        cx = _parse_float(_get_attr(attrs, "cx"))
        cy = _parse_float(_get_attr(attrs, "cy"))
        rr = _parse_float(_get_attr(attrs, "r"))
        if cx is None or cy is None or rr is None or rr <= 0:
            continue
        circles.append({
            "span": cm.span(),
            "attrs": attrs,
            "slash": cm.group(2),
            "cx": cx, "cy": cy, "r": rr,
            "is_light": _is_light_fill(attrs),
        })

    # Choose the primary white CENTER circle
    primary = None
    if center_tx is not None and center_ty is not None:
        near_light = [
            c for c in circles
            if c["is_light"] and c["r"] >= 10.0 and _m.hypot(c["cx"] - center_tx, c["cy"] - center_ty) <= max(c["r"] * 1.15, 22.0)
        ]
        if near_light:
            primary = min(near_light, key=lambda c: (_m.hypot(c["cx"] - center_tx, c["cy"] - center_ty), c["r"]))
    if primary is None:
        light_big = [c for c in circles if c["is_light"] and c["r"] >= 22.0]
        if light_big:
            primary = max(light_big, key=lambda c: c["r"])

    if primary is None:
        if center_tx is not None and center_ty is not None:
            def _repl_el(em):
                attrs = em.group(1)
                cx = _parse_float(_get_attr(attrs, "cx"))
                cy = _parse_float(_get_attr(attrs, "cy"))
                rx = _parse_float(_get_attr(attrs, "rx"))
                ry = _parse_float(_get_attr(attrs, "ry"))
                if None in (cx, cy, rx, ry) or not _is_light_fill(attrs):
                    return em.group(0)
                if _m.hypot(cx - center_tx, cy - center_ty) <= max(rx, ry, 20.0):
                    na = _set_attr(attrs, "rx", f"{rx * scale:.2f}")
                    na = _set_attr(na, "ry", f"{ry * scale:.2f}")
                    return f"<ellipse{na}{em.group(2)}>"
                return em.group(0)
            patched_el = _re.sub(r'<ellipse\b([^>]*?)(\s*/?)>', _repl_el, svg_text, flags=_re.IGNORECASE | _re.DOTALL)
            if patched_el != svg_text:
                return _re.sub(r'<svg\b', '<svg data-kc-center-scaled="1"', patched_el, count=1, flags=_re.IGNORECASE)
        return svg_text

    cx0, cy0, old_r = primary["cx"], primary["cy"], primary["r"]
    new_r = max(2.5, old_r * scale)

    # 3. Collect exact-span edits (applied back-to-front so offsets never drift)
    edits: list[tuple[int, int, str]] = []

    for c in circles:
        dist_c = _m.hypot(c["cx"] - cx0, c["cy"] - cy0)
        if dist_c > 2.5:
            continue
        r_ratio = c["r"] / old_r
        if 0.72 <= r_ratio <= 1.18:
            nr = c["r"] * scale
            na = _set_attr(c["attrs"], "r", f"{nr:.2f}")
            sw_raw = _get_style_prop(na, "stroke-width") or _get_attr(na, "stroke-width")
            sw_val = _parse_float(sw_raw)
            if sw_val is not None and sw_val > 0.8:
                na = _set_style_or_attr_num(na, "stroke-width", f"{max(0.8, sw_val * 0.65):.2f}")
            edits.append((c["span"][0], c["span"][1], f"<circle{na}{c['slash']}>"))
        elif c["r"] < old_r * 0.72 and c["r"] >= new_r * 0.65:
            na = _set_attr(c["attrs"], "r", f"{max(1.5, new_r * 0.35):.2f}")
            edits.append((c["span"][0], c["span"][1], f"<circle{na}{c['slash']}>"))

    # 4. Pull inward any radial compass spokes whose inner endpoint stopped at the OLD circle edge
    for lm in _re.finditer(r'<line\b([^>]*?)(\s*/?)>', svg_text, flags=_re.IGNORECASE | _re.DOTALL):
        attrs = lm.group(1)
        x1 = _parse_float(_get_attr(attrs, "x1"))
        y1 = _parse_float(_get_attr(attrs, "y1"))
        x2 = _parse_float(_get_attr(attrs, "x2"))
        y2 = _parse_float(_get_attr(attrs, "y2"))
        if None in (x1, y1, x2, y2):
            continue
        d1 = _m.hypot(x1 - cx0, y1 - cy0)
        d2 = _m.hypot(x2 - cx0, y2 - cy0)
        seg_len = _m.hypot(x2 - x1, y2 - y1)
        if seg_len < 10.0:
            continue
        perp = abs((y2 - y1) * cx0 - (x2 - x1) * cy0 + x2 * y1 - y2 * x1) / seg_len
        if perp > max(3.5, old_r * 0.08):
            continue
        changed = False
        na = attrs
        if 0.80 * old_r <= d1 <= 1.20 * old_r and d2 > d1 + 12.0:
            ux, uy = (x1 - cx0) / d1, (y1 - cy0) / d1
            na = _set_attr(na, "x1", f"{cx0 + ux * new_r:.2f}")
            na = _set_attr(na, "y1", f"{cy0 + uy * new_r:.2f}")
            changed = True
        elif 0.80 * old_r <= d2 <= 1.20 * old_r and d1 > d2 + 12.0:
            ux, uy = (x2 - cx0) / d2, (y2 - cy0) / d2
            na = _set_attr(na, "x2", f"{cx0 + ux * new_r:.2f}")
            na = _set_attr(na, "y2", f"{cy0 + uy * new_r:.2f}")
            changed = True
        if changed:
            edits.append((lm.span()[0], lm.span()[1], f"<line{na}{lm.group(2)}>"))

    # 5. Resize / re-center the CENTER <text> label proportionally so it stays clean & legible
    if center_text_match is not None:
        t_attrs = center_text_match.group(1)
        old_fs = _parse_float(_get_style_prop(t_attrs, "font-size") or _get_attr(t_attrs, "font-size")) or 9.0
        char_cnt = max(len(center_label), 1)
        if new_r >= 10.5:
            fit_fs = min(old_fs, max(4.2, (new_r * 1.62) / (char_cnt * 0.62)))
            nt = _set_attr(t_attrs, "x", f"{cx0:.2f}")
            nt = _set_attr(nt, "y", f"{cy0 + fit_fs * 0.34:.2f}")
            nt = _set_style_or_attr_num(nt, "font-size", f"{fit_fs:.2f}")
            edits.append((center_text_match.span()[0], center_text_match.span()[1], f"<text{nt}>{center_text_match.group(2)}</text>"))
        else:
            fit_fs = min(old_fs, 6.5)
            nt = _set_attr(t_attrs, "x", f"{cx0:.2f}")
            nt = _set_attr(nt, "y", f"{cy0 + new_r + fit_fs + 1.5:.2f}")
            nt = _set_style_or_attr_num(nt, "font-size", f"{fit_fs:.2f}")
            edits.append((center_text_match.span()[0], center_text_match.span()[1], f"<text{nt}>{center_text_match.group(2)}</text>"))

    out = svg_text
    for s_i, e_i, rep in sorted(edits, key=lambda t: t[0], reverse=True):
        out = out[:s_i] + rep + out[e_i:]

    out = _re.sub(r'<svg\b', '<svg data-kc-center-scaled="1"', out, count=1, flags=_re.IGNORECASE)
    return out
# === KOORMA_CENTER_CIRCLE_10PCT_V1_END ===


# === ANTH_KOORMA_EXACT_CENTER_V2_START ===
_ANTH_KC_DEFAULT_CAL: dict[str, Any] = {
    "inner_box": [0.0234375, 0.041015625, 0.9761991279069767, 0.9580078125],
    "lon_anchors": [
        [-180.0, 0.0234375], [-150.0, 0.10265261627906977], [-120.0, 0.18204941860465115],
        [-90.0, 0.26144622093023256], [-60.0, 0.34084302325581395], [-30.0, 0.42023982558139533],
        [0.0, 0.49981831395348836], [30.0, 0.579578488372093], [60.0, 0.6587936046511628],
        [90.0, 0.7383720930232558], [120.0, 0.8175872093023255], [150.0, 0.896984011627907],
        [180.0, 0.9761991279069767],
    ],
    "lat_anchors": [
        [-90.0, 0.9580078125], [-60.0, 0.8118489583333334], [-30.0, 0.6634114583333334],
        [0.0, 0.5009765625], [30.0, 0.3557942708333333], [60.0, 0.21158854166666666],
        [90.0, 0.041015625],
    ],
    "image_size": [2752, 1536],
}


def _anth_kc_load_cal() -> dict[str, Any]:
    for cand in (
        BASE_DIR / "world_map_calibration.json",
        BASE_DIR / "web_ui" / "static" / "world_map_calibration.json",
        DATA_DIR / "world_map_calibration.json",
    ):
        if cand.is_file():
            try:
                data = json.loads(cand.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data.get("inner_box") and data.get("lon_anchors") and data.get("lat_anchors"):
                    return data
            except Exception:
                pass
    return dict(_ANTH_KC_DEFAULT_CAL)


def _anth_kc_interp(val: float, anchors: list[list[float]] | list[tuple[float, float]]) -> float:
    if not anchors:
        return 0.5
    if val <= float(anchors[0][0]):
        return float(anchors[0][1])
    if val >= float(anchors[-1][0]):
        return float(anchors[-1][1])
    for i in range(len(anchors) - 1):
        x0, y0 = float(anchors[i][0]), float(anchors[i][1])
        x1, y1 = float(anchors[i + 1][0]), float(anchors[i + 1][1])
        if x0 <= val <= x1:
            t = (val - x0) / max(1e-9, (x1 - x0))
            return y0 + t * (y1 - y0)
    return float(anchors[-1][1])


def _anth_kc_sync_label(raw_label: str, lat: float, lon: float) -> str:
    lbl = str(raw_label or "").strip() or "Custom"
    presets = {
        "India - Ujjain": (23.1765, 75.7885),
        "India - New Delhi": (28.6139, 77.2090),
        "Global - Greenwich": (51.4769, 0.0000),
    }
    if lbl in presets:
        plat, plon = presets[lbl]
        if abs(lat - plat) > 0.5 or abs(lon - plon) > 0.5:
            return "Custom"
    return lbl


def _anth_render_exact_koorma_svg(
    regions_rows: list[dict[str, str]],
    center_lat: float,
    center_lon: float,
    center_label: str,
) -> str:
    """Render Koorma Chakra SVG locked 1:1 to world_map.png's 2752x1536 aspect & 13x7 tick anchors."""
    import html as _h
    import math as _m

    cal = _anth_kc_load_cal()
    img_sz = cal.get("image_size") or [2752, 1536]
    W = 1100.0
    H = round(W * (float(img_sz[1]) / max(1.0, float(img_sz[0]))), 1)  # 614.0 for 2752x1536

    ib = cal["inner_box"]
    ix0, iy0, ix1, iy1 = ib[0] * W, ib[1] * H, ib[2] * W, ib[3] * H
    iw, ih = ix1 - ix0, iy1 - iy0

    clon = max(-180.0, min(180.0, float(center_lon)))
    clat = max(-90.0, min(90.0, float(center_lat)))
    cx = _anth_kc_interp(clon, cal["lon_anchors"]) * W
    cy = _anth_kc_interp(clat, cal["lat_anchors"]) * H
    cx = max(ix0 + 12.0, min(ix1 - 12.0, cx))
    cy = max(iy0 + 12.0, min(iy1 - 12.0, cy))

    by_dir = {str(r.get("dir", "")).strip().lower(): r for r in (regions_rows or [])}

    def _tone(st_raw: str) -> tuple[str, str, str]:
        st = str(st_raw or "").lower()
        if "malefic" in st or "tension" in st:
            return ("#fee2e2", "#dc2626", "#7f1d1d")
        if "benefic" in st or "prosper" in st:
            return ("#dcfce7", "#15803d", "#14532d")
        if "mixed" in st:
            return ("#fef3c7", "#d97706", "#78350f")
        return ("#ffffff", "#475569", "#1e293b")

    svg: list[str] = [
        f'<svg id="koorma-world-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.1f} {H:.1f}" '
        f'preserveAspectRatio="xMidYMid meet" data-kc-calibrated="1" data-kc-w="{W:.1f}" data-kc-h="{H:.1f}" '
        f'style="width:100%;height:100%;display:block;background:#ffffff;">',
        f'<defs><clipPath id="kc-inner-clip"><rect x="{ix0:.2f}" y="{iy0:.2f}" width="{iw:.2f}" height="{ih:.2f}"/></clipPath></defs>',
        f'<image id="koorma-bg-img" href="/static/world_map.png" x="0" y="0" width="{W:.1f}" height="{H:.1f}" preserveAspectRatio="none" opacity="0.80"/>',
        '<g clip-path="url(#kc-inner-clip)">',
    ]

    # 8 compass sector dividers centered on exact (cx, cy)
    for k in range(8):
        ang = _m.radians(22.5 + k * 45.0)
        x2 = cx + 1400.0 * _m.sin(ang)
        y2 = cy - 1400.0 * _m.cos(ang)
        svg.append(
            f'<line x1="{cx:.1f}" y1="{cy:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="#1e3a5f" stroke-opacity="0.48" stroke-width="1.2" stroke-dasharray="5,4"/>'
        )

    # 2 concentric Koorma rings
    for rad, op in ((112.0, 0.52), (224.0, 0.32)):
        svg.append(
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{rad:.1f}" fill="none" '
            f'stroke="#1e3a5f" stroke-opacity="{op}" stroke-width="1.2" stroke-dasharray="4,4"/>'
        )

    # Single clean badge per outer direction (eliminates duplicate overlapping boxes)
    specs = [
        ("north", "North (Left Flank)", 0.0, -118.0),
        ("ne", "NE (Left Foreleg)", 132.0, -90.0),
        ("east", "East (Face)", 152.0, 0.0),
        ("se", "SE (Right Foreleg)", 132.0, 90.0),
        ("south", "South (Right Flank)", 0.0, 118.0),
        ("sw", "SW (Right Hindleg)", -132.0, 90.0),
        ("west", "West (Tail)", -152.0, 0.0),
        ("nw", "NW (Left Hindleg)", -132.0, -90.0),
    ]
    min_x, max_x = ix0 + 8.0, ix1 - 8.0
    min_y, max_y = iy0 + 8.0, iy1 - 32.0
    boxes: list[dict[str, Any]] = []
    for key, title, dx, dy in specs:
        rec = by_dir.get(key) or {}
        pls = str(rec.get("planets") or "—").strip() or "—"
        fill, stroke, fg = _tone(str(rec.get("status") or ""))
        bw = max(110.0, min(162.0, max(len(title) * 6.0, len(pls) * 6.8) + 18.0))
        bh = 31.0
        bx = max(min_x, min(max_x - bw, cx + dx - bw * 0.5))
        by = max(min_y, min(max_y - bh, cy + dy - bh * 0.5))
        boxes.append({
            "key": key, "title": title, "pls": pls,
            "fill": fill, "stroke": stroke, "fg": fg,
            "x": bx, "y": by, "w": bw, "h": bh,
        })

    # Gentle repulsion so badges never collide with each other or the CENTER marker
    for _ in range(16):
        for i in range(len(boxes)):
            a = boxes[i]
            acx, acy = a["x"] + a["w"] * 0.5, a["y"] + a["h"] * 0.5
            ddx, ddy = acx - cx, acy - cy
            if abs(ddx) < (a["w"] * 0.5 + 22.0) and abs(ddy) < (a["h"] * 0.5 + 22.0):
                px = (a["w"] * 0.5 + 24.0 - abs(ddx)) * (1.0 if ddx >= 0 else -1.0)
                py = (a["h"] * 0.5 + 24.0 - abs(ddy)) * (1.0 if ddy >= 0 else -1.0)
                if abs(px) < abs(py):
                    a["x"] += px * 0.6
                else:
                    a["y"] += py * 0.6
            for j in range(i + 1, len(boxes)):
                b = boxes[j]
                ox = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"]) + 6.0
                oy = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"]) + 5.0
                if ox > 0 and oy > 0:
                    if oy <= ox:
                        s = oy * 0.52
                        if a["y"] <= b["y"]:
                            a["y"] -= s; b["y"] += s
                        else:
                            a["y"] += s; b["y"] -= s
                    else:
                        s = ox * 0.52
                        if a["x"] <= b["x"]:
                            a["x"] -= s; b["x"] += s
                        else:
                            a["x"] += s; b["x"] -= s
            a["x"] = max(min_x, min(max_x - a["w"], a["x"]))
            a["y"] = max(min_y, min(max_y - a["h"], a["y"]))

    for b in boxes:
        mx = b["x"] + b["w"] * 0.5
        svg.append(
            f'<g class="kc-dir-pill" data-dir="{b["key"]}">'
            f'<rect x="{b["x"]:.1f}" y="{b["y"]:.1f}" width="{b["w"]:.1f}" height="{b["h"]:.1f}" rx="4.5" '
            f'fill="{b["fill"]}" fill-opacity="0.93" stroke="{b["stroke"]}" stroke-width="1.4"/>'
            f'<text x="{mx:.1f}" y="{b["y"] + 12.2:.1f}" text-anchor="middle" '
            f'font-family="Segoe UI, Arial, sans-serif" font-size="9.4" font-weight="700" fill="{b["fg"]}">{_h.escape(b["title"])}</text>'
            f'<text x="{mx:.1f}" y="{b["y"] + 25.0:.1f}" text-anchor="middle" '
            f'font-family="Segoe UI, Arial, sans-serif" font-size="10.2" font-weight="800" fill="{b["fg"]}">{_h.escape(b["pls"])}</text>'
            f'</g>'
        )

    # Exact Tortoise CENTER marker with pinpoint dot right on (cx, cy)
    c_rec = by_dir.get("center") or {}
    c_pls = str(c_rec.get("planets") or "—").strip() or "—"
    c_fill, c_stroke, c_fg = _tone(str(c_rec.get("status") or ""))
    svg.append(
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="17.5" fill="{c_fill}" fill-opacity="0.94" stroke="{c_stroke}" stroke-width="2.0"/>'
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="2.8" fill="#dc2626"/>'
        f'<text x="{cx:.1f}" y="{cy - 5.2:.1f}" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" '
        f'font-size="7.4" font-weight="800" fill="{c_fg}">CENTER</text>'
        f'<text x="{cx:.1f}" y="{cy + 11.8:.1f}" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" '
        f'font-size="7.8" font-weight="700" fill="{c_fg}">{_h.escape(c_pls[:14])}</text>'
    )

    # Synced Center label neatly placed at bottom-left inside ocean (never covers top ruler ticks)
    lat_s = f"{abs(clat):.2f}°{'N' if clat >= 0 else 'S'}"
    lon_s = f"{abs(clon):.2f}°{'E' if clon >= 0 else 'W'}"
    bar_txt = f"Koorma Center: {center_label} ({lat_s}, {lon_s})"
    bar_w = max(210.0, min(430.0, len(bar_txt) * 6.3 + 20.0))
    svg.append(
        f'<rect x="{ix0 + 8.0:.1f}" y="{iy1 - 24.0:.1f}" width="{bar_w:.1f}" height="19.0" rx="4" '
        f'fill="#ffffff" fill-opacity="0.92" stroke="#1e3a5f" stroke-width="1.1"/>'
        f'<text x="{ix0 + 16.0:.1f}" y="{iy1 - 11.2:.1f}" font-family="Segoe UI, Arial, sans-serif" '
        f'font-size="9.8" font-weight="700" fill="#0f172a">{_h.escape(bar_txt)}</text>'
    )

    svg.append("</g></svg>")
    return "".join(svg)
# === ANTH_KOORMA_EXACT_CENTER_V2_END ===

@app.post("/api/global/compute")
def api_global_compute(
    req: GlobalRequest,
    _user: dict[str, Any] | None = Depends(_require_authenticated_user),
):
    try:
        import datetime as _dt
        import global_astro_engine as gae
        import other_analysis_suite as oas

        jhd = _build_jhd(req.birth)
        chart = _compute_enriched(jhd, req.prefs)

        if req.source.lower().startswith("natal"):
            planets_src = chart["planets"]
        else:
            t_dt = _dt.datetime.now()
            if req.transit_dt.strip():
                for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
                    try:
                        t_dt = _dt.datetime.strptime(req.transit_dt.strip(), fmt)
                        break
                    except ValueError:
                        pass
            planets_src = gae.compute_sidereal_transit_planets(t_dt, float(req.birth.tz_hours))

        _sync_lbl = _anth_kc_sync_label(req.center_label or "India - Ujjain", float(req.center_lat), float(req.center_lon))
        kc = gae.compute_koorma_chakra(
            planets_src,
            center_lat=float(req.center_lat),
            center_lon=float(req.center_lon),
            center_label=_sync_lbl,
        )
        sbc = gae.compute_sarvato_bhadra_chakra(chart, planets_src, preserve_base_chart=True)
        cd = gae.compute_chakra_dasha(chart, preserve_chart=True)

        oa_html = oas.load_submodule("other_analysis_print_html")
        koorma_regions = _build_koorma_regions_rows(kc, planets_src=planets_src)
        koorma_map_svg = _anth_render_exact_koorma_svg(
            koorma_regions,
            center_lat=float(req.center_lat),
            center_lon=float(req.center_lon),
            center_label=_sync_lbl,
        )
        koorma_3x3_html = oa_html._render_koorma_3x3_html(kc)
        sbc_svg = oa_html._render_sbc_svg(sbc)

        return {
            "koorma_map_svg": koorma_map_svg,
            "koorma_3x3_html": koorma_3x3_html,
            "koorma_regions": koorma_regions,
            "sbc_svg": sbc_svg,
            "sbc_vedha_hits": sbc.get("vedha_hits") or [],
            "chakra_dasha": cd,
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Global calculation error: {exc}") from exc


# =============================================================================
# RESEARCH RULES, LONGEVITY, PANCHANG & 32 DASHAS
# =============================================================================

_WEB_RULES_FILE = DATA_DIR / "data_custom" / "user_yogas_remedies.csv"
_RULES_LOCK = threading.RLock()
_SAVED_CHARTS_LOCK = threading.RLock()

try:
    import csv_data_store as _csv_store
except Exception:
    _csv_store = None


def _load_web_rules() -> list[dict[str, Any]]:
    with _RULES_LOCK:
        try:
            import research_workstation_api as _rwa
            return _rwa.load_yogas_desktop_csv(DATA_DIR)
        except Exception:
            return []


def _save_web_rules(rules: list[dict[str, Any]]) -> None:
    with _RULES_LOCK:
        try:
            import research_workstation_api as _rwa
            _rwa.save_yogas_desktop_csv(rules, data_dir=DATA_DIR)
        except Exception:
            pass


def _describe_rule_cond(rule: dict[str, Any]) -> str:
    try:
        import research_workstation_api as _rwa
        return _rwa.summarize_yoga_conditions(rule)
    except Exception:
        return str(rule.get("condition_text") or "")


def _evaluate_web_rule(chart: dict[str, Any], rule: dict[str, Any]) -> bool:
    try:
        import custom_rules_manager as _crm
        ok, _tr = _crm.evaluate_single_yoga(chart, rule, system="All")
        return bool(ok)
    except Exception:
        return False


def _render_web_research_rules_html(chart: dict[str, Any], want_yogas: bool, want_remedies: bool) -> str:
    if not (want_yogas or want_remedies):
        return ""
    rules = _load_web_rules()
    if not rules:
        return ""
    blocks = []
    for kind, flag, title in (
        ("Yoga", want_yogas, "Research Yogas (Matched — Desktop Parity Pure CSV)"),
        ("Remedy", want_remedies, "Research Remedies (Matched — Desktop Parity Pure CSV)"),
    ):
        if not flag:
            continue
        matched = [
            r for r in rules
            if str(r.get("rule_kind") or r.get("rule_type") or "Yoga").lower() == kind.lower()
            and _evaluate_web_rule(chart, r)
        ]
        if not matched:
            continue
        blocks.append(f"<h2>{html.escape(title)} ({len(matched)})</h2>")
        for idx, r in enumerate(matched, 1):
            r_name = html.escape(str(r.get("name", "Custom Rule")))
            r_cat = html.escape(str(r.get("category", "General")))
            r_nat = html.escape(str(r.get("nature", "Benefic")))
            r_def = html.escape(str(r.get("definition", "-")))
            blocks.append(
                "<div class='bphs-yoga'>"
                f"<h3>{idx}. {r_name}</h3>"
                f"<p class='yoga-meta'><strong>Category:</strong> {r_cat} &nbsp;|&nbsp; "
                f"<strong>Nature:</strong> {r_nat}</p>"
                f"<p><strong>Matched Condition:</strong> {html.escape(_describe_rule_cond(r))}</p>"
                f"<p><strong>Details / Guidance:</strong> {r_def}</p>"
                "</div>"
            )
    return "".join(blocks)


try:
    import research_workstation_api as _rwa
    app.include_router(_rwa.create_research_router())
except Exception as _rwa_exc:
    print(f"[web_api] research_workstation_api router warning: {_rwa_exc}")

# DOC_YOGA_IMPORTER_V1
try:
    import doc_yoga_importer as _dyi
    app.include_router(_dyi.create_doc_import_router(), dependencies=[Depends(_require_astrologer_user)])
except Exception as _dyi_exc:
    print(f"[web_api] doc_yoga_importer router warning: {_dyi_exc}")



class LongevityRequest(BaseModel):
    birth: BirthInput
    prefs: PrefsInput = Field(default_factory=PrefsInput)
    methods: list[str] = Field(default_factory=lambda: ["Pindayu", "Nisargayu", "Amsayu"])
    planets: list[str] = Field(default_factory=lambda: ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"])
    h_combust: bool = True
    h_enemy: bool = True
    h_retro: bool = True
    h_chakra: bool = True
    h_krura: bool = True
    h_mod12: bool = True


@app.post("/api/longevity/compute")
def api_longevity_compute(
    req: LongevityRequest,
    _user: dict[str, Any] | None = Depends(_require_authenticated_user),
):
    try:
        import datetime as _dt
        jhd = _build_jhd(req.birth)
        chart = _compute_enriched(jhd, req.prefs)
        planets = chart.get("planets") or {}
        house_lords = chart.get("house_lords") or {}

        pin_max = {"Sun": 19.0, "Moon": 25.0, "Mars": 15.0, "Mercury": 12.0, "Jupiter": 15.0, "Venus": 21.0, "Saturn": 20.0}
        nis_max = {"Sun": 20.0, "Moon": 1.0, "Mars": 2.0, "Mercury": 9.0, "Jupiter": 18.0, "Venus": 20.0, "Saturn": 50.0}
        exalt_lon = {"Sun": 10.0, "Moon": 33.0, "Mars": 298.0, "Mercury": 165.0, "Jupiter": 95.0, "Venus": 357.0, "Saturn": 200.0}
        enemies = {
            "Sun": {"Venus", "Saturn"}, "Moon": set(), "Mars": {"Mercury"},
            "Mercury": {"Moon"}, "Jupiter": {"Mercury", "Venus"},
            "Venus": {"Sun", "Moon"}, "Saturn": {"Sun", "Moon", "Mars"},
        }
        sign_lords = {
            1: "Mars", 2: "Venus", 3: "Mercury", 4: "Moon", 5: "Sun", 6: "Mercury",
            7: "Venus", 8: "Mars", 9: "Jupiter", 10: "Saturn", 11: "Saturn", 12: "Jupiter",
        }
        malefics = {"Sun", "Mars", "Saturn", "Rahu", "Ketu"}
        chakra_mal = {12: 1.0, 11: 0.5, 10: 1.0 / 3.0, 9: 0.25, 8: 0.2, 7: 1.0 / 6.0}
        chakra_ben = {12: 0.5, 11: 0.25, 10: 1.0 / 6.0, 9: 0.125, 8: 0.1, 7: 1.0 / 12.0}

        enabled = set(req.planets)
        contribs = []
        tot_pin = tot_nis = tot_ams = 0.0
        mal_in_lagna = [p for p in malefics if p in planets and int(planets[p].get("house", 0) or 0) == 1]

        for body in ("Ascendant", "Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"):
            if body != "Ascendant" and body not in enabled:
                continue
            pd = planets.get(body)
            if not pd:
                continue
            lon = float(pd.get("longitude", 0.0)) % 360.0
            h_num = int(pd.get("house", 1) or 1)
            s_num = int(pd.get("sign_num", 1) or 1)
            retro = bool(pd.get("retrograde", False))
            combust = bool(pd.get("combust", False))
            haranas_applied = []

            nav_units = lon / (360.0 / 108.0)
            a_y = (nav_units % 12.0) if req.h_mod12 else nav_units
            p_y = 0.0
            n_y = 0.0

            if body != "Ascendant":
                arc = (lon - exalt_lon[body]) % 360.0
                if arc > 180.0:
                    arc = 360.0 - arc
                frac = 1.0 - (arc / 360.0)
                p_y = pin_max[body] * frac
                n_y = nis_max[body] * frac

                if req.h_retro and (retro or pd.get("dignity") in ("Exalted", "Own Sign")):
                    a_y *= 3.0
                    haranas_applied.append("Amsayu×3")
                if req.h_combust and combust and body not in ("Venus", "Saturn"):
                    p_y *= 0.5
                    n_y *= 0.5
                    a_y *= 0.5
                    haranas_applied.append("Astangata(½)")
                disp = sign_lords.get(s_num, "")
                if req.h_enemy and disp in enemies.get(body, set()) and not (req.h_retro and retro):
                    p_y *= (2.0 / 3.0)
                    n_y *= (2.0 / 3.0)
                    a_y *= (2.0 / 3.0)
                    haranas_applied.append("Shatru(-⅓)")
                if req.h_chakra and h_num in chakra_mal:
                    ded = chakra_mal[h_num] if body in malefics else chakra_ben[h_num]
                    keep = max(0.0, 1.0 - ded)
                    p_y *= keep
                    n_y *= keep
                    a_y *= keep
                    haranas_applied.append(f"Chakrapata(H{h_num})")
            else:
                if req.h_krura and mal_in_lagna:
                    ded_frac = (lon % 30.0) / 30.0
                    a_y *= max(0.25, 1.0 - 0.5 * ded_frac)
                    mal_txt = ", ".join(mal_in_lagna)
                    haranas_applied.append(f"Krurodaya({mal_txt})")

            tot_pin += p_y
            tot_nis += n_y
            tot_ams += a_y
            contribs.append({
                "body": body,
                "longitude": f"{lon:.2f}°",
                "pindayu": round(p_y, 2),
                "nisargayu": round(n_y, 2),
                "amsayu": round(a_y, 2),
                "haranas": ", ".join(haranas_applied) if haranas_applied else "None",
            })

        bdt = _dt.date(jhd.year, jhd.month, jhd.day)

        def _add_yrs(y_val: float) -> str:
            try:
                return (bdt + _dt.timedelta(days=int(round(y_val * 365.2425)))).strftime("%d-%m-%Y")
            except Exception:
                return "—"

        asc_d = planets.get("Ascendant", {})
        sat_d = planets.get("Saturn", {})
        hl1 = house_lords.get(1, {})
        hl2 = house_lords.get(2, {})
        hl3 = house_lords.get(3, {})
        hl7 = house_lords.get(7, {})
        hl8 = house_lords.get(8, {})
        factors = [
            f"Lagna: {asc_d.get('sign', '-')} ({asc_d.get('dms', '-')}) | Lagna Lord: {hl1.get('lord', '-')} in H{hl1.get('placed_house', '-')}",
            f"8th House: {hl8.get('sign', '-')} | 8th Lord: {hl8.get('lord', '-')} in H{hl8.get('placed_house', '-')}",
            f"3rd House: {hl3.get('sign', '-')} | 3rd Lord: {hl3.get('lord', '-')} in H{hl3.get('placed_house', '-')}",
            f"Ayush Karaka Saturn: {sat_d.get('sign', '-')} (H{sat_d.get('house', '-')}, {sat_d.get('dignity', '-')})",
            f"Maraka Lords: 2L={hl2.get('lord', '-')} (H{hl2.get('placed_house', '-')}) | 7L={hl7.get('lord', '-')} (H{hl7.get('placed_house', '-')})",
        ]

        return {
            "pindayu": round(tot_pin, 2),
            "nisargayu": round(tot_nis, 2),
            "amsayu": round(tot_ams, 2),
            "dates": {
                "pindayu": _add_yrs(tot_pin),
                "nisargayu": _add_yrs(tot_nis),
                "amsayu": _add_yrs(tot_ams),
            },
            "contribs": contribs,
            "factors": factors,
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Longevity calculation error: {exc}") from exc


class PanchangComputeRequest(BaseModel):
    mode: str = "daily"
    city: str = "Guntur"
    country: str = "India"
    lat: float = 16.3067
    lon: float = 80.4365
    tz_hours: float = 5.5
    year: int = 2026
    month: int = 12
    day: int = 8
    time: str = "06:30"
    varga: str = "D1"
    chart_style: str = "South Indian"
    muhurta_event: str = "Vivaha (Marriage / Wedding)"
    from_date: str = ""
    to_date: str = ""
    janma_star: str = "auto"
    min_score: int = 65
    birth: BirthInput | None = None
    prefs: PrefsInput = Field(default_factory=PrefsInput)


@app.post("/api/panchang/compute")
def api_panchang_compute(
    req: PanchangComputeRequest,
    _user: dict[str, Any] | None = Depends(_require_authenticated_user),
):
    try:
        import datetime as _dt
        import panchang_muhurta_tab as pm_mod
        import panchang_print as pp_mod

        d_sel = _dt.date(int(req.year), int(req.month), int(req.day))
        city_lbl = f"{req.city}, {req.country}".strip(", ")

        if req.mode == "daily":
            p = pm_mod.compute_daily_panchang(d_sel, float(req.lat), float(req.lon), float(req.tz_hours), compute_end_times=True)
            date_lbl = d_sel.strftime("%A, %d %b %Y")
            chart_time_str = str(req.time or p.get("sunrise") or "06:30").strip()
            chart_style_str = str(getattr(req, "chart_style", "") or req.prefs.chart_style or "South Indian")
            chart_varga_str = str(getattr(req, "varga", "D1") or "D1").upper()
            ch_obj = pm_mod.compute_panchang_horoscope_chart(
                d_sel, chart_time_str, float(req.lat), float(req.lon), float(req.tz_hours), city_label=city_lbl
            )
            ch_svg = pm_mod.render_panchang_chart_svg(ch_obj, style=chart_style_str, varga=chart_varga_str, size=270)

            em_dash = "\u2014"
            en_dash = "\u2013"
            mid_dot = "\u00b7"
            deg_sym = "\u00b0"
            moon_rise = html.escape(str(p.get("moonrise") or em_dash))
            moon_set = html.escape(str(p.get("moonset") or em_dash))
            amrit_val = html.escape(str(p.get("amrit_kalam") or em_dash))
            varjyam_val = html.escape(str(p.get("varjyam") or em_dash))

            chog_rows = "".join(
                "<tr class='dp-click-row {cls}' data-pan-time='{st}' data-rem-key='Choghadiya: {nm}' data-rem-val='{q} ({st}{nd}{en})' title='Click -> Chart | Double-click -> Remedies'>"
                "<td class='c'>{slot}</td>"
                "<td><strong>{nm}</strong></td>"
                "<td class='c'>{st}{nd}{en}</td>"
                "<td>{q}</td></tr>".format(
                    cls=("dp-chog-good" if c.get("tone") == "good" else ("dp-chog-bad" if c.get("tone") == "bad" else "dp-chog-neutral")),
                    slot=html.escape(c["slot"]),
                    nm=html.escape(c["name"]),
                    st=html.escape(c["start"]),
                    en=html.escape(c["end"]),
                    nd=en_dash,
                    q=html.escape(c["quality"]),
                )
                for c in (list(p["day_choghadiya"]) + list(p["night_choghadiya"]))
            )
            hora_rows = "".join(
                "<tr class='dp-click-row' data-pan-time='{st}' data-rem-key='Hora: {pl}' data-rem-val='{nt} ({st}{nd}{en})' title='Click -> Chart | Double-click -> Remedies'>"
                "<td class='c'>{num}</td>"
                "<td><strong>{pl}</strong></td>"
                "<td class='c'>{st}{nd}{en}</td>"
                "<td>{nt}</td></tr>".format(
                    num=html.escape(h["num"]),
                    pl=html.escape(h["planet"]),
                    st=html.escape(h["start"]),
                    en=html.escape(h["end"]),
                    nd=en_dash,
                    nt=html.escape(h["note"]),
                )
                for h in p["horas"]
            )
            planet_rows = []
            for _bn in pm_mod._CHART_BODY_ORDER:
                _bd = ch_obj["bodies"][_bn]
                _sh = _bd["short"] + (" (R)" if (_bd["retrograde"] and _bn not in ("Ascendant", "Rahu", "Ketu")) else "")
                _sg = _bd["d9_sign"] if chart_varga_str == "D9" else _bd["sign"]
                _deg_txt = f"{_bd['deg_in_sign']:05.2f}{deg_sym}"
                planet_rows.append(
                    f"<tr><td><strong>{html.escape(_sh)}</strong></td>"
                    f"<td>{html.escape(_sg)}</td>"
                    f"<td class='c'>{_deg_txt}</td>"
                    f"<td>{html.escape(_bd['nakshatra'])} P{_bd['pada']}</td></tr>"
                )

            sel_d1 = " selected" if chart_varga_str == "D1" else ""
            sel_d9 = " selected" if chart_varga_str == "D9" else ""
            sel_si = " selected" if chart_style_str == "South Indian" else ""
            sel_ni = " selected" if chart_style_str == "North Indian" else ""
            planet_tbody = "".join(planet_rows)

            html_out = (
                "<div class='dp-3col-grid'>"
                # Column 1: 5 Limbs (Top) + Day & Night Choghadiya (Bottom)
                "<div class='dp-col'>"
                "<div class='dp-card dp-top-card'>"
                "<div class='dp-card-hdr'>Panchanga 5 Limbs, Anandadi Yoga &amp; Rashi (Double-click &rarr; Remedies)</div>"
                "<table class='dp-tbl'><thead><tr><th style='width:28%;'>Field</th><th>Value</th><th style='width:24%;'>Ends At</th></tr></thead><tbody>"
                f"<tr class='dp-rem-row' data-rem-key='Samvatsara' data-rem-val='{html.escape(p['samvatsara'])}'><td><strong>Samvatsara &amp; Eras</strong></td><td>{html.escape(p['samvatsara'])} (Shaka {p['shaka_year']} {mid_dot} Vikram {p['vikram_year']})</td><td class='c'>Kali {p['kali_year']}</td></tr>"
                f"<tr class='dp-rem-row' data-rem-key='Lunar Month' data-rem-val='{html.escape(p['lunar_month'])}'><td><strong>Lunar Month (Masa)</strong></td><td>{html.escape(p['lunar_month'])} ({html.escape(p['paksha'])} Paksha)</td><td class='c'>{html.escape(p['ritu'])}</td></tr>"
                f"<tr class='dp-rem-row' data-rem-key='Vara' data-rem-val='{html.escape(p['vara'])}'><td><strong>Vara (Weekday)</strong></td><td>{html.escape(p['vara'])} ({html.escape(p['vara_skt'])} {mid_dot} {html.escape(p['vara_lord'])})</td><td class='c'>Sunrise&rarr;Sunrise</td></tr>"
                f"<tr class='dp-rem-row' data-rem-key='Tithi' data-rem-val='{html.escape(p['tithi'])}'><td><strong>Tithi</strong></td><td>{html.escape(p['tithi'])}</td><td class='c'>{html.escape(p['tithi_end'])}</td></tr>"
                f"<tr class='dp-rem-row' data-rem-key='Nakshatra' data-rem-val='{html.escape(p['nakshatra'])}'><td><strong>Nakshatra</strong></td><td>{html.escape(p['nakshatra'])} (Pada {p['pada']})</td><td class='c'>{html.escape(p['nakshatra_end'])}</td></tr>"
                f"<tr class='dp-rem-row' data-rem-key='Yoga' data-rem-val='{html.escape(p['yoga'])}'><td><strong>Yoga / Anandadi</strong></td><td>{html.escape(p['yoga'])} {mid_dot} Anandadi: {html.escape(p['anandadi_yoga'])}</td><td class='c'>{html.escape(p['yoga_end'])}</td></tr>"
                f"<tr class='dp-rem-row' data-rem-key='Karana' data-rem-val='{html.escape(p['karana'])}'><td><strong>Karana</strong></td><td>{html.escape(p['karana'])}</td><td class='c'>{html.escape(p['karana_end'])}</td></tr>"
                f"<tr class='dp-rem-row' data-rem-key='Rashi' data-rem-val='{html.escape(p['moon_rashi'])}'><td><strong>Sun / Moon Rashi</strong></td><td>Sun: {html.escape(p['sun_rashi'])} | Moon: {html.escape(p['moon_rashi'])}</td><td class='c'>8th: {html.escape(p['chandrashtama'])}</td></tr>"
                "</tbody></table></div>"
                "<div class='dp-card dp-bot-card'>"
                "<div class='dp-card-hdr'>Day &amp; Night Choghadiya (Click &rarr; Chart | Double-click &rarr; Remedies)</div>"
                f"<div class='dp-scroll'><table class='dp-tbl'><thead><tr><th style='width:18%;'>Slot</th><th style='width:22%;'>Choghadiya</th><th style='width:28%;'>Time</th><th>Quality</th></tr></thead><tbody>{chog_rows}</tbody></table></div>"
                "</div></div>"
                # Column 2: Sunrise/Muhurtas (Top) + 24 Planetary Horas (Bottom)
                "<div class='dp-col'>"
                "<div class='dp-card dp-top-card'>"
                "<div class='dp-card-hdr'>Sunrise, Muhurtas &amp; Disha Shoola (Double-click row &rarr; Auto Remedies)</div>"
                "<table class='dp-tbl'><thead><tr><th style='width:36%;'>Window</th><th>Time / Guidance</th></tr></thead><tbody>"
                f"<tr class='dp-rem-row' data-rem-key='Sun &amp; Moon' data-rem-val='{p['sunrise']} / {p['sunset']}'><td><strong>Sun &amp; Moon Rise/Set</strong></td><td>&#9728; {p['sunrise']} / &#127751; {p['sunset']} | &#9790; {moon_rise} / {moon_set}</td></tr>"
                f"<tr class='dp-rem-row' data-rem-key='Brahma Muhurta' data-rem-val='{html.escape(p['brahma_muhurta'])}'><td><strong>Brahma Muhurta</strong></td><td>{html.escape(p['brahma_muhurta'])}</td></tr>"
                f"<tr class='dp-rem-row' data-rem-key='Abhijit Muhurta' data-rem-val='{html.escape(p['abhijit'])}'><td><strong>Abhijit Muhurta</strong></td><td>{html.escape(p['abhijit'])}</td></tr>"
                f"<tr class='dp-rem-row' data-rem-key='Amrit Kalam' data-rem-val='{amrit_val}'><td><strong>Amrit Kalam</strong></td><td>{amrit_val}</td></tr>"
                f"<tr class='dp-rem-row' data-rem-key='Rahu Kalam' data-rem-val='{html.escape(p['rahu_kalam'])}'><td><strong>Rahu Kalam</strong></td><td>{html.escape(p['rahu_kalam'])}</td></tr>"
                f"<tr class='dp-rem-row' data-rem-key='Yamaganda / Gulika' data-rem-val='Yama: {html.escape(p['yamaganda'])} | Gulika: {html.escape(p['gulika'])}'><td><strong>Yamaganda / Gulika</strong></td><td>Yama: {html.escape(p['yamaganda'])} | Gulika: {html.escape(p['gulika'])}</td></tr>"
                f"<tr class='dp-rem-row' data-rem-key='Varjyam' data-rem-val='{varjyam_val}'><td><strong>Varjyam (Tyajya)</strong></td><td>{varjyam_val}</td></tr>"
                f"<tr class='dp-rem-row' data-rem-key='Dur Muhurta' data-rem-val='{html.escape(p['dur_muhurta'])}'><td><strong>Dur Muhurta</strong></td><td>{html.escape(p['dur_muhurta'])}</td></tr>"
                f"<tr class='dp-rem-row' data-rem-key='Disha Shoola' data-rem-val='{html.escape(p['disha_shoola'])}'><td><strong>Disha Shoola</strong></td><td>{html.escape(p['disha_shoola'])}</td></tr>"
                "</tbody></table></div>"
                "<div class='dp-card dp-bot-card'>"
                "<div class='dp-card-hdr'>24 Planetary Horas (Click &rarr; Chart | Double-click &rarr; Remedies)</div>"
                f"<div class='dp-scroll'><table class='dp-tbl'><thead><tr><th style='width:12%;'>#</th><th style='width:18%;'>Planet</th><th style='width:26%;'>Time</th><th>Guidance</th></tr></thead><tbody>{hora_rows}</tbody></table></div>"
                "</div></div>"
                # Column 3: Horoscope Chart (Date & Time Under Review) + Planetary Table
                "<div class='dp-col dp-right-col'>"
                "<div class='dp-card' style='height:100%;'>"
                "<div class='dp-card-hdr'>Horoscope Chart (Date &amp; Time Under Review)</div>"
                "<div class='dp-chart-bar'>"
                f"<select id='dp-chart-varga' class='tb-select' style='height:23px;'><option value='D1'{sel_d1}>D1 (Rashi)</option><option value='D9'{sel_d9}>D9 (Navamsa)</option></select>"
                f"<select id='dp-chart-style' class='tb-select' style='height:23px;'><option value='South Indian'{sel_si}>South Indian</option><option value='North Indian'{sel_ni}>North Indian</option></select>"
                "</div>"
                f"<div class='dp-chart-svg-wrap'>{ch_svg}</div>"
                f"<table class='dp-tbl'><thead><tr><th style='width:18%;'>Body</th><th style='width:28%;'>Sign</th><th style='width:18%;'>Deg</th><th>Nakshatra</th></tr></thead><tbody>{planet_tbody}</tbody></table>"
                "</div></div>"
                "</div>"
            )
            full_summary = (
                f"{date_lbl} | {p['samvatsara']} Samvatsara {mid_dot} Shaka {p['shaka_year']} {mid_dot} Vikram {p['vikram_year']} | "
                f"{p['ayana']} {mid_dot} {p['ritu']} {mid_dot} {p['lunar_month']} ({p['paksha']}) | "
                f"\u2600 {p['sunrise']} {en_dash} \U0001f307 {p['sunset']} ({city_lbl})"
            )
            return {
                "html": html_out,
                "summary": full_summary,
                "chart_svg": ch_svg,
                "chart_time": ch_obj["time_str"],
            }
        if req.mode == "monthly":
            ecl_map = {e["date"]: e for e in pm_mod.compute_eclipses_for_year(int(req.year), float(req.tz_hours))}
            cal_html = pp_mod._build_month_calendar_with_festivals_html(
                pm_mod, int(req.year), int(req.month), city_lbl,
                float(req.lat), float(req.lon), float(req.tz_hours), ecl_map,
                {"include_end_times": True, "include_sun_moon": True, "include_rahu_kalam": True, "include_abhijit_varjyam": True, "include_festivals_below": True},
                is_landscape=True,
            )
            return {"html": f"<div class='anth-embedded-report'>{cal_html}</div>"}

        if req.mode == "yearly_festivals":
            yr = int(req.year)
            eclipses = pm_mod.compute_eclipses_for_year(yr, float(req.tz_hours))
            ecl_list = [
                {
                    "date": e["date_str"], "kind": e["kind"], "type": e["type"],
                    "peak": e["peak_local"], "sutak": e["sutak_start"], "rashi": e["sun_rashi"],
                }
                for e in eclipses
            ]
            f_rows = []
            d_cur, d_end = _dt.date(yr, 1, 1), _dt.date(yr, 12, 31)
            while d_cur <= d_end:
                p = pm_mod.compute_daily_panchang(d_cur, float(req.lat), float(req.lon), float(req.tz_hours), compute_end_times=False)
                if p["festivals"]:
                    iso_d = d_cur.strftime("%Y-%m-%d")
                    f_joined = html.escape(", ".join(p["festivals"]))
                    f_rows.append(
                        f"<tr style='cursor:pointer;' data-fdate='{iso_d}'>"
                        f"<td><strong>{iso_d}</strong></td><td>{p['vara'][:3]}</td>"
                        f"<td>{html.escape(p['lunar_month'])}</td><td>{html.escape(p['tithi'])}</td>"
                        f"<td class='left'><strong>{f_joined}</strong></td></tr>"
                    )
                d_cur += _dt.timedelta(days=1)
            tbody = "".join(f_rows) or "<tr><td colspan=5>No festivals found.</td></tr>"
            f_html = (
                "<table class='data-table'><thead><tr><th>Date</th><th>Day</th><th>Masa</th><th>Tithi</th><th>Festival / Vrat</th></tr></thead>"
                f"<tbody>{tbody}</tbody></table>"
            )
            return {"eclipses": ecl_list, "festivals_html": f_html}

        if req.mode == "muhurta":
            f_dt = _dt.date.fromisoformat(req.from_date) if req.from_date else d_sel
            t_dt = _dt.date.fromisoformat(req.to_date) if req.to_date else (f_dt + _dt.timedelta(days=120))
            if (t_dt - f_dt).days > 366:
                t_dt = f_dt + _dt.timedelta(days=366)
            n_nak = None
            n_rashi = None
            if req.janma_star and req.janma_star != "auto":
                for idx_n, nk in enumerate(astro_engine.NAKSHATRAS):
                    if nk.lower() == req.janma_star.strip().lower():
                        n_nak = idx_n
                        break
            elif req.birth is not None:
                c = _compute_enriched(_build_jhd(req.birth), req.prefs)
                moon = (c.get("planets") or {}).get("Moon") or {}
                if "longitude" in moon:
                    n_nak = int((float(moon["longitude"]) % 360.0) // (360.0 / 27.0)) % 27
                n_rashi = int(moon.get("sign_num") or 1)
            rows = pm_mod.find_muhurtas(
                req.muhurta_event, f_dt, t_dt,
                float(req.lat), float(req.lon), float(req.tz_hours),
                n_nak, n_rashi, int(req.min_score),
            ) or []
            return {"count": len(rows), "rows": rows[:60]}

        raise HTTPException(status_code=400, detail=f"Unsupported panchang mode: {req.mode}")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Panchang error: {exc}") from exc


class OtherDashasRequest(BaseModel):
    birth: BirthInput
    prefs: PrefsInput = Field(default_factory=PrefsInput)
    chart_choice: str = "D1"


@app.post("/api/other-analysis/dashas")
def api_other_analysis_dashas(
    req: OtherDashasRequest,
    _user: dict[str, Any] | None = Depends(_require_authenticated_user),
):
    try:
        jhd = _build_jhd(req.birth)
        chart = _compute_enriched(jhd, req.prefs)
        if req.chart_choice == "D9":
            chart = _get_part2().project_chart_to_varga(chart, "D9")

        systems: list[dict[str, Any]] = []
        seen_names: set[str] = set()

        # === OA32_UNIVERSAL_COLLECTOR_V1_START ===
        import inspect as _insp
        import re as _oa_re

        def _norm_dasha_key(text: str) -> str:
            s = _oa_re.sub(r"\([^)]*\)", "", str(text or "").lower())
            s = _oa_re.sub(r"\bdasha\b|\bdasa\b", "", s)
            return _oa_re.sub(r"[^a-z0-9]", "", s)

        _seen_norm: set[str] = set()
        _collect_errors: list[str] = []

        def _call_dasha_fn(fn, fallback_name: str):
            try:
                sig = _insp.signature(fn)
                params = list(sig.parameters.values())
                pos_req = [
                    p for p in params
                    if p.kind in (
                        _insp.Parameter.POSITIONAL_ONLY,
                        _insp.Parameter.POSITIONAL_OR_KEYWORD,
                    )
                    and p.default is _insp.Parameter.empty
                ]
                has_varargs = any(p.kind == _insp.Parameter.VAR_POSITIONAL for p in params)
            except Exception:
                pos_req = [None]
                has_varargs = False

            if len(pos_req) == 0:
                if has_varargs or params:
                    try:
                        return fn(chart)
                    except TypeError:
                        return fn()
                return fn()
            if len(pos_req) == 1:
                return fn(chart)
            if len(pos_req) == 2:
                # Some helpers accept (chart, key) or (chart, system_name) or (jhd, chart)
                p1 = str(pos_req[1].name).lower()
                if any(k in p1 for k in ("name", "key", "id", "sys", "dasha")):
                    return fn(chart, fallback_name)
                try:
                    return fn(chart, jhd)
                except TypeError:
                    return fn(jhd, chart)
            return fn(chart)

        def _add_system_result(res: Any, meta_name: str, meta_cat: str, meta_cycle: Any = None, meta_order: int = 999):
            if not isinstance(res, dict):
                return False
            mds = res.get("mahadashas") or res.get("periods") or res.get("mds") or []
            if not isinstance(mds, list):
                mds = []
            nm = str(res.get("system_name") or res.get("name") or res.get("title") or meta_name or "").strip()
            if not nm:
                return False
            nkey = _norm_dasha_key(nm)
            if not nkey or nkey in _seen_norm or nm in seen_names:
                return False
            if not mds and "applicable" not in res:
                return False
            _seen_norm.add(nkey)
            seen_names.add(nm)
            out_rec = dict(res)
            out_rec["system_name"] = nm
            out_rec["mahadashas"] = mds
            out_rec.setdefault("category", str(out_rec.get("group") or meta_cat or "Other Dasha Systems"))
            if "applicable" not in out_rec:
                out_rec["applicable"] = bool(mds)
            if out_rec.get("total_cycle_years") in (None, "", 0, 0.0) and meta_cycle:
                try:
                    out_rec["total_cycle_years"] = float(str(meta_cycle).lower().replace("y", "").strip())
                except Exception:
                    pass
            out_rec["_oa_sort_order"] = meta_order
            systems.append(out_rec)
            return True

        def _extract_callable(obj: Any):
            if callable(obj):
                return obj
            if isinstance(obj, dict):
                for ck in ("fn", "compute", "func", "function", "calculator", "handler", "runner", "eval", "compute_fn"):
                    cand = obj.get(ck)
                    if callable(cand):
                        return cand
            return None

        def _walk_registry_obj(obj: Any, default_cat: str, key_hint: str = "", depth: int = 0, order_base: int = 900):
            if obj is None or depth > 4:
                return
            # Unwrap (registry, extra...) tuple returned by some loaders
            if isinstance(obj, tuple) and obj and isinstance(obj[0], (dict, list)):
                _walk_registry_obj(obj[0], default_cat, key_hint, depth + 1, order_base)
                return

            if isinstance(obj, dict):
                # Direct spec dict representing ONE dasha system
                direct_fn = _extract_callable(obj)
                if direct_fn is not None and not any(isinstance(v, (dict, list)) and _extract_callable(v) is not None for v in obj.values()):
                    nm = str(obj.get("name") or obj.get("system_name") or obj.get("title") or obj.get("label") or key_hint or getattr(direct_fn, "__name__", ""))
                    cat = str(obj.get("category") or obj.get("group") or obj.get("pack") or default_cat)
                    cyc = obj.get("cycle_years") or obj.get("total_cycle_years") or obj.get("cycle")
                    ord_v = obj.get("order") or obj.get("num") or obj.get("index") or order_base
                    try:
                        res = _call_dasha_fn(direct_fn, str(key_hint or nm))
                        _add_system_result(res, nm, cat, cyc, int(ord_v) if str(ord_v).isdigit() else order_base)
                    except Exception as _exc:
                        _collect_errors.append(f"{nm or key_hint}: {_exc}")
                    return

                # Mapping of key -> spec / callable / nested registry / submodule
                for idx, (rk, rv) in enumerate(obj.items()):
                    rk_s = str(rk)
                    if callable(rv):
                        nm = rk_s.replace("compute_", "").replace("_dasha", "").replace("_", " ").strip().title()
                        if "dasha" not in nm.lower() and "dasa" not in nm.lower():
                            nm = f"{nm} Dasha"
                        try:
                            res = _call_dasha_fn(rv, rk_s)
                            _add_system_result(res, nm, default_cat, None, order_base + idx)
                        except Exception as _exc:
                            _collect_errors.append(f"{rk_s}: {_exc}")
                    elif isinstance(rv, (dict, list, tuple)):
                        sub_cat = default_cat
                        if any(t in rk_s.lower() for t in ("conditional", "nakshatra", "pack1", "pack_1")):
                            sub_cat = "1. Conditional Nakshatra"
                        elif any(t in rk_s.lower() for t in ("kalachakra", "pinda", "pack2", "pack_2")):
                            sub_cat = "2. Kalachakra, Rashi & Pinda"
                        elif any(t in rk_s.lower() for t in ("tara", "brahma", "special", "pack3", "pack_3")):
                            sub_cat = "3. Tara, Special & Brahma"
                        elif any(t in rk_s.lower() for t in ("jaimini", "hora", "pack4", "pack_4")):
                            sub_cat = "4. Jaimini Rashi & Hora"
                        elif any(t in rk_s.lower() for t in ("ayurdaya", "mool", "patyanshi", "pack5", "pack_5")):
                            sub_cat = "5. Ayurdaya, Moola & Patyanshi"
                        _walk_registry_obj(rv, sub_cat, rk_s, depth + 1, order_base + idx)
                    elif hasattr(rv, "__dict__") and not isinstance(rv, (str, int, float, bool)):
                        _collect_from_loaded_mod(rv, default_cat, order_base + idx)
                return

            if isinstance(obj, (list, tuple)):
                for idx, item in enumerate(obj):
                    if isinstance(item, dict):
                        _walk_registry_obj(item, default_cat, str(item.get("key") or item.get("name") or f"item_{idx}"), depth + 1, order_base + idx)
                    elif callable(item):
                        nm = getattr(item, "__name__", f"dasha_{idx}").replace("compute_", "").replace("_dasha", "").replace("_", " ").strip().title()
                        try:
                            res = _call_dasha_fn(item, nm)
                            _add_system_result(res, nm, default_cat, None, order_base + idx)
                        except Exception as _exc:
                            _collect_errors.append(f"{nm}: {_exc}")
                    elif isinstance(item, (list, tuple)):
                        # Handle tuple specs like (name, fn) or (num, name, cat, fn)
                        fn_cand = next((x for x in item if callable(x)), None)
                        if fn_cand is not None:
                            strs = [str(x) for x in item if isinstance(x, str)]
                            nm = strs[0] if strs else getattr(fn_cand, "__name__", f"dasha_{idx}")
                            cat = strs[1] if len(strs) > 1 else default_cat
                            ord_v = next((x for x in item if isinstance(x, int)), order_base + idx)
                            try:
                                res = _call_dasha_fn(fn_cand, nm)
                                _add_system_result(res, nm, cat, None, ord_v)
                            except Exception as _exc:
                                _collect_errors.append(f"{nm}: {_exc}")
                    elif hasattr(item, "__dict__") and not isinstance(item, (str, int, float, bool)):
                        _collect_from_loaded_mod(item, default_cat, order_base + idx)

        def _collect_from_loaded_mod(mod: Any, default_cat: str, order_base: int = 900):
            before = len(systems)

            # 1) Multi-pack registry loader (`dasha_packs_all_part1` & `dasha_packs_all_part2`)
            loader = getattr(mod, "load_all_dasha_registries", None)
            if callable(loader):
                try:
                    reg_obj = loader()
                    _walk_registry_obj(reg_obj, default_cat, getattr(mod, "__name__", ""), 0, order_base)
                except Exception as _exc:
                    _collect_errors.append(f"{getattr(mod, '__name__', 'mod')}.load_all_dasha_registries(): {_exc}")

            # 2) Direct DASHA_REGISTRY (dict or list)
            reg_attr = getattr(mod, "DASHA_REGISTRY", None)
            if isinstance(reg_attr, (dict, list, tuple)):
                _walk_registry_obj(reg_attr, default_cat, getattr(mod, "__name__", ""), 0, order_base)

            # 3) Legacy DASHA_SYSTEMS list/tuple
            ds_attr = getattr(mod, "DASHA_SYSTEMS", None)
            if isinstance(ds_attr, (list, tuple)):
                _walk_registry_obj(ds_attr, default_cat, getattr(mod, "__name__", ""), 0, order_base)

            # 4) Batch evaluator (`evaluate_all_pack5_dashas`, etc.)
            for attr in sorted(dir(mod)):
                if attr.startswith("evaluate_all_") and attr.endswith("_dashas"):
                    efn = getattr(mod, attr, None)
                    if callable(efn):
                        try:
                            eres = _call_dasha_fn(efn, attr)
                            if isinstance(eres, list):
                                for idx, er in enumerate(eres):
                                    _add_system_result(er, "", default_cat, None, order_base + idx)
                            elif isinstance(eres, dict):
                                _walk_registry_obj(eres, default_cat, attr, 0, order_base)
                        except Exception as _exc:
                            _collect_errors.append(f"{getattr(mod, '__name__', 'mod')}.{attr}: {_exc}")

            # 5) Top-level compute_*_dasha fallback
            if len(systems) == before or getattr(mod, "__name__", "").endswith("pack_5_ayurdaya_mool_patyanshi"):
                for idx, attr in enumerate(sorted(dir(mod))):
                    if not attr.startswith("compute_") or not attr.endswith("_dasha") or attr == "compute_dasha":
                        continue
                    fn = getattr(mod, attr, None)
                    if not callable(fn):
                        continue
                    try:
                        res = _call_dasha_fn(fn, attr)
                        nm = attr.replace("compute_", "").replace("_", " ").title()
                        _add_system_result(res, nm, default_cat, None, order_base + idx)
                    except Exception as _exc:
                        _collect_errors.append(f"{attr}: {_exc}")

        def _collect_from_module(mod_name: str, default_cat: str, order_base: int = 900):
            try:
                mod = importlib.import_module(mod_name)
            except Exception as _exc:
                _collect_errors.append(f"import {mod_name}: {_exc}")
                return
            _collect_from_loaded_mod(mod, default_cat, order_base)

        _collect_from_module("dasha_packs_all_part1", "1. Conditional & Rashi Dashas", 100)
        _collect_from_module("dasha_packs_all_part2", "3. Tara, Jaimini & Special Dashas", 300)
        _collect_from_module("dasha_pack_5_ayurdaya_mool_patyanshi", "5. Ayurdaya, Moola & Patyanshi", 500)

        # Keep natural Pack 1 -> Pack 5 ordering and drop internal sort tag
        def _cat_rank(rec: dict[str, Any]) -> tuple[int, int, str]:
            c_txt = str(rec.get("category") or "")
            m_c = _oa_re.match(r"^\s*([1-5])\b", c_txt)
            rank = int(m_c.group(1)) if m_c else (5 if "ayurdaya" in c_txt.lower() else 3)
            return (rank, int(rec.pop("_oa_sort_order", 999)), str(rec.get("system_name") or ""))

        systems.sort(key=_cat_rank)
        # === OA32_UNIVERSAL_COLLECTOR_V1_END ===

        if not systems:
            for nm, mds, cyc in (
                ("Vimshottari Dasha (120y)", chart.get("dasha", {}).get("mahadashas", []), 120.0),
                ("Yogini Dasha (36y)", chart.get("yogini_dasha", []), 36.0),
                ("Jaimini Chara Dasha", chart.get("chara_dasha", []), 84.0),
                ("Ashtottari Dasha (108y)", chart.get("ashtottari_dasha", []), 108.0),
            ):
                if mds:
                    systems.append({
                        "system_name": nm,
                        "category": "Core Parashari / Jaimini",
                        "applicable": True,
                        "applicability_reason": "Standard active Dasha schedule.",
                        "total_cycle_years": cyc,
                        "balance_at_birth": chart.get("dasha", {}).get("balance_at_birth", "-") if "Vimshottari" in nm else "-",
                        "current_pratyantardasha": chart.get("dasha", {}).get("current_pratyantardasha", "-") if "Vimshottari" in nm else "-",
                        "mahadashas": mds,
                    })

        return {"count": len(systems), "systems": systems, "errors": _collect_errors[:25]}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Other Analysis dashas error: {exc}") from exc


# =============================================================================
# CLOUD-PERSISTED PER-USER CSV SAVED CHARTS (.JHD + .TXT NOTES)
# PER_USER_CHARTS_API_V2
# =============================================================================

class SavedChartInput(BaseModel):
    key: str = ""
    name: str
    date: str
    time: str = "12:00:00"
    place: str = "Guntur"
    country: str = "India"
    lat: float = 16.3067
    lon: float = 80.4365
    tz_hours: float = 5.5
    gender: str = "Male"
    notes: str = ""
    jhd_filename: str = ""
    txt_filename: str = ""
    source_type: str = "manual"
    overwrite_notes: bool = True


class ChartNotesUpdateInput(BaseModel):
    notes: str = ""
    txt_filename: str = ""


def _decode_notes_bytes(raw: bytes) -> str:
    if not raw:
        return ""
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)[:100_000]
        except Exception:
            continue
    return raw.decode("utf-8", errors="replace")[:100_000]


def _build_jhd_text_from_chart(c: dict[str, Any]) -> str:
    y, m, d = 1990, 1, 1
    try:
        parts = str(c.get("date") or "1990-01-01").split("-")
        y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
    except Exception:
        pass
    hh, mm, ss = 12, 0, 0
    try:
        tp = str(c.get("time") or "12:00:00").split(":")
        hh = int(tp[0]) if len(tp) > 0 else 12
        mm = int(tp[1]) if len(tp) > 1 else 0
        ss = int(float(tp[2])) if len(tp) > 2 else 0
    except Exception:
        pass
    tz_val = -float(c.get("tz_hours") if c.get("tz_hours") is not None else 5.5)
    lon_val = -float(c.get("lon") if c.get("lon") is not None else 80.4365)
    lat_val = float(c.get("lat") if c.get("lat") is not None else 16.3067)

    def _deg_to_jhd(v: float) -> str:
        sgn = "-" if v < 0 else ""
        av = abs(v)
        dg = int(av)
        rem = (av - dg) * 60.0
        mn = int(rem)
        sc = int(round((rem - mn) * 60.0))
        if sc >= 60:
            sc -= 60
            mn += 1
        if mn >= 60:
            mn -= 60
            dg += 1
        return f"{sgn}{dg}.{mn:02d}{sc:02d}00"

    t_jhd = f"{hh}.{mm:02d}{ss:02d}00"
    tz_jhd = _deg_to_jhd(tz_val)
    lon_jhd = _deg_to_jhd(lon_val)
    lat_jhd = _deg_to_jhd(lat_val)
    gender_code = "1" if str(c.get("gender") or "").strip().lower().startswith("f") else "0"
    place = str(c.get("place") or "Unknown")
    country = str(c.get("country") or "India")
    return "\n".join([
        str(m), str(d), str(y), t_jhd, tz_jhd, lon_jhd, lat_jhd,
        "0.000000", tz_jhd, tz_jhd, gender_code, "105", place, country, "1", "0",
    ]) + "\n"


def _user_charts_file(user: dict[str, Any] | None) -> Path:
    email = str((user or {}).get("email") or "public").strip().lower()
    uid = hashlib.sha256(email.encode("utf-8")).hexdigest()[:16]
    return DATA_DIR / "data_user_charts" / uid / "charts_001.csv"


def _chart_key(name: str, date_str: str) -> str:
    raw = f"{name.strip().lower()}|{date_str.strip()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def _auto_save_user_chart(
    user: dict[str, Any] | None,
    birth_dict: dict[str, Any],
    *,
    notes: str = "",
    jhd_filename: str = "",
    txt_filename: str = "",
    jhd_raw_bytes: bytes | None = None,
    source_type: str = "computed",
    overwrite_notes: bool = False,
) -> dict[str, Any] | None:
    if _csv_store is None:
        return None
    try:
        email = str((user or {}).get("email") or "public").strip().lower()
        name = str(birth_dict.get("name") or "Native").strip() or "Native"
        date_str = str(birth_dict.get("date") or "").strip()
        if not date_str:
            return None
        ckey = str(birth_dict.get("key") or "").strip() or _chart_key(name, date_str)
        rec = {
            "key": ckey,
            "name": name,
            "date": date_str,
            "time": str(birth_dict.get("time") or "12:00:00"),
            "place": str(birth_dict.get("place") or ""),
            "country": str(birth_dict.get("country") or "India"),
            "lat": birth_dict.get("lat"),
            "lon": birth_dict.get("lon"),
            "tz_hours": birth_dict.get("tz_hours"),
            "gender": str(birth_dict.get("gender") or "Male"),
            "notes": notes,
            "jhd_filename": jhd_filename,
            "txt_filename": txt_filename,
            "jhd_raw_b64": base64.b64encode(jhd_raw_bytes).decode("ascii") if jhd_raw_bytes else "",
            "source_type": source_type,
        }
        with _SAVED_CHARTS_LOCK:
            _csv_store.upsert_saved_chart_csv(DATA_DIR, email, rec, overwrite_notes=overwrite_notes)
            return _csv_store.get_saved_chart_csv(DATA_DIR, email, ckey, include_raw=False)
    except Exception:
        return None


def _load_user_charts(user: dict[str, Any] | None, query: str = "") -> list[dict[str, Any]]:
    email = str((user or {}).get("email") or "public").strip().lower()
    with _SAVED_CHARTS_LOCK:
        if _csv_store is not None:
            return _csv_store.load_saved_charts_csv(DATA_DIR, email, query=query)
        return []


def _save_user_charts(user: dict[str, Any] | None, items: list[dict[str, Any]]) -> None:
    email = str((user or {}).get("email") or "public").strip().lower()
    with _SAVED_CHARTS_LOCK:
        if _csv_store is not None:
            for ci in items:
                if isinstance(ci, dict):
                    _csv_store.upsert_saved_chart_csv(DATA_DIR, email, ci)


@app.get("/api/charts/saved")
def api_get_saved_charts(
    q: str = Query("", description="Optional filter across name, place, date, filenames, or notes"),
    user: dict[str, Any] | None = Depends(_require_any_authenticated_user),
):
    email = str((user or {}).get("email") or "public").strip().lower()
    stats = _csv_store.get_user_charts_stats(DATA_DIR, email) if _csv_store is not None else {}
    _all_c = _load_user_charts(user, query="")
    _lim = _get_user_chart_limit(user) if "_get_user_chart_limit" in globals() else None
    return {
        "charts": _load_user_charts(user, query=q) if q else _all_c,
        "stats": stats,
        "quota": {
            "plan": str((user or {}).get("plan") or ""),
            "max_charts": _lim,
            "used": len(_all_c),
            "is_learner": _lim is not None,
        },
        "persistent": _STORAGE_PERSISTENT,
        "format": "per_user_csv",
    }


@app.get("/api/charts/saved/export.csv")
def api_export_saved_charts_csv(
    user: dict[str, Any] | None = Depends(_require_any_authenticated_user),
):
    if _csv_store is None:
        raise HTTPException(status_code=503, detail="CSV storage module unavailable.")
    email = str((user or {}).get("email") or "public").strip().lower()
    slug = _csv_store.user_charts_slug(email)
    csv_txt = _csv_store.export_user_charts_csv_text(DATA_DIR, email)
    return Response(
        content=csv_txt.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="antharyaami_charts_{slug}.csv"'},
    )


@app.post("/api/charts/saved")
def api_save_chart(
    item: SavedChartInput,
    user: dict[str, Any] | None = Depends(_require_any_authenticated_user),
):
    name = item.name.strip() or "Native"
    key = item.key.strip() or _chart_key(name, item.date)
    rec = item.model_dump()
    rec["name"] = name
    rec["key"] = key
    email = str((user or {}).get("email") or "public").strip().lower()
    if _csv_store is not None:
        charts = _csv_store.upsert_saved_chart_csv(DATA_DIR, email, rec, overwrite_notes=item.overwrite_notes)
        saved_one = _csv_store.get_saved_chart_csv(DATA_DIR, email, key, include_raw=False) or rec
    else:
        charts = _load_user_charts(user)
        saved_one = rec
    return {"ok": True, "chart": saved_one, "charts": charts, "persistent": _STORAGE_PERSISTENT}


@app.post("/api/charts/saved/{chart_key}/notes")
@app.patch("/api/charts/saved/{chart_key}/notes")
def api_update_chart_notes(
    chart_key: str,
    payload: ChartNotesUpdateInput,
    user: dict[str, Any] | None = Depends(_require_any_authenticated_user),
):
    if _csv_store is None:
        raise HTTPException(status_code=503, detail="CSV storage module unavailable.")
    email = str((user or {}).get("email") or "public").strip().lower()
    updated = _csv_store.update_saved_chart_notes_csv(
        DATA_DIR, email, chart_key, payload.notes, txt_filename=payload.txt_filename
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Saved chart not found for this user.")
    return {"ok": True, "chart": updated, "charts": _load_user_charts(user)}


@app.post("/api/charts/saved/{chart_key}/upload-txt")
async def api_upload_chart_txt_notes(
    chart_key: str,
    file: UploadFile = File(...),
    user: dict[str, Any] | None = Depends(_require_any_authenticated_user),
):
    if _csv_store is None:
        raise HTTPException(status_code=503, detail="CSV storage module unavailable.")
    email = str((user or {}).get("email") or "public").strip().lower()
    txt_fn = Path(file.filename or "notes.txt").name
    notes_text = _decode_notes_bytes(await file.read())
    updated = _csv_store.update_saved_chart_notes_csv(
        DATA_DIR, email, chart_key, notes_text, txt_filename=txt_fn
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Saved chart not found for this user.")
    return {"ok": True, "chart": updated, "charts": _load_user_charts(user)}


@app.get("/api/charts/saved/{chart_key}/download-jhd")
def api_download_saved_chart_jhd(
    chart_key: str,
    user: dict[str, Any] | None = Depends(_require_any_authenticated_user),
):
    if _csv_store is None:
        raise HTTPException(status_code=503, detail="CSV storage module unavailable.")
    email = str((user or {}).get("email") or "public").strip().lower()
    rec = _csv_store.get_saved_chart_csv(DATA_DIR, email, chart_key, include_raw=True)
    if not rec:
        raise HTTPException(status_code=404, detail="Saved chart not found for this user.")
    raw_b64 = str(rec.get("jhd_raw_b64") or "").strip()
    if raw_b64:
        content = base64.b64decode(raw_b64.encode("ascii"))
    else:
        content = _build_jhd_text_from_chart(rec).encode("utf-8")
    safe = re.sub(r"[^\w\-]+", "_", str(rec.get("name") or "Chart")).strip("_") or "Chart"
    fname = Path(rec.get("jhd_filename") or f"{safe}.jhd").name
    return Response(
        content=content,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.get("/api/charts/saved/{chart_key}/download-txt")
def api_download_saved_chart_txt(
    chart_key: str,
    user: dict[str, Any] | None = Depends(_require_any_authenticated_user),
):
    if _csv_store is None:
        raise HTTPException(status_code=503, detail="CSV storage module unavailable.")
    email = str((user or {}).get("email") or "public").strip().lower()
    rec = _csv_store.get_saved_chart_csv(DATA_DIR, email, chart_key, include_raw=False)
    if not rec:
        raise HTTPException(status_code=404, detail="Saved chart not found for this user.")
    safe = re.sub(r"[^\w\-]+", "_", str(rec.get("name") or "Chart")).strip("_") or "Chart"
    fname = Path(rec.get("txt_filename") or f"{safe}.txt").name
    return Response(
        content=str(rec.get("notes") or "").encode("utf-8"),
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.delete("/api/charts/saved/{chart_key}")
def api_delete_saved_chart(
    chart_key: str,
    user: dict[str, Any] | None = Depends(_require_any_authenticated_user),
):
    email = str((user or {}).get("email") or "public").strip().lower()
    if _csv_store is not None:
        kept = _csv_store.delete_saved_chart_csv(DATA_DIR, email, chart_key)
    else:
        kept = []
    return {"ok": True, "charts": kept}


# DESKTOP_SETTINGS_PARITY_API_V1
def _anth_settings_load_all() -> dict[str, Any]:
    data: dict[str, Any] = {}
    if _csv_store is not None and hasattr(_csv_store, "load_app_settings_csv"):
        try:
            loaded = _csv_store.load_app_settings_csv(DATA_DIR)
            if isinstance(loaded, dict):
                data.update(loaded)
        except Exception:
            pass
    else:
        import csv as _s_csv
        fp = DATA_DIR / "data_config" / "app_settings.csv"
        if fp.is_file():
            try:
                with fp.open("r", encoding="utf-8-sig", newline="") as fh:
                    for row in _s_csv.DictReader(fh):
                        k = str(row.get("key") or "").strip()
                        vt = str(row.get("value_type") or "str").strip().lower()
                        raw = str(row.get("value") or "")
                        if not k:
                            continue
                        if vt == "bool":
                            data[k] = raw.strip().lower() in ("true", "1", "yes", "on")
                        elif vt == "int":
                            data[k] = int(raw.strip() or 0)
                        elif vt == "float":
                            data[k] = float(raw.strip() or 0.0)
                        elif vt == "json":
                            data[k] = json.loads(raw)
                        else:
                            data[k] = raw
            except Exception:
                pass
    return data


def _anth_settings_save_updates(updates: dict[str, Any]) -> dict[str, Any]:
    if _csv_store is not None and hasattr(_csv_store, "update_app_settings_csv"):
        return _csv_store.update_app_settings_csv(DATA_DIR, updates)
    import csv as _s_csv
    import datetime as _s_dt
    cur = _anth_settings_load_all()
    cur.update(updates or {})
    fp = DATA_DIR / "data_config" / "app_settings.csv"
    fp.parent.mkdir(parents=True, exist_ok=True)
    now = _s_dt.datetime.now(_s_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with fp.open("w", encoding="utf-8-sig", newline="") as fh:
        w = _s_csv.DictWriter(fh, fieldnames=["key", "value_type", "value", "updated_at"])
        w.writeheader()
        for k in sorted(cur.keys()):
            v = cur[k]
            if isinstance(v, bool):
                vt, vs = "bool", ("true" if v else "false")
            elif isinstance(v, int):
                vt, vs = "int", str(v)
            elif isinstance(v, float):
                vt, vs = "float", repr(v)
            elif isinstance(v, (list, dict)):
                vt, vs = "json", json.dumps(v, ensure_ascii=False, separators=(",", ":"))
            else:
                vt, vs = "str", str(v if v is not None else "")
            w.writerow({"key": k, "value_type": vt, "value": vs, "updated_at": now})
    return cur


def _anth_apply_runtime_settings_locked(s: dict[str, Any] | None = None) -> None:
    cfg = s if isinstance(s, dict) else _anth_settings_load_all()
    if not cfg:
        return
    try:
        p2 = _get_part2()
        lm = cfg.get("lunar_month_system")
        ly = cfg.get("lunar_year_system")
        if hasattr(p2, "set_lunar_calendar_preferences") and (lm or ly):
            p2.set_lunar_calendar_preferences(month_system=lm, year_system=ly)
        ar = cfg.get("arudha_labels")
        if isinstance(ar, dict):
            if hasattr(p2, "SHOW_ARUDHA_LABELS"):
                for k, v in ar.items():
                    if k in p2.SHOW_ARUDHA_LABELS:
                        p2.SHOW_ARUDHA_LABELS[k] = bool(v)
            if hasattr(print_manager, "set_chart_signification_settings"):
                print_manager.set_chart_signification_settings(ar)
    except Exception:
        pass
    try:
        cov = cfg.get("cover_page")
        if isinstance(cov, dict) and hasattr(print_manager, "set_cover_page_settings"):
            print_manager.set_cover_page_settings(cov, persist=False)
    except Exception:
        pass


def _anth_save_branding_data_uri(data_uri: str, filename: str) -> str:
    import base64 as _b64
    raw_s = str(data_uri or "").strip()
    target = DATA_DIR / "data_config" / filename
    if not raw_s:
        target.unlink(missing_ok=True)
        return ""
    if not raw_s.startswith("data:image/"):
        return ""
    b64_part = raw_s.split(",", 1)[1] if "," in raw_s else ""
    img_bytes = _b64.b64decode(b64_part)
    if len(img_bytes) > 2 * 1024 * 1024:
        raise ValueError("Image exceeds 2 MB limit.")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(img_bytes)
    return str(target.resolve())


def _anth_file_to_preview_uri(path_str: str) -> str:
    import base64 as _b64
    p = Path(str(path_str or "").strip())
    if not p.is_file():
        return ""
    try:
        ext = p.suffix.lower().lstrip(".") or "png"
        mime = "image/jpeg" if ext in ("jpg", "jpeg") else f"image/{ext}"
        return f"data:{mime};base64," + _b64.b64encode(p.read_bytes()).decode("ascii")
    except Exception:
        return ""


@app.get("/api/settings")
def api_get_settings(_user: dict[str, Any] | None = Depends(_require_authenticated_user)):
    s = _anth_settings_load_all()
    cov = dict(s.get("cover_page") or {})
    if hasattr(print_manager, "get_cover_page_settings"):
        try:
            live_cov = print_manager.get_cover_page_settings()
            for k, v in live_cov.items():
                if k not in cov or cov[k] in (None, ""):
                    cov[k] = v
        except Exception:
            pass
    default_ar = {k: True for k in ("AL", "UL", *(f"A{i}" for i in range(1, 13)))}
    ar_cfg = dict(default_ar)
    if isinstance(s.get("arudha_labels"), dict):
        ar_cfg.update({k: bool(v) for k, v in s["arudha_labels"].items() if k in ar_cfg})
    logo_p = str(cov.get("logo_path") or "")
    qr_p = str(cov.get("qr_code_path") or "")
    resp_settings = {
        "ayanamsha": s.get("ayanamsha", "Traditional Lahiri (Chitrapaksha)"),
        "node_mode": s.get("node_mode", "True Nodes (Rahu & Ketu)"),
        "siddhanta": s.get("siddhanta", "Drik Siddhanta (JHora Default)"),
        "dasha_year": s.get("dasha_year", "Solar Year (365.2425 days)"),
        "lunar_month_system": s.get("lunar_month_system", "Amanta (New Moon to New Moon)"),
        "lunar_year_system": s.get("lunar_year_system", "Shaka Samvat + Samvatsara"),
        "supplementary_bodies": s.get("supplementary_bodies", ["Uranus", "Neptune", "Pluto"]),
        "jhora_exe_path": s.get("jhora_exe_path", ""),
        "default_chart_style": s.get("default_chart_style", "South Indian"),
        "arudha_labels": ar_cfg,
        "app_font_size": int(s.get("app_font_size", 11) or 11),
        "ui_theme": s.get("ui_theme", "vedic-desktop"),
        "print_color_theme": s.get("print_color_theme", "Royal Navy (Default)"),
        "print_font_color": s.get("print_font_color", "#111111"),
        "print_font_family": s.get("print_font_family", ""),
        "print_font_size": int(s.get("print_font_size", 11) or 11),
        "app_language": s.get("app_language", "English"),
        "print_language": s.get("print_language", "English"),
        "cover_page": cov,
        "cover_logo_preview": _anth_file_to_preview_uri(logo_p) if logo_p else "",
        "cover_logo_label": Path(logo_p).name if logo_p and Path(logo_p).is_file() else "",
        "cover_qr_preview": _anth_file_to_preview_uri(qr_p) if qr_p else "",
        "cover_qr_label": Path(qr_p).name if qr_p and Path(qr_p).is_file() else "",
    }
    return {
        "ok": True,
        "settings": resp_settings,
        "storage_path": "data_config/app_settings.csv (Pure CSV)",
    }


@app.post("/api/settings")
def api_save_settings(
    payload: dict[str, Any],
    _user: dict[str, Any] | None = Depends(_require_authenticated_user),
):
    cur = _anth_settings_load_all()
    updates: dict[str, Any] = {}
    for k in (
        "ayanamsha", "node_mode", "siddhanta", "dasha_year",
        "lunar_month_system", "lunar_year_system", "supplementary_bodies",
        "jhora_exe_path", "default_chart_style", "arudha_labels",
        "app_font_size", "ui_theme", "print_color_theme",
        "print_font_color", "print_font_family", "print_font_size",
        "app_language", "print_language",
    ):
        if k in payload and payload[k] is not None:
            updates[k] = payload[k]

    cov = dict(cur.get("cover_page") or {})
    if isinstance(payload.get("cover_page"), dict):
        cov.update(payload["cover_page"])
    if "cover_logo_data_uri" in payload:
        cov["logo_path"] = _anth_save_branding_data_uri(payload["cover_logo_data_uri"], "branding_logo.png")
    if "cover_qr_data_uri" in payload:
        cov["qr_code_path"] = _anth_save_branding_data_uri(payload["cover_qr_data_uri"], "branding_qr.png")
    updates["cover_page"] = cov

    saved = _anth_settings_save_updates(updates)
    with _COMPUTE_LOCK:
        _anth_apply_runtime_settings_locked(saved)
    return api_get_settings(_user=_user)


# === DESKTOP_ACG_KOORMA_PARITY_V2_START ===
@app.get("/static/world_map.png")
def serve_world_map_png():
    from fastapi.responses import FileResponse, Response
    for cand in (
        BASE_DIR / "world_map.png",
        BASE_DIR / "web_ui" / "static" / "world_map.png",
        DATA_DIR / "world_map.png",
    ):
        if cand.is_file():
            return FileResponse(path=str(cand), media_type="image/png", headers={"Cache-Control": "public, max-age=3600"})
    return Response(status_code=404, content=b"world_map.png not found")


_KOORMA_REGIONS_STATIC = [
    ("Center", "Krittika, Rohini, Mrigashira", "Central Eurasia / Reference Epicenter, Madhya Pradesh, Ujjain"),
    ("East", "Ardra, Punarvasu, Pushya", "China, Japan, Korea, Taiwan, Eastern India (Bengal, Odisha, Assam)"),
    ("SE", "Ashlesha, Magha, P.Phalguni", "SE Asia, Singapore, Indonesia, Australia, AP, Telangana, Tamil Nadu"),
    ("South", "U.Phalguni, Hasta, Chitra", "Indian Ocean, Maldives, Antarctica, Sri Lanka, Southern Tamil Nadu, Kerala"),
    ("SW", "Swati, Vishakha, Anuradha", "East & South Africa, South America, Maharashtra, Goa, Karnataka"),
    ("West", "Jyeshtha, Mula, P.Ashadha", "Middle East, UAE, Saudi Arabia, Egypt, Gujarat, Rajasthan"),
    ("NW", "U.Ashadha, Shravana, Dhanishta", "Western & Central Europe, UK, USA, Canada, Punjab, Haryana, Delhi"),
    ("North", "Shatabhisha, P.Bhadra, U.Bhadra", "Russia, Central Asia, Scandinavia, Arctic, J&K, Himachal, Uttarakhand"),
    ("NE", "Revati, Ashwini, Bharani", "Mongolia, Northern China, Siberia, Nepal, Sikkim, Arunachal, Bihar"),
]
_KOORMA_MALEFICS = {"Sun", "Mars", "Saturn", "Rahu", "Ketu", "Su", "Ma", "Sa", "Ra", "Ke"}
_KOORMA_BENEFICS = {"Jupiter", "Venus", "Moon", "Mercury", "Ju", "Ve", "Mo", "Me"}


def _build_koorma_regions_rows(
    kc: dict[str, Any],
    planets_src: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    """Build the 9-row Directional Activation & Global / Indian Regions table with Nakshatra fallback."""
    dir_map: dict[str, dict[str, Any]] = {}
    if isinstance(kc, dict):
        for container_key in ("directions", "sectors", "cells", "grid", "rows"):
            raw = kc.get(container_key)
            if isinstance(raw, dict):
                for dk, dv in raw.items():
                    if isinstance(dv, dict):
                        dir_map[str(dk).strip().lower()] = dv
            elif isinstance(raw, list):
                for item in raw:
                    if isinstance(item, dict):
                        dk = str(item.get("dir") or item.get("direction") or item.get("key") or "").strip().lower()
                        if dk:
                            dir_map[dk] = item

    # Direct Brihat Samhita 27-Nakshatra fallback from planets_src when kc keys differ
    fallback_dir_planets: dict[str, list[str]] = {d[0].lower(): [] for d in _KOORMA_REGIONS_STATIC}
    if isinstance(planets_src, dict):
        _short_p = {
            "Sun": "Su", "Moon": "Mo", "Mars": "Ma", "Mercury": "Me",
            "Jupiter": "Ju", "Venus": "Ve", "Saturn": "Sa", "Rahu": "Ra", "Ketu": "Ke",
        }
        _nak_to_dir = {
            2: "center", 3: "center", 4: "center",
            5: "east", 6: "east", 7: "east",
            8: "se", 9: "se", 10: "se",
            11: "south", 12: "south", 13: "south",
            14: "sw", 15: "sw", 16: "sw",
            17: "west", 18: "west", 19: "west",
            20: "nw", 21: "nw", 22: "nw",
            23: "north", 24: "north", 25: "north",
            26: "ne", 0: "ne", 1: "ne",
        }
        for pname, sh in _short_p.items():
            pd = planets_src.get(pname)
            if not isinstance(pd, dict):
                continue
            lon = pd.get("longitude")
            if lon is None:
                continue
            n_idx = int((float(lon) % 360.0) // (360.0 / 27.0)) % 27
            dkey = _nak_to_dir.get(n_idx, "center")
            lbl = sh + ("(R)" if (pd.get("retrograde") and pname not in ("Rahu", "Ketu")) else "")
            fallback_dir_planets[dkey].append(lbl)

    rows_out: list[dict[str, str]] = []
    for d_name, def_naks, def_regs in _KOORMA_REGIONS_STATIC:
        rec = dir_map.get(d_name.lower()) or dir_map.get(d_name.lower()[:2]) or {}
        raw_pl = rec.get("planets") or rec.get("active_planets") or []
        if isinstance(raw_pl, str):
            pl_list = [x.strip() for x in raw_pl.split(",") if x.strip() and x.strip() not in ("-", "—", "None")]
        elif isinstance(raw_pl, list):
            pl_list = []
            for p in raw_pl:
                if isinstance(p, dict):
                    lbl = str(p.get("short") or p.get("label") or p.get("name") or "").strip()
                    if p.get("retrograde") and "(R)" not in lbl:
                        lbl += "(R)"
                    if lbl:
                        pl_list.append(lbl)
                elif str(p).strip():
                    pl_list.append(str(p).strip())
        else:
            pl_list = []

        if not pl_list and fallback_dir_planets.get(d_name.lower()):
            pl_list = list(fallback_dir_planets[d_name.lower()])

        naks_raw = rec.get("nakshatras") or def_naks
        naks_str = ", ".join(str(x) for x in naks_raw) if isinstance(naks_raw, list) else str(naks_raw)
        regs_raw = rec.get("regions") or rec.get("global_regions") or def_regs
        regs_str = ", ".join(str(x) for x in regs_raw) if isinstance(regs_raw, list) else str(regs_raw)

        status_str = str(rec.get("status") or "").strip()
        if not status_str:
            if not pl_list:
                status_str = "Quiet / Neutral"
            else:
                bases = {p.replace("(R)", "").strip() for p in pl_list}
                has_mal = any(b in _KOORMA_MALEFICS for b in bases)
                has_ben = any(b in _KOORMA_BENEFICS for b in bases)
                if has_mal and has_ben:
                    status_str = "Mixed (Growth + Friction)"
                elif has_mal:
                    status_str = "Malefic / Tension Active"
                else:
                    status_str = "Benefic / Prosperous Focus"

        rows_out.append({
            "dir": d_name,
            "nakshatras": naks_str,
            "planets": ", ".join(pl_list) if pl_list else "—",
            "status": status_str,
            "regions": regs_str,
        })
    return rows_out


def _inject_koorma_planet_indications_svg(
    svg_text: str,
    regions_rows: list[dict[str, str]],
    center_lat: float = 23.1765,
    center_lon: float = 75.7885,
) -> str:
    """Overlay crisp, color-coded planetary indication badges for all 9 Koorma directions on the map SVG."""
    if not svg_text or "<svg" not in svg_text or 'data-kc-indications="1"' in svg_text or not regions_rows:
        return svg_text

    # 1. Extract viewBox dimensions
    vb_x, vb_y, vb_w, vb_h = 0.0, 0.0, 900.0, 450.0
    m_vb = re.search(r'viewBox\s*=\s*["\']([^"\']+)["\']', svg_text, flags=re.IGNORECASE)
    if m_vb:
        nums = [float(x) for x in re.findall(r'[-+]?\d+(?:\.\d+)?', m_vb.group(1))]
        if len(nums) == 4 and nums[2] > 50 and nums[3] > 50:
            vb_x, vb_y, vb_w, vb_h = nums

    # 2. Anchor exact Tortoise Center (cx0, cy0) from CENTER text/circle or equirectangular projection
    cx0 = vb_x + ((float(center_lon) + 180.0) / 360.0) * vb_w
    cy0 = vb_y + ((90.0 - float(center_lat)) / 180.0) * vb_h
    for tm in re.finditer(r'<text\b([^>]*)>(.*?)</text>', svg_text, flags=re.IGNORECASE | re.DOTALL):
        plain = re.sub(r'<[^>]+>', '', tm.group(2)).strip().upper()
        if plain == "CENTER":
            mx = re.search(r'(?:^|\s)x\s*=\s*["\']([-+]?\d+(?:\.\d+)?)', tm.group(1), flags=re.I)
            my = re.search(r'(?:^|\s)y\s*=\s*["\']([-+]?\d+(?:\.\d+)?)', tm.group(1), flags=re.I)
            if mx and my:
                cx0, cy0 = float(mx.group(1)), float(my.group(1))
                break

    # 3. Compass unit vectors (+x = East, -y = North)
    vecs = {
        "north": (0.0, -1.0),
        "ne": (0.7071, -0.7071),
        "east": (1.0, 0.0),
        "se": (0.7071, 0.7071),
        "south": (0.0, 1.0),
        "sw": (-0.7071, 0.7071),
        "west": (-1.0, 0.0),
        "nw": (-0.7071, -0.7071),
    }
    rad = min(vb_w, vb_h) * 0.27
    fs = max(8.5, min(11.0, vb_w * 0.0115))
    pill_h = fs + 7.0

    badges: list[str] = ['<g id="kc-planet-indications" font-family="Segoe UI, Arial, sans-serif">']
    for row in regions_rows:
        d_raw = str(row.get("dir") or "").strip()
        d_low = d_raw.lower()
        p_txt = str(row.get("planets") or "").strip()
        if not p_txt or p_txt in ("—", "-", "None"):
            continue
        status_low = str(row.get("status") or "").lower()
        if "mixed" in status_low:
            bg, bd, fg = "#fef3c7", "#b45309", "#78350f"
        elif "malefic" in status_low or "tension" in status_low:
            bg, bd, fg = "#fee2e2", "#b91c1c", "#7f1d1d"
        else:
            bg, bd, fg = "#dcfce7", "#15803d", "#14532d"

        lbl = f"{d_raw}: {p_txt}"
        pill_w = max(48.0, len(lbl) * (fs * 0.60) + 14.0)

        if d_low == "center":
            bx = cx0
            by = cy0 + 22.0 if (cy0 + 36.0 < vb_y + vb_h) else (cy0 - 22.0)
        else:
            ux, uy = vecs.get(d_low, (0.0, 0.0))
            bx = cx0 + ux * rad
            by = cy0 + uy * rad

        # Clamp strictly inside SVG viewBox
        bx = max(vb_x + pill_w / 2.0 + 6.0, min(vb_x + vb_w - pill_w / 2.0 - 6.0, bx))
        by = max(vb_y + pill_h / 2.0 + 6.0, min(vb_y + vb_h - pill_h / 2.0 - 6.0, by))
        tip = html.escape(f"{d_raw} | Planets: {p_txt} | {row.get('status', '')} | Nakshatras: {row.get('nakshatras', '')} | Regions: {row.get('regions', '')}")

        badges.append(
            f'<g class="kc-dir-badge" data-dir="{html.escape(d_raw)}">'
            f'<title>{tip}</title>'
            f'<rect x="{bx - pill_w / 2.0:.1f}" y="{by - pill_h / 2.0:.1f}" width="{pill_w:.1f}" height="{pill_h:.1f}" '
            f'rx="4" fill="{bg}" fill-opacity="0.94" stroke="{bd}" stroke-width="1.25"/>'
            f'<text x="{bx:.1f}" y="{by + fs * 0.34:.1f}" text-anchor="middle" '
            f'font-size="{fs:.1f}" font-weight="700" fill="{fg}">{html.escape(lbl)}</text>'
            f'</g>'
        )

    badges.append("</g>")
    overlay = "\n".join(badges)
    out = re.sub(r'</svg\s*>', lambda _m: overlay + "\n</svg>", svg_text, count=1, flags=re.IGNORECASE)
    out = re.sub(r'<svg\b', '<svg data-kc-indications="1"', out, count=1, flags=re.IGNORECASE)
    return out

class AcgRequest(BaseModel):
    birth: BirthInput
    prefs: PrefsInput = Field(default_factory=PrefsInput)
    city: str = "New York, USA"
    lat: float = 40.7128
    lon: float = -74.0060
    angles: list[str] = Field(default_factory=lambda: ["MC", "IC", "ASC", "DSC"])
    planets: list[str] = Field(default_factory=lambda: [
        "Sun", "Moon", "Mercury", "Venus", "Mars", "Jupiter", "Saturn", "Uranus", "Neptune", "Pluto"
    ])
    house_system: str = "Placidus"


# === ANTH_ACG_ANY_PAYLOAD_V2_START ===
def _anth_v2_wrap_lon(lon: float) -> float:
    x = ((float(lon) + 180.0) % 360.0) - 180.0
    return 180.0 if (x == -180.0 and float(lon) > 0.0) else x


def _anth_v2_extract_pts(seg) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    if not isinstance(seg, (list, tuple)):
        return out
    for p in seg:
        if isinstance(p, (list, tuple)) and len(p) >= 2:
            out.append((float(p[0]), float(p[1])))
        elif isinstance(p, dict) and "lon" in p and "lat" in p:
            out.append((float(p["lon"]), float(p["lat"])))
    return out


def _anth_v2_repack(pts: list[tuple[float, float]], sample_pt) -> list:
    if isinstance(sample_pt, dict):
        return [{"lon": round(lo, 4), "lat": round(la, 4)} for lo, la in pts]
    if isinstance(sample_pt, tuple):
        return [(round(lo, 4), round(la, 4)) for lo, la in pts]
    return [[round(lo, 4), round(la, 4)] for lo, la in pts]


def _anth_v2_split_180(pts: list[tuple[float, float]]) -> list[list[tuple[float, float]]]:
    if len(pts) < 2:
        return [pts] if pts else []
    segs: list[list[tuple[float, float]]] = []
    cur: list[tuple[float, float]] = [pts[0]]
    for i in range(1, len(pts)):
        lo0, la0 = pts[i - 1]
        lo1, la1 = pts[i]
        diff = lo1 - lo0
        if abs(diff) > 180.0:
            if diff > 180.0:
                d_adj = (lo1 - 360.0) - lo0
                t = (-180.0 - lo0) / d_adj if abs(d_adj) > 1e-9 else 0.5
                lc = la0 + max(0.0, min(1.0, t)) * (la1 - la0)
                cur.append((-180.0, round(lc, 4)))
                if len(cur) >= 2:
                    segs.append(cur)
                cur = [(180.0, round(lc, 4)), (lo1, la1)]
            else:
                d_adj = (lo1 + 360.0) - lo0
                t = (180.0 - lo0) / d_adj if abs(d_adj) > 1e-9 else 0.5
                lc = la0 + max(0.0, min(1.0, t)) * (la1 - la0)
                cur.append((180.0, round(lc, 4)))
                if len(cur) >= 2:
                    segs.append(cur)
                cur = [(-180.0, round(lc, 4)), (lo1, la1)]
        else:
            cur.append((lo1, la1))
    if len(cur) >= 2:
        segs.append(cur)
    return segs


def _anth_v2_extend_planet_entry(info: dict) -> None:
    import math as _m
    if not isinstance(info, dict):
        return

    # Find actual key names (case-insensitive: MC/mc, IC/ic, ASC/asc/asc_segs, DSC/dsc/dsc_segs)
    kmap: dict[str, str] = {}
    for k in info.keys():
        kl = str(k).lower()
        if kl in ("mc", "mc_segs", "mc_lines"):
            kmap["MC"] = k
        elif kl in ("ic", "ic_segs", "ic_lines"):
            kmap["IC"] = k
        elif kl in ("asc", "asc_segs", "asc_lines"):
            kmap["ASC"] = k
        elif kl in ("dsc", "dsc_segs", "dsc_lines"):
            kmap["DSC"] = k

    if not kmap:
        return

    def _as_seg_list(val):
        """Normalize either [[pt, pt], ...] or [pt, pt] into (list_of_segs, was_flat)."""
        if not isinstance(val, list) or not val:
            return [], False
        first = val[0]
        if isinstance(first, dict) and "lon" in first:
            return [val], True
        if isinstance(first, (list, tuple)) and len(first) >= 2 and isinstance(first[0], (int, float)):
            return [val], True
        return val, False

    sample_pt = [0.0, 0.0]
    for canon in ("MC", "IC", "ASC", "DSC"):
        if canon in kmap:
            segs, _ = _as_seg_list(info.get(kmap[canon]))
            if segs and segs[0]:
                sample_pt = segs[0][0]
                break

    # 1. Extend MC & IC meridians to full [-90, +90]
    mc_lon = None
    if isinstance(info.get("mc_lon"), (int, float)):
        mc_lon = float(info["mc_lon"])
    for canon in ("MC", "IC"):
        if canon not in kmap:
            continue
        raw_val = info.get(kmap[canon])
        segs, was_flat = _as_seg_list(raw_val)
        if not segs:
            continue
        pts = _anth_v2_extract_pts(segs[0])
        if not pts:
            continue
        lon_val = pts[0][0]
        if canon == "MC":
            mc_lon = lon_val
        elif canon == "IC" and mc_lon is None:
            mc_lon = _anth_v2_wrap_lon(lon_val + 180.0)
        full_m = [(lon_val, float(lt)) for lt in range(-90, 91, 5)]
        repacked = _anth_v2_repack(full_m, sample_pt)
        info[kmap[canon]] = repacked if was_flat else [repacked]

    if mc_lon is None:
        return

    # 2. Recover exact tan(dec) from ASC/DSC curves and extend to polar turnaround +/-(90 - |dec|)
    asc_pts = []
    dsc_pts = []
    if "ASC" in kmap:
        segs_a, _ = _as_seg_list(info.get(kmap["ASC"]))
        asc_pts = [pt for sg in segs_a for pt in _anth_v2_extract_pts(sg)]
    if "DSC" in kmap:
        segs_d, _ = _as_seg_list(info.get(kmap["DSC"]))
        dsc_pts = [pt for sg in segs_d for pt in _anth_v2_extract_pts(sg)]

    ref_pts = asc_pts if asc_pts else dsc_pts
    if len(ref_pts) < 4:
        return

    tan_ds = []
    for lo, la in ref_pts:
        if 15.0 <= abs(la) <= 65.0:
            h_deg = _anth_v2_wrap_lon(lo - mc_lon)
            td = -_m.cos(_m.radians(h_deg)) / _m.tan(_m.radians(la))
            if abs(td) < 5.0:
                tan_ds.append(td)
    if not tan_ds:
        for lo, la in ref_pts:
            if 5.0 <= abs(la) <= 72.0:
                h_deg = _anth_v2_wrap_lon(lo - mc_lon)
                td = -_m.cos(_m.radians(h_deg)) / _m.tan(_m.radians(la))
                if abs(td) < 5.0:
                    tan_ds.append(td)
    if not tan_ds:
        return
    tan_ds.sort()
    tan_dec = tan_ds[len(tan_ds) // 2]
    dec_deg = _m.degrees(_m.atan(tan_dec))
    phi_max = min(89.8, max(0.5, 90.0 - abs(dec_deg) - 0.02))

    def _hlon(phi_deg: float, sgn: float) -> float | None:
        v = -_m.tan(_m.radians(phi_deg)) * tan_dec
        if v < -1.0 or v > 1.0:
            return None
        return _anth_v2_wrap_lon(mc_lon + sgn * _m.degrees(_m.acos(max(-1.0, min(1.0, v)))))

    def _best_sign(pts_chk: list[tuple[float, float]]) -> tuple[float, float]:
        bs, be = -1.0, 999.0
        for sgn in (-1.0, 1.0):
            errs = []
            for lo, la in pts_chk:
                if abs(la) <= phi_max - 0.5:
                    pr = _hlon(la, sgn)
                    if pr is not None:
                        errs.append(abs(_anth_v2_wrap_lon(pr - lo)))
            if errs:
                errs.sort()
                med = errs[len(errs) // 2]
                if med < be:
                    be, bs = med, sgn
        return bs, be

    lat_grid: list[float] = [-phi_max]
    for d in (0.15, 0.4, 0.8, 1.5, 2.5):
        if -phi_max + d < -_m.floor(phi_max - 3.0):
            lat_grid.append(-phi_max + d)
    for lt in range(int(-_m.floor(phi_max - 2.0)), int(_m.floor(phi_max - 2.0)) + 1, 2):
        if -phi_max < lt < phi_max:
            lat_grid.append(float(lt))
    for d in (2.5, 1.5, 0.8, 0.4, 0.15):
        if phi_max - d > _m.floor(phi_max - 3.0):
            lat_grid.append(phi_max - d)
    lat_grid.append(phi_max)
    lat_grid = sorted(set(round(x, 4) for x in lat_grid))

    for canon, raw_pts in (("ASC", asc_pts), ("DSC", dsc_pts)):
        if not raw_pts or canon not in kmap:
            continue
        _, was_flat = _as_seg_list(info.get(kmap[canon]))
        sgn, err = _best_sign(raw_pts)
        if err > 1.5:
            continue
        fpts = []
        for lt in lat_grid:
            lo_c = _hlon(lt, sgn)
            if lo_c is not None:
                fpts.append((lo_c, lt))
        if len(fpts) >= 2:
            if was_flat:
                info[kmap[canon]] = _anth_v2_repack(fpts, sample_pt)
            else:
                segs = _anth_v2_split_180(fpts)
                info[kmap[canon]] = [_anth_v2_repack(sg, sample_pt) for sg in segs if len(sg) >= 2]


def _anth_extend_any_acg_payload(payload):
    """Recursively locate and extend ACG line containers inside any /api/... ACG JSON response."""
    if not isinstance(payload, dict):
        return payload
    for key in ("lines", "acg_lines", "curves", "planetary_lines", "planet_lines"):
        cont = payload.get(key)
        if isinstance(cont, dict):
            for v in cont.values():
                if isinstance(v, dict):
                    _anth_v2_extend_planet_entry(v)
        elif isinstance(cont, list):
            for item in cont:
                if isinstance(item, dict):
                    _anth_v2_extend_planet_entry(item)
    return payload
# === ANTH_ACG_ANY_PAYLOAD_V2_END ===

@app.post("/api/western/acg")
def api_western_acg(
    req: AcgRequest,
    _user: dict[str, Any] | None = Depends(_require_authenticated_user),
):
    import math as _m
    import skyfield_ephem as _swe
    try:
        jhd = _build_jhd(req.birth)
        ut_hour = jhd.hour + jhd.minute / 60.0 + jhd.second / 3600.0 - float(jhd.tz_hours)
        jd_ut = float(_swe.julday(jhd.year, jhd.month, jhd.day, ut_hour))
        _d_gmst = jd_ut - 2451545.0
        _t_gmst = _d_gmst / 36525.0
        gmst_deg = (
            280.46061837
            + 360.98564736629 * _d_gmst
            + 0.000387933 * _t_gmst * _t_gmst
            - (_t_gmst ** 3) / 38710000.0
        ) % 360.0
        eps_deg = 23.439291 - 0.0130042 * _t_gmst

        rashis = [
            "Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
            "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces",
        ]
        hsys_map = {
            "Placidus": b"P", "Koch": b"K", "Whole Sign": b"W", "Equal House": b"E",
            "Campanus": b"C", "Regiomontanus": b"R", "Porphyry": b"O",
        }
        h_code = hsys_map.get(str(req.house_system or "Placidus"), b"P")

        def _deg_to_sign_dms(deg_val: float) -> str:
            d360 = float(deg_val) % 360.0
            s_idx = int(d360 // 30) % 12
            rem = d360 % 30.0
            dd = int(rem)
            mm = int((rem - dd) * 60)
            ss = int(((rem - dd) * 60 - mm) * 60)
            return f"{rashis[s_idx]} {dd:02d}\u00b0{mm:02d}'{ss:02d}\""

        def _norm_lon(deg_val: float) -> float:
            return ((float(deg_val) + 180.0) % 360.0) - 180.0

        def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
            r_km = 6371.0
            p1, p2 = _m.radians(lat1), _m.radians(lat2)
            dp = _m.radians(lat2 - lat1)
            dl = _m.radians(lon2 - lon1)
            h = _m.sin(dp / 2) ** 2 + _m.cos(p1) * _m.cos(p2) * (_m.sin(dl / 2) ** 2)
            return round(2.0 * r_km * _m.asin(_m.sqrt(max(0.0, min(1.0, h)))), 0)

        def _split_dateline(pts: list[dict[str, float]]) -> list[list[dict[str, float]]]:
            if not pts:
                return []
            segs: list[list[dict[str, float]]] = [[pts[0]]]
            for pt in pts[1:]:
                if abs(pt["lon"] - segs[-1][-1]["lon"]) > 160.0:
                    segs.append([pt])
                else:
                    segs[-1].append(pt)
            return [s for s in segs if len(s) >= 2]

        def _ecl_to_eq(lon_d: float, lat_d: float = 0.0) -> tuple[float, float]:
            lam = _m.radians(lon_d)
            bet = _m.radians(lat_d)
            ep = _m.radians(eps_deg)
            sin_dec = _m.sin(bet) * _m.cos(ep) + _m.cos(bet) * _m.sin(ep) * _m.sin(lam)
            dec_d = _m.degrees(_m.asin(max(-1.0, min(1.0, sin_dec))))
            ra_d = _m.degrees(_m.atan2(_m.sin(lam) * _m.cos(ep) - _m.tan(bet) * _m.sin(ep), _m.cos(lam))) % 360.0
            return ra_d, dec_d

        def _analytical_chiron_lon(jd_v: float) -> float:
            d = jd_v - 2451545.0
            t = d / 36525.0
            sun_m = _m.radians((357.52911 + 35999.05029 * t) % 360.0)
            sun_l = (280.46646 + 36000.76983 * t + 1.9146 * _m.sin(sun_m) + 0.02 * _m.sin(2.0 * sun_m)) % 360.0
            r_e = 1.00014 - 0.01671 * _m.cos(sun_m) - 0.00014 * _m.cos(2.0 * sun_m)
            e_l = _m.radians((sun_l + 180.0) % 360.0)
            xe, ye = r_e * _m.cos(e_l), r_e * _m.sin(e_l)
            m_rad = _m.radians((26.85 + 0.019449 * d) % 360.0)
            ecc = 0.3791
            ea = m_rad
            for _ in range(8):
                ea = m_rad + ecc * _m.sin(ea)
            ta = 2.0 * _m.atan2(_m.sqrt(1.0 + ecc) * _m.sin(ea * 0.5), _m.sqrt(1.0 - ecc) * _m.cos(ea * 0.5))
            rc = 13.698 * (1.0 - ecc * _m.cos(ea))
            u = ta + _m.radians(339.56)
            om = _m.radians(209.34)
            inc = _m.radians(6.931)
            xh = rc * (_m.cos(om) * _m.cos(u) - _m.sin(om) * _m.sin(u) * _m.cos(inc))
            yh = rc * (_m.sin(om) * _m.cos(u) + _m.cos(om) * _m.sin(u) * _m.cos(inc))
            return _m.degrees(_m.atan2(yh - ye, xh - xe)) % 360.0

        swe_bodies = {
            "Sun": _swe.SUN, "Moon": _swe.MOON, "Mercury": _swe.MERCURY,
            "Venus": _swe.VENUS, "Mars": _swe.MARS, "Jupiter": _swe.JUPITER,
            "Saturn": _swe.SATURN, "Uranus": _swe.URANUS, "Neptune": _swe.NEPTUNE,
            "Pluto": _swe.PLUTO, "NorthNode": _swe.TRUE_NODE, "North Node": _swe.TRUE_NODE,
            "Chiron": _swe.CHIRON,
        }
        planet_short = {
            "Sun": "Su", "Moon": "Mo", "Mercury": "Me", "Venus": "Ve",
            "Mars": "Ma", "Jupiter": "Ju", "Saturn": "Sa", "Uranus": "Ur",
            "Neptune": "Ne", "Pluto": "Pl", "NorthNode": "NN", "North Node": "NN", "Chiron": "Ch",
        }
        planet_colors = {
            "Sun": "#d97706", "Moon": "#334155", "Mercury": "#059669", "Venus": "#db2777",
            "Mars": "#dc2626", "Jupiter": "#b45309", "Saturn": "#1d4ed8", "Uranus": "#0284c7",
            "Neptune": "#4f46e5", "Pluto": "#7e22ce", "NorthNode": "#0f766e", "North Node": "#0f766e",
            "Chiron": "#9333ea",
        }
        influences = {
            "Sun": "Visibility, vitality, leadership, creative expression & confidence.",
            "Moon": "Emotional belonging, home comfort, public rapport & sensitivity.",
            "Mercury": "Communication, writing, commerce, learning & mental agility.",
            "Venus": "Relationships, harmony, beauty, social ease & financial flow.",
            "Mars": "Drive, ambition, courage, initiative & dynamic friction.",
            "Jupiter": "Expansion, optimism, abundance, teaching, higher learning & good fortune.",
            "Saturn": "Discipline, long-term mastery, responsibility & structural growth.",
            "Uranus": "Breakthroughs, independence, innovation & unexpected turning points.",
            "Neptune": "Imagination, spirituality, artistry & subtle intuition.",
            "Pluto": "Deep transformation, personal power, regeneration & psychological intensity.",
            "NorthNode": "Destiny connections, worldly pull & karmic acceleration.",
            "North Node": "Destiny connections, worldly pull & karmic acceleration.",
            "Chiron": "Healing, mentoring & turning experience into wisdom.",
        }
        angle_desc = {
            "MC": "Midheaven (Culminating) \u2014 Career zenith, public reputation, vocation & outward achievements.",
            "IC": "Imum Coeli (Nadir) \u2014 Private roots, domestic sanctuary, family & inner foundation.",
            "ASC": "Ascendant (Rising) \u2014 Personal presence, vitality, identity & bold new starts.",
            "DSC": "Descendant (Setting) \u2014 One-on-one partnerships, marriage, collaborations & clientele.",
        }

        with _COMPUTE_LOCK:
            natal_cusps, natal_ascmc = _swe.houses(jd_ut, float(jhd.lat_deg), float(jhd.lon_deg), h_code)
            reloc_cusps, reloc_ascmc = _swe.houses(jd_ut, float(req.lat), float(req.lon), h_code)

            inc_planets = req.planets or list(swe_bodies.keys())[:10]
            inc_angles = req.angles or ["MC", "IC", "ASC", "DSC"]
            eq_data: dict[str, tuple[float, float, float]] = {}
            for pl in inc_planets:
                bid = swe_bodies.get(pl)
                if bid is None:
                    continue
                try:
                    ec_lon = float(_swe.calc_ut(jd_ut, bid, _swe.FLG_SWIEPH)[0][0]) % 360.0
                    if pl in ("NorthNode", "North Node"):
                        ra_d, dec_d = _ecl_to_eq(ec_lon, 0.0)
                        eq_data[pl] = (ra_d, dec_d, ec_lon)
                    else:
                        eq_res = _swe.calc_ut(jd_ut, bid, _swe.FLG_SWIEPH | _swe.FLG_EQUATORIAL)[0]
                        eq_data[pl] = (float(eq_res[0]) % 360.0, float(eq_res[1]), ec_lon)
                except Exception:
                    if pl == "Chiron":
                        ec_lon = _analytical_chiron_lon(jd_ut)
                        ra_d, dec_d = _ecl_to_eq(ec_lon, 0.0)
                        eq_data[pl] = (ra_d, dec_d, ec_lon)

        lines_out = []
        nearby = []
        lat_samples = [float(x) for x in range(-90, 91, 3)]

        for pl, (ra_deg, dec_deg, _ec_lon) in eq_data.items():
            tan_dec = _m.tan(_m.radians(dec_deg))
            sh = planet_short.get(pl, pl[:2])
            p_col = planet_colors.get(pl, "#1e3a5f")
            p_dms = _deg_to_sign_dms(_ec_lon)
            for ang in inc_angles:
                pts: list[dict[str, float]] = []
                if ang == "MC":
                    lon_v = _norm_lon(ra_deg - gmst_deg)
                    pts = [{"lat": lt, "lon": round(lon_v, 3)} for lt in lat_samples]
                elif ang == "IC":
                    lon_v = _norm_lon(ra_deg + 180.0 - gmst_deg)
                    pts = [{"lat": lt, "lon": round(lon_v, 3)} for lt in lat_samples]
                else:
                    for lt in lat_samples:
                        val = -_m.tan(_m.radians(lt)) * tan_dec
                        if -1.0 <= val <= 1.0:
                            h_deg = _m.degrees(_m.acos(val))
                            lon_v = _norm_lon((ra_deg - h_deg - gmst_deg) if ang == "ASC" else (ra_deg + h_deg - gmst_deg))
                            pts.append({"lat": lt, "lon": round(lon_v, 3)})

                segs = _split_dateline(pts)
                if not segs:
                    continue
                lines_out.append({
                    "planet": pl,
                    "short": sh,
                    "label": f"{sh}-{ang}",
                    "angle": ang,
                    "color": p_col,
                    "sign_dms": p_dms,
                    "segments": segs,
                })

                best_pt = min(pts, key=lambda q: _haversine_km(float(req.lat), float(req.lon), q["lat"], q["lon"]))
                dist_km = _haversine_km(float(req.lat), float(req.lon), best_pt["lat"], best_pt["lon"])
                orb_deg = round(dist_km / 111.0, 2)
                if orb_deg <= 4.0:
                    dlon = _norm_lon(best_pt["lon"] - float(req.lon))
                    dir_ew = "East" if dlon >= 0 else "West"
                    nearby.append({
                        "line": f"{sh} {pl} {ang}",
                        "orb": f"{orb_deg:.2f}\u00b0",
                        "distance": f"{int(dist_km)} km {dir_ew}",
                        "influence": influences.get(pl, ""),
                        "_sort_orb": orb_deg,
                        "_ang_desc": angle_desc.get(ang, ""),
                    })

        nearby.sort(key=lambda x: x["_sort_orb"])
        top_near = nearby[:10]

        def _house_of_lon(lon_v: float, cusps_seq) -> int:
            c = [float(cusps_seq[i]) % 360.0 for i in range(12)]
            x = float(lon_v) % 360.0
            for i in range(12):
                a = c[i]
                b = c[(i + 1) % 12]
                if a < b:
                    if a <= x < b:
                        return i + 1
                else:
                    if x >= a or x < b:
                        return i + 1
            return 1

        delin_lines = [
            f"WESTERN ASTROCARTOGRAPHY (ACG) & RELOCATION REPORT: {(jhd.name or 'NATIVE').upper()}",
            "=" * 74,
            f"Birth Data         : {jhd.year:04d}-{jhd.month:02d}-{jhd.day:02d} {jhd.hour:02d}:{jhd.minute:02d} (UTC{jhd.tz_hours:+g}) \u2014 {jhd.place}",
            f"Target Destination : {req.city} (Lat: {float(req.lat):.4f}\u00b0, Lon: {float(req.lon):.4f}\u00b0)",
            f"House System       : {req.house_system} (Tropical Zodiac)",
            "",
            "1. RELOCATED ANGULAR AXES (ASCENDANT & MIDHEAVEN SHIFT)",
            "-" * 74,
            f"  Natal Ascendant  : {_deg_to_sign_dms(natal_ascmc[0]):24s} -->  Relocated Ascendant : {_deg_to_sign_dms(reloc_ascmc[0])}",
            f"  Natal Midheaven  : {_deg_to_sign_dms(natal_ascmc[1]):24s} -->  Relocated Midheaven : {_deg_to_sign_dms(reloc_ascmc[1])}",
            "",
            "2. ACTIVE ASTROCARTOGRAPHY LINES AT THIS LOCATION (WITHIN 4.0\u00b0 ORB)",
            "-" * 74,
        ]
        if top_near:
            for item in top_near:
                delin_lines.append(f"  \u2605 {item['line']:18s} | Orb: {item['orb']} (~{item['distance']})")
                delin_lines.append(f"    {item['_ang_desc']} | {item['influence']}")
                delin_lines.append("")
        else:
            delin_lines.append("  No planetary ACG line within 4.0\u00b0 orb of this destination. Click near any line on the map to inspect.")
            delin_lines.append("")

        delin_lines.append("3. RELOCATED PLANETARY HOUSE PLACEMENTS")
        delin_lines.append("-" * 74)
        for pl, (_ra, _dec, ec_lon) in eq_data.items():
            nh = _house_of_lon(ec_lon, natal_cusps)
            rh = _house_of_lon(ec_lon, reloc_cusps)
            delin_lines.append(f"  {pl:10s}: {_deg_to_sign_dms(ec_lon):20s} | Natal H{nh:<2d} --> Relocated H{rh}")

        clean_near = [
            {"line": x["line"], "orb": x["orb"], "distance": x["distance"], "influence": x["influence"]}
            for x in top_near
        ]
        return _anth_extend_any_acg_payload({
            "ok": True,
            "city": req.city,
            "lat": float(req.lat),
            "lon": float(req.lon),
            "lines": _anth_extend_acg_lines_full_globe(lines_out),
            "nearby_lines": clean_near,
            "delineation_text": "\n".join(delin_lines),
        })
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"ACG calculation error: {exc}") from exc
# === ANTH_ACG_FULL_SPAN_V1_START ===
def _anth_wrap_lon_180(lon: float) -> float:
    x = ((float(lon) + 180.0) % 360.0) - 180.0
    return 180.0 if x == -180.0 and float(lon) > 0 else x


def _anth_split_antimeridian_pts(pts: list[tuple[float, float]]) -> list[list[tuple[float, float]]]:
    """Split a (lon, lat) polyline cleanly at +/-180 deg, inserting exact border crossings."""
    if len(pts) < 2:
        return [pts] if pts else []
    segs: list[list[tuple[float, float]]] = []
    cur: list[tuple[float, float]] = [pts[0]]
    for i in range(1, len(pts)):
        lon0, lat0 = pts[i - 1]
        lon1, lat1 = pts[i]
        diff = lon1 - lon0
        if abs(diff) > 180.0:
            # Interpolate exact +/-180 border crossing so line reaches left/right navy edges cleanly
            if diff > 180.0:
                # Wrapped from near -180 to near +180 (moving westward)
                d_adj = (lon1 - 360.0) - lon0
                t = (-180.0 - lon0) / d_adj if abs(d_adj) > 1e-9 else 0.5
                lat_cross = lat0 + max(0.0, min(1.0, t)) * (lat1 - lat0)
                cur.append((-180.0, round(lat_cross, 4)))
                if len(cur) >= 2:
                    segs.append(cur)
                cur = [(180.0, round(lat_cross, 4)), (lon1, lat1)]
            else:
                # Wrapped from near +180 to near -180 (moving eastward)
                d_adj = (lon1 + 360.0) - lon0
                t = (180.0 - lon0) / d_adj if abs(d_adj) > 1e-9 else 0.5
                lat_cross = lat0 + max(0.0, min(1.0, t)) * (lat1 - lat0)
                cur.append((180.0, round(lat_cross, 4)))
                if len(cur) >= 2:
                    segs.append(cur)
                cur = [(-180.0, round(lat_cross, 4)), (lon1, lat1)]
        else:
            cur.append((lon1, lat1))
    if len(cur) >= 2:
        segs.append(cur)
    return segs


def _anth_extract_pt_list(seg) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    if not isinstance(seg, (list, tuple)):
        return out
    for p in seg:
        if isinstance(p, (list, tuple)) and len(p) >= 2:
            out.append((float(p[0]), float(p[1])))
        elif isinstance(p, dict) and "lon" in p and "lat" in p:
            out.append((float(p["lon"]), float(p["lat"])))
    return out


def _anth_repack_pts(pts: list[tuple[float, float]], sample_pt) -> list:
    if isinstance(sample_pt, dict):
        return [{"lon": round(lo, 4), "lat": round(la, 4)} for lo, la in pts]
    if isinstance(sample_pt, tuple):
        return [(round(lo, 4), round(la, 4)) for lo, la in pts]
    return [[round(lo, 4), round(la, 4)] for lo, la in pts]


def _anth_extend_acg_lines_full_globe(acg_lines: dict) -> dict:
    """Extend MC/IC lines to full [-90, +90] latitude and ASC/DSC curves to their
    exact spherical polar turnaround latitude +/-(90 - |dec|) without altering ephemeris accuracy."""
    import math as _m
    if not isinstance(acg_lines, dict):
        return acg_lines

    for _bname, info in acg_lines.items():
        if not isinstance(info, dict):
            continue

        # Detect point representation style (tuple, list, or dict)
        sample_pt = [0.0, 0.0]
        for ang_k in ("MC", "IC", "ASC", "DSC"):
            segs = info.get(ang_k) or []
            if segs and isinstance(segs, list) and segs[0]:
                sample_pt = segs[0][0]
                break

        # 1. Extend MC & IC vertical meridians to full pole-to-pole [-90, +90]
        mc_lon = None
        for ang_k in ("MC", "IC"):
            segs = info.get(ang_k)
            if not segs or not isinstance(segs, list):
                continue
            pts = _anth_extract_pt_list(segs[0])
            if not pts:
                continue
            lon_val = pts[0][0]
            if ang_k == "MC":
                mc_lon = lon_val
            elif ang_k == "IC" and mc_lon is None:
                mc_lon = _anth_wrap_lon_180(lon_val + 180.0)
            full_meridian = [(lon_val, float(lat)) for lat in range(-90, 91, 5)]
            info[ang_k] = [_anth_repack_pts(full_meridian, sample_pt)]

        if mc_lon is None:
            continue

        # 2. Recover exact tan(dec) from existing ASC/DSC points & verify fit (< 0.4 deg)
        asc_raw_pts = [pt for seg in (info.get("ASC") or []) for pt in _anth_extract_pt_list(seg)]
        dsc_raw_pts = [pt for seg in (info.get("DSC") or []) for pt in _anth_extract_pt_list(seg)]
        ref_pts = asc_raw_pts if asc_raw_pts else dsc_raw_pts
        if len(ref_pts) < 4:
            continue

        # Determine tan(dec) = -cos(H) / tan(phi) using mid-latitude points (18..62 deg)
        tan_d_vals: list[float] = []
        for lo, la in ref_pts:
            if 18.0 <= abs(la) <= 64.0:
                h_deg = _anth_wrap_lon_180(lo - mc_lon)
                td = -_m.cos(_m.radians(h_deg)) / _m.tan(_m.radians(la))
                if abs(td) < 5.0:
                    tan_d_vals.append(td)
        if not tan_d_vals:
            for lo, la in ref_pts:
                if 5.0 <= abs(la) <= 72.0:
                    h_deg = _anth_wrap_lon_180(lo - mc_lon)
                    td = -_m.cos(_m.radians(h_deg)) / _m.tan(_m.radians(la))
                    if abs(td) < 5.0:
                        tan_d_vals.append(td)
        if not tan_d_vals:
            continue
        tan_d_vals.sort()
        tan_dec = tan_d_vals[len(tan_d_vals) // 2]
        dec_deg = _m.degrees(_m.atan(tan_dec))
        phi_max = min(89.8, max(0.5, 90.0 - abs(dec_deg) - 0.02))

        # Verify formula sign & accuracy against existing ASC & DSC points
        def _horizon_lon(phi_deg: float, sign_h: float) -> float | None:
            val = -_m.tan(_m.radians(phi_deg)) * tan_dec
            if val < -1.0 or val > 1.0:
                return None
            h_rad = _m.acos(max(-1.0, min(1.0, val)))
            return _anth_wrap_lon_180(mc_lon + sign_h * _m.degrees(h_rad))

        def _fit_sign(pts_chk: list[tuple[float, float]]) -> tuple[float, float]:
            best_s, best_err = -1.0, 999.0
            for sgn in (-1.0, 1.0):
                errs = []
                for lo, la in pts_chk:
                    if abs(la) <= phi_max - 0.5:
                        pred = _horizon_lon(la, sgn)
                        if pred is not None:
                            errs.append(abs(_anth_wrap_lon_180(pred - lo)))
                if errs:
                    errs.sort()
                    med = errs[len(errs) // 2]
                    if med < best_err:
                        best_err, best_s = med, sgn
            return best_s, best_err

        # Build dense latitude grid reaching exact -phi_max .. +phi_max
        lat_grid: list[float] = [-phi_max]
        # Fine steps near south polar apex
        for d in (0.15, 0.4, 0.8, 1.5, 2.5):
            if -phi_max + d < -math.floor(phi_max - 3.0):
                lat_grid.append(-phi_max + d)
        lo_int = int(-math.floor(phi_max - 2.0))
        hi_int = int(math.floor(phi_max - 2.0))
        for lt in range(lo_int, hi_int + 1, 2):
            if -phi_max < lt < phi_max:
                lat_grid.append(float(lt))
        # Fine steps near north polar apex
        for d in (2.5, 1.5, 0.8, 0.4, 0.15):
            if phi_max - d > math.floor(phi_max - 3.0):
                lat_grid.append(phi_max - d)
        lat_grid.append(phi_max)
        lat_grid = sorted(set(round(x, 4) for x in lat_grid))

        for ang_k, raw_pts in (("ASC", asc_raw_pts), ("DSC", dsc_raw_pts)):
            if not raw_pts:
                continue
            sgn, err = _fit_sign(raw_pts)
            if err > 1.2:
                continue
            full_pts: list[tuple[float, float]] = []
            for lt in lat_grid:
                lo_c = _horizon_lon(lt, sgn)
                if lo_c is not None:
                    full_pts.append((lo_c, lt))
            if len(full_pts) >= 2:
                split_segs = _anth_split_antimeridian_pts(full_pts)
                info[ang_k] = [_anth_repack_pts(sg, sample_pt) for sg in split_segs if len(sg) >= 2]

    return acg_lines
# === ANTH_ACG_FULL_SPAN_V1_END ===
# === DESKTOP_ACG_KOORMA_PARITY_V2_END ===


# PHASE1_VEDIC_DESKTOP_UI_V1
try:
    from fastapi.staticfiles import StaticFiles as _AnthStaticFiles
    _static_dir = BASE_DIR / 'web_ui' / 'static'
    if _static_dir.is_dir():
        app.mount('/static', _AnthStaticFiles(directory=str(_static_dir)), name='static')
except Exception as _st_exc:
    print(f'[web_api] StaticFiles mount warning: {_st_exc}')

try:
    import vedic_ui_api as _vedic_ui_api
    app.include_router(_vedic_ui_api.create_vedic_router(), dependencies=[Depends(_require_astrologer_user)])
except Exception as _vui_exc:
    print(f'[web_api] vedic_ui_api router warning: {_vui_exc}')

# PHASE2_SYSTEMS_DESKTOP_UI_V1
try:
    import systems_ui_api as _systems_ui_api
    app.include_router(_systems_ui_api.create_systems_router(), dependencies=[Depends(_require_astrologer_user)])
except Exception as _sui_exc:
    import traceback as _tb_sui
    print(f'[web_api] systems_ui_api router warning: {_sui_exc}\n{_tb_sui.format_exc()}')


# === ANTH_KNOWLEDGE_HUB_WEB_V1_START ===
try:
    import knowledge_hub_ui_api as _kh_ui_api
    app.include_router(_kh_ui_api.create_knowledge_hub_router(
        base_dir=BASE_DIR,
        data_dir=DATA_DIR,
        birth_model=BirthInput,
        prefs_model=PrefsInput,
        build_jhd_fn=_build_jhd,
        compute_enriched_fn=_compute_enriched,
        require_user_dep=_require_authenticated_user,
        require_admin_dep=_require_astrologer_user,
    ))
except Exception as _kh_exc:
    print(f'[web_api] knowledge_hub_ui_api router warning: {_kh_exc}')
# === ANTH_KNOWLEDGE_HUB_WEB_V1_END ===
# PARITY_BATCH1_DESKTOP_UI_V1
try:
    import parity_batch1_api as _parity_batch1_api
    app.include_router(_parity_batch1_api.create_parity1_router(), dependencies=[Depends(_require_astrologer_user)])
except Exception as _pb1_exc:
    import traceback as _tb_pb1
    print(f'[web_api] parity_batch1_api router warning: {_pb1_exc}\n{_tb_pb1.format_exc()}')

# PARITY_BATCH2_DESKTOP_UI_V1
try:
    import parity_batch2_api as _parity_batch2_api
    app.include_router(_parity_batch2_api.create_parity2_router(), dependencies=[Depends(_require_astrologer_user)])
except Exception as _pb2_exc:
    import traceback as _tb_pb2
    print(f'[web_api] parity_batch2_api router warning: {_pb2_exc}\n{_tb_pb2.format_exc()}')

# INSTANT_ANSWERS_PORTAL_V1
try:
    import instant_answers_api as _instant_answers_api
    app.include_router(_instant_answers_api.create_instant_answers_router())
except Exception as _ia_exc:
    import traceback as _tb_ia
    print(f'[web_api] instant_answers_api router warning: {_ia_exc}\n{_tb_ia.format_exc()}')

# ADMIN_USERS_PORTAL_V1
try:
    import admin_users_api as _admin_users_api
    app.include_router(_admin_users_api.create_admin_users_router())
except Exception as _adm_exc:
    import traceback as _tb_adm
    print(f'[web_api] admin_users_api router warning: {_adm_exc}\n{_tb_adm.format_exc()}')

# FB_CC_V2 — Prevent Firebase Hosting CDN from caching auth, HTML pages, APIs, or 302 redirects
@app.middleware("http")
async def _fb_cc(req: Request, nxt):
    r = await nxt(req)
    if not req.url.path.startswith("/static/"):
        r.headers["Cache-Control"] = "private, no-store, no-cache, must-revalidate"
        r.headers["Vary"] = "Origin, Cookie, Authorization"
    return r

# === ANTH_PDF_FOOTER_GUARD_V1_START ===
_ANTH_PAPER_SIZES_MM: dict[str, tuple[float, float]] = {
    "A4": (210.0, 297.0),
    "Letter": (215.9, 279.4),
    "Legal": (215.9, 355.6),
    "A3": (297.0, 420.0),
    "A5": (148.0, 210.0),
    "A6": (105.0, 148.0),
    "B4": (250.0, 353.0),
    "B5": (176.0, 250.0),
    "B6": (125.0, 176.0),
    "JIS B4": (257.0, 364.0),
    "JIS B5": (182.0, 257.0),
    "Tabloid": (279.4, 431.8),
    "Executive": (184.15, 266.7),
    "Statement": (139.7, 215.9),
    "Folio": (215.9, 330.2),
    "Quarto": (215.0, 275.0),
    "C5": (162.0, 229.0),
    "Royal Octavo": (156.0, 234.0),
}


def _anth_pdf_esc(txt: str) -> str:
    s = str(txt or "").replace("\u2014", "-").replace("\u2013", "-").replace("\u2192", "->").replace("\u00b7", "|")
    s = s.encode("latin-1", errors="ignore").decode("latin-1").strip()
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _anth_helv_w(text: str, sz: float, bold: bool = False) -> float:
    b = 0.54 if bold else 0.50
    return sz * sum(
        0.28 if c in "ilI1|.,:;!' " else (0.80 if c in "mwMW@" else ((0.66 if bold else 0.62) if c.isupper() else b))
        for c in text
    )


def _anth_build_vector_overlay_pdf(pw: float, ph: float, idx: int, total: int, brand: str, hdr: str, draw_border: bool) -> bytes:
    import io as _io
    compact = (pw < 390.0)
    m = 8.0 if compact else 12.0
    gap = 2.0 if compact else 2.5
    il = ib = m + gap
    iw, ih = max(40.0, pw - 2.0 * il), max(40.0, ph - 2.0 * ib)
    f_sz = 6.2 if compact else 7.3
    p_sz = 6.4 if compact else 7.5
    eff_brand = "Destiny Hints | https://DestinyHints.com" if compact else brand

    cmds = ["q"]
    if draw_border:
        hh = 13.5 if compact else 15.5
        hy = ph - ib - hh
        hp = f"Page {idx} of {total}"
        cmds += [
            f"0.06 0.20 0.36 RG 1.0 w {m:.2f} {m:.2f} {pw - 2*m:.2f} {ph - 2*m:.2f} re S",
            f"0.5 w {il:.2f} {ib:.2f} {iw:.2f} {ih:.2f} re S",
            f"0.94 0.96 0.99 rg {il+0.8:.2f} {hy:.2f} {max(20.0, iw-1.6):.2f} {hh-0.5:.2f} re f",
            f"0.72 0.79 0.87 RG 0.5 w {il+0.8:.2f} {hy:.2f} m {il+iw-0.8:.2f} {hy:.2f} l S",
            f"0.06 0.20 0.36 rg BT /AnthFtrBold {f_sz:.1f} Tf {il+5:.2f} {hy+4.0:.2f} Td ({_anth_pdf_esc(hdr[:80])}) Tj ET",
            f"BT /AnthFtrReg {f_sz:.1f} Tf {max(il+60, il+iw-5-_anth_helv_w(hp, f_sz)):.2f} {hy+4.0:.2f} Td ({_anth_pdf_esc(hp)}) Tj ET",
        ]

    # Always draw crisp white-backed bottom footer bar on EVERY page
    bh = 15.0 if compact else 18.0
    fy = (ib + 0.5) if draw_border else 10.0
    fl = (il + 0.8) if draw_border else (m + 2.0)
    fw = (iw - 1.6) if draw_border else max(40.0, pw - 2.0 * (m + 2.0))
    pstr = f"||  Page {idx} of {total}"
    rx = max(fl + 80.0, fl + fw - 5.0 - _anth_helv_w(pstr, p_sz, True))
    # Auto-shorten brand if needed so it never touches page counter
    if fl + 5.0 + _anth_helv_w(eff_brand, f_sz, False) > (rx - 6.0):
        eff_brand = "Destiny Hints | https://DestinyHints.com"
    if fl + 5.0 + _anth_helv_w(eff_brand, f_sz, False) > (rx - 6.0):
        eff_brand = "DestinyHints.com"

    cmds += [
        f"1 1 1 rg {fl:.2f} {fy:.2f} {fw:.2f} {bh:.2f} re f",
        f"0.68 0.76 0.84 RG 0.6 w {fl:.2f} {fy+bh:.2f} m {fl+fw:.2f} {fy+bh:.2f} l S",
        f"0.14 0.21 0.30 rg BT /AnthFtrReg {f_sz:.1f} Tf {fl+5:.2f} {fy+4.8:.2f} Td ({_anth_pdf_esc(eff_brand)}) Tj ET",
        f"0.06 0.20 0.36 rg BT /AnthFtrBold {p_sz:.1f} Tf {rx:.2f} {fy+4.8:.2f} Td ({_anth_pdf_esc(pstr)}) Tj ET",
        "Q",
    ]

    st = ("\n".join(cmds) + "\n").encode("latin-1")
    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        f"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {pw:.2f} {ph:.2f}] /Resources << /Font << /AnthFtrReg 4 0 R /AnthFtrBold 5 0 R >> >> /Contents 6 0 R >>\nendobj\n".encode("latin-1"),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>\nendobj\n",
        f"6 0 obj\n<< /Length {len(st)} >>\nstream\n".encode("latin-1") + st + b"endstream\nendobj\n",
    ]
    buf, offs = _io.BytesIO(), [0]
    buf.write(b"%PDF-1.4\n")
    for o in objs:
        offs.append(buf.tell())
        buf.write(o)
    xref = buf.tell()
    buf.write(f"xref\n0 {len(objs)+1}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offs[1:]:
        buf.write(f"{off:010d} 00000 n \n".encode("latin-1"))
    buf.write(f"trailer\n<< /Size {len(objs)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("latin-1"))
    return buf.getvalue()


def _anth_finalize_pdf_bytes(pdf_bytes: bytes, page_size: str = "A4", page_orientation: str = "Portrait") -> bytes:
    """Enforce target Paper Size & Orientation and stamp vector Destiny Hints footer (pypdf 7.0+ safe)."""
    import io as _io
    if len(pdf_bytes) < 200 or not pdf_bytes.startswith(b"%PDF"):
        return pdf_bytes
    try:
        try:
            from pypdf import PdfReader as _PR, PdfWriter as _PW, Transformation as _TR
        except ImportError:
            from PyPDF2 import PdfReader as _PR, PdfWriter as _PW, Transformation as _TR  # type: ignore

        key = next((k for k in _ANTH_PAPER_SIZES_MM if k.lower() == str(page_size or "A4").strip().lower()), "A4")
        bw_mm, bh_mm = _ANTH_PAPER_SIZES_MM[key]
        is_land = str(page_orientation or "Portrait").strip().lower() == "landscape"
        tw_mm, th_mm = (bh_mm, bw_mm) if is_land else (bw_mm, bh_mm)
        tw_pt = round(tw_mm * 72.0 / 25.4, 2)
        th_pt = round(th_mm * 72.0 / 25.4, 2)

        rdr = _PR(_io.BytesIO(pdf_bytes))
        total = len(rdr.pages)
        if total == 0:
            return pdf_bytes

        p0 = rdr.pages[0]
        p0_w, p0_h = float(p0.mediabox.width), float(p0.mediabox.height)
        size_matches = (abs(p0_w - tw_pt) <= 8.0 and abs(p0_h - th_pt) <= 8.0)
        _stamp_tag = f"v5:{key}:{'L' if is_land else 'P'}:{total}"
        _meta_tag = str((getattr(rdr, "metadata", None) or {}).get("/AnthFooterStamped", ""))
        if size_matches and _meta_tag == _stamp_tag:
            return pdf_bytes

        brand = "Destiny Hints by GSPari Labs (Ganesh Solutions) | https://DestinyHints.com"
        hdr = "Destiny Hints - Horoscope Report"
        writer = _PW()
        resized_any = False

        for idx, page in enumerate(rdr.pages, start=1):
            ll_x = float(page.mediabox.left)
            ll_y = float(page.mediabox.bottom)
            pw = float(page.mediabox.width)
            ph = float(page.mediabox.height)

            if abs(pw - tw_pt) > 8.0 or abs(ph - th_pt) > 8.0:
                resized_any = True
                pad_lr = 14.0 if tw_pt >= 390.0 else 9.0
                pad_bot = 22.0 if tw_pt >= 390.0 else 18.0
                pad_top = (14.0 if idx == 1 else 26.0) if tw_pt >= 390.0 else 16.0
                avail_w = max(40.0, tw_pt - 2.0 * pad_lr)
                avail_h = max(40.0, th_pt - pad_bot - pad_top)
                sc = min(avail_w / max(1.0, pw), avail_h / max(1.0, ph))
                tx = pad_lr + (avail_w - pw * sc) * 0.5
                ty = pad_bot + (avail_h - ph * sc) * 0.5
                # Attach blank page to writer FIRST (pypdf 7.0+ requirement)
                target_pg = writer.add_blank_page(width=tw_pt, height=th_pt)
                op = _TR().translate(-ll_x, -ll_y).scale(sc, sc).translate(tx, ty)
                target_pg.merge_transformed_page(page, op)
                ll_x, ll_y, pw, ph = 0.0, 0.0, tw_pt, th_pt
            else:
                # Attach page to writer FIRST (pypdf 7.0+ requirement)
                target_pg = writer.add_page(page)

            draw_border = (idx > 1) if total > 1 else False
            ov_bytes = _anth_build_vector_overlay_pdf(pw, ph, idx, total, brand, hdr, draw_border)
            ov_pg = _PR(_io.BytesIO(ov_bytes)).pages[0]
            if ll_x or ll_y:
                ov_pg.mediabox.lower_left = (ll_x, ll_y)
                ov_pg.mediabox.upper_right = (ll_x + pw, ll_y + ph)
            try:
                target_pg.merge_page(ov_pg, over=True)
            except TypeError:
                target_pg.merge_page(ov_pg)

        try:
            writer.add_metadata({"/AnthFooterStamped": _stamp_tag})
        except Exception:
            pass
        out_buf = _io.BytesIO()
        writer.write(out_buf)
        res_bytes = out_buf.getvalue()
        if len(res_bytes) > 256:
            print(
                f"[PDF-FOOTER] Stamped {total} page(s) -> {key} {'Landscape' if is_land else 'Portrait'} "
                f"({tw_pt:.0f}x{th_pt:.0f}pt, resized={resized_any})"
            )
            return res_bytes
    except Exception as _exc:
        print(f"[PDF-FOOTER] Error stamping PDF: {type(_exc).__name__}: {_exc}")
    return pdf_bytes


def _install_anth_pdf_footer_guarantee() -> None:
    if getattr(app, "_anth_pdf_footer_guard_v2", False):
        return
    import gzip as _gz
    import json as _json

    class _AnthPdfFooterMiddlewareV2:
        def __init__(self, inner_app):
            self.inner_app = inner_app

        async def __call__(self, scope, receive, send):
            if scope.get("type") != "http":
                await self.inner_app(scope, receive, send)
                return
            path = str(scope.get("path") or "").lower()
            if not (path.startswith("/api/") or "/download" in path or "/pdf" in path):
                await self.inner_app(scope, receive, send)
                return

            # 1. Extract requested paper size & orientation from headers AND/OR JSON body
            hdr_sz = ""
            hdr_ori = ""
            for hk, hv in scope.get("headers") or []:
                kl = hk.lower()
                if kl == b"x-print-paper-size":
                    hdr_sz = hv.decode("latin1", errors="ignore").strip()
                elif kl == b"x-print-orientation":
                    hdr_ori = hv.decode("latin1", errors="ignore").strip()

            body_bytes = b""
            replay_needed = False
            if scope.get("method") == "POST" and (not hdr_sz or not hdr_ori):
                chunks_in = []
                while True:
                    msg = await receive()
                    if msg.get("type") == "http.request":
                        ch = msg.get("body", b"")
                        if ch:
                            chunks_in.append(ch)
                        if not msg.get("more_body", False):
                            break
                    elif msg.get("type") == "http.disconnect":
                        return
                body_bytes = b"".join(chunks_in)
                replay_needed = True
                try:
                    jobj = _json.loads(body_bytes.decode("utf-8", errors="ignore"))
                    if isinstance(jobj, dict):
                        opts_sub = jobj.get("print_options") if isinstance(jobj.get("print_options"), dict) else (jobj.get("options") if isinstance(jobj.get("options"), dict) else {})
                        hdr_sz = hdr_sz or str(jobj.get("page_size") or jobj.get("paper_size") or opts_sub.get("page_size") or "").strip()
                        hdr_ori = hdr_ori or str(jobj.get("page_orientation") or jobj.get("orientation") or opts_sub.get("page_orientation") or "").strip()
                except Exception:
                    pass

            _sess_ck = b""
            for _ck_k, _ck_v in scope.get("headers") or []:
                if _ck_k.lower() == b"cookie":
                    _sess_ck = _ck_v
                    break
            _pref_store = getattr(app, "_anth_sess_print_prefs", None)
            if _pref_store is None:
                _pref_store = {}
                app._anth_sess_print_prefs = _pref_store
            if hdr_sz or hdr_ori:
                _prev = _pref_store.get(_sess_ck) or _pref_store.get(b"__last__") or ("A4", "Portrait")
                req_sz = hdr_sz or _prev[0]
                req_ori = hdr_ori or _prev[1]
                _pref_store[_sess_ck] = (req_sz, req_ori)
                _pref_store[b"__last__"] = (req_sz, req_ori)
            else:
                req_sz, req_ori = _pref_store.get(_sess_ck) or _pref_store.get(b"__last__") or ("A4", "Portrait")

            sent_in = False
            async def _replay_receive():
                nonlocal sent_in
                if not replay_needed:
                    return await receive()
                if not sent_in:
                    sent_in = True
                    return {"type": "http.request", "body": body_bytes, "more_body": False}
                return {"type": "http.request", "body": b"", "more_body": False}

            # Propagate prefs into print_manager ContextVar for the duration of this request
            pm_tok = None
            pm_mod = None
            try:
                import print_manager as _pm_ref
                if hasattr(_pm_ref, "set_request_print_prefs"):
                    pm_mod = _pm_ref
                    pm_tok = _pm_ref.set_request_print_prefs(req_sz, req_ori)
            except Exception:
                pass

            is_pdf = False
            is_gzip = False
            start_msg = None
            out_chunks = []

            async def _intercept_send(message):
                nonlocal is_pdf, is_gzip, start_msg
                mtype = message.get("type")
                if mtype == "http.response.start":
                    status = int(message.get("status", 200))
                    hdrs = list(message.get("headers") or [])
                    ct = ""
                    ce = ""
                    for k, v in hdrs:
                        kl = k.lower()
                        if kl == b"content-type":
                            ct = v.decode("latin1", errors="ignore").lower()
                        elif kl == b"content-encoding":
                            ce = v.decode("latin1", errors="ignore").lower()
                    if any(k in path for k in ("report", "print", "pdf", "download")):
                        print(f"[PRINT-TRACE] {scope.get('method')} {path} -> status={status} ct={ct!r} prefs=({req_sz}, {req_ori})")
                    if status == 200 and ("application/pdf" in ct or ("octet-stream" in ct and any(k in path for k in ("report", "print", "pdf", "download")))):
                        is_pdf = True
                        is_gzip = ("gzip" in ce)
                        start_msg = {"status": status, "headers": hdrs}
                        return
                    await send(message)
                    return

                if mtype == "http.response.body" and is_pdf:
                    part = message.get("body", b"")
                    if part:
                        out_chunks.append(part)
                    if not message.get("more_body", False):
                        raw = b"".join(out_chunks)
                        if is_gzip or raw.startswith(b"\x1f\x8b"):
                            try:
                                raw = _gz.decompress(raw)
                                is_gzip = True
                            except Exception:
                                pass
                        final_pdf = _anth_finalize_pdf_bytes(raw, page_size=req_sz, page_orientation=req_ori)
                        out_hdrs = [
                            (k, v) for k, v in start_msg["headers"]
                            if k.lower() not in (b"content-length", b"content-encoding")
                        ]
                        out_hdrs.append((b"content-length", str(len(final_pdf)).encode("ascii")))
                        await send({"type": "http.response.start", "status": start_msg["status"], "headers": out_hdrs})
                        await send({"type": "http.response.body", "body": final_pdf, "more_body": False})
                    return

                await send(message)

            try:
                await self.inner_app(scope, _replay_receive, _intercept_send)
            finally:
                if pm_mod is not None and pm_tok is not None:
                    pm_mod.reset_request_print_prefs(pm_tok)

    app.add_middleware(_AnthPdfFooterMiddlewareV2)
    app._anth_pdf_footer_guard_v2 = True


_install_anth_pdf_footer_guarantee()
# === ANTH_PDF_FOOTER_GUARD_V1_END ===

# === ANTH_PRINT_SPEED_OPT_V1_START ===
def _install_anth_print_speed_optimizations() -> None:
    import hashlib as _hl
    import threading as _th
    import time as _tm
    from collections import OrderedDict as _OD
    from pathlib import Path as _P

    # 1. Sidereal-mode-aware LRU memoization for skyfield_ephem (speeds up cold multi-section prints)
    try:
        import skyfield_ephem as _swe
        if not getattr(_swe, "_anth_memo_installed", False):
            _ephem_lock = _th.Lock()
            _ephem_tls = _th.local()
            _calc_cache: _OD = _OD()
            _house_cache: _OD = _OD()
            _ayan_cache: _OD = _OD()
            _MAX_EPHEM = 8192

            _orig_set_sid = _swe.set_sid_mode
            _orig_calc_ut = _swe.calc_ut
            _orig_houses = _swe.houses
            _orig_houses_ex = getattr(_swe, "houses_ex", None)
            _orig_get_ayan = getattr(_swe, "get_ayanamsa_ut", None)
            _flg_sid = int(getattr(_swe, "FLG_SIDEREAL", 65536))

            def _sid_key():
                return getattr(_ephem_tls, "sid_key", ("default",))

            def _clone_val(v):
                if isinstance(v, list):
                    return [_clone_val(x) for x in v]
                if isinstance(v, tuple):
                    return tuple(_clone_val(x) for x in v)
                return v

            def _lru_get(cache_obj, key):
                with _ephem_lock:
                    val = cache_obj.get(key)
                    if val is not None:
                        cache_obj.move_to_end(key)
                        return _clone_val(val)
                return None

            def _lru_put(cache_obj, key, val):
                stored = _clone_val(val)
                with _ephem_lock:
                    cache_obj[key] = stored
                    cache_obj.move_to_end(key)
                    while len(cache_obj) > _MAX_EPHEM:
                        cache_obj.popitem(last=False)

            def _wrapped_set_sid_mode(*args, **kwargs):
                _ephem_tls.sid_key = (args, tuple(sorted(kwargs.items())))
                return _orig_set_sid(*args, **kwargs)

            def _wrapped_calc_ut(jd_ut, ipl, iflag=0):
                sk = _sid_key() if (int(iflag) & _flg_sid) else None
                key = (float(jd_ut), int(ipl), int(iflag), sk)
                hit = _lru_get(_calc_cache, key)
                if hit is not None:
                    return hit
                res = _orig_calc_ut(jd_ut, ipl, iflag)
                _lru_put(_calc_cache, key, res)
                return res

            def _wrapped_houses(jd_ut, lat, lon, hsys=b"P"):
                hk = hsys.decode("latin1") if isinstance(hsys, (bytes, bytearray)) else str(hsys)
                key = ("h", float(jd_ut), float(lat), float(lon), hk)
                hit = _lru_get(_house_cache, key)
                if hit is not None:
                    return hit
                res = _orig_houses(jd_ut, lat, lon, hsys)
                _lru_put(_house_cache, key, res)
                return res

            _swe.set_sid_mode = _wrapped_set_sid_mode
            _swe.calc_ut = _wrapped_calc_ut
            _swe.houses = _wrapped_houses

            if callable(_orig_houses_ex):
                def _wrapped_houses_ex(jd_ut, lat, lon, hsys=b"P", iflag=0):
                    hk = hsys.decode("latin1") if isinstance(hsys, (bytes, bytearray)) else str(hsys)
                    sk = _sid_key() if (int(iflag) & _flg_sid) else None
                    key = ("hx", float(jd_ut), float(lat), float(lon), hk, int(iflag), sk)
                    hit = _lru_get(_house_cache, key)
                    if hit is not None:
                        return hit
                    res = _orig_houses_ex(jd_ut, lat, lon, hsys, iflag)
                    _lru_put(_house_cache, key, res)
                    return res
                _swe.houses_ex = _wrapped_houses_ex

            if callable(_orig_get_ayan):
                def _wrapped_get_ayan(jd_ut):
                    key = (float(jd_ut), _sid_key())
                    hit = _lru_get(_ayan_cache, key)
                    if hit is not None:
                        return hit
                    res = _orig_get_ayan(jd_ut)
                    _lru_put(_ayan_cache, key, res)
                    return res
                _swe.get_ayanamsa_ut = _wrapped_get_ayan

            _swe._anth_memo_installed = True
    except Exception:
        pass

    # 2. Pure-ASGI Report Response Cache + Timing Profiler for /api/report/* & /api/print*
    if not getattr(app, "_anth_print_cache_installed", False):
        _resp_lock = _th.Lock()
        _resp_cache: _OD = _OD()
        _MAX_RESP = 24
        _TTL_SEC = 900.0
        _MAX_BYTES = 18 * 1024 * 1024
        _base = _P(__file__).resolve().parent
        _watch_files = (
            _base / "data" / "data_custom" / "user_yogas_remedies.csv",
            _base / "data_config" / "app_settings.csv",
        )

        def _data_stamp() -> str:
            parts = []
            for fp in _watch_files:
                try:
                    st = fp.stat()
                    parts.append(f"{st.st_mtime_ns}:{st.st_size}")
                except OSError:
                    parts.append("0")
            return "|".join(parts)

        class _AnthReportCacheMiddleware:
            def __init__(self, inner_app):
                self.inner_app = inner_app

            async def __call__(self, scope, receive, send):
                if scope.get("type") != "http" or scope.get("method") != "POST":
                    await self.inner_app(scope, receive, send)
                    return

                path = str(scope.get("path") or "")
                low_path = path.lower()
                if not ("/api/report" in low_path or "/api/print" in low_path):
                    await self.inner_app(scope, receive, send)
                    return

                t0 = _tm.perf_counter()
                body_chunks = []
                while True:
                    msg = await receive()
                    if msg.get("type") == "http.request":
                        chunk = msg.get("body", b"")
                        if chunk:
                            body_chunks.append(chunk)
                        if not msg.get("more_body", False):
                            break
                    elif msg.get("type") == "http.disconnect":
                        return
                body_bytes = b"".join(body_chunks)

                # Scope cache per session cookie + payload + CSV mtimes
                cookie_val = b""
                for hk, hv in scope.get("headers") or []:
                    if hk.lower() == b"cookie":
                        cookie_val = hv
                        break
                h = _hl.sha256()
                h.update(path.encode("utf-8"))
                h.update(b"\x00")
                h.update(body_bytes)
                h.update(b"\x00")
                h.update(cookie_val)
                h.update(b"\x00")
                h.update(_data_stamp().encode("utf-8"))
                for _hk, _hv in scope.get("headers") or []:
                    if _hk.lower() in (b"x-print-paper-size", b"x-print-orientation"):
                        h.update(b"|" + _hk.lower() + b"=" + _hv)
                cache_key = h.hexdigest()

                now_ts = _tm.time()
                cached_entry = None
                with _resp_lock:
                    ent = _resp_cache.get(cache_key)
                    if ent is not None:
                        if (now_ts - ent["ts"]) <= _TTL_SEC:
                            _resp_cache.move_to_end(cache_key)
                            cached_entry = ent
                        else:
                            _resp_cache.pop(cache_key, None)

                if cached_entry is not None:
                    dt_ms = (_tm.perf_counter() - t0) * 1000.0
                    hdrs = [
                        (k, v) for k, v in cached_entry["headers"]
                        if k.lower() not in (b"x-report-cache", b"x-print-time-ms")
                    ]
                    hdrs.append((b"x-report-cache", b"HIT"))
                    hdrs.append((b"x-print-time-ms", f"{dt_ms:.1f}".encode("ascii")))
                    await send({"type": "http.response.start", "status": cached_entry["status"], "headers": hdrs})
                    await send({"type": "http.response.body", "body": cached_entry["body"], "more_body": False})
                    print(f"[PRINT-PERF] {path} -> {dt_ms:.1f}ms (CACHE HIT, {len(cached_entry['body']) // 1024} KB)")
                    return

                sent_body = False
                async def _replay_receive():
                    nonlocal sent_body
                    if not sent_body:
                        sent_body = True
                        return {"type": "http.request", "body": body_bytes, "more_body": False}
                    return {"type": "http.request", "body": b"", "more_body": False}

                cap_status = 500
                cap_headers = []
                cap_chunks = []
                cap_size = 0

                async def _capture_send(message):
                    nonlocal cap_status, cap_headers, cap_size
                    mtype = message.get("type")
                    if mtype == "http.response.start":
                        cap_status = int(message.get("status", 200))
                        cap_headers = list(message.get("headers") or [])
                        dt_ms = (_tm.perf_counter() - t0) * 1000.0
                        out_hdrs = list(cap_headers)
                        out_hdrs.append((b"x-report-cache", b"MISS"))
                        out_hdrs.append((b"x-print-time-ms", f"{dt_ms:.1f}".encode("ascii")))
                        await send({"type": "http.response.start", "status": cap_status, "headers": out_hdrs})
                        return
                    if mtype == "http.response.body":
                        part = message.get("body", b"")
                        if part and cap_size <= _MAX_BYTES:
                            cap_chunks.append(part)
                            cap_size += len(part)
                        await send(message)
                        if not message.get("more_body", False):
                            dt_sec = _tm.perf_counter() - t0
                            if cap_status == 200 and 0 < cap_size <= _MAX_BYTES:
                                full_body = b"".join(cap_chunks)
                                with _resp_lock:
                                    _resp_cache[cache_key] = {
                                        "ts": _tm.time(),
                                        "status": cap_status,
                                        "headers": cap_headers,
                                        "body": full_body,
                                    }
                                    _resp_cache.move_to_end(cache_key)
                                    while len(_resp_cache) > _MAX_RESP:
                                        _resp_cache.popitem(last=False)
                            print(f"[PRINT-PERF] {path} -> {dt_sec:.2f}s (CACHE MISS, status={cap_status}, {cap_size // 1024} KB)")
                        return
                    await send(message)

                await self.inner_app(scope, _replay_receive, _capture_send)

        app.add_middleware(_AnthReportCacheMiddleware)

        # 3. Add GZip compression for large HTML/SVG report payloads if not already present
        try:
            from starlette.middleware.gzip import GZipMiddleware as _GZipMW
            has_gzip = any(getattr(m, "cls", None) is _GZipMW for m in getattr(app, "user_middleware", []))
            if not has_gzip:
                app.add_middleware(_GZipMW, minimum_size=1024)
        except Exception:
            pass

        app._anth_print_cache_installed = True


_install_anth_print_speed_optimizations()
# === ANTH_PRINT_SPEED_OPT_V1_END ===

# === ANTH_OWNER_ADMIN_CONSOLE_V1_START ===
try:
    import admin_console_api as _anth_admin_api
    def _anth_admin_get_session_user(_req):
        for _fn_name in ('_get_optional_user', '_get_current_user_optional', '_current_user_from_request', '_extract_user_from_request', '_get_session_user'):
            _fn = globals().get(_fn_name)
            if callable(_fn):
                try:
                    _u = _fn(_req)
                    if isinstance(_u, dict) and _u.get('email'):
                        return _u
                except Exception:
                    pass
        _req_fn = globals().get('_require_authenticated_user')
        if callable(_req_fn):
            try:
                _u = _req_fn(_req)
                if isinstance(_u, dict) and _u.get('email'):
                    return _u
            except Exception:
                pass
        _vfn = globals().get('_verify_session_token')
        if callable(_vfn):
            _cnames = [globals().get(k) for k in ('SESSION_COOKIE_NAME', 'SESSION_COOKIE', 'AUTH_COOKIE_NAME') if isinstance(globals().get(k), str)]
            for _cn in _cnames + list(_req.cookies.keys()):
                _tok = _req.cookies.get(_cn)
                if _tok:
                    try:
                        _u = _vfn(_tok)
                        if isinstance(_u, dict) and _u.get('email'):
                            return _u
                    except Exception:
                        pass
        return None
    def _anth_admin_reload_subs():
        for _rfn_name in ('_clear_subscriptions_cache', '_invalidate_subscriptions_cache', '_reload_subscriptions'):
            _rfn = globals().get(_rfn_name)
            if callable(_rfn):
                _rfn()
                return
    _anth_admin_api.install_admin_console(
        app=app,
        base_dir=BASE_DIR,
        data_dir=DATA_DIR,
        web_ui_dir=BASE_DIR / 'web_ui',
        get_session_user_fn=_anth_admin_get_session_user,
        on_subscriptions_changed=_anth_admin_reload_subs,
    )
except Exception as _adm_exc:
    print('[web_api] admin_console_api mount warning:', _adm_exc)
# === ANTH_OWNER_ADMIN_CONSOLE_V1_END ===

# === ANTH_RAZORPAY_PAYMENTS_V1 ===
try:
    import razorpay_payments_api as _anth_rzp_api
    app.include_router(_anth_rzp_api.router)
except Exception as _rzp_exc:
    print('[web_api] razorpay_payments_api mount warning:', _rzp_exc)


# === ANTH_FULL_LIFE_REPORT_WEB_V1 ===
@app.get("/life-report", response_class=HTMLResponse)
def serve_full_life_report(request: Request):
    # ANTH_WEB_LR_COMING_SOON_GUARD_V1
    try:
        import instant_answers_api as _ia_lr_flag
        _lr_enabled_flag = _ia_lr_flag._is_life_report_enabled() if hasattr(_ia_lr_flag, "_is_life_report_enabled") else False
    except Exception:
        _lr_enabled_flag = False
    _lr_user_chk = _verify_session_token(request.cookies.get(SESSION_COOKIE_NAME))
    if (not _lr_enabled_flag) and (not (_lr_user_chk and _lr_user_chk.get("is_admin"))):
        return RedirectResponse(url="/landing-home?mode=life_report#signin-box", status_code=302)
    _guest_ok = False
    _q_oid = (request.query_params.get("order") or "").strip()
    _q_tok = (request.query_params.get("tok") or "").strip()
    if _q_oid and _q_tok:
        try:
            import instant_answers_api as _ia_lr
            _guest_ok = bool(_ia_lr.verify_order_access_token_for_id(_q_oid, _q_tok))
        except Exception:
            _guest_ok = False
    if _is_auth_required() and not _guest_ok:
        user = _verify_session_token(request.cookies.get(SESSION_COOKIE_NAME))
        if not user:
            return RedirectResponse(url="/?mode=life_report#signin-box", status_code=302)
        if not (user.get("can_instant") or user.get("can_astrologer") or user.get("is_admin")):
            return RedirectResponse(url="/astrologer?denied=instant", status_code=302)
    return _serve_html_candidates(
        (BASE_DIR / "web_ui" / "life_report.html", BASE_DIR / "life_report.html"),
        "<h1>Destiny Hints Full Life Report</h1><p>life_report.html not found.</p>",
    )

try:
    import full_life_report_api as _flr_api
    app.include_router(_flr_api.router)
except Exception as _flr_exc:
    print(f"[web_api] full_life_report_api router warning: {_flr_exc}")


# === ANTH_LANDING_HOME_DIRECT_V1 ===
@app.get("/landing-home", response_class=HTMLResponse)
def serve_landing_home_direct():
    return _serve_html_candidates(
        (BASE_DIR / "web_ui" / "landing.html", BASE_DIR / "landing.html"),
        "<h1>Destiny Hints</h1><p>landing.html not found.</p>",
    )

# === ANTH_WEB_LR_STRICT_LOCK_V2 ===
_LR_COMING_SOON_HTML_V2 = '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Full Life Report — Available Soon · Destiny Hints</title><style>body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#f6f3ee;font-family:"Segoe UI",system-ui,sans-serif;color:#1c1917;padding:20px;}.card{max-width:520px;width:100%;background:#fff;border:1.5px solid #f59e0b;border-radius:16px;padding:32px 26px;text-align:center;box-shadow:0 12px 34px rgba(28,25,23,.08);}.pill{display:inline-block;padding:4px 12px;border-radius:999px;background:#fef3c7;color:#92400e;font-size:12px;font-weight:800;letter-spacing:.5px;text-transform:uppercase;margin-bottom:12px;}h1{margin:0 0 8px;font-size:24px;color:#7c2d12;}p{margin:0 0 20px;font-size:14.5px;color:#57534e;line-height:1.6;}.btn{display:inline-block;padding:11px 20px;border-radius:10px;background:#7c2d12;color:#fffbeb;text-decoration:none;font-weight:800;font-size:14px;}</style></head><body><div class="card"><div class="pill">⏳ Coming Soon</div><h1>Full Life Report Will Be Available Soon</h1><p>We are finalizing the presentation and chronological timeline of our Full Life Report from Destiny Hints (powered by GSPari Labs). Please check back shortly, or explore Instant Answers in the meantime.</p><a class="btn" href="/landing-home">← Return to Destiny Hints</a></div></body></html>'


def _is_life_report_unlocked_for_request(request: Request) -> bool:
    try:
        import instant_answers_api as _ia_f
        if hasattr(_ia_f, "_is_life_report_enabled") and _ia_f._is_life_report_enabled():
            return True
    except Exception:
        pass
    # Strict opt-in ONLY: even Owner/Admin sees "Available Soon" unless explicitly passing ?preview_life=1
    wants_preview = (
        (request.query_params.get("preview_life") or "").strip() == "1"
        or (request.headers.get("x-preview-life") or "").strip() == "1"
    )
    if wants_preview:
        try:
            u = _verify_session_token(request.cookies.get(SESSION_COOKIE_NAME))
            if u and u.get("is_admin"):
                return True
        except Exception:
            pass
    return False


@app.middleware("http")
async def _enforce_life_report_coming_soon_mw(request: Request, call_next):
    p = request.url.path or ""
    if p == "/life-report" or p.startswith("/life-report/") or p.startswith("/api/life-report"):
        if not _is_life_report_unlocked_for_request(request):
            if p.startswith("/api/"):
                from fastapi.responses import JSONResponse as _LRJsonResp
                return _LRJsonResp(
                    status_code=503,
                    content={"detail": "Full Life Report will be available soon. Please check back shortly."},
                )
            return HTMLResponse(
                content=_LR_COMING_SOON_HTML_V2,
                status_code=200,
                headers={"Cache-Control": "no-store, max-age=0"},
            )
    return await call_next(request)

# === ANTH_LEARNER_25CHARTS_WEB_V1 ===
def _get_user_chart_limit(user: dict[str, Any] | None) -> int | None:
    if not user or user.get("is_admin"):
        return None
    plan = str(user.get("plan") or "").strip().lower()
    if "learner" in plan:
        raw = os.environ.get("ASTRO_LEARNER_MAX_CHARTS", "25").strip()
        try:
            return max(1, int(raw))
        except Exception:
            return 25
    return None


def _chart_identity_tuple(b: dict[str, Any]) -> tuple[str, str, str]:
    nm = str(b.get("name") or "").strip().lower()
    dt = str(b.get("date") or "").strip()
    tm = str(b.get("time") or "").strip()[:5]
    return (nm, dt, tm)


def _chart_exists_in_list(existing: list[dict[str, Any]], b_dict: dict[str, Any], key_hint: str = "") -> bool:
    kh = str(key_hint or b_dict.get("key") or "").strip()
    target_id = _chart_identity_tuple(b_dict)
    for item in existing:
        if not isinstance(item, dict):
            continue
        if kh and str(item.get("key") or "").strip() == kh:
            return True
        if target_id[0] and target_id[1] and _chart_identity_tuple(item) == target_id:
            return True
    return False


if "_auto_save_user_chart" in globals():
    _orig_auto_save_user_chart_lrn25 = _auto_save_user_chart

    def _auto_save_user_chart(user, birth_dict, *args, **kwargs):
        limit = _get_user_chart_limit(user)
        if limit is not None and isinstance(birth_dict, dict):
            try:
                existing = _load_user_charts(user, query="")
            except Exception:
                existing = []
            if len(existing) >= limit and not _chart_exists_in_list(existing, birth_dict):
                src = str(kwargs.get("source_type") or "").strip().lower()
                # Allow viewing/computing a chart on-screen without crashing, while refusing to save a 26th chart
                if src == "computed":
                    return None
                raise HTTPException(
                    status_code=403,
                    detail=(
                        f"Astrologer Learner plan allows up to {limit} saved charts "
                        f"({len(existing)}/{limit} used). Delete an older chart or upgrade to Astrologer Pro for unlimited charts."
                    ),
                )
        return _orig_auto_save_user_chart_lrn25(user, birth_dict, *args, **kwargs)


@app.middleware("http")
async def _enforce_learner_chart_quota_mw(request: Request, call_next):
    p = request.url.path or ""
    if request.method == "POST" and p in ("/api/chart/upload-jhd", "/api/chart/upload-batch"):
        try:
            u = _verify_session_token(_extract_session_token(request))
            limit = _get_user_chart_limit(u)
            if limit is not None:
                existing = _load_user_charts(u, query="")
                if len(existing) >= limit:
                    from fastapi.responses import JSONResponse as _QJsonResp
                    return _QJsonResp(
                        status_code=403,
                        content={
                            "detail": (
                                f"Astrologer Learner plan allows up to {limit} saved charts "
                                f"({len(existing)}/{limit} used). Delete an older chart or upgrade to Astrologer Pro for unlimited charts."
                            )
                        },
                    )
        except Exception:
            pass
    return await call_next(request)


# === ANTH_ADMIN_GCP_BILLING_MOUNT_V1 ===
try:
    import admin_gcp_billing_api as _gcp_bill_api
    app.include_router(_gcp_bill_api.router)
except Exception as _gcpb_exc:
    print(f"[web_api] admin_gcp_billing_api router warning: {_gcpb_exc}")

# === ANTH_RESEARCH_USER_ISOLATION_MW_V1 ===
@app.middleware("http")
async def _bind_research_user_scope_mw(request: Request, call_next):
    _tok = None
    _rwa_m = None
    try:
        import research_workstation_api as _rwa_m
        if hasattr(_rwa_m, "set_active_research_user"):
            if _is_auth_required():
                _raw_tok = _extract_session_token(request)
                _u = _verify_session_token(_raw_tok) if _raw_tok else None
                if _u:
                    _tok = _rwa_m.set_active_research_user(_u)
                else:
                    _tok = _rwa_m.set_active_research_user({"email": "", "is_admin": False, "is_guest": True})
            else:
                _tok = _rwa_m.set_active_research_user(None)
    except Exception:
        _tok = None
    try:
        return await call_next(request)
    finally:
        if _rwa_m is not None and _tok is not None:
            _rwa_m.reset_active_research_user(_tok)

# === ANTH_UNIFIED_LEGAL_ROUTES_V2_START ===
import gzip as _gzip_leg

_DH_CONSENT_LOG_HEADERS = [
    "timestamp_utc",
    "timestamp_ist",
    "event_type",
    "email",
    "order_id",
    "payment_id",
    "product_or_mode",
    "terms_version",
    "checkbox_verified",
    "ip",
    "user_agent",
    "referer",
]
_DH_PDF_FOOTER_MARKER = "dh-pdf-legal-footer-v1"
_DH_PDF_FOOTER_SNIPPET = (
    '<div id="dh-pdf-legal-footer-v1" '
    'style="margin:18px auto 6px;padding:7px 11px;border-top:1px solid #cbd5e1;'
    'font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;font-size:10.5px;'
    'line-height:1.42;color:#475569;text-align:center;page-break-inside:avoid;">'
    '<strong>Disclaimer:</strong> Interpretive astrological &amp; AI-assisted output by '
    '<strong>Destiny Hints (Ganesh Solutions / GSPari Labs)</strong> &mdash; for entertainment, '
    'spiritual reflection, study &amp; practitioner reference only; not medical, legal, financial, '
    'or psychological advice. Use constitutes acceptance of '
    '<a href="https://destinyhints.com/terms" style="color:#752b0e;text-decoration:underline;">'
    'destinyhints.com/terms</a>.</div>'
)
_DH_PRINT_ROUTE_PREFIXES = (
    "/api/print",
    "/api/panchang/print",
    "/api/instant/",
    "/api/life-report/",
    "/instant",
    "/life-report",
    "/print",
)


def _dh_stamp_disclaimer_html(html_str: str) -> str:
    if not isinstance(html_str, str) or len(html_str) < 120:
        return html_str
    if _DH_PDF_FOOTER_MARKER in html_str:
        return html_str
    low = html_str.lower()
    idx = low.rfind("</body>")
    if idx != -1:
        return html_str[:idx] + "\n" + _DH_PDF_FOOTER_SNIPPET + "\n" + html_str[idx:]
    if "<div" in low or "<table" in low or "<section" in low:
        return html_str + "\n" + _DH_PDF_FOOTER_SNIPPET
    return html_str


def _dh_append_consent_audit_async(row: dict) -> None:
    def _worker() -> None:
        try:
            import admin_console_api as _aca_leg
            _st = _aca_leg.CsvStorageBackend(data_dir=DATA_DIR)
            _st.append_row("auth/terms_consent_log.csv", _DH_CONSENT_LOG_HEADERS, row, max_rows=25000)
            try:
                import user_folder_store as _ufs_con
                _ufs_con.mirror_user_consent(str(row.get("email") or ""), row, async_write=False)
            except Exception:
                pass
        except Exception:
            pass
    try:
        threading.Thread(target=_worker, daemon=True).start()
    except Exception:
        pass


def _dh_decode_body_for_inspect(orig_resp, raw_bytes: bytes) -> tuple[bytes, str, bool]:
    """
    Safely decode response bytes when Starlette GZipMiddleware ran inside call_next().
    Returns (plain_bytes, content_encoding_lower, can_safely_modify).
    """
    cenc = (orig_resp.headers.get("content-encoding") or "").strip().lower()
    if cenc == "gzip" or (not cenc and raw_bytes[:2] == b"\x1f\x8b"):
        try:
            return (_gzip_leg.decompress(raw_bytes), "gzip", True)
        except Exception:
            return (raw_bytes, cenc or "gzip", False)
    if cenc:
        return (raw_bytes, cenc, False)
    return (raw_bytes, "", True)


def _dh_clone_response_with_body(orig_resp, new_body: bytes, media_type: str | None = None, keep_encoding: bool = True):
    from fastapi.responses import Response as _LegRawResp
    new_resp = _LegRawResp(
        content=new_body,
        status_code=orig_resp.status_code,
        media_type=media_type or orig_resp.media_type,
    )
    skip_hdrs = (b"content-length",) if keep_encoding else (b"content-length", b"content-encoding")
    try:
        raw_hdrs = [
            (k, v) for (k, v) in getattr(orig_resp, "raw_headers", [])
            if k.lower() not in skip_hdrs
        ]
        raw_hdrs.append((b"content-length", str(len(new_body)).encode("ascii")))
        new_resp.raw_headers = raw_hdrs
    except Exception:
        skip_s = ("content-length",) if keep_encoding else ("content-length", "content-encoding")
        for k, v in orig_resp.headers.items():
            if k.lower() not in skip_s:
                new_resp.headers[k] = v
    return new_resp


@app.middleware("http")
async def _serve_unified_legal_pages_mw(request: Request, call_next):
    _p = (request.url.path or "").rstrip("/").lower()

    # 1. Serve unified Terms + 7-Day Refund + Privacy page on /terms, /privacy, /refund
    if request.method in ("GET", "HEAD") and _p in ("/terms", "/privacy", "/refund"):
        try:
            _terms_fp = Path(__file__).resolve().parent / "web_ui" / "terms.html"
            if _terms_fp.is_file():
                _sup_email = (os.environ.get("SUPPORT_EMAIL") or "consult@parishodana.xyz").strip()
                _sup_phone = (os.environ.get("SUPPORT_PHONE") or "+91 8074 192 876").strip()
                _sup_phone_tel = re.sub(r"[^+\d]", "", _sup_phone) or "+918074192876"
                _office_addr = (
                    os.environ.get("OFFICE_ADDRESS")
                    or "Flat No 304, Chalapathi Paradise, 2nd Line Venkataramana Colony, Guntur, Andhra Pradesh, India"
                ).strip()
                _html_out = (
                    _terms_fp.read_text(encoding="utf-8", errors="replace")
                    .replace("{{SUPPORT_EMAIL}}", _sup_email)
                    .replace("{{SUPPORT_PHONE}}", _sup_phone)
                    .replace("{{SUPPORT_PHONE_TEL}}", _sup_phone_tel)
                    .replace("{{OFFICE_ADDRESS}}", _office_addr)
                )
                from fastapi.responses import HTMLResponse as _LegalHtmlResp
                return _LegalHtmlResp(content=_html_out, headers={"Cache-Control": "no-cache"})
        except Exception:
            pass

    _hdr_ver = (request.headers.get("x-dh-terms-version") or "2026-12-25-unified").strip()[:40]
    _is_consent_evt = (
        request.method == "POST"
        and _p in ("/api/auth/google", "/api/payments/create-order", "/api/payments/verify")
    )

    resp = await call_next(request)
    if request.method in ("GET", "HEAD") and _p.startswith("/static/") and resp.status_code == 200:
        try:
            if "cache-control" not in resp.headers:
                resp.headers["Cache-Control"] = "public, max-age=86400"
        except Exception:
            pass

    # 2. Log server-side default/implied terms acceptance proof to auth/terms_consent_log.csv (GZip-safe, non-blocking)
    if _is_consent_evt and resp.status_code == 200:
        try:
            body_chunks = []
            async for chunk in resp.body_iterator:
                body_chunks.append(chunk)
            raw_bytes = b"".join(body_chunks)
            plain_bytes, _cenc, _can_mod = _dh_decode_body_for_inspect(resp, raw_bytes)
            payload = {}
            try:
                payload = json.loads(plain_bytes.decode("utf-8", errors="replace"))
            except Exception:
                payload = {}

            import datetime as _dt_leg
            _now_utc = _dt_leg.datetime.now(_dt_leg.timezone.utc)
            _now_ist = _now_utc.astimezone(_dt_leg.timezone(_dt_leg.timedelta(hours=5, minutes=30)))
            _u_obj = payload.get("user") if isinstance(payload, dict) and isinstance(payload.get("user"), dict) else {}
            _pf_obj = payload.get("prefill") if isinstance(payload, dict) and isinstance(payload.get("prefill"), dict) else {}
            _sess_u = None
            try:
                _rtok = _extract_session_token(request)
                _sess_u = _verify_session_token(_rtok) if _rtok else None
            except Exception:
                _sess_u = None
            _email = (
                (_u_obj.get("email") or "")
                or (payload.get("email") if isinstance(payload, dict) else "")
                or (_pf_obj.get("email") or "")
                or ((_sess_u or {}).get("email") or "")
            )
            _xff = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
            _ip = _xff or (request.client.host if request.client else "")
            _evt_name = (
                "google_signin" if _p == "/api/auth/google"
                else ("payment_order_created" if _p == "/api/payments/create-order" else "payment_verified")
            )
            _dh_append_consent_audit_async({
                "timestamp_utc": _now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "timestamp_ist": _now_ist.strftime("%Y-%m-%d %H:%M:%S IST"),
                "event_type": _evt_name,
                "email": str(_email or "guest").strip().lower(),
                "order_id": str((payload.get("order_id") or payload.get("razorpay_order_id") or "") if isinstance(payload, dict) else ""),
                "payment_id": str((payload.get("razorpay_payment_id") or payload.get("payment_id") or "") if isinstance(payload, dict) else ""),
                "product_or_mode": str((payload.get("product_type") or payload.get("mode") or payload.get("plan") or "") if isinstance(payload, dict) else ""),
                "terms_version": _hdr_ver,
                "checkbox_verified": "implied_by_use",
                "ip": _ip,
                "user_agent": (request.headers.get("user-agent") or "")[:160],
                "referer": (request.headers.get("referer") or "")[:160],
            })
            return _dh_clone_response_with_body(resp, raw_bytes, keep_encoding=True)
        except Exception:
            return resp

    # 3. Stamp compact 1-line Legal Disclaimer Footer onto every exported report / print HTML (GZip-safe!)
    _is_report_route = (
        resp.status_code == 200
        and (not _p.startswith("/api/admin"))
        and (not _p.startswith("/admin"))
        and any(_p == pref or _p.startswith(pref) for pref in _DH_PRINT_ROUTE_PREFIXES)
    )
    if _is_report_route:
        ctype = (resp.headers.get("content-type") or "").lower()
        if "text/html" in ctype or "application/json" in ctype:
            try:
                chunks = []
                async for chunk in resp.body_iterator:
                    chunks.append(chunk)
                raw_bytes = b"".join(chunks)
                plain_bytes, cenc, can_mod = _dh_decode_body_for_inspect(resp, raw_bytes)
                if not can_mod:
                    return _dh_clone_response_with_body(resp, raw_bytes, keep_encoding=True)

                if "text/html" in ctype:
                    txt = plain_bytes.decode("utf-8", errors="replace")
                    stamped = _dh_stamp_disclaimer_html(txt)
                    if stamped == txt:
                        return _dh_clone_response_with_body(resp, raw_bytes, keep_encoding=True)
                    out_bytes = stamped.encode("utf-8")
                    if cenc == "gzip":
                        out_bytes = _gzip_leg.compress(out_bytes, compresslevel=6)
                        return _dh_clone_response_with_body(resp, out_bytes, keep_encoding=True)
                    return _dh_clone_response_with_body(resp, out_bytes, keep_encoding=False)
                else:
                    try:
                        obj = json.loads(plain_bytes.decode("utf-8"))
                        if isinstance(obj, dict):
                            changed = False
                            for hkey in ("html", "print_html", "report_html", "document_html"):
                                if isinstance(obj.get(hkey), str) and len(obj[hkey]) >= 120:
                                    ns = _dh_stamp_disclaimer_html(obj[hkey])
                                    if ns != obj[hkey]:
                                        obj[hkey] = ns
                                        changed = True
                            if changed:
                                out_bytes = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                                if cenc == "gzip":
                                    out_bytes = _gzip_leg.compress(out_bytes, compresslevel=6)
                                    return _dh_clone_response_with_body(resp, out_bytes, keep_encoding=True)
                                return _dh_clone_response_with_body(resp, out_bytes, keep_encoding=False)
                    except Exception:
                        pass
                    return _dh_clone_response_with_body(resp, raw_bytes, keep_encoding=True)
            except Exception:
                return resp

    return resp
# === ANTH_UNIFIED_LEGAL_ROUTES_V2_END ===

# === ANTH_SUPPORT_MAINT_MOUNT_V1_START ===
try:
    import support_and_maint_api as _support_maint_mod
    _support_maint_mod.register_support_and_maint_routes(app)
except Exception as _sma_err:
    print(f"[WARN] support_and_maint_api mount skipped: {_sma_err}")
# === ANTH_SUPPORT_MAINT_MOUNT_V1_END ===


@app.get("/match-making")
def page_match_making():
    """DH_MATCH_MAKING_V1_2: Match Making & 3-Month Dual-Fit Muhurath UI."""
    from pathlib import Path as _DhPath
    from fastapi.responses import HTMLResponse as _DhHTML
    p = _DhPath(__file__).resolve().parent / "web_ui" / "match_making.html"
    if not p.is_file():
        return _DhHTML("<h3>match_making.html not found</h3>", status_code=404)
    return _DhHTML(p.read_text(encoding="utf-8", errors="replace"), headers={"Cache-Control": "no-store"})







# === DH_MATCH_MAKING_ROUTER_MOUNT_V1_6 ===
def _dh_mount_match_making_router_v1_6(_app):
    try:
        existing_paths = {getattr(r, "path", "") for r in getattr(_app, "routes", [])}
        if "/api/match-making/preview" in existing_paths:
            return
        import match_making_api as _dh_mm_mod
        _app.include_router(_dh_mm_mod.router)
        print("[DH_MATCH_MAKING] Mounted /api/match-making router OK")
    except Exception as _mm_err:
        import traceback as _dh_tb
        _err_msg = f"Match Making backend failed to load ({type(_mm_err).__name__}: {_mm_err}). Confirm match_making_api.py is uploaded to GitHub repo root."
        print("[DH_MATCH_MAKING][ERROR]", _err_msg)
        _dh_tb.print_exc()
        from fastapi.responses import JSONResponse as _DhJSON
        @_app.api_route("/api/match-making/{rest:path}", methods=["GET", "POST"])
        def _dh_mm_diag_fallback(rest: str = ""):
            return _DhJSON({"ok": False, "detail": _err_msg}, status_code=503)

_dh_mount_match_making_router_v1_6(app)
# === /DH_MATCH_MAKING_ROUTER_MOUNT_V1_6 ===

# === DH_MATCH_MAKING_LANDING_MW_V1_5 ===
_DH_MM_LANDING_INJECT_HTML_V15 = r"""
<!-- DH_MATCH_MAKING_V1_5 -->
<style id="dh-mm-inline-css">
  .dh-mm-hidden { display: none !important; }
  .dh-mm-expanded-grid { grid-template-columns: 1fr !important; }
  .dh-mm-expanded-card {
    grid-column: 1 / -1 !important;
    width: 100% !important;
    max-width: 1260px !important;
    margin-left: auto !important;
    margin-right: auto !important;
    overflow: visible !important;
    transition: all 0.2s ease;
  }
  .dhmm-ac-inflow {
    display: none;
    margin-top: 4px;
    background: #ffffff;
    border: 1.5px solid #2563eb;
    border-radius: 8px;
    max-height: 220px;
    overflow-y: auto;
    box-shadow: 0 8px 20px rgba(15,41,74,0.16);
    width: 100%;
    position: relative;
    z-index: 50;
  }
  .dhmm-ac-inflow-hdr {
    padding: 4px 10px;
    font-size: 10.5px;
    font-weight: 700;
    color: #1d4ed8;
    background: #eff6ff;
    border-bottom: 1px solid #dbeafe;
    display: flex;
    justify-content: space-between;
  }
  .dhmm-ac-inflow-item {
    padding: 7px 10px;
    font-size: 12.5px;
    cursor: pointer;
    border-bottom: 1px solid #f1f5f9;
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
    color: #0f294a;
    background: #ffffff;
  }
  .dhmm-ac-inflow-item:hover, .dhmm-ac-inflow-item.dhmm-hi {
    background: #eff6ff;
    color: #1d4ed8;
  }
  .dhmm-lbl-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 3px;
  }
  .dhmm-lbl-row label { margin-bottom: 0 !important; }
  .dhmm-browse-btn {
    border: none;
    background: #dbeafe;
    color: #1e40af;
    border-radius: 6px;
    padding: 1px 7px;
    font-size: 10.5px;
    font-weight: 700;
    cursor: pointer;
    font-family: inherit;
  }
  .dhmm-browse-btn:hover { background: #bfdbfe; }
  #dh-mm-inline-pane {
    padding: 18px 20px 20px;
    background: #ffffff;
    color: #0f294a;
    font-family: "Noto Sans", "Noto Sans Telugu", "Noto Sans Devanagari", "Segoe UI", sans-serif;
    box-sizing: border-box;
    text-align: left;
  }
  #dh-mm-inline-pane * { box-sizing: border-box; }
  .dhmm-modes { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-bottom: 14px; }
  .dhmm-mode-btn {
    border: 2px solid #cbd5e1; background: #f8fafc; border-radius: 10px; padding: 11px 14px;
    text-align: left; cursor: pointer; font-family: inherit; transition: all .15s;
  }
  .dhmm-mode-btn.active { border-color: #1d4ed8; background: #eff6ff; box-shadow: 0 3px 10px rgba(29,78,216,.14); }
  .dhmm-mode-t { font-weight: 800; font-size: 14px; color: #0f294a; }
  .dhmm-mode-s { font-size: 11.5px; color: #475569; margin-top: 2px; }
  .dhmm-pair { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
  @media (max-width: 860px) { .dhmm-pair, .dhmm-modes, .dhmm-prefs { grid-template-columns: 1fr !important; } }
  .dhmm-box { background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 11px; padding: 14px 15px; }
  .dhmm-box-hdr {
    display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px;
    padding-bottom: 6px; border-bottom: 1px solid #dbeafe;
  }
  .dhmm-box-hdr h4 { margin: 0; font-size: 14px; font-weight: 800; color: #1d4ed8; }
  .dhmm-reset {
    background: #fff; border: 1px solid #cbd5e1; color: #475569; border-radius: 7px;
    padding: 3px 9px; font-size: 11.5px; font-weight: 700; cursor: pointer; font-family: inherit;
  }
  .dhmm-row4 { display: grid; grid-template-columns: 1.4fr 0.85fr 1.15fr 1.05fr; gap: 8px; margin-bottom: 9px; }
  .dhmm-row2 { display: grid; grid-template-columns: 1.6fr 1fr; gap: 8px; margin-bottom: 9px; }
  .dhmm-row3 { display: grid; grid-template-columns: 1fr 1fr 0.85fr; gap: 8px; }
  @media (max-width: 640px) { .dhmm-row4, .dhmm-row2 { grid-template-columns: 1fr 1fr; } }
  .dhmm-fld { position: relative; }
  .dhmm-fld label { display: block; font-size: 11.5px; font-weight: 700; color: #334155; margin-bottom: 3px; }
  .dhmm-fld input, .dhmm-fld select {
    width: 100%; padding: 7.5px 9px; border: 1.5px solid #cbd5e1; border-radius: 7px;
    font-size: 13px; font-family: inherit; background: #fff; color: #0f294a;
  }
  .dhmm-fld input:focus, .dhmm-fld select:focus { outline: none; border-color: #1d4ed8; }
  .dhmm-ac {
    position: absolute; left: 0; right: 0; top: 100%; z-index: 9999; background: #fff;
    border: 1.5px solid #2563eb; border-radius: 8px; max-height: 210px; overflow-y: auto;
    box-shadow: 0 10px 24px rgba(15,41,74,.20); display: none;
  }
  .dhmm-ac-item {
    padding: 8px 10px; font-size: 12.5px; cursor: pointer; border-bottom: 1px solid #f1f5f9;
    display: flex; justify-content: space-between; gap: 8px;
  }
  .dhmm-ac-item:hover { background: #eff6ff; color: #1d4ed8; }
  .dhmm-ac-sub { font-size: 11px; color: #64748b; white-space: nowrap; }
  .dhmm-prefs {
    margin-top: 12px; padding: 11px 14px; background: #eff6ff; border: 1px solid #bfdbfe;
    border-radius: 10px; display: grid; grid-template-columns: 1.8fr 1fr 1fr; gap: 10px; align-items: end;
  }
  .dhmm-actions {
    margin-top: 14px; display: flex; flex-wrap: wrap; gap: 10px; align-items: center; justify-content: space-between;
  }
  .dhmm-btn-blue {
    background: linear-gradient(180deg,#2563eb,#1d4ed8); color: #fff; border: none; border-radius: 9px;
    padding: 11px 20px; font-size: 14px; font-weight: 800; cursor: pointer; font-family: inherit;
    box-shadow: 0 4px 12px rgba(29,78,216,.25);
  }
  .dhmm-btn-gold {
    background: linear-gradient(180deg,#d97706,#b45309); color: #fff; border: none; border-radius: 9px;
    padding: 11px 20px; font-size: 14px; font-weight: 800; cursor: pointer; font-family: inherit;
    box-shadow: 0 4px 12px rgba(180,83,9,.26);
  }
  .dhmm-btn-blue:disabled, .dhmm-btn-gold:disabled { opacity: .6; cursor: wait; }
  .dhmm-err {
    display: none; margin-top: 10px; padding: 9px 12px; border-radius: 8px;
    background: #fef2f2; border: 1px solid #fecaca; color: #991b1b; font-size: 12.5px; font-weight: 700;
  }
  .dhmm-pv {
    display: none; margin-top: 14px; padding: 16px 18px; border-radius: 12px;
    background: #f8fafc; border: 2px solid #2563eb;
  }
  .dhmm-pv-top { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; }
  .dhmm-ring {
    width: 64px; height: 64px; border-radius: 50%; background: linear-gradient(135deg,#0f294a,#1d4ed8);
    color: #fde68a; border: 3px solid #d97706; display: flex; align-items: center; justify-content: center;
    font-size: 20px; font-weight: 900; flex-shrink: 0;
  }
  .dhmm-kpis { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin: 12px 0; }
  @media (max-width: 700px) { .dhmm-kpis { grid-template-columns: 1fr; } }
  .dhmm-kpi { background: #fff; border: 1px solid #cbd5e1; border-radius: 8px; padding: 9px 11px; }
  .dhmm-kpi-l { font-size: 10.5px; font-weight: 700; color: #64748b; text-transform: uppercase; }
  .dhmm-kpi-v { font-size: 15px; font-weight: 800; color: #0f294a; margin-top: 2px; }
  .dhmm-muh {
    background: linear-gradient(90deg,#fffbeb,#fef3c7); border: 1.5px solid #f59e0b; border-radius: 9px;
    padding: 11px 14px; display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px;
  }
</style>
<script id="dh-mm-landing-placer-v15">
(function(){
  var _mmOpen = false;
  var _mmMode = "marriage";
  var _mmStatus = { price_inr: 49, is_admin: false, payment_required: true };
  var _mmRefs = { heroRow: null, leftCol: null, gsCard: null, gsHeaderTop: null, bodySibs: [], tabBtn: null, navBtn: null, otherTabs: [], activeTabStyle: null, inactiveTabStyle: null };
  var _mmAutoFilledA = false;

  function _readExistingBirthDefaults(){
    var out = {};
    try{
      if(!_mmRefs.gsCard) return out;
      var inputs = _mmRefs.gsCard.querySelectorAll("input, select");
      for(var i=0;i<inputs.length;i++){
        var el = inputs[i];
        if(el.closest && el.closest("#dh-mm-inline-pane")) continue;
        var v = (el.value || "").trim();
        if(!v) continue;
        var idl = ((el.id || "") + " " + (el.name || "") + " " + (el.placeholder || "")).toLowerCase();
        var lbl = "";
        if(el.parentElement){ lbl = (el.parentElement.textContent || "").toLowerCase(); }
        var ctx = idl + " " + lbl;
        if(!out.name && el.tagName === "INPUT" && el.type === "text" && /full\s*name|native|name/.test(ctx) && !/city|country/.test(ctx)) out.name = v;
        else if(!out.gender && el.tagName === "SELECT" && /gender/.test(ctx)) out.gender = v;
        else if(!out.date && (el.type === "date" || /date\s*of\s*birth|dob/.test(ctx))) out.date = v;
        else if(!out.time && (el.type === "time" || /time\s*\(|tob/.test(ctx))) out.time = v;
        else if(!out.city && el.tagName === "INPUT" && /birth\s*city|city/.test(ctx)) out.city = v;
        else if(!out.country && el.tagName === "INPUT" && /country/.test(ctx)) out.country = v;
        else if(!out.lat && /latitude|\blat\b/.test(ctx)) out.lat = v;
        else if(!out.lon && /longitude|\blon\b/.test(ctx)) out.lon = v;
        else if(!out.tz && /\butc\b|\btz\b|timezone/.test(ctx)) out.tz = v;
      }
    }catch(e){}
    return out;
  }

  function _ensureRazorpayScript(cb){
    if(typeof window.Razorpay !== "undefined"){ cb(); return; }
    var sc = document.createElement("script");
    sc.src = "https://checkout.razorpay.com/v1/checkout.js";
    sc.onload = cb;
    sc.onerror = cb;
    document.head.appendChild(sc);
  }

  function _buildInlinePaneHtml(){
    return '' +
      '<div class="dhmm-modes">' +
        '<button type="button" id="dhmm_tab_m" class="dhmm-mode-btn active" onclick="window._dhmmSetMode(\'marriage\')">' +
          '<div class="dhmm-mode-t">💍 Marriage &amp; Engagement Match + 3-Month Muhurath</div>' +
          '<div class="dhmm-mode-s">36-Pt Ashtakoota · 10 South Indian Porutham · Manglik Cancellation · D1/D9 · Dual-Fit Dates</div>' +
        '</button>' +
        '<button type="button" id="dhmm_tab_b" class="dhmm-mode-btn" onclick="window._dhmmSetMode(\'business\')">' +
          '<div class="dhmm-mode-t">🤝 Business Partnership Synergy + 3-Month Muhurath</div>' +
          '<div class="dhmm-mode-s">6-Pillar Venture Matrix · Founder Role Fit · D1/D10 · 10-Yr Dasha Sync · Signing &amp; Launch Dates</div>' +
        '</button>' +
      '</div>' +

      '<div class="dhmm-pair">' +
        '<div class="dhmm-box">' +
          '<div class="dhmm-box-hdr"><h4 id="dhmm_hdr_a">👤 Person A (Bride / Partner 1)</h4><button type="button" class="dhmm-reset" onclick="window._dhmmReset(\'a\')">↺ Reset</button></div>' +
          '<div class="dhmm-row4">' +
            '<div class="dhmm-fld"><label>Full Name</label><input id="dhmm_a_name" type="text" placeholder="e.g. Kishore"></div>' +
            '<div class="dhmm-fld"><label>Gender</label><select id="dhmm_a_gender"><option value="Male">Male</option><option value="Female">Female</option></select></div>' +
            '<div class="dhmm-fld"><label>Date of Birth</label><input id="dhmm_a_date" type="date" value="1987-11-25"></div>' +
            '<div class="dhmm-fld"><label>Time (24h)</label><input id="dhmm_a_time" type="time" step="1" value="18:06:06"></div>' +
          '</div>' +
          '<div class="dhmm-row2">' +
            '<div class="dhmm-fld"><div class="dhmm-lbl-row"><label>Birth City (Type &amp; Pick)</label><button type="button" id="dhmm_a_browse" class="dhmm-browse-btn">📍 Pick City</button></div><input id="dhmm_a_city" type="text" list="dhmm_city_datalist" value="Guntur" autocomplete="off" placeholder="Type city/town (e.g. Guntur, Tenali, Mumbai)..."><div id="dhmm_a_ac" class="dhmm-ac-inflow"></div></div>' +
            '<div class="dhmm-fld"><label>Country</label><input id="dhmm_a_country" type="text" value="India"></div>' +
          '</div>' +
          '<div class="dhmm-row3">' +
            '<div class="dhmm-fld"><label>Latitude</label><input id="dhmm_a_lat" type="number" step="0.0001" value="16.3067"></div>' +
            '<div class="dhmm-fld"><label>Longitude</label><input id="dhmm_a_lon" type="number" step="0.0001" value="80.4365"></div>' +
            '<div class="dhmm-fld"><label>UTC</label><input id="dhmm_a_tz" type="number" step="0.5" value="5.5"></div>' +
          '</div>' +
          '<div id="dhmm_a_loc_ok" style="font-size:11px;color:#64748b;margin-top:5px;">Auto-filled when you pick a Birth City <span style="opacity:.65;">(v1.5)</span></div>' +
        '</div>' +

        '<div class="dhmm-box">' +
          '<div class="dhmm-box-hdr"><h4 id="dhmm_hdr_b">👤 Person B (Groom / Partner 2)</h4><button type="button" class="dhmm-reset" onclick="window._dhmmReset(\'b\')">↺ Reset</button></div>' +
          '<div class="dhmm-row4">' +
            '<div class="dhmm-fld"><label>Full Name</label><input id="dhmm_b_name" type="text" placeholder="e.g. Ananya"></div>' +
            '<div class="dhmm-fld"><label>Gender</label><select id="dhmm_b_gender"><option value="Female">Female</option><option value="Male">Male</option></select></div>' +
            '<div class="dhmm-fld"><label>Date of Birth</label><input id="dhmm_b_date" type="date" value="1990-05-14"></div>' +
            '<div class="dhmm-fld"><label>Time (24h)</label><input id="dhmm_b_time" type="time" step="1" value="09:25:00"></div>' +
          '</div>' +
          '<div class="dhmm-row2">' +
            '<div class="dhmm-fld"><div class="dhmm-lbl-row"><label>Birth City (Type &amp; Pick)</label><button type="button" id="dhmm_b_browse" class="dhmm-browse-btn">📍 Pick City</button></div><input id="dhmm_b_city" type="text" list="dhmm_city_datalist" value="Hyderabad" autocomplete="off" placeholder="Type city/town (e.g. Hyderabad, Vijayawada)..."><div id="dhmm_b_ac" class="dhmm-ac-inflow"></div></div>' +
            '<div class="dhmm-fld"><label>Country</label><input id="dhmm_b_country" type="text" value="India"></div>' +
          '</div>' +
          '<div class="dhmm-row3">' +
            '<div class="dhmm-fld"><label>Latitude</label><input id="dhmm_b_lat" type="number" step="0.0001" value="17.3850"></div>' +
            '<div class="dhmm-fld"><label>Longitude</label><input id="dhmm_b_lon" type="number" step="0.0001" value="78.4867"></div>' +
            '<div class="dhmm-fld"><label>UTC</label><input id="dhmm_b_tz" type="number" step="0.5" value="5.5"></div>' +
          '</div>' +
          '<div id="dhmm_b_loc_ok" style="font-size:11px;color:#64748b;margin-top:5px;">Auto-filled when you pick a Birth City <span style="opacity:.65;">(v1.5)</span></div>' +
        '</div>' +
      '</div>' +

      '<div class="dhmm-prefs">' +
        '<div class="dhmm-fld"><div class="dhmm-lbl-row"><label>Event / Muhurath City (Type &amp; Pick — sunrise &amp; Lagna)</label><button type="button" id="dhmm_ev_browse" class="dhmm-browse-btn">📍 Pick City</button></div><input id="dhmm_ev_city" type="text" list="dhmm_city_datalist" value="Guntur, Andhra Pradesh, India" autocomplete="off" placeholder="Type event city..."><div id="dhmm_ev_ac" class="dhmm-ac-inflow"></div><input id="dhmm_ev_country" type="hidden" value="India"><input id="dhmm_ev_lat" type="hidden" value="16.3067"><input id="dhmm_ev_lon" type="hidden" value="80.4365"><input id="dhmm_ev_tz" type="hidden" value="5.5"><datalist id="dhmm_city_datalist"></datalist></div>' +
        '<div class="dhmm-fld"><label>Report Language</label><select id="dhmm_lang"><option value="English">English</option><option value="Telugu">Telugu (తెలుగు)</option><option value="Hindi">Hindi (हिन्दी)</option></select></div>' +
        '<div class="dhmm-fld"><label>Chart Style</label><select id="dhmm_style"><option value="South Indian">South Indian</option><option value="North Indian">North Indian</option></select></div>' +
      '</div>' +

      '<div class="dhmm-actions">' +
        '<div style="display:flex;gap:10px;flex-wrap:wrap;">' +
          '<button type="button" id="dhmm_btn_pv" class="dhmm-btn-blue" onclick="window._dhmmPreview()">✨ Check Free Compatibility &amp; 3-Month Muhurath Count</button>' +
          '<button type="button" id="dhmm_btn_ul" class="dhmm-btn-gold" onclick="window._dhmmUnlock()">🔓 Unlock Full Book + 3-Month Muhuraths — ₹49</button>' +
        '</div>' +
        '<span id="dhmm_admin_note" style="font-size:12px;color:#15803d;font-weight:800;display:none;">⚡ Admin Free Test Mode Active</span>' +
      '</div>' +
      '<div id="dhmm_err" class="dhmm-err"></div>' +

      '<div id="dhmm_pv_box" class="dhmm-pv">' +
        '<div class="dhmm-pv-top">' +
          '<div id="dhmm_ring" class="dhmm-ring">--%</div>' +
          '<div><div id="dhmm_verdict" style="font-size:16.5px;font-weight:800;color:#0f294a;"></div><div id="dhmm_meta" style="font-size:12px;color:#475569;margin-top:2px;"></div></div>' +
        '</div>' +
        '<div id="dhmm_kpis" class="dhmm-kpis"></div>' +
        '<div class="dhmm-muh">' +
          '<div><div id="dhmm_muh_t" style="font-size:14px;font-weight:800;color:#92400e;"></div><div id="dhmm_muh_s" style="font-size:12px;color:#78350f;margin-top:2px;"></div></div>' +
          '<button type="button" id="dhmm_btn_ul2" class="dhmm-btn-gold" onclick="window._dhmmUnlock()">🔓 Unlock Exact Dates &amp; Printable Book — ₹49</button>' +
        '</div>' +
      '</div>' +
      '<div style="margin-top:12px;padding:8px 11px;border-radius:7px;background:#fffbeb;border:1px solid #fde68a;font-size:11px;color:#78350f;">' +
        '<strong>Disclaimer:</strong> Interpretive Vedic astrology &amp; Panchang Muhurath guidance by Destiny Hints (GSPari Labs / Ganesh Solutions) for reflection and cultural planning; not legal, financial, or medical advice.' +
      '</div>';
  }

  function _updateButtons(){
    var p = _mmStatus.price_inr || 49;
    var b1 = document.getElementById("dhmm_btn_ul");
    var b2 = document.getElementById("dhmm_btn_ul2");
    var an = document.getElementById("dhmm_admin_note");
    var isSub = !!_mmStatus.free_sub_allowed;
    var rem = Number(_mmStatus.free_sub_remaining || 0);
    if(_mmStatus.is_admin){
      if(b1) b1.textContent = "⚡ Admin Bypass — Generate Full Book + 3-Month Muhuraths (Free)";
      if(b2) b2.textContent = "⚡ Admin Bypass — Open Printable Book Now";
      if(an){ an.textContent = "⚡ Admin Free Test Mode Active"; an.style.color = "#15803d"; an.style.display = "inline-block"; }
    } else if(isSub){
      if(b1) b1.textContent = "🎁 Free Monthly Pass — Generate Full Book (" + rem + " left)";
      if(b2) b2.textContent = "🎁 Use Free Pass — Open Printable Book (" + rem + " left)";
      if(an){ an.textContent = "🎁 Free Monthly Subscription Active (" + (_mmStatus.user_email || "") + " · " + rem + " left)"; an.style.color = "#15803d"; an.style.display = "inline-block"; }
    } else {
      if(b1) b1.textContent = "🔓 Unlock Full Book + 3-Month Muhuraths — ₹" + p;
      if(b2) b2.textContent = "🔓 Unlock Exact Dates & Printable Book — ₹" + p;
      if(an){
        if(!_mmStatus.user_email){ an.textContent = "Have a Free Pass? Sign in with your Gmail in Instant Answers tab first."; an.style.color = "#1d4ed8"; an.style.display = "inline-block"; }
        else { an.style.display = "none"; }
      }
    }
  }

  function _showErr(msg){
    var e = document.getElementById("dhmm_err");
    if(!e) return;
    e.textContent = msg || "";
    e.style.display = msg ? "block" : "none";
  }

  window._dhmmSetMode = function(m){
    _mmMode = m;
    var bm = document.getElementById("dhmm_tab_m"), bb = document.getElementById("dhmm_tab_b");
    if(bm) bm.classList.toggle("active", m === "marriage");
    if(bb) bb.classList.toggle("active", m === "business");
    var ha = document.getElementById("dhmm_hdr_a"), hb = document.getElementById("dhmm_hdr_b");
    if(ha) ha.textContent = (m === "business") ? "👤 Person A (Co-Founder / Partner 1)" : "👤 Person A (Bride / Partner 1)";
    if(hb) hb.textContent = (m === "business") ? "👤 Person B (Co-Founder / Partner 2)" : "👤 Person B (Groom / Partner 2)";
  };

  window._dhmmReset = function(side){
    ["name", "city", "country", "lat", "lon", "tz"].forEach(function(f){
      var el = document.getElementById("dhmm_" + side + "_" + f);
      if(el) el.value = (f === "country" ? "India" : (f === "tz" ? "5.5" : ""));
    });
    var st = document.getElementById("dhmm_" + side + "_loc_ok");
    if(st){ st.textContent = "Type & pick a Birth City to auto-fill Lat, Lon & UTC"; st.style.color = "#64748b"; }
  };

  var _DHMM_LOCAL_CITIES = [["Guntur","Andhra Pradesh","India",16.3067,80.4365,5.5],["Vijayawada","Andhra Pradesh","India",16.5062,80.648,5.5],["Hyderabad","Telangana","India",17.385,78.4867,5.5],["Visakhapatnam","Andhra Pradesh","India",17.6868,83.2185,5.5],["Tirupati","Andhra Pradesh","India",13.6288,79.4192,5.5],["Tenali","Andhra Pradesh","India",16.2428,80.64,5.5],["Ongole","Andhra Pradesh","India",15.5057,80.0499,5.5],["Nellore","Andhra Pradesh","India",14.4426,79.9865,5.5],["Kakinada","Andhra Pradesh","India",16.9891,82.2475,5.5],["Rajahmundry","Andhra Pradesh","India",17.0005,81.804,5.5],["Kurnool","Andhra Pradesh","India",15.8281,78.0373,5.5],["Narasaraopet","Andhra Pradesh","India",16.2349,80.049,5.5],["Eluru","Andhra Pradesh","India",16.7107,81.0952,5.5],["Bhimavaram","Andhra Pradesh","India",16.5449,81.5212,5.5],["Machilipatnam","Andhra Pradesh","India",16.1875,81.1389,5.5],["Kadapa","Andhra Pradesh","India",14.4673,78.8242,5.5],["Anantapur","Andhra Pradesh","India",14.6819,77.6006,5.5],["Chittoor","Andhra Pradesh","India",13.2172,79.1003,5.5],["Srikakulam","Andhra Pradesh","India",18.2949,83.8938,5.5],["Vizianagaram","Andhra Pradesh","India",18.1067,83.3956,5.5],["Chirala","Andhra Pradesh","India",15.8238,80.3522,5.5],["Bapatla","Andhra Pradesh","India",15.9044,80.4675,5.5],["Nandyal","Andhra Pradesh","India",15.4777,78.4836,5.5],["Proddatur","Andhra Pradesh","India",14.7502,78.5481,5.5],["Mangalagiri","Andhra Pradesh","India",16.4307,80.5681,5.5],["Gudivada","Andhra Pradesh","India",16.4345,80.9931,5.5],["Sattenapalle","Andhra Pradesh","India",16.3962,80.1497,5.5],["Chilakaluripet","Andhra Pradesh","India",16.0892,80.1672,5.5],["Tadepalligudem","Andhra Pradesh","India",16.8147,81.5272,5.5],["Tanuku","Andhra Pradesh","India",16.7536,81.6816,5.5],["Amalapuram","Andhra Pradesh","India",16.5787,82.0061,5.5],["Hindupur","Andhra Pradesh","India",13.8281,77.4914,5.5],["Madanapalle","Andhra Pradesh","India",13.5503,78.5029,5.5],["Adoni","Andhra Pradesh","India",15.6275,77.275,5.5],["Dharmavaram","Andhra Pradesh","India",14.4142,77.721,5.5],["Kavali","Andhra Pradesh","India",14.9132,79.993,5.5],["Palakollu","Andhra Pradesh","India",16.5174,81.7253,5.5],["Ponnur","Andhra Pradesh","India",16.0672,80.5522,5.5],["Repalle","Andhra Pradesh","India",16.0175,80.8294,5.5],["Markapur","Andhra Pradesh","India",15.7351,79.2704,5.5],["Warangal","Telangana","India",17.9689,79.5941,5.5],["Secunderabad","Telangana","India",17.4399,78.4983,5.5],["Karimnagar","Telangana","India",18.4386,79.1288,5.5],["Nizamabad","Telangana","India",18.6725,78.0941,5.5],["Khammam","Telangana","India",17.2473,80.1514,5.5],["Nalgonda","Telangana","India",17.0575,79.2684,5.5],["Mahbubnagar","Telangana","India",16.7488,78.0035,5.5],["Suryapet","Telangana","India",17.1415,79.6236,5.5],["Miryalaguda","Telangana","India",16.8758,79.566,5.5],["Siddipet","Telangana","India",18.1019,78.8521,5.5],["Adilabad","Telangana","India",19.6641,78.532,5.5],["Mancherial","Telangana","India",18.8714,79.4443,5.5],["Kothagudem","Telangana","India",17.5544,80.6197,5.5],["Bengaluru","Karnataka","India",12.9716,77.5946,5.5],["Mysuru","Karnataka","India",12.2958,76.6394,5.5],["Mangaluru","Karnataka","India",12.9141,74.856,5.5],["Hubballi","Karnataka","India",15.3647,75.124,5.5],["Belagavi","Karnataka","India",15.8497,74.4977,5.5],["Ballari","Karnataka","India",15.1394,76.9214,5.5],["Chennai","Tamil Nadu","India",13.0827,80.2707,5.5],["Coimbatore","Tamil Nadu","India",11.0168,76.9558,5.5],["Madurai","Tamil Nadu","India",9.9252,78.1198,5.5],["Tiruchirappalli","Tamil Nadu","India",10.7905,78.7047,5.5],["Salem","Tamil Nadu","India",11.6643,78.146,5.5],["Vellore","Tamil Nadu","India",12.9165,79.1325,5.5],["Erode","Tamil Nadu","India",11.341,77.7172,5.5],["Kochi","Kerala","India",9.9312,76.2673,5.5],["Thiruvananthapuram","Kerala","India",8.5241,76.9366,5.5],["Kozhikode","Kerala","India",11.2588,75.7804,5.5],["Thrissur","Kerala","India",10.5276,76.2144,5.5],["Mumbai","Maharashtra","India",19.076,72.8777,5.5],["Pune","Maharashtra","India",18.5204,73.8567,5.5],["Nagpur","Maharashtra","India",21.1458,79.0882,5.5],["Nashik","Maharashtra","India",19.9975,73.7898,5.5],["Thane","Maharashtra","India",19.2183,72.9781,5.5],["New Delhi","Delhi","India",28.6139,77.209,5.5],["Noida","Uttar Pradesh","India",28.5355,77.391,5.5],["Gurugram","Haryana","India",28.4595,77.0266,5.5],["Lucknow","Uttar Pradesh","India",26.8467,80.9462,5.5],["Varanasi","Uttar Pradesh","India",25.3176,82.9739,5.5],["Kanpur","Uttar Pradesh","India",26.4499,80.3319,5.5],["Prayagraj","Uttar Pradesh","India",25.4358,81.8463,5.5],["Agra","Uttar Pradesh","India",27.1767,78.0081,5.5],["Jaipur","Rajasthan","India",26.9124,75.7873,5.5],["Jodhpur","Rajasthan","India",26.2389,73.0243,5.5],["Udaipur","Rajasthan","India",24.5854,73.7125,5.5],["Ahmedabad","Gujarat","India",23.0225,72.5714,5.5],["Surat","Gujarat","India",21.1702,72.8311,5.5],["Vadodara","Gujarat","India",22.3072,73.1812,5.5],["Rajkot","Gujarat","India",22.3039,70.8022,5.5],["Kolkata","West Bengal","India",22.5726,88.3639,5.5],["Bhubaneswar","Odisha","India",20.2961,85.8245,5.5],["Cuttack","Odisha","India",20.4625,85.883,5.5],["Patna","Bihar","India",25.5941,85.1376,5.5],["Ranchi","Jharkhand","India",23.3441,85.3096,5.5],["Indore","Madhya Pradesh","India",22.7196,75.8577,5.5],["Bhopal","Madhya Pradesh","India",23.2599,77.4126,5.5],["Raipur","Chhattisgarh","India",21.2514,81.6296,5.5],["Chandigarh","Chandigarh","India",30.7333,76.7794,5.5],["Amritsar","Punjab","India",31.634,74.8723,5.5],["Ludhiana","Punjab","India",30.901,75.8573,5.5],["Guwahati","Assam","India",26.1445,91.7362,5.5],["Dehradun","Uttarakhand","India",30.3165,78.0322,5.5],["New York","New York","USA",40.7128,-74.006,-5.0],["New Jersey","New Jersey","USA",40.0583,-74.4057,-5.0],["San Jose","California","USA",37.3382,-121.8863,-8.0],["San Francisco","California","USA",37.7749,-122.4194,-8.0],["Los Angeles","California","USA",34.0522,-118.2437,-8.0],["Dallas","Texas","USA",32.7767,-96.797,-6.0],["Houston","Texas","USA",29.7604,-95.3698,-6.0],["Austin","Texas","USA",30.2672,-97.7431,-6.0],["Chicago","Illinois","USA",41.8781,-87.6298,-6.0],["Seattle","Washington","USA",47.6062,-122.3321,-8.0],["Atlanta","Georgia","USA",33.749,-84.388,-5.0],["London","England","UK",51.5074,-0.1278,0.0],["Dubai","Dubai","UAE",25.2048,55.2708,4.0],["Abu Dhabi","Abu Dhabi","UAE",24.4539,54.3773,4.0],["Singapore","Singapore","Singapore",1.3521,103.8198,8.0],["Sydney","New South Wales","Australia",-33.8688,151.2093,10.0],["Melbourne","Victoria","Australia",-37.8136,144.9631,10.0],["Toronto","Ontario","Canada",43.6532,-79.3832,-5.0],["Vancouver","British Columbia","Canada",49.2827,-123.1207,-8.0]].map(function(a){
    return { city:a[0], state:a[1], country:a[2], lat:a[3], lon:a[4], tz:a[5], name:a[0] + (a[1] ? (', ' + a[1]) : '') + (a[2] ? (', ' + a[2]) : '') };
  });
  var _acTimers = {}, _acItemsByPrefix = { a:[], b:[], ev:[] }, _acIdxByPrefix = { a:-1, b:-1, ev:-1 };
  function _tzFromIana(tzName, lat, lon){
    if(tzName){
      try{
        var fmt = new Intl.DateTimeFormat('en-US', { timeZone: tzName, timeZoneName: 'shortOffset' });
        var parts = fmt.formatToParts(new Date());
        for(var i=0;i<parts.length;i++){
          if(parts[i].type === 'timeZoneName'){
            var m = /GMT([+-])(\d{1,2})(?::(\d{2}))?/i.exec(parts[i].value || '');
            if(m){
              var sgn = (m[1] === '-') ? -1 : 1;
              return Math.round(sgn * ((parseInt(m[2], 10) || 0) + (parseInt(m[3] || '0', 10) || 0) / 60.0) * 100) / 100;
            }
            if(/GMT|UTC/i.test(parts[i].value || '')) return 0;
          }
        }
      }catch(_){}
    }
    if(lat >= 6 && lat <= 36.5 && lon >= 68 && lon <= 98) return 5.5;
    return Math.round((lon / 15.0) * 2) / 2.0;
  }
  function _hideInflowBox(prefix){
    var list = prefix ? [prefix] : ['a', 'b', 'ev'];
    list.forEach(function(pf){
      var box = document.getElementById('dhmm_' + pf + '_ac');
      if(box) box.style.display = 'none';
      _acIdxByPrefix[pf] = -1;
    });
  }
  function _populateDatalist(){
    var dl = document.getElementById('dhmm_city_datalist');
    if(!dl || dl.children.length > 0) return;
    var frag = document.createDocumentFragment();
    _DHMM_LOCAL_CITIES.forEach(function(c){
      var opt = document.createElement('option');
      opt.value = c.city + (c.state ? (', ' + c.state) : '') + ', ' + c.country;
      frag.appendChild(opt);
    });
    dl.appendChild(frag);
  }
  function _applyPlace(prefix, p){
    if(!p) return;
    var inp = document.getElementById('dhmm_' + prefix + '_city');
    var cEl = document.getElementById('dhmm_' + prefix + '_country');
    var laEl = document.getElementById('dhmm_' + prefix + '_lat');
    var loEl = document.getElementById('dhmm_' + prefix + '_lon');
    var tzEl = document.getElementById('dhmm_' + prefix + '_tz');
    if(inp) inp.value = (prefix === 'ev') ? (p.name || p.city) : (p.city || p.name);
    if(cEl) cEl.value = p.country || 'India';
    if(laEl) laEl.value = p.lat;
    if(loEl) loEl.value = p.lon;
    if(tzEl) tzEl.value = p.tz;
    var stEl = document.getElementById('dhmm_' + prefix + '_loc_ok');
    if(stEl){
      stEl.textContent = '✓ Auto-filled: ' + (p.city || p.name) + (p.state ? (', ' + p.state) : '') + ' (' + p.lat + ', ' + p.lon + ' · UTC' + (p.tz >= 0 ? '+' : '') + p.tz + ')';
      stEl.style.color = '#15803d';
      stEl.style.fontWeight = '700';
    }
    if(prefix === 'a'){
      var evInp = document.getElementById('dhmm_ev_city');
      if(evInp && !evInp.dataset.userEdited){
        evInp.value = p.name || p.city;
        document.getElementById('dhmm_ev_country').value = p.country || 'India';
        document.getElementById('dhmm_ev_lat').value = p.lat;
        document.getElementById('dhmm_ev_lon').value = p.lon;
        document.getElementById('dhmm_ev_tz').value = p.tz;
      }
    }
    _hideInflowBox(prefix);
  }
  function _renderInflowItems(prefix, arr, statusNote){
    var box = document.getElementById('dhmm_' + prefix + '_ac');
    if(!box) return;
    _acItemsByPrefix[prefix] = arr || [];
    _acIdxByPrefix[prefix] = -1;
    if((!arr || !arr.length) && !statusNote){ box.style.display = 'none'; return; }
    box.innerHTML = '';
    var hdr = document.createElement('div');
    hdr.className = 'dhmm-ac-inflow-hdr';
    hdr.innerHTML = '<span>' + (statusNote || ('Select location (' + arr.length + ' matches)')) + '</span><span style="cursor:pointer;color:#64748b;">✕ Close</span>';
    hdr.onmousedown = function(ev){ ev.preventDefault(); _hideInflowBox(prefix); };
    box.appendChild(hdr);
    (arr || []).forEach(function(p, idx){
      var row = document.createElement('div');
      row.className = 'dhmm-ac-inflow-item';
      row.setAttribute('data-idx', String(idx));
      row.innerHTML = '<span><strong>' + (p.city || p.name) + '</strong>' + (p.state ? (', ' + p.state) : '') + (p.country ? (', ' + p.country) : '') + '</span><span style="font-size:11px;color:#64748b;white-space:nowrap;">' + p.lat + ', ' + p.lon + ' · UTC' + (p.tz >= 0 ? '+' : '') + p.tz + '</span>';
      function _pick(ev){ if(ev){ ev.preventDefault(); ev.stopPropagation(); } _applyPlace(prefix, p); }
      row.addEventListener('pointerdown', _pick);
      row.addEventListener('mousedown', _pick);
      row.addEventListener('click', _pick);
      box.appendChild(row);
    });
    box.style.display = 'block';
  }
  function _mergeUnique(baseArr, extraArr){
    var out = [], seen = {};
    (baseArr || []).concat(extraArr || []).forEach(function(p){
      if(!p || p.lat === undefined || p.lon === undefined) return;
      var k = String(p.city || p.name || '').toLowerCase() + '|' + Math.round(Number(p.lat)*10) + '|' + Math.round(Number(p.lon)*10);
      if(!seen[k]){ seen[k] = 1; out.push(p); }
    });
    return out.slice(0, 12);
  }
  function _filterLocalCities(q){
    var low = String(q || '').trim().toLowerCase();
    if(!low) return _DHMM_LOCAL_CITIES.slice(0, 12);
    var firstPart = low.split(',')[0].trim();
    var starts = [], contains = [];
    for(var i=0;i<_DHMM_LOCAL_CITIES.length;i++){
      var c = _DHMM_LOCAL_CITIES[i];
      var cl = c.city.toLowerCase(), nl = c.name.toLowerCase();
      if(cl.indexOf(firstPart) === 0) starts.push(c);
      else if(nl.indexOf(firstPart) !== -1 || nl.indexOf(low) !== -1) contains.push(c);
    }
    return starts.concat(contains).slice(0, 12);
  }
  function _normAnyPlace(it){
    if(!it || typeof it !== 'object') return null;
    var la = (it.lat !== undefined) ? it.lat : it.latitude;
    var lo = (it.lon !== undefined) ? it.lon : ((it.lng !== undefined) ? it.lng : it.longitude);
    if(la === undefined || lo === undefined || isNaN(Number(la)) || isNaN(Number(lo))) return null;
    la = Math.round(Number(la)*10000)/10000; lo = Math.round(Number(lo)*10000)/10000;
    var nm = String(it.name || it.label || it.display_name || it.city || '').trim();
    var ci = String(it.city || (nm ? nm.split(',')[0] : '')).trim();
    var st = String(it.state || it.admin1 || '').trim();
    var co = String(it.country || (nm.indexOf(',') !== -1 ? nm.split(',').pop() : 'India')).trim();
    var tz = (it.tz !== undefined && it.tz !== null && it.tz !== '') ? Number(it.tz) : ((it.tz_hours !== undefined && it.tz_hours !== null) ? Number(it.tz_hours) : _tzFromIana(it.timezone || '', la, lo));
    if(isNaN(tz)) tz = _tzFromIana(it.timezone || '', la, lo);
    return { city:ci || nm, state:st, country:co, name:nm || (ci + (st ? ', '+st : '') + (co ? ', '+co : '')), lat:la, lon:lo, tz:tz };
  }
  function _fetchRemotePlaces(q, cb){
    if(typeof fetch !== 'function' || String(q || '').trim().length < 2){ cb([]); return; }
    var endpoints = [
      '/api/match-making/places?q=' + encodeURIComponent(q),
      '/api/places?q=' + encodeURIComponent(q),
      '/api/cities?q=' + encodeURIComponent(q)
    ];
    function _tryOpenMeteo(existing){
      fetch('https://geocoding-api.open-meteo.com/v1/search?name=' + encodeURIComponent(q) + '&count=10&language=en&format=json')
        .then(function(r2){ return r2.ok ? r2.json() : null; })
        .then(function(d2){
          var om = [];
          if(d2 && d2.results){ d2.results.forEach(function(it){ var n = _normAnyPlace(it); if(n) om.push(n); }); }
          cb(_mergeUnique(existing, om));
        }).catch(function(){ cb(existing || []); });
    }
    function _tryIdx(idx){
      if(idx >= endpoints.length){ _tryOpenMeteo([]); return; }
      fetch(endpoints[idx], { credentials: 'same-origin' })
        .then(function(r){ return r.ok ? r.json() : null; })
        .then(function(d){
          var rawArr = Array.isArray(d) ? d : ((d && (d.places || d.cities || d.results || d.items)) || []);
          var norm = [];
          rawArr.forEach(function(it){ var n = _normAnyPlace(it); if(n) norm.push(n); });
          if(norm.length >= 3){ cb(norm); }
          else if(norm.length > 0){ _tryOpenMeteo(norm); }
          else { _tryIdx(idx + 1); }
        }).catch(function(){ _tryIdx(idx + 1); });
    }
    _tryIdx(0);
  }
  window._dhmmCitySearch = function(prefix, forceShowAll){
    clearTimeout(_acTimers[prefix]);
    var inp = document.getElementById('dhmm_' + prefix + '_city');
    if(!inp) return;
    if(prefix === 'ev' && document.activeElement === inp) inp.dataset.userEdited = '1';
    var q = forceShowAll ? '' : (inp.value || '').trim();
    // If user selected from native datalist (`City, State, Country`), auto-apply immediately!
    if(!forceShowAll && q.indexOf(',') !== -1){
      var dlMatches = _filterLocalCities(q);
      for(var m=0;m<dlMatches.length;m++){
        if(dlMatches[m].name.toLowerCase() === q.toLowerCase()){ _applyPlace(prefix, dlMatches[m]); return; }
      }
    }
    var localHits = _filterLocalCities(q);
    _renderInflowItems(prefix, localHits, localHits.length ? ('Pick a city (' + localHits.length + ' matches)') : (q.length >= 2 ? 'Searching worldwide cities...' : 'Popular cities'));
    if(q.length < 2) return;
    _acTimers[prefix] = setTimeout(function(){
      _fetchRemotePlaces(q, function(remoteHits){
        var curQ = (inp.value || '').trim();
        if(curQ !== q) return;
        var merged = _mergeUnique(localHits, remoteHits);
        if(merged.length) _renderInflowItems(prefix, merged, 'Pick a city (' + merged.length + ' matches)');
        else _renderInflowItems(prefix, [], 'No exact city match found — you can enter Lat/Lon manually below');
      });
    }, 180);
  };
  window._dhmmCityKey = function(prefix, ev){
    var box = document.getElementById('dhmm_' + prefix + '_ac');
    var items = _acItemsByPrefix[prefix] || [];
    if(!box || box.style.display === 'none' || !items.length) return;
    if(ev.key === 'ArrowDown'){
      ev.preventDefault();
      _acIdxByPrefix[prefix] = (_acIdxByPrefix[prefix] + 1) % items.length;
    } else if(ev.key === 'ArrowUp'){
      ev.preventDefault();
      _acIdxByPrefix[prefix] = (_acIdxByPrefix[prefix] <= 0 ? items.length - 1 : _acIdxByPrefix[prefix] - 1);
    } else if(ev.key === 'Enter'){
      ev.preventDefault();
      var idx = _acIdxByPrefix[prefix] >= 0 ? _acIdxByPrefix[prefix] : 0;
      if(items[idx]) _applyPlace(prefix, items[idx]);
      return;
    } else if(ev.key === 'Escape'){
      _hideInflowBox(prefix); return;
    } else { return; }
    var rows = box.querySelectorAll('.dhmm-ac-inflow-item');
    for(var i=0;i<rows.length;i++){ rows[i].classList.toggle('dhmm-hi', i === _acIdxByPrefix[prefix]); }
  };
  window._dhmmCityBlur = function(prefix){
    setTimeout(function(){
      var inp = document.getElementById('dhmm_' + prefix + '_city');
      if(!inp) return;
      var q = (inp.value || '').trim();
      if(q.length >= 2){
        var exact = _filterLocalCities(q);
        var q0 = q.split(',')[0].trim().toLowerCase();
        if(exact.length && exact[0].city.toLowerCase() === q0){
          _applyPlace(prefix, exact[0]);
        } else if(exact.length && !document.getElementById('dhmm_' + prefix + '_lat').value){
          _applyPlace(prefix, exact[0]);
        } else if(!document.getElementById('dhmm_' + prefix + '_lat').value){
          _fetchRemotePlaces(q, function(rem){ if(rem && rem.length) _applyPlace(prefix, rem[0]); });
        }
      }
      _hideInflowBox(prefix);
    }, 220);
  };
  function _bindCityInputs(){
    _populateDatalist();
    ['a', 'b', 'ev'].forEach(function(pf){
      var inp = document.getElementById('dhmm_' + pf + '_city');
      if(inp && !inp.dataset.dhBound){
        inp.dataset.dhBound = '1';
        inp.addEventListener('focus', function(){ window._dhmmCitySearch(pf, false); });
        inp.addEventListener('click', function(){ window._dhmmCitySearch(pf, false); });
        inp.addEventListener('input', function(){ window._dhmmCitySearch(pf, false); });
        inp.addEventListener('change', function(){ window._dhmmCitySearch(pf, false); });
        inp.addEventListener('keydown', function(ev){ window._dhmmCityKey(pf, ev); });
        inp.addEventListener('blur', function(){ window._dhmmCityBlur(pf); });
      }
      var btn = document.getElementById('dhmm_' + pf + '_browse');
      if(btn && !btn.dataset.dhBound){
        btn.dataset.dhBound = '1';
        btn.addEventListener('click', function(ev){
          ev.preventDefault(); ev.stopPropagation();
          var box = document.getElementById('dhmm_' + pf + '_ac');
          if(box && box.style.display === 'block'){ _hideInflowBox(pf); }
          else { if(inp) inp.focus(); window._dhmmCitySearch(pf, true); }
        });
      }
    });
  }
  document.addEventListener('mousedown', function(e){
    ['a', 'b', 'ev'].forEach(function(pf){
      var box = document.getElementById('dhmm_' + pf + '_ac');
      var inp = document.getElementById('dhmm_' + pf + '_city');
      var btn = document.getElementById('dhmm_' + pf + '_browse');
      if(!box || box.style.display === 'none') return;
      if(box.contains(e.target) || (inp && inp.contains(e.target)) || (btn && btn.contains(e.target))) return;
      box.style.display = 'none';
    });
  });

  function _collectPayload(){
    var na = (document.getElementById("dhmm_a_name").value || "").trim();
    var nb = (document.getElementById("dhmm_b_name").value || "").trim();
    if(!na || !nb){ _showErr("Please enter Full Name for both Person A and Person B."); return null; }
    _showErr("");
    var aCity = (document.getElementById("dhmm_a_city").value || "Guntur").trim();
    var aCtry = (document.getElementById("dhmm_a_country").value || "India").trim();
    var bCity = (document.getElementById("dhmm_b_city").value || "Hyderabad").trim();
    var bCtry = (document.getElementById("dhmm_b_country").value || "India").trim();
    var evCity = (document.getElementById("dhmm_ev_city").value || aCity).trim();
    return {
      person_a: {
        name: na, gender: document.getElementById("dhmm_a_gender").value,
        date: document.getElementById("dhmm_a_date").value, time: document.getElementById("dhmm_a_time").value || "12:00:00",
        place: aCity.indexOf(",") !== -1 ? aCity : (aCity + ", " + aCtry),
        lat: parseFloat(document.getElementById("dhmm_a_lat").value || "16.3067"),
        lon: parseFloat(document.getElementById("dhmm_a_lon").value || "80.4365"),
        tz_hours: parseFloat(document.getElementById("dhmm_a_tz").value || "5.5")
      },
      person_b: {
        name: nb, gender: document.getElementById("dhmm_b_gender").value,
        date: document.getElementById("dhmm_b_date").value, time: document.getElementById("dhmm_b_time").value || "12:00:00",
        place: bCity.indexOf(",") !== -1 ? bCity : (bCity + ", " + bCtry),
        lat: parseFloat(document.getElementById("dhmm_b_lat").value || "17.3850"),
        lon: parseFloat(document.getElementById("dhmm_b_lon").value || "78.4867"),
        tz_hours: parseFloat(document.getElementById("dhmm_b_tz").value || "5.5")
      },
      prefs: {
        mode: _mmMode,
        language: document.getElementById("dhmm_lang").value,
        chart_style: document.getElementById("dhmm_style").value,
        event_place: evCity,
        event_lat: parseFloat(document.getElementById("dhmm_ev_lat").value || document.getElementById("dhmm_a_lat").value || "16.3067"),
        event_lon: parseFloat(document.getElementById("dhmm_ev_lon").value || document.getElementById("dhmm_a_lon").value || "80.4365"),
        event_tz_hours: parseFloat(document.getElementById("dhmm_ev_tz").value || document.getElementById("dhmm_a_tz").value || "5.5")
      }
    };
  }

  window._dhmmPreview = function(){
    var payload = _collectPayload();
    if(!payload) return;
    var btn = document.getElementById("dhmm_btn_pv");
    btn.disabled = true; btn.textContent = "Computing Dual Charts & 90-Day Muhuraths...";
    fetch("/api/match-making/preview", {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    })
    .then(function(r){ return r.json(); })
    .then(function(d){
      if(!d.ok){ _showErr(d.detail || "Preview failed."); return; }
      _mmStatus.is_admin = !!d.is_admin;
      _mmStatus.free_sub_allowed = !!d.free_sub_allowed;
      _mmStatus.free_sub_remaining = Number(d.free_sub_remaining || 0);
      if(d.user_email) _mmStatus.user_email = d.user_email;
      _mmStatus.price_inr = d.price_inr || 49;
      _mmStatus.payment_required = !!d.payment_required;
      _updateButtons();

      document.getElementById("dhmm_ring").textContent = d.overall_pct + "%";
      document.getElementById("dhmm_verdict").textContent = d.verdict;
      document.getElementById("dhmm_meta").textContent =
        d.person_a.name + " (" + d.person_a.rising + " / " + d.person_a.moon + " · " + d.person_a.nakshatra + ")  ×  " +
        d.person_b.name + " (" + d.person_b.rising + " / " + d.person_b.moon + " · " + d.person_b.nakshatra + ")";
      var kpis = document.getElementById("dhmm_kpis");
      if(d.mode === "marriage"){
        kpis.innerHTML =
          '<div class="dhmm-kpi"><div class="dhmm-kpi-l">Ashtakoota Guna Milan</div><div class="dhmm-kpi-v">' + d.ashtakoota_total + ' / 36 Points</div></div>' +
          '<div class="dhmm-kpi"><div class="dhmm-kpi-l">South Indian 10 Porutham</div><div class="dhmm-kpi-v">' + d.porutham_score + ' / 10 Matched</div></div>' +
          '<div class="dhmm-kpi"><div class="dhmm-kpi-l">Kuja / Manglik Check</div><div class="dhmm-kpi-v" style="font-size:13px;color:' + (d.manglik_ok ? '#15803d' : '#b45309') + ';">' + d.manglik_verdict + '</div></div>';
      } else {
        kpis.innerHTML =
          '<div class="dhmm-kpi"><div class="dhmm-kpi-l">Venture Synergy</div><div class="dhmm-kpi-v">' + d.overall_pct + '% Overall</div></div>' +
          '<div class="dhmm-kpi"><div class="dhmm-kpi-l">' + d.person_a.name + ' Best Role</div><div class="dhmm-kpi-v" style="font-size:13px;color:#1d4ed8;">' + d.role_a + '</div></div>' +
          '<div class="dhmm-kpi"><div class="dhmm-kpi-l">' + d.person_b.name + ' Best Role</div><div class="dhmm-kpi-v" style="font-size:13px;color:#1d4ed8;">' + d.role_b + '</div></div>';
      }
      var mt = d.muhurath_teaser || {};
      document.getElementById("dhmm_muh_t").textContent = "📅 " + (mt.total_found || 0) + " Dual-Fit Auspicious Muhurath Windows Found (" + (mt.range_start || "") + " – " + (mt.range_end || "") + ")";
      document.getElementById("dhmm_muh_s").textContent = "Verified for BOTH horoscopes in " + (mt.event_place || "") + " (Tara Bala + Chandra Bala + exact Lagna windows outside Rahu Kalam)." + (mt.advisory ? (" " + mt.advisory) : "");
      var pv = document.getElementById("dhmm_pv_box");
      pv.style.display = "block";
      pv.scrollIntoView({ behavior: "smooth", block: "nearest" });
    })
    .catch(function(e){ _showErr("Error: " + e); })
    .finally(function(){ btn.disabled = false; btn.textContent = "✨ Check Free Compatibility & 3-Month Muhurath Count"; });
  };

  window._dhmmUnlock = function(){
    var payload = _collectPayload();
    if(!payload) return;
    var b1 = document.getElementById("dhmm_btn_ul"), b2 = document.getElementById("dhmm_btn_ul2");
    if(b1) b1.disabled = true; if(b2) b2.disabled = true;
    fetch("/api/match-making/checkout", {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    })
    .then(function(r){ return r.json(); })
    .then(function(d){
      if(!d.ok){ _showErr(d.detail || "Checkout failed."); return; }
      if(d.bypass && d.report_url){ window.location.href = d.report_url; return; }
      _ensureRazorpayScript(function(){
        if(typeof window.Razorpay === "undefined"){ _showErr("Razorpay failed to load. Please retry."); return; }
        var rzp = new window.Razorpay({
          key: d.razorpay_key_id, amount: d.amount_paise, currency: d.currency || "INR",
          name: "Destiny Hints — GSPari Labs",
          description: "Match Making + 3-Month Dual-Fit Muhurath (Flat ₹" + d.price_inr + ")",
          order_id: d.razorpay_order_id, theme: { color: "#1d4ed8" },
          handler: function(resp){
            fetch("/api/match-making/verify-payment", {
              method: "POST", credentials: "same-origin",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                order_id: d.order_id, razorpay_order_id: resp.razorpay_order_id,
                razorpay_payment_id: resp.razorpay_payment_id, razorpay_signature: resp.razorpay_signature
              })
            }).then(function(vr){ return vr.json(); }).then(function(vd){
              if(vd.ok && vd.report_url){ window.location.href = vd.report_url; }
              else { _showErr(vd.detail || "Payment verification failed."); }
            });
          }
        });
        rzp.open();
      });
    })
    .catch(function(e){ _showErr("Checkout error: " + e); })
    .finally(function(){ if(b1) b1.disabled = false; if(b2) b2.disabled = false; });
  };

  function _openInlineMatchMaking(ev){
    if(ev){ ev.preventDefault(); ev.stopPropagation(); }
    if(!_mmRefs.gsCard){ window.location.href = "/match-making"; return; }

    var pane = document.getElementById("dh-mm-inline-pane");
    if(!pane){
      pane = document.createElement("div");
      pane.id = "dh-mm-inline-pane";
      pane.innerHTML = _buildInlinePaneHtml();
      _mmRefs.gsCard.appendChild(pane);
      _bindCityInputs();
    }
    _bindCityInputs();

    // Auto-fill Person A from existing landing page form on first open!
    if(!_mmAutoFilledA){
      var d = _readExistingBirthDefaults();
      if(d.name) document.getElementById("dhmm_a_name").value = d.name;
      if(d.gender) document.getElementById("dhmm_a_gender").value = d.gender;
      if(d.date && /^\d{4}-\d{2}-\d{2}$/.test(d.date)) document.getElementById("dhmm_a_date").value = d.date;
      if(d.time) document.getElementById("dhmm_a_time").value = d.time.slice(0, 8);
      if(d.city){
        document.getElementById("dhmm_a_city").value = d.city;
        document.getElementById("dhmm_ev_city").value = d.city + (d.country ? (", " + d.country) : "");
      }
      if(d.country) document.getElementById("dhmm_a_country").value = d.country;
      if(d.lat){ document.getElementById("dhmm_a_lat").value = d.lat; document.getElementById("dhmm_ev_lat").value = d.lat; }
      if(d.lon){ document.getElementById("dhmm_a_lon").value = d.lon; document.getElementById("dhmm_ev_lon").value = d.lon; }
      if(d.tz){ document.getElementById("dhmm_a_tz").value = d.tz; document.getElementById("dhmm_ev_tz").value = d.tz; }
      _mmAutoFilledA = true;
    }

    // Expand Get Started card to full width & collapse left hero column
    if(_mmRefs.leftCol) _mmRefs.leftCol.classList.add("dh-mm-hidden");
    if(_mmRefs.heroRow) _mmRefs.heroRow.classList.add("dh-mm-expanded-grid");
    (_mmRefs.gsOuter || _mmRefs.gsCard).classList.add("dh-mm-expanded-card"); _mmRefs.gsCard.classList.add("dh-mm-expanded-card");

    // Hide other panes inside Get Started card, show inline Match Making pane
    _mmRefs.bodySibs.forEach(function(el){
      if(el.id === "dh-mm-inline-pane") return;
      el.classList.add("dh-mm-hidden");
    });
    pane.style.display = "block";

    // Highlight Match Making tab cleanly (white pill matching Instant Answers active state)
    _mmRefs.otherTabs.forEach(function(tb){
      tb.classList.remove("active"); tb.classList.remove("is-active"); tb.classList.remove("selected");
      tb.style.background = "rgba(255,255,255,0.12)";
      tb.style.color = "#ffffff";
    });
    if(_mmRefs.tabBtn){
      _mmRefs.tabBtn.classList.add("active");
      _mmRefs.tabBtn.style.background = "#ffffff";
      _mmRefs.tabBtn.style.color = "#0f294a";
    }
    _updateButtons();
    _mmOpen = true;
    try{ _mmRefs.gsCard.scrollIntoView({ behavior: "smooth", block: "start" }); }catch(_){ _mmRefs.gsCard.scrollIntoView(true); }
  }

  function _closeInlineMatchMaking(){
    if(!_mmOpen) return;
    var pane = document.getElementById("dh-mm-inline-pane");
    if(pane) pane.style.display = "none";

    // Restore original Get Started inner panes
    _mmRefs.bodySibs.forEach(function(el){
      if(el.id === "dh-mm-inline-pane") return;
      el.classList.remove("dh-mm-hidden");
    });

    // Collapse back to original 2-column layout
    if(_mmRefs.leftCol) _mmRefs.leftCol.classList.remove("dh-mm-hidden");
    if(_mmRefs.heroRow) _mmRefs.heroRow.classList.remove("dh-mm-expanded-grid");
    if(_mmRefs.gsOuter) _mmRefs.gsOuter.classList.remove("dh-mm-expanded-card"); if(_mmRefs.gsCard) _mmRefs.gsCard.classList.remove("dh-mm-expanded-card");

    // Reset inline style overrides on tabs so native active classes take over
    _mmRefs.otherTabs.forEach(function(tb){ tb.style.background = ""; tb.style.color = ""; });
    if(_mmRefs.tabBtn){
      _mmRefs.tabBtn.classList.remove("active");
      _mmRefs.tabBtn.style.background = "";
      _mmRefs.tabBtn.style.color = "";
    }
    _mmOpen = false;
  }

  function _wireLandingInline(){
    try{
      // Remove any older V1.2 external strips/buttons so the landing page stays clean
      ["dh-mm-feature-strip", "dh-mm-hero-cta", "dh-mm-injected-card"].forEach(function(oldId){
        var o = document.getElementById(oldId);
        if(o && o.parentNode) o.parentNode.removeChild(o);
      });

      var clickables = Array.prototype.slice.call(document.querySelectorAll("a, button, [role='tab']"));
      var flrTop = null, flrTab = null;
      for(var i=0;i<clickables.length;i++){
        var el = clickables[i];
        if(el.id && el.id.indexOf("dh-mm-") === 0) continue;
        var txt = (el.textContent || "").replace(/\s+/g, " ").trim();
        if(txt.length >= 12 && txt.length <= 42 && /full\s+life\s+report/i.test(txt)){
          var r = el.getBoundingClientRect();
          var ptxt = el.parentElement ? (el.parentElement.textContent || "") : "";
          var isTop = (r.top < 110) || !!(el.closest && el.closest("header, nav, .navbar, .topbar"));
          if(isTop && !flrTop) flrTop = el;
          else if((/instant\s+answers/i.test(ptxt) || !isTop) && !flrTab) flrTab = el;
        }
      }
      if(!flrTab) return;

      // Locate Get Started card (gsCard) and the 2-column Hero Row (heroRow) + Left Hero Column (leftCol)
      var cur = flrTab;
      var gsCard = null, heroRow = null, leftCol = null;
      while(cur && cur !== document.body && cur !== document.documentElement){
        var par = cur.parentElement;
        if(par && par !== document.body){
          var visKids = Array.prototype.slice.call(par.children).filter(function(c){
            return c.tagName !== "SCRIPT" && c.tagName !== "STYLE" && window.getComputedStyle(c).display !== "none";
          });
          if(visKids.length === 2 && cur.querySelector("input")){
            var sib = (visKids[0] === cur) ? visKids[1] : visKids[0];
            var curTxt = (cur.textContent || "");
            var sibTxt = (sib.textContent || "");
            var rC = cur.getBoundingClientRect(), rS = sib.getBoundingClientRect();
            var isSideBySide = Math.abs(rC.left - rS.left) > 80;
            var looksLikeHeroPair = (/get\s+started/i.test(curTxt) && !sib.querySelector("input") && sibTxt.length > 20);
            if(/get\s+started/i.test(curTxt) && (isSideBySide || looksLikeHeroPair)){
              gsCard = cur;
              heroRow = par;
              leftCol = sib;
              break;
            }
          }
        }
        cur = par;
      }
      if(!gsCard){
        // Fallback: climb from flrTab to the container holding both "Get Started" and an <input>
        var c2 = flrTab.parentElement;
        while(c2 && c2 !== document.body){
          if(/get\s+started/i.test(c2.textContent || "") && c2.querySelector("input")){
            gsCard = c2; break;
          }
          c2 = c2.parentElement;
        }
      }
      if(!gsCard) return;

      // Find the header block vs form body siblings inside gsCard
      var host = gsCard;
      while(host.children.length === 1 && host.children[0].tagName === "DIV"){
        host = host.children[0];
      }
      var headerTop = null, bodySibs = [];
      for(var j=0;j<host.children.length;j++){
        var ch = host.children[j];
        if(ch.tagName === "SCRIPT" || ch.tagName === "STYLE") continue;
        if(ch.contains(flrTab)) headerTop = ch;
        else bodySibs.push(ch);
      }

      _mmRefs.heroRow = heroRow;
      _mmRefs.leftCol = leftCol;
      _mmRefs.gsOuter = gsCard;
      _mmRefs.gsCard = host;
      _mmRefs.gsHeaderTop = headerTop;
      _mmRefs.bodySibs = bodySibs;

      // Insert Match Making tab right after Full Life Report LIVE inside Get Started tab bar
      if(!document.getElementById("dh-mm-tab-btn")){
        var tabBtn = flrTab.cloneNode(false);
        tabBtn.id = "dh-mm-tab-btn";
        tabBtn.removeAttribute("onclick"); tabBtn.removeAttribute("data-tab"); tabBtn.removeAttribute("data-mode");
        tabBtn.classList.remove("active"); tabBtn.classList.remove("is-active"); tabBtn.classList.remove("selected");
        if(tabBtn.tagName === "A") tabBtn.setAttribute("href", "#match-making");
        else { tabBtn.setAttribute("type", "button"); tabBtn.style.cursor = "pointer"; }
        tabBtn.innerHTML = '💍 Match Making <span style="margin-left:5px;padding:1px 6px;border-radius:999px;background:#16a34a;color:#ffffff;font-size:9.5px;font-weight:800;vertical-align:middle;">NEW</span>';
        tabBtn.addEventListener("click", _openInlineMatchMaking, true);
        flrTab.parentNode.insertBefore(tabBtn, flrTab.nextSibling);
        _mmRefs.tabBtn = tabBtn;
      }

      // Wire sibling tabs in Get Started tab bar to collapse Match Making smoothly
      if(flrTab.parentElement){
        var tabSibs = Array.prototype.slice.call(flrTab.parentElement.querySelectorAll("a, button, [role='tab']"));
        _mmRefs.otherTabs = [];
        tabSibs.forEach(function(tb){
          if(tb.id === "dh-mm-tab-btn") return;
          _mmRefs.otherTabs.push(tb);
          if(!tb.dataset.dhMmExitWired){
            tb.dataset.dhMmExitWired = "1";
            tb.addEventListener("click", _closeInlineMatchMaking, true);
          }
        });
      }

      // Insert Match Making button right after Full Life Report in Top Navbar (also opens inline!)
      if(flrTop && !document.getElementById("dh-mm-nav-btn")){
        var navBtn = flrTop.cloneNode(false);
        navBtn.id = "dh-mm-nav-btn";
        navBtn.removeAttribute("onclick");
        navBtn.classList.remove("active"); navBtn.classList.remove("is-active"); navBtn.classList.remove("selected");
        if(navBtn.tagName === "A") navBtn.setAttribute("href", "#match-making");
        else { navBtn.setAttribute("type", "button"); navBtn.style.cursor = "pointer"; }
        navBtn.innerHTML = '💍 Match Making';
        navBtn.addEventListener("click", _openInlineMatchMaking, true);
        flrTop.parentNode.insertBefore(navBtn, flrTop.nextSibling);
        _mmRefs.navBtn = navBtn;

        // Wire top navbar Instant Answers / Full Life Report / Astrologer Login to collapse Match Making
        if(flrTop.parentElement){
          Array.prototype.slice.call(flrTop.parentElement.querySelectorAll("a, button")).forEach(function(nb){
            if(nb.id === "dh-mm-nav-btn") return;
            if(!nb.dataset.dhMmExitWired){
              nb.dataset.dhMmExitWired = "1";
              nb.addEventListener("click", _closeInlineMatchMaking, true);
            }
          });
        }
      }
    }catch(e){}
  }

  // Fetch status (₹49 / Admin bypass) silently
  if(typeof fetch === "function") fetch("/api/match-making/status", { credentials: "same-origin" })
    .then(function(r){ return r.json(); })
    .then(function(d){ if(d && d.ok){ _mmStatus = d; _updateButtons(); } })
    .catch(function(){});

  if(document.readyState === "loading") document.addEventListener("DOMContentLoaded", _wireLandingInline);
  else _wireLandingInline();
  setTimeout(_wireLandingInline, 300);
  setTimeout(_wireLandingInline, 1000);
})();
</script>
<!-- /DH_MATCH_MAKING_V1_5 -->
"""


@app.middleware("http")
async def _dh_inject_match_making_landing_card_v1(request, call_next):
    response = await call_next(request)
    try:
        path = (request.url.path or "").strip().lower().rstrip("/") or "/"
        ctype = (response.headers.get("content-type") or "").lower()
        if request.method == "GET" and path in ("/", "/landing-home", "/home", "/landing", "/index.html", "/landing.html") and "text/html" in ctype and response.status_code == 200:
            raw_bytes = b""
            if hasattr(response, "body_iterator") and response.body_iterator is not None:
                chunks = []
                async for chunk in response.body_iterator:
                    chunks.append(chunk if isinstance(chunk, (bytes, bytearray)) else str(chunk).encode("utf-8"))
                raw_bytes = b"".join(chunks)
            elif hasattr(response, "body") and response.body is not None:
                raw_bytes = bytes(response.body)
            if not raw_bytes:
                return response
            cenc = (response.headers.get("content-encoding") or "").lower()
            if "gzip" in cenc:
                import gzip as _dh_gz
                raw_bytes = _dh_gz.decompress(raw_bytes)
            elif cenc and cenc != "identity":
                from fastapi.responses import Response as _DhResp
                return _DhResp(content=raw_bytes, status_code=response.status_code, headers=dict(response.headers))
            html_txt = raw_bytes.decode("utf-8", errors="replace")
            if "DH_MATCH_MAKING_V1_5" not in html_txt:
                low = html_txt.lower()
                idx = low.rfind("</body>")
                if idx == -1:
                    idx = low.rfind("</html>")
                if idx != -1:
                    html_txt = html_txt[:idx] + _DH_MM_LANDING_INJECT_HTML_V15 + html_txt[idx:]
                else:
                    html_txt = html_txt + _DH_MM_LANDING_INJECT_HTML_V15
                new_bytes = html_txt.encode("utf-8")
                from fastapi.responses import Response as _DhResp
                hdrs = {k: v for k, v in response.headers.items() if k.lower() not in ("content-length", "content-encoding")}
                hdrs["Cache-Control"] = "no-store"
                hdrs["X-DH-MM-Injected"] = "v1.5-inflow-loc"
                return _DhResp(content=new_bytes, status_code=response.status_code, headers=hdrs, media_type="text/html")
            from fastapi.responses import Response as _DhResp
            hdrs = {k: v for k, v in response.headers.items() if k.lower() not in ("content-length", "content-encoding")}
            return _DhResp(content=raw_bytes, status_code=response.status_code, headers=hdrs, media_type="text/html")
    except Exception:
        pass
    return response
# === /DH_MATCH_MAKING_LANDING_MW_V1_5 ===


# === DH_FREE_SUBS_DIAG_V1_9 ===
@app.get("/api/free-sub/me")
def api_dh_free_sub_me(request: Request):
    """V1.9 Live verification endpoint for DH_FREE_SUBS, GCS CSV, and ALL session cookies."""
    ck_names = sorted(list((getattr(request, "cookies", None) or {}).keys()))
    try:
        import free_subs_guard as _fsg
        user, is_admin, auth_src = _fsg.extract_signed_in_user(request)
        em = str((user or {}).get("email") or "").strip().lower()
        res = _fsg.get_diagnostic_summary(em, include_all_emails=is_admin)
        res["auth_source"] = auth_src
        res["received_cookie_names"] = ck_names
        return res
    except Exception as exc:
        return {"ok": False, "error": f"free_subs_guard error: {exc}", "received_cookie_names": ck_names}
# === /DH_FREE_SUBS_DIAG_V1_9 ===
