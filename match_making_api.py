#!/usr/bin/env python3
"""
match_making_api.py
===================
Destiny Hints — Dual-Mode Match Making & Upcoming 3-Month Dual-Fit Muhurath Engine
  - Mode 1: Marriage & Engagement (36-pt Ashtakoota + 10 South Indian Porutham +
            Kuja/Manglik Dosha & Cancellation + D1/D9 Synastry + 10-Yr Dasha Sync
            + 90-Day Dual-Fit Marriage/Engagement Muhuraths)
  - Mode 2: Business Partnership (6-Pillar Venture Synergy + Founder Role-Fit +
            D1/D10 Synastry + 10-Yr Business Cycle Sync + 90-Day Dual-Fit
            Signing/Launch Muhuraths)
  - Commercial Model:
      * Free Instant Preview (/api/match-making/preview) — ₹0 AI cost, <1s
      * Flat ₹49 (4900 paise) Unlock (/api/match-making/checkout + /verify-payment)
        whether GST is registered or not (set DH_GST_REGISTERED=1 when GSTIN active)
      * Automatic Admin Bypass for free unlimited testing
  - Output Book: Direct V10.10 paginated HTML sheets (.dh-sheet) with exact literal
    `Destiny Hints by GSPari Labs (Ganesh Solutions) | https://destinyhints.com || Page X of N`
    footers across Firefox, Brave, Chrome, Opera, Edge & Safari.
"""
from __future__ import annotations

import base64
import datetime as _dt
import hashlib
import hmac
import html as _html
import inspect
import json
import math
import os
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/match-making", tags=["match-making"])

MATCH_PRICE_INR: int = int(os.environ.get("DH_MATCH_PRICE_INR", "49") or "49")
MATCH_PRICE_PAISE: int = MATCH_PRICE_INR * 100

SIGN_NAMES = [
    "", "Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
    "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces",
]
SIGN_LORDS = [
    "", "Mars", "Venus", "Mercury", "Moon", "Sun", "Mercury",
    "Venus", "Mars", "Jupiter", "Saturn", "Saturn", "Jupiter",
]
NAKSHATRA_NAMES = [
    "Ashwini", "Bharani", "Krittika", "Rohini", "Mrigashira", "Ardra",
    "Punarvasu", "Pushya", "Ashlesha", "Magha", "Purva Phalguni", "Uttara Phalguni",
    "Hasta", "Chitra", "Swati", "Vishakha", "Anuradha", "Jyeshtha",
    "Mula", "Purva Ashadha", "Uttara Ashadha", "Shravana", "Dhanishta",
    "Shatabhisha", "Purva Bhadrapada", "Uttara Bhadrapada", "Revati",
]
TITHI_NAMES = [
    "",
    "Shukla Pratipada", "Shukla Dwitiya", "Shukla Tritiya", "Shukla Chaturthi", "Shukla Panchami",
    "Shukla Shashthi", "Shukla Saptami", "Shukla Ashtami", "Shukla Navami", "Shukla Dashami",
    "Shukla Ekadashi", "Shukla Dwadashi", "Shukla Trayodashi", "Shukla Chaturdashi", "Purnima",
    "Krishna Pratipada", "Krishna Dwitiya", "Krishna Tritiya", "Krishna Chaturthi", "Krishna Panchami",
    "Krishna Shashthi", "Krishna Saptami", "Krishna Ashtami", "Krishna Navami", "Krishna Dashami",
    "Krishna Ekadashi", "Krishna Dwadashi", "Krishna Trayodashi", "Krishna Chaturdashi", "Amavasya",
]
YOGA_NAMES = [
    "Vishkambha", "Priti", "Ayushman", "Saubhagya", "Shobhana", "Atiganda", "Sukarma", "Dhriti", "Shula",
    "Ganda", "Vriddhi", "Dhruva", "Vyaghata", "Harshana", "Vajra", "Siddhi", "Vyatipata", "Variyan",
    "Parigha", "Shiva", "Siddha", "Sadhya", "Shubha", "Shukla", "Brahma", "Indra", "Vaidhriti",
]
WEEKDAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

_RASHI_VARNA = [0, 3, 2, 1, 4, 3, 2, 1, 4, 3, 2, 1, 4]
_RASHI_VASHYA = ["", "C", "C", "M", "J", "V", "M", "M", "K", "C", "J", "M", "J"]
_VASHYA_SCORE = {
    ("C", "C"): 2.0, ("C", "M"): 0.5, ("C", "J"): 1.0, ("C", "V"): 0.0, ("C", "K"): 1.0,
    ("M", "C"): 0.5, ("M", "M"): 2.0, ("M", "J"): 0.5, ("M", "V"): 0.0, ("M", "K"): 1.0,
    ("J", "C"): 1.0, ("J", "M"): 0.5, ("J", "J"): 2.0, ("J", "V"): 1.0, ("J", "K"): 1.0,
    ("V", "C"): 0.0, ("V", "M"): 0.0, ("V", "J"): 1.0, ("V", "V"): 2.0, ("V", "K"): 0.0,
    ("K", "C"): 1.0, ("K", "M"): 1.0, ("K", "J"): 1.0, ("K", "V"): 0.0, ("K", "K"): 2.0,
}
_NAK_YONI = [
    "Horse", "Elephant", "Sheep", "Serpent", "Serpent", "Dog", "Cat", "Sheep", "Cat",
    "Rat", "Rat", "Cow", "Buffalo", "Tiger", "Buffalo", "Tiger", "Deer", "Deer",
    "Dog", "Monkey", "Mongoose", "Monkey", "Lion", "Horse", "Lion", "Cow", "Elephant",
]
_YONI_ENEMIES = {
    ("Horse", "Buffalo"), ("Buffalo", "Horse"), ("Elephant", "Lion"), ("Lion", "Elephant"),
    ("Sheep", "Monkey"), ("Monkey", "Sheep"), ("Serpent", "Mongoose"), ("Mongoose", "Serpent"),
    ("Dog", "Deer"), ("Deer", "Dog"), ("Cat", "Rat"), ("Rat", "Cat"), ("Cow", "Tiger"), ("Tiger", "Cow"),
}
_YONI_FRIENDS = {
    ("Horse", "Deer"), ("Deer", "Horse"), ("Elephant", "Cow"), ("Cow", "Elephant"),
    ("Sheep", "Cow"), ("Cow", "Sheep"), ("Monkey", "Deer"), ("Deer", "Monkey"),
    ("Dog", "Horse"), ("Horse", "Dog"), ("Cat", "Tiger"), ("Tiger", "Cat"), ("Buffalo", "Cow"), ("Cow", "Buffalo"),
}
_PLANET_REL = {
    "Sun":     {"F": {"Moon", "Mars", "Jupiter"}, "N": {"Mercury"}, "E": {"Venus", "Saturn"}},
    "Moon":    {"F": {"Sun", "Mercury"}, "N": {"Mars", "Jupiter", "Venus", "Saturn"}, "E": set()},
    "Mars":    {"F": {"Sun", "Moon", "Jupiter"}, "N": {"Venus", "Saturn"}, "E": {"Mercury"}},
    "Mercury": {"F": {"Sun", "Venus"}, "N": {"Mars", "Jupiter", "Saturn"}, "E": {"Moon"}},
    "Jupiter": {"F": {"Sun", "Moon", "Mars"}, "N": {"Saturn"}, "E": {"Mercury", "Venus"}},
    "Venus":   {"F": {"Mercury", "Saturn"}, "N": {"Mars", "Jupiter"}, "E": {"Sun", "Moon"}},
    "Saturn":  {"F": {"Mercury", "Venus"}, "N": {"Jupiter"}, "E": {"Sun", "Moon", "Mars"}},
}
_NAK_GANA = [
    0, 1, 2, 1, 0, 1, 0, 0, 2,
    2, 1, 1, 0, 2, 0, 2, 0, 2,
    2, 1, 1, 0, 2, 2, 1, 1, 0,
]
_GANA_LABEL = ["Deva (Harmonious)", "Manushya (Practical)", "Rakshasa (Independent)"]
_NAK_NADI = [
    0, 1, 2, 2, 1, 0, 0, 1, 2,
    2, 1, 0, 0, 1, 2, 2, 1, 0,
    0, 1, 2, 2, 1, 0, 0, 1, 2,
]
_NADI_LABEL = ["Adi (Vata)", "Madhya (Pitta)", "Antya (Kapha)"]
_NAK_RAJJU = [
    0, 1, 2, 3, 4, 3, 2, 1, 0,
    0, 1, 2, 3, 4, 3, 2, 1, 0,
    0, 1, 2, 3, 4, 3, 2, 1, 0,
]
_RAJJU_LABEL = ["Pada (Feet)", "Kati (Waist)", "Nabhi (Navel)", "Kanta (Neck)", "Siro (Head)"]
_VEDHA_PAIRS = {
    (0, 17), (1, 16), (2, 15), (3, 14), (5, 21), (6, 20), (7, 19), (8, 18),
    (9, 26), (10, 25), (11, 24), (12, 23), (4, 13), (4, 22), (13, 22),
}

_BUILTIN_CITIES = [
    {"name": "Guntur, Andhra Pradesh, India", "lat": 16.3067, "lon": 80.4365, "tz": 5.5},
    {"name": "Vijayawada, Andhra Pradesh, India", "lat": 16.5062, "lon": 80.6480, "tz": 5.5},
    {"name": "Hyderabad, Telangana, India", "lat": 17.3850, "lon": 78.4867, "tz": 5.5},
    {"name": "Visakhapatnam, Andhra Pradesh, India", "lat": 17.6868, "lon": 83.2185, "tz": 5.5},
    {"name": "Tirupati, Andhra Pradesh, India", "lat": 13.6288, "lon": 79.4192, "tz": 5.5},
    {"name": "Nellore, Andhra Pradesh, India", "lat": 14.4426, "lon": 79.9865, "tz": 5.5},
    {"name": "Kakinada, Andhra Pradesh, India", "lat": 16.9891, "lon": 82.2475, "tz": 5.5},
    {"name": "Rajahmundry, Andhra Pradesh, India", "lat": 17.0005, "lon": 81.8040, "tz": 5.5},
    {"name": "Kurnool, Andhra Pradesh, India", "lat": 15.8281, "lon": 78.0373, "tz": 5.5},
    {"name": "Warangal, Telangana, India", "lat": 17.9689, "lon": 79.5941, "tz": 5.5},
    {"name": "Bengaluru, Karnataka, India", "lat": 12.9716, "lon": 77.5946, "tz": 5.5},
    {"name": "Chennai, Tamil Nadu, India", "lat": 13.0827, "lon": 80.2707, "tz": 5.5},
    {"name": "Coimbatore, Tamil Nadu, India", "lat": 11.0168, "lon": 76.9558, "tz": 5.5},
    {"name": "Madurai, Tamil Nadu, India", "lat": 9.9252, "lon": 78.1198, "tz": 5.5},
    {"name": "Kochi, Kerala, India", "lat": 9.9312, "lon": 76.2673, "tz": 5.5},
    {"name": "Thiruvananthapuram, Kerala, India", "lat": 8.5241, "lon": 76.9366, "tz": 5.5},
    {"name": "Mumbai, Maharashtra, India", "lat": 19.0760, "lon": 72.8777, "tz": 5.5},
    {"name": "Pune, Maharashtra, India", "lat": 18.5204, "lon": 73.8567, "tz": 5.5},
    {"name": "Nagpur, Maharashtra, India", "lat": 21.1458, "lon": 79.0882, "tz": 5.5},
    {"name": "New Delhi, Delhi, India", "lat": 28.6139, "lon": 77.2090, "tz": 5.5},
    {"name": "Noida, Uttar Pradesh, India", "lat": 28.5355, "lon": 77.3910, "tz": 5.5},
    {"name": "Gurugram, Haryana, India", "lat": 28.4595, "lon": 77.0266, "tz": 5.5},
    {"name": "Lucknow, Uttar Pradesh, India", "lat": 26.8467, "lon": 80.9462, "tz": 5.5},
    {"name": "Varanasi, Uttar Pradesh, India", "lat": 25.3176, "lon": 82.9739, "tz": 5.5},
    {"name": "Jaipur, Rajasthan, India", "lat": 26.9124, "lon": 75.7873, "tz": 5.5},
    {"name": "Ahmedabad, Gujarat, India", "lat": 23.0225, "lon": 72.5714, "tz": 5.5},
    {"name": "Surat, Gujarat, India", "lat": 21.1702, "lon": 72.8311, "tz": 5.5},
    {"name": "Kolkata, West Bengal, India", "lat": 22.5726, "lon": 88.3639, "tz": 5.5},
    {"name": "Bhubaneswar, Odisha, India", "lat": 20.2961, "lon": 85.8245, "tz": 5.5},
    {"name": "Patna, Bihar, India", "lat": 25.5941, "lon": 85.1376, "tz": 5.5},
    {"name": "Indore, Madhya Pradesh, India", "lat": 22.7196, "lon": 75.8577, "tz": 5.5},
    {"name": "Bhopal, Madhya Pradesh, India", "lat": 23.2599, "lon": 77.4126, "tz": 5.5},
    {"name": "Chandigarh, India", "lat": 30.7333, "lon": 76.7794, "tz": 5.5},
    {"name": "Mysuru, Karnataka, India", "lat": 12.2958, "lon": 76.6394, "tz": 5.5},
    {"name": "Mangaluru, Karnataka, India", "lat": 12.9141, "lon": 74.8560, "tz": 5.5},
    {"name": "New York, USA", "lat": 40.7128, "lon": -74.0060, "tz": -5.0},
    {"name": "San Jose, California, USA", "lat": 37.3382, "lon": -121.8863, "tz": -8.0},
    {"name": "Dallas, Texas, USA", "lat": 32.7767, "lon": -96.7970, "tz": -6.0},
    {"name": "Chicago, Illinois, USA", "lat": 41.8781, "lon": -87.6298, "tz": -6.0},
    {"name": "London, UK", "lat": 51.5074, "lon": -0.1278, "tz": 0.0},
    {"name": "Dubai, UAE", "lat": 25.2048, "lon": 55.2708, "tz": 4.0},
    {"name": "Singapore", "lat": 1.3521, "lon": 103.8198, "tz": 8.0},
    {"name": "Sydney, Australia", "lat": -33.8688, "lon": 151.2093, "tz": 10.0},
    {"name": "Toronto, Canada", "lat": 43.6532, "lon": -79.3832, "tz": -5.0},
]

_UI_STRINGS: Dict[str, Dict[str, str]] = {
    "English": {
        "brand_title": "Destiny Hints — Match Making & 3-Month Muhurath",
        "brand_sub": "GSPari Labs · Dual-Horoscope Compatibility & Muhurath Book",
        "marriage_title": "Marriage & Engagement Compatibility Report",
        "business_title": "Business Partnership Synergy Report",
        "muhurath_title": "Upcoming 3-Month Dual-Fit Muhurath Calendar",
        "btn_print": "Print / Save PDF",
        "btn_back": "← Landing",
        "person_a": "Person A",
        "person_b": "Person B",
        "toc_title": "Table of Contents (Master Index)",
        "col_section": "Part / Section",
        "col_page": "Page",
        "disclaimer_lbl": "Disclaimer",
        "disclaimer_txt": "Interpretive Vedic astrology & Panchang Muhurath guidance by Destiny Hints (GSPari Labs / Ganesh Solutions) for spiritual reflection, cultural consultation, and planning reference; not legal, financial, or medical advice.",
    },
    "Hindi": {
        "brand_title": "डेस्टिनी हिंट्स — कुंडली मिलान एवं 3-माह मुहूर्त",
        "brand_sub": "GSPari Labs · द्वि-कुंडली मिलान एवं शुभ मुहूर्त रिपोर्ट",
        "marriage_title": "विवाह एवं सगाई कुंडली मिलान रिपोर्ट",
        "business_title": "व्यापारिक साझेदारी अनुकूलता रिपोर्ट",
        "muhurath_title": "आगामी 3 माह के द्वि-कुंडली शुभ मुहूर्त",
        "btn_print": "प्रिंट / PDF सेव करें",
        "btn_back": "← होम पेज",
        "person_a": "व्यक्ति A",
        "person_b": "व्यक्ति B",
        "toc_title": "विषय सूची (मास्टर इंडेक्स)",
        "col_section": "भाग / अनुभाग",
        "col_page": "पृष्ठ",
        "disclaimer_lbl": "अस्वीकरण",
        "disclaimer_txt": "डेस्टिनी हिंट्स (GSPari Labs / Ganesh Solutions) द्वारा प्रस्तुत वैदिक ज्योतिष एवं पंचांग मुहूर्त मार्गदर्शन केवल सांस्कृतिक एवं योजना संदर्भ हेतु है; यह कानूनी, वित्तीय या चिकित्सीय सलाह नहीं है।",
    },
    "Telugu": {
        "brand_title": "డెస్టినీ హింట్స్ — వివాహ/వ్యాపార పొంతన & 3 నెలల ముహూర్తాలు",
        "brand_sub": "GSPari Labs · జంట జాతక పొంతన & శుభ ముహూర్త గ్రంథం",
        "marriage_title": "వివాహ & నిశ్చితార్థ జాతక పొంతన నివేదిక",
        "business_title": "వ్యాపార భాగస్వామ్య పొంతన నివేదిక",
        "muhurath_title": "రాబోయే 3 నెలల జంట శుభ ముహూర్త పట్టిక",
        "btn_print": "ప్రింట్ / PDF సేవ్",
        "btn_back": "← హోమ్ పేజీ",
        "person_a": "వ్యక్తి A",
        "person_b": "వ్యక్తి B",
        "toc_title": "విషయ సూచిక (మాస్టర్ ఇండెక్స్)",
        "col_section": "విభాగం",
        "col_page": "పేజీ",
        "disclaimer_lbl": "గమనిక",
        "disclaimer_txt": "డెస్టినీ హింట్స్ (GSPari Labs / Ganesh Solutions) అందించే వైదిక జ్యోతిష్య మరియు పంచాంగ ముహూర్త మార్గదర్శకం సాంస్కృతిక మరియు ప్రణాళికా సూచన కోసం మాత్రమే; ఇది చట్టపరమైన, ఆర్థిక లేదా వైద్య సలహా కాదు.",
    },
}


class MatchPersonInput(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    date: str = Field(..., description="YYYY-MM-DD")
    time: str = Field("12:00:00", description="HH:MM or HH:MM:SS")
    place: str = Field("Guntur, Andhra Pradesh, India")
    lat: float = Field(16.3067)
    lon: float = Field(80.4365)
    tz_hours: float = Field(5.5)
    gender: str = Field("Male")


class MatchPrefsInput(BaseModel):
    mode: str = Field("marriage", description="marriage | business")
    language: str = Field("English")
    chart_style: str = Field("South Indian")
    ayanamsa: str = Field("Lahiri")
    event_place: str = Field("")
    event_lat: Optional[float] = None
    event_lon: Optional[float] = None
    event_tz_hours: Optional[float] = None


class MatchPreviewReq(BaseModel):
    person_a: MatchPersonInput
    person_b: MatchPersonInput
    prefs: MatchPrefsInput = Field(default_factory=MatchPrefsInput)


class MatchVerifyReq(BaseModel):
    order_id: str
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


def _web_mod():
    import web_api
    return web_api


def _ia_mod():
    try:
        import instant_answers_api as ia
        return ia
    except Exception:
        return None


def _norm_lang(lang: str) -> str:
    low = str(lang or "English").strip().lower()
    if low.startswith("hi") or "हिं" in low:
        return "Hindi"
    if low.startswith("te") or "తె" in low:
        return "Telugu"
    return "English"


def _norm_mode(mode: str) -> str:
    low = str(mode or "marriage").strip().lower()
    if any(k in low for k in ("bus", "part", "vent", "corp", "co")):
        return "business"
    return "marriage"


def _is_gst_registered() -> bool:
    return str(os.environ.get("DH_GST_REGISTERED", "0")).strip().lower() in ("1", "true", "yes", "on")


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
    email = str(user.get("email") or (nested.get("email") if isinstance(nested, dict) else "") or "").strip().lower()
    admin_env = os.environ.get("ADMIN_EMAILS", "") or os.environ.get("ANTH_ADMIN_EMAILS", "")
    admins = {e.strip().lower() for e in admin_env.split(",") if e.strip()}
    admins.add("ravikishoreca@gmail.com")
    return bool(email and email in admins)


def _get_current_user(request: Request) -> Tuple[Optional[Dict[str, Any]], bool]:
    """DH_MM_UNIV_AUTH_V1_9: Recognizes BOTH Astrologer/Admin AND Customer Gmail Sign-In cookies."""
    try:
        import free_subs_guard as _fsg
        user, is_adm, _src = _fsg.extract_signed_in_user(request)
        if user is not None:
            return user, (is_adm or _is_admin_user(user))
    except Exception:
        pass
    try:
        wm = _web_mod()
        ck = request.cookies.get(wm.SESSION_COOKIE_NAME)
        user = wm._verify_session_token(ck) if ck else None
        return user, _is_admin_user(user)
    except Exception:
        return None, False


def _get_razorpay_creds() -> Tuple[str, str]:
    kid = (os.environ.get("RAZORPAY_KEY_ID") or os.environ.get("RZP_KEY_ID") or "").strip()
    ksec = (os.environ.get("RAZORPAY_KEY_SECRET") or os.environ.get("RZP_KEY_SECRET") or "").strip()
    if not (kid and ksec):
        ia = _ia_mod()
        if ia is not None:
            for a_id in ("RAZORPAY_KEY_ID", "_RAZORPAY_KEY_ID"):
                if not kid and getattr(ia, a_id, None):
                    kid = str(getattr(ia, a_id)).strip()
            for a_sec in ("RAZORPAY_KEY_SECRET", "_RAZORPAY_KEY_SECRET"):
                if not ksec and getattr(ia, a_sec, None):
                    ksec = str(getattr(ia, a_sec)).strip()
    return kid, ksec


def _is_payment_required() -> bool:
    ia = _ia_mod()
    if ia is not None and hasattr(ia, "_is_payment_gateway_required"):
        try:
            if not ia._is_payment_gateway_required():
                return False
        except Exception:
            pass
    kid, ksec = _get_razorpay_creds()
    return bool(kid and ksec)


def _match_data_dir() -> Path:
    try:
        wm = _web_mod()
        base = Path(wm.DATA_DIR) / "match_orders"
    except Exception:
        base = Path(__file__).resolve().parent / "data" / "match_orders"
    base.mkdir(parents=True, exist_ok=True)
    return base


def _gcs_bucket():
    bname = ""
    for k in ("GCS_DATA_BUCKET", "ANTH_GCS_BUCKET", "GCS_BUCKET", "STORAGE_BUCKET", "BUCKET_NAME"):
        val = (os.environ.get(k) or "").strip()
        if val:
            bname = val[5:].split("/", 1)[0].strip() if val.startswith("gs://") else val
            break
    if not bname:
        return None
    try:
        from google.cloud import storage  # type: ignore
        return storage.Client().bucket(bname)
    except Exception:
        return None


def _save_match_order(rec: Dict[str, Any]) -> None:
    oid = str(rec.get("order_id") or "").strip()
    if not oid:
        return
    raw = json.dumps(rec, ensure_ascii=False).encode("utf-8")
    try:
        (_match_data_dir() / f"{oid}.json").write_bytes(raw)
    except Exception:
        pass
    try:
        bkt = _gcs_bucket()
        if bkt is not None:
            bkt.blob(f"match_orders/{oid}.json").upload_from_string(raw, content_type="application/json")
    except Exception:
        pass


def _load_match_order(oid: str) -> Optional[Dict[str, Any]]:
    safe = re.sub(r"[^A-Za-z0-9_\-]", "", str(oid or ""))
    if not safe:
        return None
    fp = _match_data_dir() / f"{safe}.json"
    if fp.is_file():
        try:
            return json.loads(fp.read_text(encoding="utf-8"))
        except Exception:
            pass
    try:
        bkt = _gcs_bucket()
        if bkt is not None:
            bl = bkt.blob(f"match_orders/{safe}.json")
            if bl.exists():
                data = json.loads(bl.download_as_bytes().decode("utf-8"))
                try:
                    fp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                except Exception:
                    pass
                return data
    except Exception:
        pass
    return None


def _secret_key() -> bytes:
    s = (os.environ.get("SESSION_SECRET") or os.environ.get("RAZORPAY_KEY_SECRET") or "destinyhints-match-secret-2026").strip()
    return s.encode("utf-8")


def _sign_rtok(rec: Dict[str, Any]) -> str:
    slim = {
        "order_id": rec.get("order_id"),
        "status": rec.get("status"),
        "owner_email": rec.get("owner_email"),
        "amount_paise": rec.get("amount_paise", 0),
        "created_at": rec.get("created_at"),
        "person_a": rec.get("person_a"),
        "person_b": rec.get("person_b"),
        "prefs": rec.get("prefs"),
    }
    raw = json.dumps(slim, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii")
    sig = hmac.new(_secret_key(), b64.encode("ascii"), hashlib.sha256).hexdigest()[:24]
    return f"{b64}.{sig}"


def _verify_rtok(oid: str, rtok: Optional[str]) -> Optional[Dict[str, Any]]:
    if not rtok or "." not in rtok:
        return None
    try:
        b64, sig = rtok.rsplit(".", 1)
        exp = hmac.new(_secret_key(), b64.encode("ascii"), hashlib.sha256).hexdigest()[:24]
        if not hmac.compare_digest(sig, exp):
            return None
        data = json.loads(base64.urlsafe_b64decode(b64.encode("ascii")).decode("utf-8"))
        if str(data.get("order_id") or "") != str(oid):
            return None
        return data
    except Exception:
        return None


def _julian_day_ut(y: int, m: int, d: int, ut_hours: float) -> float:
    if m <= 2:
        y -= 1
        m += 12
    a = y // 100
    b = 2 - a + (a // 4)
    return int(365.25 * (y + 4716)) + int(30.6001 * (m + 1)) + d + (ut_hours / 24.0) + b - 1524.5


def _lahiri_ayanamsa_deg(jd: float) -> float:
    t_yr = (jd - 2451545.0) / 365.25
    return (23.853055 + t_yr * (50.290966 / 3600.0)) % 360.0


def _try_swe():
    try:
        import swisseph as swe  # type: ignore
        swe.set_sid_mode(swe.SIDM_LAHIRI, 0, 0)
        return swe
    except Exception:
        return None


def _planet_sidereal_lons(jd: float) -> Dict[str, float]:
    swe = _try_swe()
    if swe is not None:
        flags = swe.FLG_SWIEPH | swe.FLG_SIDEREAL
        mapping = {
            "Sun": swe.SUN, "Moon": swe.MOON, "Mars": swe.MARS,
            "Mercury": swe.MERCURY, "Jupiter": swe.JUPITER, "Venus": swe.VENUS,
            "Saturn": swe.SATURN, "Rahu": swe.TRUE_NODE,
        }
        out: Dict[str, float] = {}
        try:
            for name, pid in mapping.items():
                pos, _ = swe.calc_ut(jd, pid, flags)
                out[name] = float(pos[0]) % 360.0
            out["Ketu"] = (out["Rahu"] + 180.0) % 360.0
            return out
        except Exception:
            pass

    d = jd - 2451545.0
    t = d / 36525.0
    aya = _lahiri_ayanamsa_deg(jd)
    l0 = (280.46646 + 36000.76983 * t) % 360.0
    m_s = math.radians((357.52911 + 35999.05029 * t) % 360.0)
    c_s = (1.914602 - 0.004817 * t) * math.sin(m_s) + 0.019993 * math.sin(2 * m_s)
    sun_trop = (l0 + c_s) % 360.0

    lm = (218.3164477 + 481267.88123421 * t) % 360.0
    dm = math.radians((297.8501921 + 445267.1114034 * t) % 360.0)
    mm = math.radians((134.9633964 + 477198.8675055 * t) % 360.0)
    fm = math.radians((93.2720950 + 483202.0175233 * t) % 360.0)
    moon_trop = (
        lm + 6.288774 * math.sin(mm) + 1.274027 * math.sin(2 * dm - mm)
        + 0.658314 * math.sin(2 * dm) + 0.213618 * math.sin(2 * mm)
        - 0.185116 * math.sin(m_s) - 0.114332 * math.sin(2 * fm)
    ) % 360.0

    def _mean_geo(l_ref: float, rate: float, r_au: float) -> float:
        lp = math.radians((l_ref + rate * d) % 360.0)
        le = math.radians((100.46645 + 0.98564736 * d) % 360.0)
        return math.degrees(math.atan2(r_au * math.sin(lp) - math.sin(le), r_au * math.cos(lp) - math.cos(le))) % 360.0

    rahu_trop = (125.04452 - 0.05295376 * d) % 360.0
    trop = {
        "Sun": sun_trop, "Moon": moon_trop,
        "Mercury": _mean_geo(252.25084, 4.09233445, 0.3871),
        "Venus": _mean_geo(181.97973, 1.60213034, 0.7233),
        "Mars": _mean_geo(355.45332, 0.52403295, 1.5237),
        "Jupiter": _mean_geo(34.40438, 0.08309121, 5.2034),
        "Saturn": _mean_geo(49.94432, 0.03345965, 9.5371),
        "Rahu": rahu_trop,
    }
    sid = {k: (v - aya) % 360.0 for k, v in trop.items()}
    sid["Ketu"] = (sid["Rahu"] + 180.0) % 360.0
    return sid


def _sidereal_ascendant_deg(jd: float, lat: float, lon: float) -> float:
    swe = _try_swe()
    if swe is not None:
        try:
            _, ascmc = swe.houses_ex(jd, float(lat), float(lon), b"P", swe.FLG_SIDEREAL)
            return float(ascmc[0]) % 360.0
        except Exception:
            pass
    t = (jd - 2451545.0) / 36525.0
    gmst = (280.46061837 + 360.98564736629 * (jd - 2451545.0) + 0.000387933 * t * t) % 360.0
    lst = math.radians((gmst + float(lon)) % 360.0)
    eps = math.radians(23.439291 - 0.0130042 * t)
    phi = math.radians(float(lat))
    asc_trop = (math.degrees(math.atan2(-math.cos(lst), math.sin(lst) * math.cos(eps) + math.tan(phi) * math.sin(eps))) + 180.0) % 360.0
    return (asc_trop - _lahiri_ayanamsa_deg(jd)) % 360.0


def _approx_sunrise_sunset_hours(date_obj: _dt.date, lat: float, lon: float, tz_hours: float) -> Tuple[float, float]:
    n = date_obj.timetuple().tm_yday
    decl = math.radians(23.44 * math.sin(math.radians((360.0 / 365.0) * (n - 81))))
    phi = math.radians(max(-60.0, min(60.0, float(lat))))
    cos_h = max(-0.98, min(0.98, -math.tan(phi) * math.tan(decl)))
    half_day = math.degrees(math.acos(cos_h)) / 15.0
    b = math.radians((360.0 / 365.0) * (n - 81))
    eot_min = 9.87 * math.sin(2 * b) - 7.53 * math.cos(b) - 1.5 * math.sin(b)
    solar_noon = 12.0 + float(tz_hours) - (float(lon) / 15.0) - (eot_min / 60.0)
    return max(4.5, solar_noon - half_day), min(21.0, solar_noon + half_day)


def _fmt_hhmm(h_float: float) -> str:
    h_float = h_float % 24.0
    tot_m = int(round(h_float * 60))
    hh = (tot_m // 60) % 24
    mm = tot_m % 60
    ap = "AM" if hh < 12 else "PM"
    h12 = hh % 12 or 12
    return f"{h12:02d}:{mm:02d} {ap}"


def _parse_date_time(date_s: str, time_s: str) -> Tuple[int, int, int, float]:
    m = re.match(r"^\s*(\d{4})-(\d{1,2})-(\d{1,2})", str(date_s or "1995-01-01"))
    y, mo, da = (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else (1995, 1, 1)
    tm = re.match(r"^\s*(\d{1,2}):(\d{1,2})(?::(\d{1,2}))?", str(time_s or "12:00:00"))
    hh = int(tm.group(1)) if tm else 12
    mm = int(tm.group(2)) if tm else 0
    ss = int(tm.group(3) or 0) if tm else 0
    return y, mo, da, hh + mm / 60.0 + ss / 3600.0


def _compute_navamsa_sign(lon_deg: float) -> int:
    lon = float(lon_deg) % 360.0
    sign_idx = int(lon // 30.0) + 1
    part = int((lon % 30.0) // (30.0 / 9.0))
    rem = sign_idx % 4
    start = 1 if rem == 1 else (10 if rem == 2 else (7 if rem == 3 else 4))
    return ((start - 1 + part) % 12) + 1


def _compute_dashamsa_sign(lon_deg: float) -> int:
    lon = float(lon_deg) % 360.0
    sign_idx = int(lon // 30.0) + 1
    part = int((lon % 30.0) // 3.0)
    start = sign_idx if (sign_idx % 2 == 1) else (((sign_idx + 8 - 1) % 12) + 1)
    return ((start - 1 + part) % 12) + 1


def _compute_vimshottari_10yr(moon_lon: float, dob: _dt.date) -> List[Dict[str, Any]]:
    seq = [("Ketu", 7), ("Venus", 20), ("Sun", 6), ("Moon", 10), ("Mars", 7), ("Rahu", 18), ("Jupiter", 16), ("Saturn", 19), ("Mercury", 17)]
    nak_span = 360.0 / 27.0
    nak_idx = int((moon_lon % 360.0) // nak_span) % 27
    frac_rem = 1.0 - ((moon_lon % nak_span) / nak_span)
    start_lord_idx = nak_idx % 9
    cur_dt = dob
    periods: List[Dict[str, Any]] = []
    for k in range(18):
        lord, yrs = seq[(start_lord_idx + k) % 9]
        dur_days = int(round((yrs * frac_rem if k == 0 else yrs) * 365.2425))
        end_dt = cur_dt + _dt.timedelta(days=dur_days)
        periods.append({"lord": lord, "start": cur_dt, "end": end_dt})
        cur_dt = end_dt
    today = _dt.date.today()
    out = []
    for yr_off in range(10):
        probe = _dt.date(today.year + yr_off, today.month, min(today.day, 28))
        md_lord, ad_lord = "Jupiter", "Saturn"
        for p in periods:
            if p["start"] <= probe <= p["end"]:
                md_lord = p["lord"]
                md_idx = [s[0] for s in seq].index(md_lord)
                md_yrs = seq[md_idx][1]
                ad_cur = p["start"]
                for j in range(9):
                    al, ay = seq[(md_idx + j) % 9]
                    ad_days = max(1, int(round((md_yrs * ay / 120.0) * 365.2425)))
                    ad_end = ad_cur + _dt.timedelta(days=ad_days)
                    if ad_cur <= probe <= ad_end:
                        ad_lord = al
                        break
                    ad_cur = ad_end
                break
        out.append({"year": probe.year, "md": md_lord, "ad": ad_lord})
    return out


def _fallback_rashi_svg(name: str, vcode: str, sign_map: Dict[str, int], style: str = "South Indian") -> str:
    abbr = {"Ascendant": "Asc", "Sun": "Su", "Moon": "Mo", "Mars": "Ma", "Mercury": "Me", "Jupiter": "Ju", "Venus": "Ve", "Saturn": "Sa", "Rahu": "Ra", "Ketu": "Ke"}
    by_sign: Dict[int, List[str]] = {s: [] for s in range(1, 13)}
    for p, s in sign_map.items():
        if p in abbr:
            by_sign[s].append(abbr[p])
    asc_s = sign_map.get("Ascendant", 1)
    pos = {12: (0, 0), 1: (1, 0), 2: (2, 0), 3: (3, 0), 4: (3, 1), 5: (3, 2), 6: (3, 3), 7: (2, 3), 8: (1, 3), 9: (0, 3), 10: (0, 2), 11: (0, 1)}
    cells = []
    for s, (c, r) in pos.items():
        x, y = c * 65, r * 55
        fill = "#fef3c7" if s == asc_s else "#ffffff"
        h_num = ((s - asc_s) % 12) + 1
        pts = " ".join(by_sign[s])
        cells.append(
            f'<rect x="{x}" y="{y}" width="65" height="55" fill="{fill}" stroke="#334155" stroke-width="1"/>'
            f'<text x="{x+4}" y="{y+12}" font-size="8.5" fill="#64748b" font-family="sans-serif">H{h_num}</text>'
            f'<text x="{x+32}" y="{y+33}" text-anchor="middle" font-size="10.5" font-weight="700" fill="#0f294a" font-family="sans-serif">{_html.escape(pts)}</text>'
        )
    center = (
        f'<rect x="65" y="55" width="130" height="110" fill="#f8fafc" stroke="#334155" stroke-width="1"/>'
        f'<text x="130" y="103" text-anchor="middle" font-size="12" font-weight="700" fill="#0f294a" font-family="sans-serif">{_html.escape(name[:16])}</text>'
        f'<text x="130" y="121" text-anchor="middle" font-size="10" fill="#1d4ed8" font-family="sans-serif">{_html.escape(vcode)} · {_html.escape(SIGN_NAMES[asc_s])}</text>'
    )
    return f'<svg viewBox="0 0 260 220" width="260" height="220" xmlns="http://www.w3.org/2000/svg">{"".join(cells)}{center}</svg>'


def _compute_person_profile(person: MatchPersonInput, prefs: MatchPrefsInput, include_svgs: bool = False) -> Dict[str, Any]:
    chart: Dict[str, Any] = {}
    svgs: Dict[str, str] = {}
    lang = _norm_lang(prefs.language)
    style = str(prefs.chart_style or "South Indian").strip() or "South Indian"

    try:
        wm = _web_mod()
        web_birth = wm.BirthInput(
            name=person.name, date=person.date, time=person.time,
            place=person.place, lat=float(person.lat), lon=float(person.lon),
            tz_hours=float(person.tz_hours), gender=person.gender or "Male",
        )
        web_prefs = wm.PrefsInput(ayanamsa=prefs.ayanamsa or "Lahiri", language=lang, chart_style=style)
        with wm._COMPUTE_LOCK:
            jhd = wm._build_jhd(web_birth)
            chart = wm._compute_enriched(jhd, web_prefs)
            if include_svgs:
                try:
                    import print_manager as pm
                    vfn = pm.render_varga_north_indian_svg if style.lower().startswith("north") else pm.render_varga_south_indian_svg
                    sig_v = inspect.signature(vfn)
                    vkw: Dict[str, Any] = {"lang": lang} if "lang" in sig_v.parameters else {}
                    for vc in ("D1", "D9", "D10"):
                        out_s = vfn(chart, vc, **vkw)
                        if isinstance(out_s, str) and "<svg" in out_s:
                            svgs[vc] = out_s
                except Exception:
                    pass
    except Exception:
        chart = {}

    planets_raw = chart.get("planets") or {}
    y, mo, da, local_h = _parse_date_time(person.date, person.time)
    jd_birth = _julian_day_ut(y, mo, da, local_h - float(person.tz_hours))
    fallback_lons = _planet_sidereal_lons(jd_birth)
    fallback_asc = _sidereal_ascendant_deg(jd_birth, person.lat, person.lon)

    def _p_lon(name: str) -> float:
        p = planets_raw.get(name)
        if isinstance(p, dict):
            for k in ("longitude", "lon", "deg", "degree"):
                if p.get(k) is not None:
                    v = float(p[k])
                    if k in ("deg", "degree") and v < 30.0 and p.get("sign_num"):
                        return ((int(p["sign_num"]) - 1) * 30.0 + v) % 360.0
                    return v % 360.0
            if p.get("sign_num"):
                return ((int(p["sign_num"]) - 1) * 30.0 + float(p.get("deg_in_sign") or 15.0)) % 360.0
        return fallback_asc if name == "Ascendant" else fallback_lons.get(name, 0.0)

    lons: Dict[str, float] = {"Ascendant": _p_lon("Ascendant")}
    for pn in ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"):
        lons[pn] = _p_lon(pn)

    asc_sign = int(lons["Ascendant"] // 30.0) + 1
    moon_lon = lons["Moon"]
    moon_sign = int(moon_lon // 30.0) + 1
    moon_nak_idx = int(moon_lon // (360.0 / 27.0)) % 27
    moon_pada = int((moon_lon % (360.0 / 27.0)) // (360.0 / 108.0)) + 1

    p_signs = {k: int(v // 30.0) + 1 for k, v in lons.items()}
    p_houses = {k: ((s - asc_sign) % 12) + 1 for k, s in p_signs.items()}
    d9_signs = {k: _compute_navamsa_sign(v) for k, v in lons.items()}
    d10_signs = {k: _compute_dashamsa_sign(v) for k, v in lons.items()}

    sav_by_sign: Dict[int, int] = {s: 28 for s in range(1, 13)}
    av = chart.get("ashtakavarga") or {}
    sav_raw = av.get("sav") or av.get("SAV") or av.get("totals")
    if isinstance(sav_raw, dict):
        for s_idx in range(1, 13):
            sn = SIGN_NAMES[s_idx]
            if sn in sav_raw:
                try:
                    sav_by_sign[s_idx] = int(sav_raw[sn])
                except Exception:
                    pass
    elif isinstance(sav_raw, (list, tuple)) and len(sav_raw) >= 12:
        for s_idx in range(1, 13):
            try:
                sav_by_sign[s_idx] = int(sav_raw[s_idx - 1])
            except Exception:
                pass

    if include_svgs:
        for vcode, smap in (("D1", p_signs), ("D9", d9_signs), ("D10", d10_signs)):
            if vcode not in svgs:
                svgs[vcode] = _fallback_rashi_svg(person.name, vcode, smap, style)

    return {
        "name": person.name, "date": person.date, "time": person.time, "place": person.place, "gender": person.gender,
        "lons": lons, "signs": p_signs, "houses": p_houses, "d9_signs": d9_signs, "d10_signs": d10_signs,
        "asc_sign": asc_sign, "asc_name": SIGN_NAMES[asc_sign],
        "moon_sign": moon_sign, "moon_name": SIGN_NAMES[moon_sign],
        "moon_nak_idx": moon_nak_idx, "moon_nak_name": NAKSHATRA_NAMES[moon_nak_idx], "moon_pada": moon_pada,
        "sav_by_sign": sav_by_sign, "vim_10yr": _compute_vimshottari_10yr(moon_lon, _dt.date(y, mo, da)), "svgs": svgs,
    }


def _planet_relation(p1: str, p2: str) -> str:
    if p1 == p2:
        return "F"
    r = _PLANET_REL.get(p1, {})
    return "F" if p2 in r.get("F", set()) else ("E" if p2 in r.get("E", set()) else "N")


def _build_dasha_sync_10yr(pa: Dict[str, Any], pb: Dict[str, Any]) -> List[Dict[str, Any]]:
    benefics = {"Jupiter", "Venus", "Mercury", "Moon"}
    out = []
    for a_row, b_row in zip(pa["vim_10yr"], pb["vim_10yr"]):
        a_good = (a_row["md"] in benefics) or (a_row["ad"] in benefics)
        b_good = (b_row["md"] in benefics) or (b_row["ad"] in benefics)
        sync = "Peak Dual-Growth Year" if (a_good and b_good) else ("Balanced — One Partner Anchors Momentum" if (a_good or b_good) else "Disciplined Pace — Avoid Over-Leverage")
        out.append({"year": a_row["year"], "a_dasha": f"{a_row['md']}–{a_row['ad']}", "b_dasha": f"{b_row['md']}–{b_row['ad']}", "sync": sync})
    return out


def _compute_marriage_match(pa: Dict[str, Any], pb: Dict[str, Any]) -> Dict[str, Any]:
    ga = str(pa.get("gender") or "").strip().lower()
    gb = str(pb.get("gender") or "").strip().lower()
    bride, groom = (pb, pa) if (ga.startswith("m") and gb.startswith("f")) else (pa, pb)
    bs, gs = bride["moon_sign"], groom["moon_sign"]
    bn, gn = bride["moon_nak_idx"], groom["moon_nak_idx"]
    bl, gl = SIGN_LORDS[bs], SIGN_LORDS[gs]

    bv, gv = _RASHI_VARNA[bs], _RASHI_VARNA[gs]
    varna_pts = 1.0 if gv >= bv else 0.0
    vashya_pts = _VASHYA_SCORE.get((_RASHI_VASHYA[bs], _RASHI_VASHYA[gs]), 1.0)
    t_bg = ((gn - bn) % 27) % 9 + 1
    t_gb = ((bn - gn) % 27) % 9 + 1
    bad_t = {3, 5, 7}
    tara_pts = 3.0 if (t_bg not in bad_t and t_gb not in bad_t) else (1.5 if ((t_bg not in bad_t) or (t_gb not in bad_t)) else 0.0)
    by, gy = _NAK_YONI[bn], _NAK_YONI[gn]
    yoni_pts = 4.0 if by == gy else (0.0 if (by, gy) in _YONI_ENEMIES else (3.0 if (by, gy) in _YONI_FRIENDS else 2.0))
    r1, r2 = _planet_relation(bl, gl), _planet_relation(gl, bl)
    maitri_pts = {("F","F"):5.0,("F","N"):4.0,("N","F"):4.0,("N","N"):3.0,("F","E"):1.0,("E","F"):1.0,("N","E"):0.5,("E","N"):0.5,("E","E"):0.0}.get((r1, r2), 2.5)
    bg_g, gg_g = _NAK_GANA[bn], _NAK_GANA[gn]
    gana_pts = 6.0 if bg_g == gg_g else (5.0 if {bg_g, gg_g} == {0, 1} else (1.0 if (bg_g == 2 and gg_g == 0) else 0.0))

    dist_bg = ((gs - bs) % 12) + 1
    bhakoot_bad = dist_bg in (2, 12, 5, 9, 6, 8)
    bhakoot_cancelled = False
    bhakoot_note = "Auspicious Moon-sign axis supporting prosperity and harmony."
    if bhakoot_bad:
        if bl == gl or (r1 == "F" and r2 == "F"):
            bhakoot_cancelled = True
            bhakoot_pts = 7.0
            bhakoot_note = f"Axis {dist_bg}/{14-dist_bg} cancelled by friendly/same Rashi lords ({bl} & {gl})."
        else:
            bhakoot_pts = 0.0
            bhakoot_note = f"Bhakoot axis {dist_bg}/{14-dist_bg}; review D9 Navamsa & financial communication."
    else:
        bhakoot_pts = 7.0

    bn_n, gn_n = _NAK_NADI[bn], _NAK_NADI[gn]
    if bn_n != gn_n:
        nadi_pts = 8.0
        nadi_note = f"Distinct Nadis ({_NADI_LABEL[bn_n]} & {_NADI_LABEL[gn_n]}) — strong constitutional vitality."
    elif (bs == gs and bn != gn) or (bn == gn and bs != gs) or (bn == gn and bride["moon_pada"] != groom["moon_pada"]):
        nadi_pts = 8.0
        nadi_note = "Same Nadi exception applies (distinct Nakshatra/Rashi/Pada classical cancellation)."
    else:
        nadi_pts = 0.0
        nadi_note = f"Same Nadi ({_NADI_LABEL[bn_n]}); verify health/vitality compatibility and apply ethical remedies."

    ashtakoota_rows = [
        {"koota": "Varna (Work & Ego Harmony)", "max": 1, "score": varna_pts, "detail": f"Bride Varna {bv} · Groom Varna {gv}"},
        {"koota": "Vashya (Mutual Attraction)", "max": 2, "score": vashya_pts, "detail": f"{bride['moon_name']} ↔ {groom['moon_name']}"},
        {"koota": "Tara (Destiny & Longevity)", "max": 3, "score": tara_pts, "detail": f"Tara counts {t_bg} & {t_gb}"},
        {"koota": "Yoni (Intimacy & Instinct)", "max": 4, "score": yoni_pts, "detail": f"{by} ↔ {gy}"},
        {"koota": "Graha Maitri (Mental Wavelength)", "max": 5, "score": maitri_pts, "detail": f"{bl} ↔ {gl} ({r1}/{r2})"},
        {"koota": "Gana (Temperament Fit)", "max": 6, "score": gana_pts, "detail": f"{_GANA_LABEL[bg_g]} ↔ {_GANA_LABEL[gg_g]}"},
        {"koota": "Bhakoot (Emotional & Financial Flow)", "max": 7, "score": bhakoot_pts, "detail": bhakoot_note},
        {"koota": "Nadi (Health & Progeny Vitality)", "max": 8, "score": nadi_pts, "detail": nadi_note},
    ]
    total_36 = round(sum(r["score"] for r in ashtakoota_rows), 1)

    d_cnt = ((gn - bn) % 27) + 1
    rajju_ok = _NAK_RAJJU[bn] != _NAK_RAJJU[gn]
    vedha_ok = ((bn, gn) not in _VEDHA_PAIRS) and ((gn, bn) not in _VEDHA_PAIRS)
    porutham_rows = [
        {"name": "1. Dina (Daily Harmony & Health)", "ok": (d_cnt % 9) in (2, 4, 6, 8, 0), "note": f"Star count {d_cnt} from Bride"},
        {"name": "2. Gana (Temperament Compatibility)", "ok": gana_pts >= 5.0, "note": f"{_GANA_LABEL[bg_g]} & {_GANA_LABEL[gg_g]}"},
        {"name": "3. Mahendra (Prosperity & Progeny)", "ok": d_cnt in (4, 7, 10, 13, 16, 19, 22, 25), "note": "Supportive growth indicator" if d_cnt in (4, 7, 10, 13, 16, 19, 22, 25) else "Secondary booster"},
        {"name": "4. Stree Deergha (Long-Term Wellbeing)", "ok": d_cnt >= 13, "note": f"Nakshatra span = {d_cnt} stars"},
        {"name": "5. Yoni (Physical & Emotional Warmth)", "ok": yoni_pts >= 2.0, "note": f"{by} & {gy}"},
        {"name": "6. Rashi (Lineage & Family Stability)", "ok": (not bhakoot_bad or bhakoot_cancelled), "note": f"{bride['moon_name']} & {groom['moon_name']}"},
        {"name": "7. Rashyadhipati (Planetary Friendship)", "ok": maitri_pts >= 3.0, "note": f"{bl} & {gl}"},
        {"name": "8. Vasya (Mutual Devotion)", "ok": vashya_pts >= 1.0, "note": "Strong affinity" if vashya_pts >= 1.0 else "Needs conscious warmth"},
        {"name": "9. Rajju (Marital Longevity — Key)", "ok": rajju_ok, "note": f"{_RAJJU_LABEL[_NAK_RAJJU[bn]]} vs {_RAJJU_LABEL[_NAK_RAJJU[gn]]}"},
        {"name": "10. Vedha (Obstacle-Free Path)", "ok": vedha_ok, "note": "No Vedha affliction" if vedha_ok else "Classical Vedha pair present"},
    ]
    porutham_score = sum(1 for r in porutham_rows if r["ok"])

    def _manglik_check(prof: Dict[str, Any]) -> Dict[str, Any]:
        mh_l = prof["houses"]["Mars"]
        mh_m = ((prof["signs"]["Mars"] - prof["moon_sign"]) % 12) + 1
        mh_v = ((prof["signs"]["Mars"] - prof["signs"]["Venus"]) % 12) + 1
        hits = [lbl for lbl, h in (("Lagna", mh_l), ("Moon", mh_m), ("Venus", mh_v)) if h in {1, 2, 4, 7, 8, 12}]
        ms, js = prof["signs"]["Mars"], prof["signs"]["Jupiter"]
        cancels = []
        if ms in (1, 8, 10):
            cancels.append(f"Mars strong in {SIGN_NAMES[ms]}")
        if (((ms - js) % 12) + 1) in (1, 5, 7, 9):
            cancels.append("Benefic Jupiter aspect/conjunction on Mars")
        active = bool(hits) and not bool(cancels)
        return {"has_raw": bool(hits), "active": active, "hits": [f"{k} H{v}" for k, v in (("Lagna", mh_l), ("Moon", mh_m), ("Venus", mh_v)) if v in {1, 2, 4, 7, 8, 12}], "cancels": cancels, "label": "Cancelled / Low" if (hits and cancels) else ("Active Kuja Dosha" if active else "Non-Manglik")}

    ma, mb = _manglik_check(pa), _manglik_check(pb)
    if ma["active"] and mb["active"]:
        manglik_verdict, manglik_ok = "Balanced (Mutual Manglik Cancellation)", True
    elif (not ma["active"]) and (not mb["active"]):
        manglik_verdict, manglik_ok = "Clear — No Active Manglik Imbalance", True
    else:
        manglik_verdict, manglik_ok = "Partial Manglik Mismatch — Review D9 & Ethical Remedies", False

    d1_axis = ((pb["asc_sign"] - pa["asc_sign"]) % 12) + 1
    d9_axis = ((pb["d9_signs"]["Ascendant"] - pa["d9_signs"]["Ascendant"]) % 12) + 1
    syn_pts = 75 + (10 if d1_axis in (1, 3, 5, 7, 9, 11) else 0) + (10 if d9_axis in (1, 3, 5, 7, 9, 11) else 0) - (0 if rajju_ok else 12)
    jaimini = _compute_jaimini_match(pa, pb, "marriage")
    overall_pct = max(38, min(96, int(round((total_36 / 36.0) * 44 + (porutham_score / 10.0) * 20 + (jaimini["score"] / 100.0) * 20 + (syn_pts / 100.0) * 16))))
    verdict = "Highly Auspicious & Recommended Match" if overall_pct >= 74 else ("Good & Workable Match with Mindful Communication" if overall_pct >= 58 else "Cautious Match — Detailed Astrologer Review Advised")
    return {
        "mode": "marriage", "overall_pct": overall_pct, "verdict": verdict, "jaimini": jaimini,
        "ashtakoota_total": total_36, "ashtakoota_max": 36, "ashtakoota_rows": ashtakoota_rows,
        "porutham_score": porutham_score, "porutham_max": 10, "porutham_rows": porutham_rows,
        "manglik_a": ma, "manglik_b": mb, "manglik_verdict": manglik_verdict, "manglik_ok": manglik_ok,
        "d1_axis": d1_axis, "d9_axis": d9_axis, "dasha_sync": _build_dasha_sync_10yr(pa, pb),
    }


def _compute_business_match(pa: Dict[str, Any], pb: Dict[str, Any]) -> Dict[str, Any]:
    def _hsav(prof: Dict[str, Any], h: int) -> int:
        return int(prof["sav_by_sign"].get(((prof["asc_sign"] - 1 + h - 1) % 12) + 1, 28))

    def _axis(s1: int, s2: int) -> int:
        d = ((s2 - s1) % 12) + 1
        return 90 if d in (1, 5, 9) else (84 if d in (3, 7, 11) else (76 if d in (4, 10) else (64 if d in (2, 12) else 56)))

    p1 = _axis(pa["asc_sign"], pb["asc_sign"])
    p2 = int(round((_axis(pa["moon_sign"], pb["moon_sign"]) + min(95, (_hsav(pa, 7) + _hsav(pb, 7)) * 1.45)) / 2))
    p3 = int(round((_axis(pa["d10_signs"]["Ascendant"], pb["d10_signs"]["Ascendant"]) + min(95, (_hsav(pa, 10) + _hsav(pb, 10)) * 1.45)) / 2))
    p4 = min(96, int(round((_hsav(pa, 11) + _hsav(pb, 11)) * 1.52)))
    p5 = min(95, int(round((_hsav(pa, 2) + _hsav(pb, 2)) * 1.50)))
    p6 = int(round((_axis(pa["signs"]["Mercury"], pb["signs"]["Mercury"]) + min(94, (_hsav(pa, 6) + _hsav(pb, 6)) * 1.45)) / 2))

    pillars = [
        {"name": "1. Vision, Leadership & Core Alignment", "score": p1, "evidence": f"Lagnas {pa['asc_name']} & {pb['asc_name']}", "guidance": "Align quarterly vision goals in writing before major pivots."},
        {"name": "2. Trust, Contracts & Partner Chemistry", "score": p2, "evidence": f"Moon {pa['moon_name']} & {pb['moon_name']} · 7H SAV {_hsav(pa,7)}/{_hsav(pb,7)}", "guidance": "Define equity, exit terms, and signing authority clearly upfront."},
        {"name": "3. Execution, D10 Karma & Work Ethic", "score": p3, "evidence": f"D10 {SIGN_NAMES[pa['d10_signs']['Ascendant']]} & {SIGN_NAMES[pb['d10_signs']['Ascendant']]} · 10H SAV {_hsav(pa,10)}/{_hsav(pb,10)}", "guidance": "Split operational ownership so neither founder bottlenecks delivery."},
        {"name": "4. Revenue, Profit & Network Scaling", "score": p4, "evidence": f"11H Gains SAV: {pa['name']} ({_hsav(pa,11)}) · {pb['name']} ({_hsav(pb,11)})", "guidance": "Strongest monetization comes from recurring B2B/platform revenue."},
        {"name": "5. Cashflow, Reserves & Risk Discipline", "score": p5, "evidence": f"2H Treasury SAV: {pa['name']} ({_hsav(pa,2)}) · {pb['name']} ({_hsav(pb,2)})", "guidance": "Maintain dual-approval banking controls and 6-month cash runway."},
        {"name": "6. Operations, Negotiation & Conflict Grit", "score": p6, "evidence": f"Mercury {SIGN_NAMES[pa['signs']['Mercury']]} ↔ {SIGN_NAMES[pb['signs']['Mercury']]} · 6H SAV {_hsav(pa,6)}/{_hsav(pb,6)}", "guidance": "Schedule weekly metric check-ins to resolve friction early."},
    ]
    overall_pct = int(round(sum(x["score"] for x in pillars) / len(pillars)))

    def _role(prof: Dict[str, Any]) -> Tuple[str, str]:
        scores = {
            "Strategy, Brand & Vision": _hsav(prof, 1) + _hsav(prof, 9) + (6 if prof["houses"]["Sun"] in (1, 9, 10, 11) else 0),
            "Finance, Compliance & Treasury": _hsav(prof, 2) + _hsav(prof, 11) + (6 if prof["houses"]["Mercury"] in (1, 2, 5, 10, 11) else 0),
            "Operations, Systems & Execution": _hsav(prof, 6) + _hsav(prof, 10) + (6 if prof["houses"]["Saturn"] in (3, 6, 10, 11) else 0),
            "Sales, Clients & Partnerships": _hsav(prof, 3) + _hsav(prof, 7) + (6 if prof["houses"]["Venus"] in (1, 2, 7, 10, 11) else 0),
        }
        best = max(scores.items(), key=lambda kv: kv[1])[0]
        return best, f"Strongest natal house support ({prof['asc_name']} Rising · {prof['moon_name']} Moon)"

    role_a, role_a_note = _role(pa)
    role_b, role_b_note = _role(pb)
    jaimini = _compute_jaimini_match(pa, pb, "business")
    overall_pct = max(38, min(96, int(round(0.78 * overall_pct + 0.22 * jaimini["score"]))))
    verdict = "High-Synergy Founding Partnership" if overall_pct >= 76 else ("Balanced Partnership — Clear Role Split Recommended" if overall_pct >= 62 else "Moderate Synergy — Protect with Strict Written Agreement")
    return {
        "mode": "business", "overall_pct": overall_pct, "verdict": verdict, "jaimini": jaimini, "pillars": pillars,
        "role_a": role_a, "role_a_note": role_a_note, "role_b": role_b, "role_b_note": role_b_note,
        "complementary": (role_a != role_b), "dasha_sync": _build_dasha_sync_10yr(pa, pb),
    }


_MARRIAGE_NAKS = {3, 4, 9, 11, 12, 14, 16, 18, 20, 25, 26}
_ENGAGE_EXTRA_NAKS = {0, 6, 7, 13, 21, 22}
_BUSINESS_NAKS = {0, 3, 4, 6, 7, 11, 12, 13, 14, 16, 20, 21, 22, 25, 26}
_GOOD_TITHIS = {2, 3, 5, 6, 7, 10, 11, 12, 13, 15, 17, 18, 20, 21, 22, 25, 26, 27}
_BAD_YOGAS = {0, 5, 8, 9, 12, 14, 16, 18, 26}
_GOOD_LAGNAS = {2, 3, 4, 6, 7, 9, 12}
_TARA_NAMES = ["", "Janma (1)", "Sampat (2)", "Vipat (3)", "Kshema (4)", "Pratyak (5)", "Sadhana (6)", "Naidhana (7)", "Mitra (8)", "Parama Mitra (9)"]
_GOOD_TARAS = {2, 4, 6, 8, 9}
_RAHU_SLOT = [2, 7, 5, 6, 4, 3, 8]
_YAMA_SLOT = [4, 3, 2, 1, 7, 6, 5]
_GULIKA_SLOT = [6, 5, 4, 3, 2, 1, 7]


def _ang_sep(a: float, b: float) -> float:
    d = abs((a - b) % 360.0)
    return min(d, 360.0 - d)


def _scan_dual_muhurath_3m(pa: Dict[str, Any], pb: Dict[str, Any], mode: str, lat: float, lon: float, tz_hours: float, event_place: str) -> Dict[str, Any]:
    today = _dt.date.today()
    start_date = today + _dt.timedelta(days=2)
    end_date_90 = today + _dt.timedelta(days=92)
    candidates: List[Dict[str, Any]] = []
    moudhyami_days = 0
    _TIER2_TARAS = {1, 2, 4, 6, 8, 9}  # Allows neutral Janma (1) as Tier 2; strictly blocks Vipat(3), Pratyak(5), Naidhana(7)

    def _eval_day(d_obj: _dt.date, tier: int = 1) -> Optional[Dict[str, Any]]:
        nonlocal moudhyami_days
        sr, ss = _approx_sunrise_sunset_hours(d_obj, lat, lon, tz_hours)
        jd_mid = _julian_day_ut(d_obj.year, d_obj.month, d_obj.day, 9.5 - tz_hours)
        lons = _planet_sidereal_lons(jd_mid)
        sun_l, moon_l, jup_l, ven_l = lons["Sun"], lons["Moon"], lons["Jupiter"], lons["Venus"]

        tithi = int(((moon_l - sun_l) % 360.0) // 12.0) + 1
        nak_idx = int((moon_l % 360.0) // (360.0 / 27.0)) % 27
        yoga_idx = int(((sun_l + moon_l) % 360.0) // (360.0 / 27.0)) % 27
        moon_sign = int((moon_l % 360.0) // 30.0) + 1

        is_moudhyami = (_ang_sep(sun_l, jup_l) < 11.0) or (_ang_sep(sun_l, ven_l) < 10.0)
        if tier == 1 and is_moudhyami and d_obj <= end_date_90:
            moudhyami_days += 1

        # Strictly block Rikta (4,9,14,19,24,29) & Amavasya (30) across all tiers
        if tithi in (4, 9, 14, 19, 24, 29, 30):
            return None
        if tier == 1 and (tithi not in _GOOD_TITHIS or yoga_idx in _BAD_YOGAS):
            return None
        if tier == 2 and yoga_idx in (16, 26):  # Always block Vyatipata & Vaidhriti
            return None

        wd = d_obj.weekday()
        if mode == "business":
            allowed_naks = _BUSINESS_NAKS if tier == 1 else (_BUSINESS_NAKS | _MARRIAGE_NAKS)
            if nak_idx not in allowed_naks or wd == 1:
                return None
        else:
            allowed_naks = _MARRIAGE_NAKS if tier == 1 else (_MARRIAGE_NAKS | _ENGAGE_EXTRA_NAKS)
            if nak_idx not in allowed_naks or wd in (1, 5):
                return None

        # Layer 2: Dual-Native Personal Fit (Person A AND Person B)
        tara_a = ((nak_idx - pa["moon_nak_idx"]) % 27) % 9 + 1
        tara_b = ((nak_idx - pb["moon_nak_idx"]) % 27) % 9 + 1
        allowed_t = _GOOD_TARAS if tier == 1 else _TIER2_TARAS
        if (tara_a not in allowed_t) or (tara_b not in allowed_t):
            return None
        cb_a = ((moon_sign - pa["moon_sign"]) % 12) + 1
        cb_b = ((moon_sign - pb["moon_sign"]) % 12) + 1
        # Strictly exclude Chandrashtama (H8) in ALL tiers; exclude H6/H12 in Tier 1
        if cb_a == 8 or cb_b == 8:
            return None
        if tier == 1 and (cb_a in (6, 12) or cb_b in (6, 12)):
            return None

        day_len = max(9.0, ss - sr)
        slot_len = day_len / 8.0
        blocked = [
            (sr + (_RAHU_SLOT[wd] - 1) * slot_len, sr + _RAHU_SLOT[wd] * slot_len),
            (sr + (_YAMA_SLOT[wd] - 1) * slot_len, sr + _YAMA_SLOT[wd] * slot_len),
            (sr + (_GULIKA_SLOT[wd] - 1) * slot_len, sr + _GULIKA_SLOT[wd] * slot_len),
        ]
        best_win = None
        for step in range(26):
            t_start = 6.5 + step * 0.5
            t_end = t_start + 1.25
            if t_start < sr + 0.25 or t_end > 20.5:
                continue
            if any((b0 - 0.08) <= t <= (b1 + 0.08) for b0, b1 in blocked for t in (t_start, t_start + 0.6, t_end)):
                continue
            jd_l = _julian_day_ut(d_obj.year, d_obj.month, d_obj.day, (t_start + 0.5) - tz_hours)
            lag_sign = int(_sidereal_ascendant_deg(jd_l, lat, lon) // 30.0) + 1
            if lag_sign in _GOOD_LAGNAS:
                best_win = (t_start, t_end, SIGN_NAMES[lag_sign])
                break
        if best_win is None:
            best_win = (sr + 0.75, sr + 2.0, "Morning Shubha Window")

        sav_a, sav_b = pa["sav_by_sign"].get(moon_sign, 28), pb["sav_by_sign"].get(moon_sign, 28)
        score = (74 if tier == 1 else 66)
        if tara_a in (2, 6, 9):
            score += 5
        if tara_b in (2, 6, 9):
            score += 5
        if sav_a >= 28:
            score += 4
        if sav_b >= 28:
            score += 4
        if wd in (0, 2, 3, 4):
            score += 3
        if tithi in (2, 3, 5, 7, 10, 11, 13):
            score += 3
        if cb_a in (6, 12) or cb_b in (6, 12):
            score -= 4
        if is_moudhyami and mode == "marriage":
            score = max(60, score - 12)

        if mode == "business":
            purpose_tag = "Peak Signing / Launch / MoU" if tier == 1 else "Good Discussion / Registration / Planning"
        else:
            if is_moudhyami:
                purpose_tag = "Engagement / Nischitartham (Moudhyami Advisory)"
            else:
                purpose_tag = "Peak Marriage & Engagement" if tier == 1 else "Good Engagement / Nischitartham"

        return {
            "date": d_obj.isoformat(), "date_disp": d_obj.strftime("%d %b %Y"), "weekday": WEEKDAY_NAMES[wd],
            "window": f"{_fmt_hhmm(best_win[0])} – {_fmt_hhmm(best_win[1])}", "lagna": best_win[2],
            "tithi": TITHI_NAMES[tithi], "nakshatra": NAKSHATRA_NAMES[nak_idx], "yoga": YOGA_NAMES[yoga_idx],
            "tara_a": _TARA_NAMES[tara_a], "tara_b": _TARA_NAMES[tara_b],
            "chandra_a": f"H{cb_a} ({SIGN_NAMES[moon_sign]})", "chandra_b": f"H{cb_b} ({SIGN_NAMES[moon_sign]})",
            "sav_pair": f"{sav_a} / {sav_b}", "rahu_kalam": f"{_fmt_hhmm(blocked[0][0])} – {_fmt_hhmm(blocked[0][1])}",
            "score": min(98, max(58, score)), "purpose": purpose_tag, "moudhyami": is_moudhyami,
        }

    for offset in range(91):
        hit = _eval_day(start_date + _dt.timedelta(days=offset), tier=1)
        if hit:
            candidates.append(hit)

    if len(candidates) < 8:
        seen = {c["date"] for c in candidates}
        for offset in range(91):
            d_obj = start_date + _dt.timedelta(days=offset)
            if d_obj.isoformat() in seen:
                continue
            hit = _eval_day(d_obj, tier=2)
            if hit:
                candidates.append(hit)

    candidates.sort(key=lambda x: (-x["score"], x["date"]))
    top_dates = sorted(candidates[:12], key=lambda x: x["date"])
    advisory = ""
    if mode == "marriage" and moudhyami_days > 15:
        advisory = f"Guru/Shukra Moudhyami (combustion) overlaps {moudhyami_days} days in this 90-day window. Dates marked with Moudhyami Advisory are suited for Engagement / Nischitartham & family talks; non-Moudhyami dates qualify for full Vivaah rituals."
    return {"event_place": event_place, "range_start": start_date.strftime("%d %b %Y"), "range_end": end_date_90.strftime("%d %b %Y"), "total_found": len(candidates), "dates": top_dates, "advisory": advisory}


# === DH_JAIMINI_AND_COMPACT_BOOK_V1_7 ===
_JAIMINI_7_PLANETS = ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn")
_JAIMINI_KARAKA_CODES = [
    ("AK", "Atmakaraka (Soul / Core Self)"),
    ("AmK", "Amatyakaraka (Career / Counsel)"),
    ("BK", "Bhratrukaraka (Support / Dharma)"),
    ("MK", "Matrukaraka (Comfort / Emotion)"),
    ("PK", "Putrakaraka (Intellect / Progeny)"),
    ("GK", "Gnatikaraka (Friction / Rivalry)"),
    ("DK", "Darakaraka (Spouse / Partner)"),
]
_JAIMINI_MOVABLE = {1, 4, 7, 10}
_JAIMINI_FIXED = {2, 5, 8, 11}
_JAIMINI_DUAL = {3, 6, 9, 12}
_JAIMINI_BENEFICS = {"Jupiter", "Venus", "Mercury", "Moon"}
_JAIMINI_MALEFICS = {"Saturn", "Mars", "Rahu", "Ketu", "Sun"}


def _jaimini_rashi_drishti(sign: int) -> set:
    """Classical Jaimini Rashi Drishti (mutual sign aspects)."""
    s = ((int(sign) - 1) % 12) + 1
    adj_next = (s % 12) + 1
    adj_prev = ((s - 2) % 12) + 1
    if s in _JAIMINI_MOVABLE:
        return {x for x in _JAIMINI_FIXED if x not in (adj_next, adj_prev)}
    if s in _JAIMINI_FIXED:
        return {x for x in _JAIMINI_MOVABLE if x not in (adj_next, adj_prev)}
    return {x for x in _JAIMINI_DUAL if x != s}


def _jaimini_has_rashi_aspect(s1: int, s2: int) -> bool:
    return (((int(s2) - 1) % 12) + 1) in _jaimini_rashi_drishti(s1)


def _jaimini_sign_lord(sign: int, p_signs: Dict[str, int]) -> str:
    """Classical Jaimini lord with dual-lordship strength check for Scorpio & Aquarius."""
    s = ((int(sign) - 1) % 12) + 1
    if s not in (8, 11):
        return SIGN_LORDS[s]
    p1, p2 = ("Mars", "Ketu") if s == 8 else ("Saturn", "Rahu")
    s1, s2 = p_signs.get(p1, s), p_signs.get(p2, s)
    # Classical Jaimini rule: if one is in own sign, pick the other
    if s1 == s and s2 != s:
        return p2
    if s2 == s and s1 != s:
        return p1
    # Next rule: pick whichever is conjoined with more planets
    c1 = sum(1 for k, v in p_signs.items() if k != "Asc" and v == s1)
    c2 = sum(1 for k, v in p_signs.items() if k != "Asc" and v == s2)
    if c2 > c1:
        return p2
    return p1


def _jaimini_arudha_pada(asc_sign: int, house_num: int, p_signs: Dict[str, int]) -> Tuple[int, str]:
    """Exact Jaimini Arudha Pada with classical 1st/7th exception (moves to 10th from P)."""
    house_sign = ((int(asc_sign) - 1 + (int(house_num) - 1)) % 12) + 1
    lord = _jaimini_sign_lord(house_sign, p_signs)
    lord_sign = p_signs.get(lord, house_sign)
    steps = (lord_sign - house_sign) % 12
    pada = ((lord_sign - 1 + steps) % 12) + 1
    rel_from_house = (pada - house_sign) % 12
    if rel_from_house in (0, 6):
        pada = ((pada - 1 + 9) % 12) + 1  # 10th from pada -> 10th or 4th from house
    return pada, lord


def _compute_jaimini_profile(p: Dict[str, Any]) -> Dict[str, Any]:
    """Computes 7-planet Chara Karakas, Karakamsha (KL), AL, A7, UL, A10, A11, and 2nd-from-UL."""
    lons = p["lons"]
    signs = p["signs"]
    d9 = p["d9_signs"]
    asc = int(p["asc_sign"])

    ranked = sorted(
        [(pl, round(float(lons.get(pl, 0.0)) % 30.0, 2)) for pl in _JAIMINI_7_PLANETS],
        key=lambda x: x[1],
        reverse=True,
    )
    karakas: Dict[str, Dict[str, Any]] = {}
    for (code, title), (pl, deg) in zip(_JAIMINI_KARAKA_CODES, ranked):
        karakas[code] = {
            "code": code,
            "title": title,
            "planet": pl,
            "deg": deg,
            "d1_sign": int(signs.get(pl, 1)),
            "d1_name": SIGN_NAMES[int(signs.get(pl, 1))],
            "d9_sign": int(d9.get(pl, 1)),
            "d9_name": SIGN_NAMES[int(d9.get(pl, 1))],
        }

    ak_pl = karakas["AK"]["planet"]
    dk_pl = karakas["DK"]["planet"]
    amk_pl = karakas["AmK"]["planet"]
    gk_pl = karakas["GK"]["planet"]

    kl_sign = int(d9.get(ak_pl, signs.get(ak_pl, 1)))
    al_sign, al_lord = _jaimini_arudha_pada(asc, 1, signs)
    a7_sign, a7_lord = _jaimini_arudha_pada(asc, 7, signs)
    ul_sign, ul_lord = _jaimini_arudha_pada(asc, 12, signs)
    a10_sign, _ = _jaimini_arudha_pada(asc, 10, signs)
    a11_sign, _ = _jaimini_arudha_pada(asc, 11, signs)

    # 2nd from Upapada (Marriage sustenance & durability in Jaimini Sutras)
    ul2_sign = (ul_sign % 12) + 1
    ul2_lord = _jaimini_sign_lord(ul2_sign, signs)
    ul2_occ = [pl for pl in ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu") if int(signs.get(pl, 0)) == ul2_sign]
    ul2_asp = [pl for pl in ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu") if _jaimini_has_rashi_aspect(int(signs.get(pl, 0)), ul2_sign)]
    ben_ul2 = [pl for pl in ul2_occ + ul2_asp if pl in _JAIMINI_BENEFICS]
    mal_ul2 = [pl for pl in ul2_occ + ul2_asp if pl in _JAIMINI_MALEFICS]
    ul2_ok = (len(ben_ul2) >= len(mal_ul2)) or (len(mal_ul2) == 0)

    al_ul_dist = ((ul_sign - al_sign) % 12) + 1
    al_ul_good = al_ul_dist in (1, 3, 4, 5, 7, 9, 10, 11)

    return {
        "karakas": karakas,
        "ak": ak_pl, "amk": amk_pl, "dk": dk_pl, "gk": gk_pl,
        "kl_sign": kl_sign, "kl_name": SIGN_NAMES[kl_sign],
        "al_sign": al_sign, "al_name": SIGN_NAMES[al_sign], "al_lord": al_lord,
        "a7_sign": a7_sign, "a7_name": SIGN_NAMES[a7_sign], "a7_lord": a7_lord,
        "ul_sign": ul_sign, "ul_name": SIGN_NAMES[ul_sign], "ul_lord": ul_lord,
        "a10_sign": a10_sign, "a10_name": SIGN_NAMES[a10_sign],
        "a11_sign": a11_sign, "a11_name": SIGN_NAMES[a11_sign],
        "ul2_sign": ul2_sign, "ul2_name": SIGN_NAMES[ul2_sign], "ul2_lord": ul2_lord,
        "ul2_occ": ul2_occ, "ul2_ben": sorted(set(ben_ul2)), "ul2_mal": sorted(set(mal_ul2)), "ul2_ok": ul2_ok,
        "al_ul_dist": al_ul_dist, "al_ul_good": al_ul_good,
    }


def _jaimini_axis_score(s1: int, s2: int) -> Tuple[int, str, bool]:
    """Evaluates mutual Jaimini sign relationship (Trikona/Kendra/Rashi Drishti vs 6/8, 2/12)."""
    d = ((int(s2) - int(s1)) % 12) + 1
    rd = _jaimini_has_rashi_aspect(s1, s2)
    if d == 1:
        return (94, "Same Sign (1/1 — Direct Conjunction)", True)
    if d in (5, 9):
        return (92, f"Trikona ({d}/{14-d} — Natural Dharma Flow)", True)
    if d == 7:
        return (88, "Samasaptaka (7/7 — Mutual Polarity)" + (" + Rashi Drishti" if rd else ""), True)
    if d in (4, 10):
        return (84 if rd else 78, f"Kendra ({d}/{14-d} — Action & Stability)" + (" + Rashi Drishti" if rd else ""), True)
    if d in (3, 11):
        return (80 if rd else 74, f"Labha-Sahaja ({d}/{14-d} — Growth Axis)" + (" + Rashi Drishti" if rd else ""), True)
    if rd:
        return (66, f"Challenging Axis ({d}/{14-d}) mitigated by Mutual Rashi Drishti", True)
    return (48, f"Adjustment Axis ({d}/{14-d} — conscious alignment needed)", False)


def _compute_jaimini_match(pa: Dict[str, Any], pb: Dict[str, Any], mode: str = "marriage") -> Dict[str, Any]:
    """Full Jaimini Sutra Compatibility Engine for Marriage & Business Partnership."""
    ja = _compute_jaimini_profile(pa)
    jb = _compute_jaimini_profile(pb)
    checks: List[Dict[str, Any]] = []

    if mode == "marriage":
        # 1. Upapada Lagna (UL) Cross-Axis & Mutual Resonance
        sc_ul_ul, txt_ul_ul, ok_ul = _jaimini_axis_score(ja["ul_sign"], jb["ul_sign"])
        a_ul_to_b_lag = ((pb["asc_sign"] - ja["ul_sign"]) % 12) + 1
        b_ul_to_a_lag = ((pa["asc_sign"] - jb["ul_sign"]) % 12) + 1
        lag_link = (a_ul_to_b_lag in (1, 5, 7, 9)) or (b_ul_to_a_lag in (1, 5, 7, 9)) or _jaimini_has_rashi_aspect(ja["ul_sign"], pb["asc_sign"]) or _jaimini_has_rashi_aspect(jb["ul_sign"], pa["asc_sign"])
        sc1 = min(96, sc_ul_ul + (8 if lag_link else 0))
        checks.append({
            "factor": "1. Upapada Lagna (UL) Axis & Lagna Link",
            "score": sc1, "ok": sc1 >= 65,
            "detail": f"A's UL: {ja['ul_name']} (Lord {ja['ul_lord']}) · B's UL: {jb['ul_name']} (Lord {jb['ul_lord']}). {txt_ul_ul}."
                      + (" Strong UL↔Lagna/Rashi-Drishti link confirms formal marriage karmic trigger." if lag_link else " UL–Lagna link is subtle; rely on supportive Dasha & Muhurath."),
        })

        # 2. 2nd House from Upapada (Marriage Longevity & Sustenance)
        sc2 = 90 if (ja["ul2_ok"] and jb["ul2_ok"]) else (72 if (ja["ul2_ok"] or jb["ul2_ok"]) else 52)
        checks.append({
            "factor": "2. 2nd from Upapada (Marriage Sustenance)",
            "score": sc2, "ok": sc2 >= 65,
            "detail": f"A's 2nd-from-UL ({ja['ul2_name']}): Benefics [{', '.join(ja['ul2_ben']) or 'None'}], Malefics [{', '.join(ja['ul2_mal']) or 'None'}]. "
                      f"B's 2nd-from-UL ({jb['ul2_name']}): Benefics [{', '.join(jb['ul2_ben']) or 'None'}], Malefics [{', '.join(jb['ul2_mal']) or 'None'}].",
        })

        # 3. Darakaraka (DK) Cross-Synastry (D1 & D9)
        dk_a, dk_b = ja["karakas"]["DK"], jb["karakas"]["DK"]
        sc_dk_d1, txt_dk_d1, _ = _jaimini_axis_score(dk_a["d1_sign"], dk_b["d1_sign"])
        sc_dk_d9, txt_dk_d9, _ = _jaimini_axis_score(dk_a["d9_sign"], dk_b["d9_sign"])
        dk_rel = _planet_relation(dk_a["planet"], dk_b["planet"])
        sc3 = round(0.50 * sc_dk_d1 + 0.35 * sc_dk_d9 + (15 if dk_rel == "Friend" else (10 if dk_rel == "Neutral" else 4)))
        checks.append({
            "factor": "3. Darakaraka (DK) Spouse Significator Sync",
            "score": min(96, sc3), "ok": sc3 >= 65,
            "detail": f"A's DK: {dk_a['planet']} ({dk_a['deg']}° {dk_a['d1_name']}, D9 {dk_a['d9_name']}) · B's DK: {dk_b['planet']} ({dk_b['deg']}° {dk_b['d1_name']}, D9 {dk_b['d9_name']}). "
                      f"D1: {txt_dk_d1}; D9: {txt_dk_d9} · Planetary relation: {dk_rel}.",
        })

        # 4. Atmakaraka (AK) & Karakamsha (KL) Soul Resonance
        ak_a, ak_b = ja["karakas"]["AK"], jb["karakas"]["AK"]
        sc_kl, txt_kl, _ = _jaimini_axis_score(ja["kl_sign"], jb["kl_sign"])
        sc_ak, txt_ak, _ = _jaimini_axis_score(ak_a["d1_sign"], ak_b["d1_sign"])
        sc4 = round(0.55 * sc_kl + 0.45 * sc_ak)
        checks.append({
            "factor": "4. Atmakaraka (AK) & Karakamsha (KL) Resonance",
            "score": sc4, "ok": sc4 >= 65,
            "detail": f"A's AK: {ak_a['planet']} (KL: {ja['kl_name']}) · B's AK: {ak_b['planet']} (KL: {jb['kl_name']}). Karakamsha axis: {txt_kl}.",
        })

        # 5. Arudha Lagna (AL) ↔ Upapada (UL) & Darapada (A7) Social Alignment
        sc_a7, txt_a7, _ = _jaimini_axis_score(ja["a7_sign"], jb["a7_sign"])
        al_ul_bonus = 90 if (ja["al_ul_good"] and jb["al_ul_good"]) else (74 if (ja["al_ul_good"] or jb["al_ul_good"]) else 56)
        sc5 = round(0.55 * sc_a7 + 0.45 * al_ul_bonus)
        checks.append({
            "factor": "5. Arudha Lagna (AL), Darapada (A7) & AL–UL Harmony",
            "score": sc5, "ok": sc5 >= 65,
            "detail": f"A: AL {ja['al_name']} / A7 {ja['a7_name']} (AL–UL {ja['al_ul_dist']}/{14-ja['al_ul_dist']}) · B: AL {jb['al_name']} / A7 {jb['a7_name']} (AL–UL {jb['al_ul_dist']}/{14-jb['al_ul_dist']}). Cross A7: {txt_a7}.",
        })

        # 6. Gnatikaraka (GK) Conflict & Friction Audit
        gk_a_s, gk_b_s = ja["karakas"]["GK"]["d1_sign"], jb["karakas"]["GK"]["d1_sign"]
        clash_a = (gk_a_s in (jb["ul_sign"], jb["karakas"]["AK"]["d1_sign"], jb["karakas"]["DK"]["d1_sign"])) or _jaimini_has_rashi_aspect(gk_a_s, jb["ul_sign"])
        clash_b = (gk_b_s in (ja["ul_sign"], ja["karakas"]["AK"]["d1_sign"], ja["karakas"]["DK"]["d1_sign"])) or _jaimini_has_rashi_aspect(gk_b_s, ja["ul_sign"])
        sc6 = 90 if (not clash_a and not clash_b) else (70 if not (clash_a and clash_b) else 54)
        checks.append({
            "factor": "6. Gnatikaraka (GK) Friction & Rivalry Audit",
            "score": sc6, "ok": sc6 >= 65,
            "detail": f"A's GK: {ja['gk']} ({SIGN_NAMES[gk_a_s]}) · B's GK: {jb['gk']} ({SIGN_NAMES[gk_b_s]}). "
                      + ("Zero direct GK affliction on partner's UL/AK/DK — smooth conflict resolution." if sc6 >= 85 else "Mild GK Rashi-Drishti overlap — keep in-law boundaries and financial transparency clear from day one."),
        })
    else:
        # BUSINESS PARTNERSHIP JAIMINI SUITE
        # 1. Amatyakaraka (AmK) Executive & Career Synergy
        am_a, am_b = ja["karakas"]["AmK"], jb["karakas"]["AmK"]
        sc_am, txt_am, _ = _jaimini_axis_score(am_a["d1_sign"], am_b["d1_sign"])
        am_rel = _planet_relation(am_a["planet"], am_b["planet"])
        sc1 = min(96, round(0.8 * sc_am + (16 if am_rel == "Friend" else (11 if am_rel == "Neutral" else 5))))
        checks.append({
            "factor": "1. Amatyakaraka (AmK) Executive Synergy",
            "score": sc1, "ok": sc1 >= 65,
            "detail": f"A's AmK: {am_a['planet']} ({am_a['d1_name']}, D9 {am_a['d9_name']}) · B's AmK: {am_b['planet']} ({am_b['d1_name']}, D9 {am_b['d9_name']}). {txt_am} · Relation: {am_rel}.",
        })

        # 2. Darapada (A7) Commercial Partnership Axis
        sc_a7, txt_a7, _ = _jaimini_axis_score(ja["a7_sign"], jb["a7_sign"])
        checks.append({
            "factor": "2. Darapada (A7) Business Partnership Axis",
            "score": sc_a7, "ok": sc_a7 >= 65,
            "detail": f"A's A7: {ja['a7_name']} (Lord {ja['a7_lord']}) · B's A7: {jb['a7_name']} (Lord {jb['a7_lord']}). {txt_a7}.",
        })

        # 3. Arudha Lagna (AL) & Labhapada (A11) Revenue Flow
        sc_al, txt_al, _ = _jaimini_axis_score(ja["al_sign"], jb["al_sign"])
        sc_11, txt_11, _ = _jaimini_axis_score(ja["a11_sign"], jb["a11_sign"])
        sc3 = round(0.5 * sc_al + 0.5 * sc_11)
        checks.append({
            "factor": "3. Arudha Lagna (AL) & Labhapada (A11) Gains Sync",
            "score": sc3, "ok": sc3 >= 65,
            "detail": f"AL Axis ({ja['al_name']} ↔ {jb['al_name']}): {txt_al}. A11 Gains ({ja['a11_name']} ↔ {jb['a11_name']}): {txt_11}.",
        })

        # 4. Atmakaraka (AK) & Karakamsha (KL) Vision Alignment
        sc_kl, txt_kl, _ = _jaimini_axis_score(ja["kl_sign"], jb["kl_sign"])
        checks.append({
            "factor": "4. Atmakaraka (AK) & Karakamsha (KL) Vision Alignment",
            "score": sc_kl, "ok": sc_kl >= 65,
            "detail": f"A's AK {ja['ak']} (KL: {ja['kl_name']}) · B's AK {jb['ak']} (KL: {jb['kl_name']}). {txt_kl}.",
        })

        # 5. Darakaraka (DK) & Rajyapada (A10) Operational Delivery
        sc_a10, txt_a10, _ = _jaimini_axis_score(ja["a10_sign"], jb["a10_sign"])
        checks.append({
            "factor": "5. Rajyapada (A10) & Darakaraka (DK) Delivery Fit",
            "score": sc_a10, "ok": sc_a10 >= 65,
            "detail": f"A's A10: {ja['a10_name']} / DK {ja['dk']} · B's A10: {jb['a10_name']} / DK {jb['dk']}. {txt_a10}.",
        })

        # 6. Gnatikaraka (GK) Dispute & Governance Risk Check
        gk_a_s, gk_b_s = ja["karakas"]["GK"]["d1_sign"], jb["karakas"]["GK"]["d1_sign"]
        clash = (gk_a_s in (jb["al_sign"], jb["a7_sign"])) or (gk_b_s in (ja["al_sign"], ja["a7_sign"])) or _jaimini_has_rashi_aspect(gk_a_s, jb["a7_sign"]) or _jaimini_has_rashi_aspect(gk_b_s, ja["a7_sign"])
        sc6 = 88 if not clash else 62
        checks.append({
            "factor": "6. Gnatikaraka (GK) Dispute & Litigation Guard",
            "score": sc6, "ok": sc6 >= 65,
            "detail": f"A's GK: {ja['gk']} ({SIGN_NAMES[gk_a_s]}) · B's GK: {jb['gk']} ({SIGN_NAMES[gk_b_s]}). "
                      + ("No GK pressure on partner's AL/A7 — low partnership litigation risk." if not clash else "GK touches partner's AL/A7 via sign/Rashi Drishti — document equity split, audit rights & exit buyback clauses upfront."),
        })

    avg_score = round(sum(c["score"] for c in checks) / max(1, len(checks)))
    verdict = (
        "Strong Jaimini Sutra Alignment" if avg_score >= 80
        else ("Supportive Jaimini Alignment" if avg_score >= 68 else "Moderate Jaimini Alignment — Mindful Protocols Advised")
    )
    return {"ja": ja, "jb": jb, "checks": checks, "score": avg_score, "verdict": verdict}


def _render_match_book_html(
    order_id: str, pa: Dict[str, Any], pb: Dict[str, Any], match_data: Dict[str, Any], muhurath: Dict[str, Any],
    prefs: MatchPrefsInput, page_size: str = "A4", is_admin_test: bool = False, amount_paise: int = 0, rtok: str = "",
) -> str:
    """V1.7: Compact Zero-Waste Pagination + Full Jaimini Sutra Considerations."""
    h = _html.escape
    lang = _norm_lang(prefs.language)
    ui = _UI_STRINGS.get(lang, _UI_STRINGS["English"])
    mode = match_data["mode"]
    jaimini = match_data.get("jaimini") or _compute_jaimini_match(pa, pb, mode)
    ja, jb = jaimini["ja"], jaimini["jb"]

    eff_paper = "B5" if str(page_size or "A4").strip().upper() == "B5" else "A4"
    other_paper = "B5" if eff_paper == "A4" else "A4"
    is_b5 = (eff_paper == "B5")
    sheet_w_mm, sheet_h_mm, body_max_mm, foot_h_mm = (158, 234, 224, 6.5) if is_b5 else (190, 281, 271, 7.0)
    foot_fsize = "7.0pt" if is_b5 else "7.8pt"
    page_margin = "6mm 7mm 6mm 7mm" if is_b5 else "6.5mm 8.5mm 6.5mm 8.5mm"
    mode_title = ui["business_title"] if mode == "business" else ui["marriage_title"]
    gen_date = _dt.datetime.now().strftime("%d %B %Y")
    other_url = f"/api/match-making/order/{order_id}/book?page_size={other_paper}" + (f"&rtok={rtok}" if rtok else "")

    if is_admin_test:
        receipt_txt = "Admin Preview Copy (Bypass)"
    elif amount_paise > 0:
        if _is_gst_registered():
            base_amt = round((amount_paise / 100.0) / 1.18, 2)
            gst_amt = round((amount_paise / 100.0) - base_amt, 2)
            receipt_txt = f"Paid ₹{amount_paise/100:.2f} (Base ₹{base_amt:.2f} + 18% GST ₹{gst_amt:.2f})"
        else:
            receipt_txt = f"Paid ₹{amount_paise/100:.2f}"
    else:
        receipt_txt = "Complimentary Copy"

    # Build clean numbered TOC including Jaimini Considerations
    toc_entries: List[Tuple[str, str]] = [
        ("sec-exec", "1. Executive Compatibility Summary & Multi-System Scorecard"),
        ("sec-charts", "2. Side-by-Side Horoscope Charts (D1 & D9/D10)"),
    ]
    if mode == "marriage":
        toc_entries.extend([
            ("sec-ashta", "3. Ashtakoota Guna Milan (36-Point Classical Audit)"),
            ("sec-porutham", "4. South Indian 10 Porutham (Dashakoota Evaluation)"),
            ("sec-jaimini", f"5. Jaimini Sutra Considerations (UL, DK, AK/KL, AL, A7 & GK — {jaimini['score']}%)"),
            ("sec-dosha", "6. Kuja / Manglik Dosha & Cancellation Analysis"),
            ("sec-dasha", "7. 10-Year Parallel Vimshottari Dasha Sync Calendar"),
            ("sec-muhurath", f"8. {ui['muhurath_title']} ({muhurath['range_start']} – {muhurath['range_end']})"),
            ("sec-remedies", "9. Practical Ethical Alignment & Relationship Playbook"),
        ])
    else:
        toc_entries.extend([
            ("sec-pillars", "3. 6-Pillar Business Partnership Synergy Matrix"),
            ("sec-jaimini", f"4. Jaimini Business Considerations (AmK, A7, AL/A11, KL & GK — {jaimini['score']}%)"),
            ("sec-roles", "5. Founder Role-Fit & Governance Blueprint"),
            ("sec-dasha", "6. 10-Year Parallel Business Dasha Sync Calendar"),
            ("sec-muhurath", f"7. {ui['muhurath_title']} ({muhurath['range_start']} – {muhurath['range_end']})"),
            ("sec-remedies", "8. Practical Partnership Protocols & Ethical Alignment"),
        ])

    toc_rows = "".join(
        f'<tr data-toc-target="{h(tid)}"><td><a href="#{h(tid)}" style="color:#0f294a;text-decoration:none;font-weight:600;">{h(lbl)}</a></td>'
        f'<td class="toc-pg-num" style="text-align:right;font-weight:800;color:#1d4ed8;"></td></tr>'
        for tid, lbl in toc_entries
    )

    # SPLIT CHARTS INTO TWO INDEPENDENT 1x2 ROWS SO PAGINATOR NEVER LEAVES HALF A PAGE BLANK!
    sec_varga = "D10" if mode == "business" else "D9"
    sec_varga_lbl = "Career & Venture (D10)" if mode == "business" else "Marriage & Dharma (D9)"
    charts_html = (
        f'<div id="sec-charts" class="sec-subhdr">2. Side-by-Side Horoscope Charts (D1 &amp; {sec_varga})</div>'
        '<div class="svg-row">'
        f'<div class="svg-box"><h4>{h(pa["name"])} — Birth Chart (D1 Rashi)</h4>{pa["svgs"].get("D1", "")}</div>'
        f'<div class="svg-box"><h4>{h(pb["name"])} — Birth Chart (D1 Rashi)</h4>{pb["svgs"].get("D1", "")}</div>'
        '</div>'
        '<div class="svg-row">'
        f'<div class="svg-box"><h4>{h(pa["name"])} — {h(sec_varga_lbl)}</h4>{pa["svgs"].get(sec_varga, "")}</div>'
        f'<div class="svg-box"><h4>{h(pb["name"])} — {h(sec_varga_lbl)}</h4>{pb["svgs"].get(sec_varga, "")}</div>'
        '</div>'
    )

    # JAIMINI SECTION (Compact Chara Karaka & Arudha Table + 6-Point Jaimini Compatibility Audit)
    j_sec_num = "5" if mode == "marriage" else "4"
    j_k_rows = ""
    for code, title in _JAIMINI_KARAKA_CODES:
        ka, kb = ja["karakas"][code], jb["karakas"][code]
        j_k_rows += (
            f'<tr><td><strong>{code}</strong> <span style="color:#64748b;font-size:9px;">{h(title.split("(")[0].strip())}</span></td>'
            f'<td><strong>{h(ka["planet"])}</strong> {ka["deg"]:.1f}° · {h(ka["d1_name"])} (D9 {h(ka["d9_name"])})</td>'
            f'<td><strong>{h(kb["planet"])}</strong> {kb["deg"]:.1f}° · {h(kb["d1_name"])} (D9 {h(kb["d9_name"])})</td></tr>'
        )
    j_pada_strip = (
        '<div class="dual-strip">'
        f'<div class="mini-card"><strong>{h(pa["name"])} Jaimini Padas:</strong> '
        f'KL (Karakamsha): <b>{h(ja["kl_name"])}</b> · AL: <b>{h(ja["al_name"])}</b> · '
        f'UL (Upapada): <b>{h(ja["ul_name"])}</b> · A7 (Darapada): <b>{h(ja["a7_name"])}</b> · '
        f'A10: <b>{h(ja["a10_name"])}</b> · A11: <b>{h(ja["a11_name"])}</b></div>'
        f'<div class="mini-card"><strong>{h(pb["name"])} Jaimini Padas:</strong> '
        f'KL (Karakamsha): <b>{h(jb["kl_name"])}</b> · AL: <b>{h(jb["al_name"])}</b> · '
        f'UL (Upapada): <b>{h(jb["ul_name"])}</b> · A7 (Darapada): <b>{h(jb["a7_name"])}</b> · '
        f'A10: <b>{h(jb["a10_name"])}</b> · A11: <b>{h(jb["a11_name"])}</b></div>'
        '</div>'
    )
    j_chk_rows = "".join(
        f'<tr><td><strong>{h(c["factor"])}</strong></td>'
        f'<td style="text-align:center;font-weight:800;color:{"#15803d" if c["score"]>=75 else ("#1d4ed8" if c["score"]>=65 else "#b45309")};">{c["score"]}%</td>'
        f'<td>{h(c["detail"])}</td></tr>'
        for c in jaimini["checks"]
    )
    jaimini_html = (
        f'<div id="sec-jaimini" class="sec-subhdr">{j_sec_num}. Jaimini Sutra Considerations — {jaimini["score"]}% ({h(jaimini["verdict"])})</div>'
        f'{j_pada_strip}'
        f'<table class="v9-tbl"><thead><tr><th style="width:24%;">Chara Karaka (7-Planet)</th><th style="width:38%;">{h(pa["name"])}</th><th style="width:38%;">{h(pb["name"])}</th></tr></thead><tbody>{j_k_rows}</tbody></table>'
        f'<table class="v9-tbl"><thead><tr><th style="width:29%;">Jaimini Compatibility Factor</th><th style="width:10%;text-align:center;">Score</th><th>Sutra-Based Analysis &amp; Rashi Drishti</th></tr></thead><tbody>{j_chk_rows}</tbody></table>'
    )

    if mode == "marriage":
        a_rows = "".join(f'<tr><td><strong>{h(r["koota"])}</strong></td><td style="text-align:center;font-weight:700;color:#1d4ed8;">{r["score"]} / {r["max"]}</td><td>{h(r["detail"])}</td></tr>' for r in match_data["ashtakoota_rows"])
        p_rows = "".join(f'<tr><td><strong>{h(r["name"])}</strong></td><td style="text-align:center;font-weight:700;color:{"#15803d" if r["ok"] else "#b45309"};">{"✓ Match" if r["ok"] else "⚠ Caution"}</td><td>{h(r["note"])}</td></tr>' for r in match_data["porutham_rows"])
        ma, mb = match_data["manglik_a"], match_data["manglik_b"]
        core_sections = (
            f'<div id="sec-ashta" class="sec-subhdr">3. Ashtakoota Guna Milan — {match_data["ashtakoota_total"]} / 36 Points</div>'
            f'<table class="v9-tbl"><thead><tr><th style="width:24%;">Koota Factor</th><th style="width:12%;text-align:center;">Score</th><th>Interpretation &amp; Classical Check</th></tr></thead><tbody>{a_rows}</tbody></table>'
            f'<div id="sec-porutham" class="sec-subhdr">4. South Indian 10 Porutham (Dashakoota) — {match_data["porutham_score"]} / 10</div>'
            f'<table class="v9-tbl"><thead><tr><th style="width:24%;">Porutham</th><th style="width:14%;text-align:center;">Status</th><th>Classical Note</th></tr></thead><tbody>{p_rows}</tbody></table>'
            f'{jaimini_html}'
            f'<div id="sec-dosha" class="sec-subhdr">6. Kuja / Manglik Dosha &amp; Cancellation Analysis</div>'
            '<div class="card-item">'
            f'<div style="font-weight:800;color:#0f294a;margin-bottom:4px;">Overall Dosha Verdict: <span style="color:{"#15803d" if match_data["manglik_ok"] else "#b45309"};">{h(match_data["manglik_verdict"])}</span> &nbsp;·&nbsp; <span style="font-weight:600;color:#475569;font-size:9.8px;">D1 Axis: {match_data["d1_axis"]}/{14-match_data["d1_axis"]} · D9 Axis: {match_data["d9_axis"]}/{14-match_data["d9_axis"]}</span></div>'
            '<div class="dual-strip" style="margin:4px 0 0;">'
            f'<div class="mini-card"><strong>{h(pa["name"])}:</strong> {h(ma["label"])} {"(" + ", ".join(ma["hits"]) + ")" if ma["hits"] else "(No Mars affliction)"} {"— Cancellation: " + "; ".join(ma["cancels"]) if ma["cancels"] else ""}</div>'
            f'<div class="mini-card"><strong>{h(pb["name"])}:</strong> {h(mb["label"])} {"(" + ", ".join(mb["hits"]) + ")" if mb["hits"] else "(No Mars affliction)"} {"— Cancellation: " + "; ".join(mb["cancels"]) if mb["cancels"] else ""}</div>'
            '</div></div>'
        )
        remedies_html = (
            '<div id="sec-remedies" class="sec-subhdr">9. Practical Ethical Alignment &amp; Relationship Playbook</div>'
            '<div class="card-item"><ul style="margin:2px 0 0 16px;padding:0;line-height:1.42;">'
            '<li><strong>Upapada &amp; Communication Anchor:</strong> Honor your spouse\'s family values (2nd from UL) and keep calm monthly check-ins on priorities and finances before assumptions build up.</li>'
            '<li><strong>Darakaraka &amp; Jupiter/Venus Harmony:</strong> Nurture mutual respect on Thursdays (Jupiter — wisdom &amp; dharma) and Fridays (Venus — warmth &amp; shared joy).</li>'
            '<li><strong>Muhurath Execution:</strong> Perform key marriage/engagement milestones strictly inside one of the dual-fit Lagna windows listed above, outside Rahu Kalam.</li>'
            '</ul></div>'
        )
    else:
        pil_rows = "".join(f'<tr><td><strong>{h(p["name"])}</strong></td><td style="text-align:center;font-weight:800;color:{"#15803d" if p["score"]>=75 else "#1d4ed8"};">{p["score"]}%</td><td>{h(p["evidence"])}</td><td>{h(p["guidance"])}</td></tr>' for p in match_data["pillars"])
        core_sections = (
            f'<div id="sec-pillars" class="sec-subhdr">3. 6-Pillar Business Partnership Synergy Matrix — {match_data["overall_pct"]}%</div>'
            f'<table class="v9-tbl"><thead><tr><th style="width:22%;">Venture Pillar</th><th style="width:9%;text-align:center;">Score</th><th style="width:33%;">Astrological Basis</th><th>Actionable Guidance</th></tr></thead><tbody>{pil_rows}</tbody></table>'
            f'{jaimini_html}'
            '<div id="sec-roles" class="sec-subhdr">5. Founder Role-Fit &amp; Governance Blueprint</div>'
            '<div class="card-item"><div class="dual-strip" style="margin:0 0 5px;">'
            f'<div class="mini-card"><strong>{h(pa["name"])} Natural Strength:</strong> <span style="color:#1d4ed8;font-weight:700;">{h(match_data["role_a"])}</span> — {h(match_data["role_a_note"])}</div>'
            f'<div class="mini-card"><strong>{h(pb["name"])} Natural Strength:</strong> <span style="color:#1d4ed8;font-weight:700;">{h(match_data["role_b"])}</span> — {h(match_data["role_b_note"])}</div>'
            '</div>'
            f'<div style="font-size:10px;"><strong>Complementarity Verdict:</strong> {"Complementary skill domains — low overlap friction when responsibilities are formally separated." if match_data["complementary"] else "Overlapping strength domains — assign distinct territories, accounts, or P&L ownership in your Founder Agreement."}</div></div>'
        )
        remedies_html = (
            '<div id="sec-remedies" class="sec-subhdr">8. Practical Partnership Protocols &amp; Ethical Alignment</div>'
            '<div class="card-item"><ul style="margin:2px 0 0 16px;padding:0;line-height:1.42;">'
            '<li><strong>Written MoU &amp; Vesting:</strong> Execute your partnership deed, equity vesting, and dual-signatory banking controls inside one of the auspicious dual-fit windows above.</li>'
            '<li><strong>Amatyakaraka &amp; Mercury/Saturn Discipline:</strong> Keep transparent weekly accounting books (Wednesday/Mercury) and honor staff/vendor commitments punctually (Saturday/Saturn).</li>'
            '<li><strong>Dasha-Aligned Scaling:</strong> Expand capital expenditure during Peak Dual-Growth Years and protect cash reserves during Disciplined Pace years.</li>'
            '</ul></div>'
        )

    dasha_rows = "".join(
        f'<tr><td style="text-align:center;font-weight:700;">{r["year"]}</td><td>{h(r["a_dasha"])}</td><td>{h(r["b_dasha"])}</td>'
        f'<td style="font-weight:600;color:{"#15803d" if "Peak" in r["sync"] else ("#1d4ed8" if "Balanced" in r["sync"] else "#b45309")};">{h(r["sync"])}</td></tr>'
        for r in match_data["dasha_sync"]
    )
    dasha_num = "7" if mode == "marriage" else "6"
    muh_num = "8" if mode == "marriage" else "7"
    dasha_html = (
        f'<div id="sec-dasha" class="sec-subhdr">{dasha_num}. 10-Year Parallel Vimshottari Dasha Sync Calendar</div>'
        f'<table class="v9-tbl"><thead><tr><th style="width:9%;text-align:center;">Year</th><th style="width:26%;">{h(pa["name"])} (MD–AD)</th><th style="width:26%;">{h(pb["name"])} (MD–AD)</th><th>Combined Cycle Guidance</th></tr></thead><tbody>{dasha_rows}</tbody></table>'
    )

    m_rows = "".join(
        f'<tr><td><strong>{h(d["date_disp"])}</strong><br><span style="color:#64748b;font-size:8.8px;">{h(d["weekday"])}</span></td>'
        f'<td><strong>{h(d["window"])}</strong><br><span style="color:#1d4ed8;font-size:8.8px;">Lagna: {h(d["lagna"])}</span></td>'
        f'<td>{h(d["tithi"])}<br><span style="color:#475569;font-size:8.8px;">{h(d["nakshatra"])} · {h(d["yoga"])}</span></td>'
        f'<td><strong>A:</strong> {h(d["tara_a"])} · {h(d["chandra_a"])}<br><strong>B:</strong> {h(d["tara_b"])} · {h(d["chandra_b"])}</td>'
        f'<td style="text-align:center;font-weight:800;color:#15803d;">{d["score"]}%<br><span style="color:#64748b;font-weight:500;font-size:8.5px;">SAV {h(d["sav_pair"])}</span></td>'
        f'<td style="font-size:9px;">{h(d["purpose"])}<br><span style="color:#b45309;">Avoid RK: {h(d["rahu_kalam"])}</span></td></tr>'
        for d in muhurath["dates"]
    )
    adv_box = f'<div class="sum-box" style="margin-bottom:5px;"><strong>Panchang Advisory:</strong> {h(muhurath["advisory"])}</div>' if muhurath.get("advisory") else ""
    # NO forced dh-break-before on Muhurath -> continuous high-density flow with zero blank gaps!
    muhurath_html = (
        f'<div id="sec-muhurath" class="sec-subhdr">{muh_num}. {h(ui["muhurath_title"])} ({h(muhurath["range_start"])} – {h(muhurath["range_end"])})</div>'
        f'<p style="margin:0 0 5px;font-size:9.8px;color:#334155;">Computed for <strong>{h(muhurath["event_place"])}</strong> · Filtered simultaneously for <strong>{h(pa["name"])}</strong> ({h(pa["moon_nak_name"])} / {h(pa["moon_name"])}) AND <strong>{h(pb["name"])}</strong> ({h(pb["moon_nak_name"])} / {h(pb["moon_name"])}) — dual Tara Bala, dual Chandra Bala (zero Chandrashtama), and zero Rahu/Yama/Gulika Kalam overlap.</p>'
        f'{adv_box}'
        f'<table class="v9-tbl"><thead><tr><th style="width:13%;">Date</th><th style="width:16%;">Best Lagna Window</th><th style="width:18%;">Panchang</th><th style="width:22%;">Dual Tara &amp; Chandra Fit</th><th style="width:9%;text-align:center;">Dual Fit</th><th>Suitability &amp; Rahu Kalam</th></tr></thead><tbody>{m_rows}</tbody></table>'
    )

    # Executive 4-KPI bar for Page 2 & Cover 4-System Snapshot (eliminates cover whitespace too!)
    if mode == "marriage":
        kpi_strip = (
            '<div class="kpi4">'
            f'<div class="kpi-c"><div class="kpi-l">Ashtakoota</div><div class="kpi-v">{match_data["ashtakoota_total"]} / 36</div></div>'
            f'<div class="kpi-c"><div class="kpi-l">10 Porutham</div><div class="kpi-v">{match_data["porutham_score"]} / 10</div></div>'
            f'<div class="kpi-c"><div class="kpi-l">Jaimini Sutras</div><div class="kpi-v">{jaimini["score"]}%</div></div>'
            f'<div class="kpi-c"><div class="kpi-l">3-Mo Muhuraths</div><div class="kpi-v">{muhurath["total_found"]} Dates</div></div>'
            '</div>'
        )
        cov_pillars = (
            '<div class="cov-grid">'
            f'<div class="cov-tile"><div class="ct-t">Parashari &amp; Dashakoota</div><div class="ct-v">{match_data["ashtakoota_total"]}/36 Guna · {match_data["porutham_score"]}/10 Porutham</div><div class="ct-s">Manglik: {h(match_data["manglik_verdict"])}</div></div>'
            f'<div class="cov-tile"><div class="ct-t">Jaimini Sutra Matrix</div><div class="ct-v">{jaimini["score"]}% — {h(jaimini["verdict"])}</div><div class="ct-s">UL: {h(ja["ul_name"])} × {h(jb["ul_name"])} · DK: {h(ja["dk"])} × {h(jb["dk"])}</div></div>'
            f'<div class="cov-tile"><div class="ct-t">Divisional &amp; Dasha Sync</div><div class="ct-v">D1 ({match_data["d1_axis"]}/{14-match_data["d1_axis"]}) · D9 ({match_data["d9_axis"]}/{14-match_data["d9_axis"]})</div><div class="ct-s">10-Year Parallel Vimshottari Calendar Included</div></div>'
            f'<div class="cov-tile"><div class="ct-t">Upcoming 3-Month Muhuraths</div><div class="ct-v">{muhurath["total_found"]} Dual-Fit Auspicious Windows</div><div class="ct-s">{h(muhurath["range_start"])} – {h(muhurath["range_end"])} · {h(muhurath["event_place"])}</div></div>'
            '</div>'
        )
    else:
        kpi_strip = (
            '<div class="kpi4">'
            f'<div class="kpi-c"><div class="kpi-l">Venture Synergy</div><div class="kpi-v">{match_data["overall_pct"]}%</div></div>'
            f'<div class="kpi-c"><div class="kpi-l">Jaimini Sutras</div><div class="kpi-v">{jaimini["score"]}%</div></div>'
            f'<div class="kpi-c"><div class="kpi-l">A7 Partnership</div><div class="kpi-v">{h(ja["a7_name"][:3])} × {h(jb["a7_name"][:3])}</div></div>'
            f'<div class="kpi-c"><div class="kpi-l">3-Mo Muhuraths</div><div class="kpi-v">{muhurath["total_found"]} Dates</div></div>'
            '</div>'
        )
        cov_pillars = (
            '<div class="cov-grid">'
            f'<div class="cov-tile"><div class="ct-t">6-Pillar Venture Matrix</div><div class="ct-v">{match_data["overall_pct"]}% Overall Synergy</div><div class="ct-s">{h(match_data["role_a"])} × {h(match_data["role_b"])}</div></div>'
            f'<div class="cov-tile"><div class="ct-t">Jaimini Business Sutras</div><div class="ct-v">{jaimini["score"]}% — {h(jaimini["verdict"])}</div><div class="ct-s">AmK: {h(ja["amk"])} × {h(jb["amk"])} · A7: {h(ja["a7_name"])} × {h(jb["a7_name"])}</div></div>'
            f'<div class="cov-tile"><div class="ct-t">Divisional &amp; Dasha Sync</div><div class="ct-v">D1 &amp; D10 Dashamsa Comparison</div><div class="ct-s">10-Year Parallel Business Cycle Calendar Included</div></div>'
            f'<div class="cov-tile"><div class="ct-t">Upcoming 3-Month Muhuraths</div><div class="ct-v">{muhurath["total_found"]} Dual-Fit Signing/Launch Windows</div><div class="ct-s">{h(muhurath["range_start"])} – {h(muhurath["range_end"])} · {h(muhurath["event_place"])}</div></div>'
            '</div>'
        )

    # Smart Compact Paginator: tight orphan protection (max 88px instead of 45% page!) -> ~85-95% page fill!
    pag_js = (
        "<script>(function(){"
        "var FOOTER_BASE = 'Destiny Hints by GSPari Labs (Ganesh Solutions) | https://destinyhints.com || Page ';"
        f"var SHEET_W_MM = {sheet_w_mm}, SHEET_H_MM = {sheet_h_mm}, BODY_MAX_MM = {body_max_mm}, FOOT_H_MM = {foot_h_mm};"
        f"var EFF_PAPER = '{eff_paper}', PAGE_MARGIN = '{page_margin}', FOOT_FSIZE = '{foot_fsize}';"
        "var _done = false;"
        "function outerH(el){ var r=el.getBoundingClientRect(), cs=getComputedStyle(el); return Math.ceil(r.height + Math.max(0,parseFloat(cs.marginTop)||0) + Math.max(0,parseFloat(cs.marginBottom)||0)); }"
        "function isHdr(el){ return el && el.nodeType===1 && (el.classList.contains('sec-subhdr') || el.classList.contains('part-banner') || /^H[1-4]$/.test(el.tagName)); }"
        "function hasBrk(el){ return el && el.nodeType===1 && (el.classList.contains('dh-break-before') || el.classList.contains('pb-before')); }"
        "function splitTable(tbl){"
        "  var hr=[], br=[];"
        "  if(tbl.tHead) for(var i=0;i<tbl.tHead.rows.length;i++) hr.push(tbl.tHead.rows[i]);"
        "  for(var j=0;j<tbl.rows.length;j++){ if(hr.indexOf(tbl.rows[j])===-1) br.push(tbl.rows[j]); }"
        "  var hh=0; for(var k=0;k<hr.length;k++) hh+=Math.ceil(hr[k].getBoundingClientRect().height);"
        "  var rhs=br.map(function(tr){ return Math.max(13, Math.ceil(tr.getBoundingClientRect().height)); });"
        "  var ref=hr[0]||br[0], pcts=null;"
        "  if(ref && ref.cells.length>1){ var tw=0, ws=[]; for(var c=0;c<ref.cells.length;c++){ var w=ref.cells[c].getBoundingClientRect().width; ws.push(w); tw+=w; } if(tw>40) pcts=ws.map(function(w){return (w/tw*100).toFixed(2)+'%';}); }"
        "  return {type:'table', el:tbl, hr:hr, br:br, hh:hh, rhs:rhs, pcts:pcts, brk:hasBrk(tbl)};"
        "}"
        "function makeChunk(spec, slice){"
        "  var t=document.createElement('table'); t.className=spec.el.className;"
        "  if(spec.pcts){ var cg=document.createElement('colgroup'); spec.pcts.forEach(function(p){ var c=document.createElement('col'); c.style.width=p; cg.appendChild(c); }); t.appendChild(cg); }"
        "  if(spec.hr.length){ var th=document.createElement('thead'); spec.hr.forEach(function(r){ th.appendChild(r.cloneNode(true)); }); t.appendChild(th); }"
        "  var tb=document.createElement('tbody'); slice.forEach(function(r){ tb.appendChild(r); }); t.appendChild(tb); return t;"
        "}"
        "function buildPages(){"
        "  if(_done) return; var wrap=document.querySelector('.dh-book-wrap'), src=document.getElementById('dh-book-source'); if(!wrap||!src) return;"
        "  var ruler=document.createElement('div'); ruler.style.cssText='position:absolute;left:-9999px;width:100mm;height:100mm;'; document.body.appendChild(ruler);"
        "  var pxMm=(ruler.getBoundingClientRect().height||377.95)/100.0; document.body.removeChild(ruler);"
        "  var maxPx=Math.floor(BODY_MAX_MM*pxMm);"
        "  wrap.style.width=SHEET_W_MM+'mm'; wrap.style.maxWidth=SHEET_W_MM+'mm'; wrap.style.padding='0';"
        "  var items=[], kids=Array.prototype.slice.call(src.children);"
        "  for(var i=0;i<kids.length;i++){"
        "    var el=kids[i]; if(el.tagName==='STYLE'||el.tagName==='SCRIPT') continue;"
        "    if(el.classList.contains('cover')){ items.push({type:'cover', el:el}); continue; }"
        "    if(el.tagName==='TABLE'){ items.push(splitTable(el)); continue; }"
        "    items.push({type:'block', el:el, h:outerH(el), brk:hasBrk(el), hdr:isHdr(el)});"
        "  }"
        "  var sheets=[], curS=null, curB=null, used=0;"
        "  function ns(isCov){ var s=document.createElement('div'); s.className='dh-sheet'; var b=document.createElement('div'); b.className='dh-sheet-body'+(isCov?' is-cover':''); var f=document.createElement('div'); f.className='dh-sheet-footer'; s.appendChild(b); s.appendChild(f); sheets.push({s:s,b:b,f:f}); curS=s; curB=b; used=0; }"
        "  for(var k=0;k<items.length;k++){"
        "    var it=items[k];"
        "    if(it.type==='cover'){ ns(true); curB.appendChild(it.el); used=maxPx; continue; }"
        "    if(it.brk && (!curS || used>0)) ns(false);"
        "    if(!curS) ns(false);"
        "    if(it.type==='table'){"
        "      var idx=0; while(idx<it.br.length){"
        "        var minC=it.hh+it.rhs[idx]+6; if(used>0 && used+minC>maxPx) ns(false);"
        "        var av=Math.max(minC, maxPx-used), ch=[], chH=it.hh+3;"
        "        while(idx<it.br.length){ var rh=it.rhs[idx]+1; if(ch.length>0 && chH+rh>av+3) break; ch.push(it.br[idx]); chH+=rh; idx++; }"
        "        curB.appendChild(makeChunk(it, ch)); used+=chH+6; if(idx<it.br.length) ns(false);"
        "      } continue;"
        "    }"
        "    var need=it.h+2;"
        "    if(it.hdr && k+1<items.length){ var nx=items[k+1]; need += (nx.type==='table' ? (nx.hh+(nx.rhs[0]||22)+8) : Math.min(nx.h||64, 96)); }"
        "    if(used>0 && used+need>maxPx) ns(false);"
        "    curB.appendChild(it.el); used+=Math.min(it.h,maxPx)+2;"
        "  }"
        "  if(sheets.length>2){    var last=sheets[sheets.length-1], prev=sheets[sheets.length-2];    if(last.b.children.length===1 && last.b.children[0].classList.contains('disc')){      var prevUsed=0; for(var ci=0;ci<prev.b.children.length;ci++){ prevUsed+=outerH(prev.b.children[ci]); }      var discH=outerH(last.b.children[0]);      if(prevUsed + discH <= maxPx + 14){ prev.b.appendChild(last.b.children[0]); sheets.pop(); }    }  }  var tot=sheets.length, frag=document.createDocumentFragment();"
        "  for(var p=0;p<tot;p++){ sheets[p].s.setAttribute('data-page', String(p+1)); sheets[p].f.textContent=FOOTER_BASE+(p+1)+' of '+tot; frag.appendChild(sheets[p].s); }"
        "  wrap.innerHTML=''; wrap.style.width=''; wrap.style.maxWidth=''; wrap.appendChild(frag);"
        "  var st=document.createElement('style');"
        "  st.textContent='@page{size:'+EFF_PAPER+' portrait;margin:'+PAGE_MARGIN+';@top-left{content:none;}@top-center{content:none;}@top-right{content:none;}@bottom-left{content:none;}@bottom-center{content:none;}@bottom-right{content:none;}}'+"
        "  'body.dh-pag{background:#dbe3ee !important;}.dh-book-wrap{background:transparent !important;box-shadow:none !important;padding:0 !important;margin:14px auto !important;max-width:none !important;}'+"
        "  '.dh-sheet{display:block;position:relative;box-sizing:border-box;width:'+(SHEET_W_MM+14)+'mm;height:'+(SHEET_H_MM+10)+'mm;margin:0 auto 14px auto;padding:6mm 7mm '+(FOOT_H_MM+3)+'mm 7mm;background:#fff;box-shadow:0 4px 18px rgba(15,41,74,.14);border:1px solid #cbd5e1;border-radius:4px;overflow:hidden;}'+"
        "  '.dh-sheet-body{display:block;width:100%;max-height:'+(BODY_MAX_MM+2)+'mm;overflow:hidden;}.dh-sheet-body.is-cover{height:'+(BODY_MAX_MM+1)+'mm;}.dh-sheet-body.is-cover>.cover{height:100%;min-height:0;}'+"
        "  '.dh-sheet-footer{display:block;position:absolute;left:7mm;right:7mm;bottom:2.5mm;height:'+FOOT_H_MM+'mm;line-height:'+FOOT_H_MM+'mm;text-align:center;border-top:0.75pt solid #cbd5e1;background:#fff;font-family:\"Noto Sans\",\"Segoe UI\",sans-serif;font-size:'+FOOT_FSIZE+';font-weight:600;color:#1e3a5f;white-space:nowrap;}'+"
        "  '@media print{html,body,body.dh-pag{background:#fff !important;margin:0 !important;padding:0 !important;}.dh-print-bar{display:none !important;}.dh-book-wrap{margin:0 !important;width:100% !important;}'+"
        "  '.dh-sheet{width:100% !important;height:'+SHEET_H_MM+'mm !important;margin:0 !important;padding:0 0 '+(FOOT_H_MM+2)+'mm 0 !important;border:none !important;box-shadow:none !important;border-radius:0 !important;page-break-after:always !important;break-after:page !important;}'+"
        "  '.dh-sheet:last-child{page-break-after:auto !important;break-after:auto !important;}.dh-sheet-footer{left:0 !important;right:0 !important;bottom:0 !important;}}';"
        "  document.head.appendChild(st); document.body.classList.add('dh-pag');"
        "  document.querySelectorAll('tr[data-toc-target]').forEach(function(tr){"
        "    var tgt=document.getElementById(tr.getAttribute('data-toc-target')); var cell=tr.querySelector('.toc-pg-num');"
        "    if(tgt && cell){ var sh=tgt.closest('.dh-sheet'); if(sh) cell.textContent=sh.getAttribute('data-page')||''; }"
        "  });"
        "  var bdg=document.getElementById('dh-est-pages'); if(bdg) bdg.textContent=' · '+tot+' Pages';"
        "  _done=true;"
        "}"
        "window.dhPrintBook=function(){ if(!_done) buildPages(); window.print(); };"
        "window.addEventListener('load', function(){ setTimeout(buildPages, 120); });"
        "})();</script>"
    )

    return (
        f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{h(ui["brand_title"])} ({h(eff_paper)})</title>'
        '<style>*{box-sizing:border-box;}body{margin:0;font-family:"Noto Sans","Noto Sans Telugu","Noto Sans Devanagari","Nirmala UI","Segoe UI",sans-serif;color:#1e293b;background:#eef2f7;font-size:10.3px;line-height:1.38;}'
        '.dh-print-bar{position:sticky;top:0;z-index:9999;background:linear-gradient(135deg,#0f294a,#1a3d6d);color:#fff;padding:9px 18px;border-bottom:3px solid #d97706;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;box-shadow:0 4px 14px rgba(0,0,0,.22);}'
        '.dh-pbtn{display:inline-flex;align-items:center;gap:6px;padding:7px 14px;border-radius:7px;font-weight:700;font-size:13px;cursor:pointer;text-decoration:none;border:1.5px solid transparent;font-family:inherit;}'
        '.dh-pbtn-gold{background:linear-gradient(180deg,#d97706,#b45309);color:#fff;}.dh-pbtn-blue{background:#2563eb;color:#fff;}.dh-pbtn-ghost{background:rgba(255,255,255,.14);color:#fff;border-color:rgba(255,255,255,.3);}'
        '.dh-book-wrap{max-width:860px;margin:14px auto;background:#fff;padding:16px;}'
        '.cover{display:flex;flex-direction:column;justify-content:space-between;padding:24px 24px 18px;background:linear-gradient(160deg,#0f294a 0%,#1a3d6d 55%,#1e40af 100%);color:#fff;border-radius:10px;border:2px solid #d97706;}'
        '.cover-badge{display:inline-block;padding:4px 12px;border-radius:999px;background:rgba(245,158,11,.22);border:1px solid #fbbf24;color:#fde68a;font-size:10px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;}'
        '.cover h1{margin:12px 0 5px;font-size:23px;line-height:1.2;color:#fff;}'
        '.cover-score{display:flex;align-items:center;gap:16px;margin:14px 0;padding:13px 18px;border-radius:10px;background:rgba(255,255,255,.12);border:1px solid rgba(255,255,255,.28);}'
        '.pair-grid{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:12px 0;}'
        '.pair-card{background:rgba(255,255,255,.10);border:1px solid rgba(255,255,255,.24);border-radius:9px;padding:11px 13px;font-size:10.6px;line-height:1.45;}'
        '.cov-grid{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:12px 0;}'
        '.cov-tile{background:rgba(15,41,74,.42);border:1px solid rgba(191,219,254,.28);border-radius:8px;padding:10px 12px;}'
        '.ct-t{font-size:9.5px;font-weight:700;letter-spacing:.05em;text-transform:uppercase;color:#fbbf24;margin-bottom:3px;}'
        '.ct-v{font-size:12.2px;font-weight:800;color:#fff;margin-bottom:2px;}'
        '.ct-s{font-size:9.8px;color:#dbeafe;line-height:1.35;}'
        '.sec-subhdr{margin:6px 0 4px;padding:4px 9px;background:linear-gradient(90deg,#eff6ff,#f8fafc);border-left:4px solid #1d4ed8;color:#0f294a;font-size:11.4px;font-weight:800;border-radius:0 5px 5px 0;}'
        '.v9-tbl{width:100%;border-collapse:collapse;font-size:9.5px;margin-bottom:5px;line-height:1.3;}'
        '.v9-tbl th{background:#0f294a;color:#fff;padding:3.5px 6px;text-align:left;font-weight:700;font-size:9.3px;}'
        '.v9-tbl td{padding:2.8px 6px;border-bottom:1px solid #e2e8f0;vertical-align:top;}'
        '.v9-tbl tr:nth-child(even) td{background:#f8fafc;}'
        '.card-item{border:1px solid #cbd5e1;border-left:4px solid #1d4ed8;border-radius:7px;padding:6px 9px;margin-bottom:5px;background:#fff;font-size:9.8px;}'
        '.sum-box{padding:6px 9px;border-left:3px solid #d97706;background:#fffbeb;border-radius:0 5px 5px 0;font-size:9.8px;}'
        '.kpi4{display:grid;grid-template-columns:repeat(4,1fr);gap:7px;margin:0 0 7px;}'
        '.kpi-c{border:1px solid #bfdbfe;background:#eff6ff;border-radius:7px;padding:6px 8px;text-align:center;}'
        '.kpi-l{font-size:8.8px;font-weight:700;text-transform:uppercase;color:#1e40af;letter-spacing:.03em;}'
        '.kpi-v{font-size:13.5px;font-weight:900;color:#0f294a;margin-top:1px;}'
        '.dual-strip{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:6px;}'
        '.mini-card{background:#f8fafc;border:1px solid #cbd5e1;border-radius:6px;padding:6px 8px;font-size:9.5px;line-height:1.38;}'
        '.svg-row{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:7px;}'
        '.svg-box{border:1px solid #cbd5e1;border-radius:7px;padding:5px 6px;text-align:center;background:#fff;}'
        '.svg-box h4{margin:0 0 2px;font-size:10px;color:#0f294a;}.svg-box svg{max-width:100%;max-height:142px;height:auto;}'
        '.disc{margin-top:6px;padding:6px 9px;background:#f8fafc;border:1px solid #cbd5e1;border-radius:6px;font-size:9px;color:#475569;}</style></head><body>'
        '<div class="dh-print-bar">'
        f'<div><strong style="font-size:14px;">📖 {h(ui["brand_title"])} ({h(eff_paper)}<span id="dh-est-pages"> · Preparing Pages...</span>)</strong>'
        f'<div style="font-size:11px;color:#bfdbfe;">{h(ui["brand_sub"])} · {h(receipt_txt)}</div></div>'
        '<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">'
        f'<button type="button" class="dh-pbtn dh-pbtn-gold" onclick="window.dhPrintBook()">🖨 {h(ui["btn_print"])} ({h(eff_paper)})</button>'
        f'<a class="dh-pbtn dh-pbtn-blue" href="{h(other_url)}">📄 {h(other_paper)}</a>'
        f'<a class="dh-pbtn dh-pbtn-ghost" href="/landing-home">{h(ui["btn_back"])}</a>'
        '</div></div>'
        '<div class="dh-book-wrap"><div id="dh-book-source">'
        '<div class="cover">'
        f'<div><span class="cover-badge">Destiny Hints · GSPari Labs · {"Business Partnership" if mode=="business" else "Marriage & Engagement"} · Parashari + South Indian + Jaimini</span>'
        f'<h1>{h(mode_title)}</h1>'
        f'<div style="font-size:12.5px;color:#bfdbfe;">{h(pa["name"])} &amp; {h(pb["name"])} · Multi-System Compatibility &amp; 3-Month Dual-Fit Muhuraths</div>'
        f'<div class="cover-score"><div style="font-size:34px;font-weight:900;color:#fde68a;line-height:1;">{match_data["overall_pct"]}%</div>'
        f'<div><div style="font-size:14px;font-weight:800;">{h(match_data["verdict"])}</div>'
        f'<div style="font-size:10.8px;color:#dbeafe;margin-top:2px;">'
        + (f'Ashtakoota: {match_data["ashtakoota_total"]}/36 · Porutham: {match_data["porutham_score"]}/10 · Jaimini: {jaimini["score"]}% · {muhurath["total_found"]} Muhuraths' if mode == "marriage" else f'Venture Synergy: {match_data["overall_pct"]}% · Jaimini: {jaimini["score"]}% · {muhurath["total_found"]} Signing/Launch Muhuraths')
        + '</div></div></div><div class="pair-grid">'
        f'<div class="pair-card"><div style="font-weight:800;color:#fde68a;margin-bottom:3px;">{h(ui["person_a"])}: {h(pa["name"])}</div>DOB: {h(pa["date"])} · {h(pa["time"])}<br>Place: {h(pa["place"])}<br>Rising: {h(pa["asc_name"])} · Moon: {h(pa["moon_name"])} ({h(pa["moon_nak_name"])} P{pa["moon_pada"]})<br>Jaimini AK: {h(ja["ak"])} (KL {h(ja["kl_name"])}) · DK: {h(ja["dk"])} · UL: {h(ja["ul_name"])}</div>'
        f'<div class="pair-card"><div style="font-weight:800;color:#fde68a;margin-bottom:3px;">{h(ui["person_b"])}: {h(pb["name"])}</div>DOB: {h(pb["date"])} · {h(pb["time"])}<br>Place: {h(pb["place"])}<br>Rising: {h(pb["asc_name"])} · Moon: {h(pb["moon_name"])} ({h(pb["moon_nak_name"])} P{pb["moon_pada"]})<br>Jaimini AK: {h(jb["ak"])} (KL {h(jb["kl_name"])}) · DK: {h(jb["dk"])} · UL: {h(jb["ul_name"])}</div>'
        f'</div>{cov_pillars}</div>'
        f'<div style="font-size:10px;color:#bfdbfe;border-top:1px solid rgba(255,255,255,.22);padding-top:9px;display:flex;justify-content:space-between;"><span>Order: {h(order_id)} · {h(receipt_txt)}</span><span>Generated: {h(gen_date)} · https://destinyhints.com</span></div></div>'
        f'<div class="sec-subhdr dh-break-before">{h(ui["toc_title"])}</div>'
        f'<table class="v9-tbl"><thead><tr><th>{h(ui["col_section"])}</th><th style="text-align:right;width:58px;">{h(ui["col_page"])}</th></tr></thead><tbody>{toc_rows}</tbody></table>'
        f'<div id="sec-exec" class="sec-subhdr">1. Executive Compatibility Summary &amp; Multi-System Scorecard</div>'
        f'{kpi_strip}'
        f'<div class="card-item"><p style="margin:0 0 5px;"><strong>Combined Verdict ({match_data["overall_pct"]}%):</strong> {h(match_data["verdict"])}. This multi-system book cross-checks <strong>{h(pa["name"])}</strong> ({h(pa["asc_name"])} Rising, {h(pa["moon_name"])} Moon, {h(pa["moon_nak_name"])}) and <strong>{h(pb["name"])}</strong> ({h(pb["asc_name"])} Rising, {h(pb["moon_name"])} Moon, {h(pb["moon_nak_name"])}) across Parashari matching, South Indian Porutham, <strong>Jaimini Sutra Considerations</strong> (UL, DK, AK/KL, AL, A7, GK), divisional synastry, parallel 10-year Dashas, and 90-day dual-horoscope Muhuraths.</p>'
        f'<div class="sum-box"><strong>Upcoming Muhurath Highlight:</strong> {muhurath["total_found"]} auspicious dual-fit dates identified between {h(muhurath["range_start"])} and {h(muhurath["range_end"])} for {h(muhurath["event_place"])}.</div></div>'
        f'{charts_html}{core_sections}{dasha_html}{muhurath_html}{remedies_html}'
        f'<div class="disc"><strong>{h(ui["disclaimer_lbl"])}:</strong> {h(ui["disclaimer_txt"])}</div>'
        f'</div></div>{pag_js}</body></html>'
    )
# === /DH_JAIMINI_AND_COMPACT_BOOK_V1_7 ===


@router.get("/status")
def api_match_status(request: Request):
    user, is_admin = _get_current_user(request)
    kid, _ = _get_razorpay_creds()
    # DH_FREE_SUBS_MM_V1
    _sub_info = {"allowed": False, "remaining": 0}
    try:
        import free_subs_guard as _fsg
        _sub_info = _fsg.check_free_subscription(str((user or {}).get("email") or ""), "match_making")
    except Exception:
        pass
    _has_free_sub = bool(_sub_info.get("allowed"))
    pay_req = _is_payment_required() and (not is_admin) and (not _has_free_sub)
    return {
        "free_sub_allowed": _has_free_sub, "free_sub_remaining": int(_sub_info.get("remaining") or 0),
        "ok": True, "price_inr": MATCH_PRICE_INR, "price_paise": MATCH_PRICE_PAISE,
        "gst_registered": _is_gst_registered(), "is_admin": is_admin,
        "payment_required": pay_req, "razorpay_key_id": kid if pay_req else "",
        "user_email": str((user or {}).get("email") or ""),
    }


# === DH_MM_PLACES_V1_3 ===
_EXTRA_INDIAN_CITIES_V13 = [
    {"name": "Tenali, Andhra Pradesh, India", "city": "Tenali", "state": "Andhra Pradesh", "country": "India", "lat": 16.2428, "lon": 80.6400, "tz": 5.5},
    {"name": "Ongole, Andhra Pradesh, India", "city": "Ongole", "state": "Andhra Pradesh", "country": "India", "lat": 15.5057, "lon": 80.0499, "tz": 5.5},
    {"name": "Narasaraopet, Andhra Pradesh, India", "city": "Narasaraopet", "state": "Andhra Pradesh", "country": "India", "lat": 16.2349, "lon": 80.0490, "tz": 5.5},
    {"name": "Eluru, Andhra Pradesh, India", "city": "Eluru", "state": "Andhra Pradesh", "country": "India", "lat": 16.7107, "lon": 81.0952, "tz": 5.5},
    {"name": "Bhimavaram, Andhra Pradesh, India", "city": "Bhimavaram", "state": "Andhra Pradesh", "country": "India", "lat": 16.5449, "lon": 81.5212, "tz": 5.5},
    {"name": "Machilipatnam, Andhra Pradesh, India", "city": "Machilipatnam", "state": "Andhra Pradesh", "country": "India", "lat": 16.1875, "lon": 81.1389, "tz": 5.5},
    {"name": "Kadapa, Andhra Pradesh, India", "city": "Kadapa", "state": "Andhra Pradesh", "country": "India", "lat": 14.4673, "lon": 78.8242, "tz": 5.5},
    {"name": "Anantapur, Andhra Pradesh, India", "city": "Anantapur", "state": "Andhra Pradesh", "country": "India", "lat": 14.6819, "lon": 77.6006, "tz": 5.5},
    {"name": "Chittoor, Andhra Pradesh, India", "city": "Chittoor", "state": "Andhra Pradesh", "country": "India", "lat": 13.2172, "lon": 79.1003, "tz": 5.5},
    {"name": "Srikakulam, Andhra Pradesh, India", "city": "Srikakulam", "state": "Andhra Pradesh", "country": "India", "lat": 18.2949, "lon": 83.8938, "tz": 5.5},
    {"name": "Vizianagaram, Andhra Pradesh, India", "city": "Vizianagaram", "state": "Andhra Pradesh", "country": "India", "lat": 18.1067, "lon": 83.3956, "tz": 5.5},
    {"name": "Chirala, Andhra Pradesh, India", "city": "Chirala", "state": "Andhra Pradesh", "country": "India", "lat": 15.8238, "lon": 80.3522, "tz": 5.5},
    {"name": "Bapatla, Andhra Pradesh, India", "city": "Bapatla", "state": "Andhra Pradesh", "country": "India", "lat": 15.9044, "lon": 80.4675, "tz": 5.5},
    {"name": "Nandyal, Andhra Pradesh, India", "city": "Nandyal", "state": "Andhra Pradesh", "country": "India", "lat": 15.4777, "lon": 78.4836, "tz": 5.5},
    {"name": "Proddatur, Andhra Pradesh, India", "city": "Proddatur", "state": "Andhra Pradesh", "country": "India", "lat": 14.7502, "lon": 78.5481, "tz": 5.5},
    {"name": "Karimnagar, Telangana, India", "city": "Karimnagar", "state": "Telangana", "country": "India", "lat": 18.4386, "lon": 79.1288, "tz": 5.5},
    {"name": "Nizamabad, Telangana, India", "city": "Nizamabad", "state": "Telangana", "country": "India", "lat": 18.6725, "lon": 78.0941, "tz": 5.5},
    {"name": "Khammam, Telangana, India", "city": "Khammam", "state": "Telangana", "country": "India", "lat": 17.2473, "lon": 80.1514, "tz": 5.5},
    {"name": "Nalgonda, Telangana, India", "city": "Nalgonda", "state": "Telangana", "country": "India", "lat": 17.0575, "lon": 79.2684, "tz": 5.5},
    {"name": "Secunderabad, Telangana, India", "city": "Secunderabad", "state": "Telangana", "country": "India", "lat": 17.4399, "lon": 78.4983, "tz": 5.5},
]


def _tz_hours_from_iana_v13(tz_name: str, lat_v: float, lon_v: float) -> float:
    if tz_name:
        try:
            import zoneinfo as _zi
            off = _dt.datetime.now(_zi.ZoneInfo(str(tz_name).strip())).utcoffset()
            if off is not None:
                return round(off.total_seconds() / 3600.0, 2)
        except Exception:
            pass
    if 6.0 <= lat_v <= 36.5 and 68.0 <= lon_v <= 98.0:
        return 5.5
    return round((lon_v / 15.0) * 2.0) / 2.0


def _norm_place_item_v13(raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    lat_v = raw.get("lat") if raw.get("lat") is not None else raw.get("latitude")
    lon_v = raw.get("lon") if raw.get("lon") is not None else (raw.get("lng") if raw.get("lng") is not None else raw.get("longitude"))
    if lat_v is None or lon_v is None:
        return None
    try:
        lat_f, lon_f = round(float(lat_v), 4), round(float(lon_v), 4)
    except Exception:
        return None
    name = str(raw.get("name") or raw.get("label") or raw.get("display_name") or raw.get("city") or "").strip()
    city = str(raw.get("city") or (name.split(",")[0] if name else "")).strip()
    state = str(raw.get("state") or raw.get("admin1") or (name.split(",")[1].strip() if len(name.split(",")) >= 3 else "")).strip()
    country = str(raw.get("country") or (name.split(",")[-1].strip() if "," in name else "India")).strip()
    if not name:
        name = ", ".join(p for p in (city, state, country) if p)
    tz_raw = raw.get("tz") if raw.get("tz") is not None else (raw.get("tz_hours") if raw.get("tz_hours") is not None else raw.get("utc_offset"))
    if tz_raw is not None:
        try:
            tz_f = round(float(tz_raw), 2)
        except Exception:
            tz_f = _tz_hours_from_iana_v13(str(raw.get("timezone") or ""), lat_f, lon_f)
    else:
        tz_f = _tz_hours_from_iana_v13(str(raw.get("timezone") or ""), lat_f, lon_f)
    return {"name": name[:100], "city": city or name, "state": state, "country": country, "lat": lat_f, "lon": lon_f, "tz": tz_f}


def _try_web_api_places_v13(q: str) -> List[Dict[str, Any]]:
    """Reuse web_api's exact native city/place search helper if available."""
    out: List[Dict[str, Any]] = []
    try:
        wm = _web_mod()
        for fn_name in ("api_city_search", "api_places", "api_search_places", "search_places", "search_cities", "place_search", "_search_places", "_search_cities", "city_search"):
            fn = getattr(wm, fn_name, None)
            if callable(fn):
                try:
                    res = fn(q=q)
                except TypeError:
                    try:
                        res = fn(q)
                    except Exception:
                        continue
                if isinstance(res, dict):
                    arr = res.get("places") or res.get("cities") or res.get("results") or res.get("items") or []
                elif isinstance(res, list):
                    arr = res
                else:
                    arr = []
                for it in arr[:10]:
                    norm = _norm_place_item_v13(it)
                    if norm:
                        out.append(norm)
                if out:
                    return out
    except Exception:
        pass
    return out


@router.get("/places")
def api_match_places(q: str = Query("", max_length=120)):
    q_clean = str(q or "").strip()
    q_low = q_clean.lower()
    hits: List[Dict[str, Any]] = []
    seen_keys = set()

    def _add(item: Optional[Dict[str, Any]]) -> None:
        if not item:
            return
        k = (item["city"].lower(), item["country"].lower(), round(item["lat"], 1), round(item["lon"], 1))
        if k not in seen_keys:
            seen_keys.add(k)
            hits.append(item)

    # 1. Native web_api city database (exact parity with Instant Answers / Full Life Report!)
    if len(q_low) >= 2:
        for it in _try_web_api_places_v13(q_clean):
            _add(it)

    # 2. Expanded built-in Indian + Global directory
    for raw_c in list(_BUILTIN_CITIES) + list(_EXTRA_INDIAN_CITIES_V13):
        if (not q_low) or (q_low in raw_c["name"].lower()):
            _add(_norm_place_item_v13(raw_c))

    # 3. Open-Meteo Geocoding API (fast, free, zero key, covers every town/mandal/village + exact IANA timezone!)
    if len(hits) < 6 and len(q_low) >= 2:
        try:
            r = requests.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": q_clean, "count": 10, "language": "en", "format": "json"},
                timeout=3.5,
            )
            if r.ok:
                for it in (r.json().get("results") or []):
                    city = str(it.get("name") or "").strip()
                    state = str(it.get("admin1") or "").strip()
                    country = str(it.get("country") or "").strip()
                    disp = ", ".join(p for p in (city, state, country) if p)
                    _add(_norm_place_item_v13({
                        "name": disp, "city": city, "state": state, "country": country,
                        "lat": it.get("latitude"), "lon": it.get("longitude"), "timezone": it.get("timezone") or "",
                    }))
        except Exception:
            pass

    # 4. Nominatim fallback if still sparse
    if len(hits) < 3 and len(q_low) >= 3:
        try:
            r = requests.get(
                "https://nominatim.openstreetmap.org/search",
                params={"q": q_clean, "format": "json", "addressdetails": 1, "limit": 6},
                headers={"User-Agent": "DestinyHints/1.3 (https://destinyhints.com)"},
                timeout=3.5,
            )
            if r.ok:
                for it in r.json():
                    addr = it.get("address") or {}
                    city = str(addr.get("city") or addr.get("town") or addr.get("village") or addr.get("county") or str(it.get("display_name") or "").split(",")[0]).strip()
                    state = str(addr.get("state") or "").strip()
                    country = str(addr.get("country") or "").strip()
                    disp = ", ".join(p for p in (city, state, country) if p) or str(it.get("display_name") or "")[:90]
                    _add(_norm_place_item_v13({
                        "name": disp, "city": city, "state": state, "country": country,
                        "lat": it.get("lat"), "lon": it.get("lon"),
                    }))
        except Exception:
            pass

    return {"ok": True, "places": hits[:10]}
# === /DH_MM_PLACES_V1_3 ===


@router.post("/preview")
def api_match_preview(req: MatchPreviewReq, request: Request):
    _pv_user, is_admin = _get_current_user(request)  # DH_FREE_SUBS_MM_PV_V1_8
    mode = _norm_mode(req.prefs.mode)
    pa = _compute_person_profile(req.person_a, req.prefs, include_svgs=False)
    pb = _compute_person_profile(req.person_b, req.prefs, include_svgs=False)
    mdata = _compute_business_match(pa, pb) if mode == "business" else _compute_marriage_match(pa, pb)
    ev_place = req.prefs.event_place.strip() or req.person_a.place or "Guntur, Andhra Pradesh, India"
    ev_lat = req.prefs.event_lat if req.prefs.event_lat is not None else req.person_a.lat
    ev_lon = req.prefs.event_lon if req.prefs.event_lon is not None else req.person_a.lon
    ev_tz = req.prefs.event_tz_hours if req.prefs.event_tz_hours is not None else req.person_a.tz_hours
    muh = _scan_dual_muhurath_3m(pa, pb, mode, float(ev_lat), float(ev_lon), float(ev_tz), ev_place)
    _pv_sub = {"allowed": False, "remaining": 0, "reason": "not_signed_in"}
    try:
        import free_subs_guard as _fsg
        _pv_sub = _fsg.check_free_subscription(str((_pv_user or {}).get("email") or ""), "match_making")
    except Exception:
        pass
    _pv_has_sub = bool(_pv_sub.get("allowed"))
    pay_req = _is_payment_required() and (not is_admin) and (not _pv_has_sub)
    resp: Dict[str, Any] = {
        "free_sub_allowed": _pv_has_sub, "free_sub_remaining": int(_pv_sub.get("remaining") or 0),
        "user_email": str((_pv_user or {}).get("email") or ""),
        "ok": True, "mode": mode, "price_inr": MATCH_PRICE_INR, "is_admin": is_admin, "payment_required": pay_req,
        "overall_pct": mdata["overall_pct"], "verdict": mdata["verdict"],
        "person_a": {"name": pa["name"], "rising": pa["asc_name"], "moon": pa["moon_name"], "nakshatra": pa["moon_nak_name"]},
        "person_b": {"name": pb["name"], "rising": pb["asc_name"], "moon": pb["moon_name"], "nakshatra": pb["moon_nak_name"]},
        "jaimini_score": (md.get("jaimini") or {}).get("score", 0), "jaimini_verdict": (md.get("jaimini") or {}).get("verdict", ""), "muhurath_teaser": {"total_found": muh["total_found"], "range_start": muh["range_start"], "range_end": muh["range_end"], "event_place": muh["event_place"], "advisory": muh["advisory"]},
    }
    if mode == "marriage":
        resp.update({"ashtakoota_total": mdata["ashtakoota_total"], "ashtakoota_max": 36, "porutham_score": mdata["porutham_score"], "porutham_max": 10, "manglik_verdict": mdata["manglik_verdict"], "manglik_ok": mdata["manglik_ok"]})
    else:
        resp.update({"pillars_summary": [{"name": p["name"], "score": p["score"]} for p in mdata["pillars"]], "role_a": mdata["role_a"], "role_b": mdata["role_b"]})
    return resp


@router.post("/checkout")
def api_match_checkout(req: MatchPreviewReq, request: Request):
    user, is_admin = _get_current_user(request)
    owner_email = str((user or {}).get("email") or "public").strip().lower()
    now_iso = _dt.datetime.now(_dt.timezone.utc).isoformat()
    oid = "MATCH_" + _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6].upper()
    _used_free_sub = False
    if (not is_admin) and _is_payment_required() and owner_email and owner_email != "public":
        try:
            import free_subs_guard as _fsg
            _cres = _fsg.consume_free_subscription(owner_email, "match_making", order_id=oid)
            _used_free_sub = bool(_cres.get("allowed"))
        except Exception:
            _used_free_sub = False
    pay_req = _is_payment_required() and (not is_admin) and (not _used_free_sub)
    rec: Dict[str, Any] = {
        "order_id": oid, "owner_email": owner_email, "created_at": now_iso,
        "status": "pending_payment" if pay_req else ("paid_admin" if is_admin else ("paid_sub_free" if _used_free_sub else "paid_free")),
        "amount_paise": MATCH_PRICE_PAISE if pay_req else 0, "price_inr": MATCH_PRICE_INR,
        "gst_registered": _is_gst_registered(), "razorpay_order_id": "", "razorpay_payment_id": "",
        "person_a": req.person_a.model_dump(), "person_b": req.person_b.model_dump(), "prefs": req.prefs.model_dump(),
    }
    if not pay_req:
        _save_match_order(rec)
        rtok = _sign_rtok(rec)
        return {"ok": True, "bypass": True, "is_admin": is_admin, "order_id": oid, "rtok": rtok, "report_url": f"/api/match-making/order/{oid}/book?page_size=A4&rtok={rtok}"}

    kid, ksec = _get_razorpay_creds()
    if not (kid and ksec):
        raise HTTPException(status_code=503, detail="Payment gateway credentials are not configured.")
    r = requests.post(
        "https://api.razorpay.com/v1/orders", auth=(kid, ksec),
        json={"amount": MATCH_PRICE_PAISE, "currency": "INR", "receipt": oid, "notes": {"product": "MatchMaking_3M_Muhurath", "mode": _norm_mode(req.prefs.mode), "flat_inr": str(MATCH_PRICE_INR)}},
        timeout=12,
    )
    if not r.ok:
        raise HTTPException(status_code=502, detail=f"Razorpay order creation failed ({r.status_code}).")
    rec["razorpay_order_id"] = str(r.json().get("id") or "")
    _save_match_order(rec)
    return {"ok": True, "bypass": False, "order_id": oid, "razorpay_key_id": kid, "razorpay_order_id": rec["razorpay_order_id"], "amount_paise": MATCH_PRICE_PAISE, "price_inr": MATCH_PRICE_INR, "currency": "INR"}


@router.post("/verify-payment")
def api_match_verify_payment(req: MatchVerifyReq):
    rec = _load_match_order(req.order_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Match Making order not found.")
    _, ksec = _get_razorpay_creds()
    if not ksec:
        raise HTTPException(status_code=503, detail="Payment verification key missing.")
    expected = hmac.new(ksec.encode("utf-8"), f"{req.razorpay_order_id}|{req.razorpay_payment_id}".encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, str(req.razorpay_signature or "").strip()):
        raise HTTPException(status_code=400, detail="Invalid payment signature.")
    rec["status"] = "paid"
    rec["razorpay_payment_id"] = req.razorpay_payment_id
    rec["paid_at"] = _dt.datetime.now(_dt.timezone.utc).isoformat()
    _save_match_order(rec)
    rtok = _sign_rtok(rec)
    return {"ok": True, "order_id": req.order_id, "rtok": rtok, "report_url": f"/api/match-making/order/{req.order_id}/book?page_size=A4&rtok={rtok}"}


@router.get("/order/{order_id}/book", response_class=HTMLResponse)
def api_match_book(order_id: str, request: Request, page_size: str = Query("A4"), rtok: Optional[str] = Query(None)):
    rec = _load_match_order(order_id)
    if not rec and rtok:
        rec = _verify_rtok(order_id, rtok)
        if rec:
            _save_match_order(rec)
    if not rec:
        raise HTTPException(status_code=404, detail="Match Making order not found. Please generate again.")
    _, is_admin = _get_current_user(request)
    status = str(rec.get("status") or "").lower()
    if status not in ("paid", "paid_admin", "paid_free", "paid_sub_free", "paid_test") and (not is_admin):
        raise HTTPException(status_code=402, detail="Payment confirmation required.")
    pa_in, pb_in, prefs_in = MatchPersonInput(**(rec.get("person_a") or {})), MatchPersonInput(**(rec.get("person_b") or {})), MatchPrefsInput(**(rec.get("prefs") or {}))
    mode = _norm_mode(prefs_in.mode)
    pa, pb = _compute_person_profile(pa_in, prefs_in, include_svgs=True), _compute_person_profile(pb_in, prefs_in, include_svgs=True)
    mdata = _compute_business_match(pa, pb) if mode == "business" else _compute_marriage_match(pa, pb)
    ev_place = prefs_in.event_place.strip() or pa_in.place or "Guntur, Andhra Pradesh, India"
    ev_lat = prefs_in.event_lat if prefs_in.event_lat is not None else pa_in.lat
    ev_lon = prefs_in.event_lon if prefs_in.event_lon is not None else pa_in.lon
    ev_tz = prefs_in.event_tz_hours if prefs_in.event_tz_hours is not None else pa_in.tz_hours
    muh = _scan_dual_muhurath_3m(pa, pb, mode, float(ev_lat), float(ev_lon), float(ev_tz), ev_place)
    html_doc = _render_match_book_html(order_id, pa, pb, mdata, muh, prefs_in, page_size=page_size, is_admin_test=(status == "paid_admin"), amount_paise=int(rec.get("amount_paise") or 0), rtok=rtok or _sign_rtok(rec))
    return HTMLResponse(content=html_doc, headers={"Cache-Control": "no-store"})
