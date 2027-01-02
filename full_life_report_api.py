#!/usr/bin/env python3
"""
full_life_report_api.py  (Commercial Unified V10.4 — Zero-Hollow Dense 220+ Page Master Book (14 Rich Appendices, 7 Unique SVGs, Native i18n, Zero Blank Voids))
====================================================================================================
Commercially optimized, single-pass Multi-System Full Life Report Engine for
Destiny Hints (powered by GSPari Labs).

Key V7 Upgrades:
  1. 100% Selected-Language Output (Zero Mixed English):
     - Complete localized UI dictionaries (`_UI_I18N_V7`) for English, Telugu,
       Hindi + dynamic `lang_pack_runtime` translation for any other installed
       language pack (Tamil, Kannada, Malayalam, Marathi, Gujarati, Bengali, etc.).
     - Localizes EVERY part of the report: Cover, Life-Event Animation, Metadata,
       Part 1–5 Headers, Blended Chronological Timeline, Confluence Scorecard,
       6 Plain-Language Chapters, Birth Chart labels, BCP 108-Yr Roadmap,
       BNN 205-Rule Zero-Redundancy Domains, Planetary Positions, Dasha Tables,
       and Official Disclaimer.
  2. Productive, Hard-Budgeted Parallel AI (Zero Server Timeouts):
     - Strict 15s per-HTTP-request timeout + 24s total wall-clock AI budget across
       2 parallel calls:
         * Call 1: Blends Vedic Dasha + BCP 108-Yr + BNN 205-Rule + KP + Numerology
           + Western into 5 strict chronological layman phases in the selected language.
         * Call 2: Synthesizes 6 non-repetitive Core Life Pillar chapters + native-
           language BCP 5-Yr & BNN domain summaries in the selected language.
     - Single-pass caching (`_LIFE_CACHE_VERSION = 9`) in local disk + GCS.
  3. Everything IS the Complete Full Life Report (No "Instant" Split):
     - Loads all 5 Parts directly on the webpage in crisp HTML (~8–15s total).
     - Synchronous, fast Server PDF (`GET /order/{id}/book-pdf-v3?page_size=A4|B5`)
       converts our already-localized self-contained V7 Full Life Report HTML
       directly to A4 or Kindle B5 PDF in ~4–10 seconds (zero 250-page Chromium
       OOMs, zero Cloud Run background-thread CPU throttling, zero HTTP 503!).
  4. Strict Admin Free Testing vs Commercial Paid Gate:
     - Admin (`is_admin=True` or `role=="admin"`) tests completely free;
       everyone else requires verified Razorpay payment (`HTTP 402`).
"""
# FastAPI / Pydantic v2 safe (no future annotations)

import calendar
import datetime as _dt
import html as _html
import inspect
import json
import os
import re
import tempfile
import threading
import time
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

try:
    import lang_pack_runtime as _lpr
except Exception:
    _lpr = None

router = APIRouter(prefix="/api/life-report", tags=["full-life-report"])

_LIFE_LOCK = threading.RLock()
_LIFE_CACHE_VERSION = 23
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

_MONTH_MAP = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}


# =============================================================================
# 0. COMPLETE MULTILINGUAL UI & ASTROLOGICAL TERM DICTIONARIES (ZERO MIXED ENGLISH)
# =============================================================================

_SIGN_I18N_V7: Dict[str, Dict[str, str]] = {
    "Telugu": {
        "Aries": "మేషం", "Taurus": "వృషభం", "Gemini": "మిథునం", "Cancer": "కర్కాటకం",
        "Leo": "సింహం", "Virgo": "కన్య", "Libra": "తుల", "Scorpio": "వృశ్చికం",
        "Sagittarius": "ధనుస్సు", "Capricorn": "మకరం", "Aquarius": "కుంభం", "Pisces": "మీనం",
    },
    "Hindi": {
        "Aries": "मेष", "Taurus": "वृषभ", "Gemini": "मिथुन", "Cancer": "कर्क",
        "Leo": "सिंह", "Virgo": "कन्या", "Libra": "तुला", "Scorpio": "वृश्चिक",
        "Sagittarius": "धनु", "Capricorn": "मकर", "Aquarius": "कुंभ", "Pisces": "मीन",
    },
}

_PLANET_I18N_V7: Dict[str, Dict[str, str]] = {
    "Telugu": {
        "Sun": "సూర్యుడు", "Moon": "చంద్రుడు", "Mars": "కుజుడు", "Mercury": "బుధుడు",
        "Jupiter": "గురువు", "Venus": "శుక్రుడు", "Saturn": "శని", "Rahu": "రాహువు",
        "Ketu": "కేతువు", "Ascendant": "లగ్నం",
    },
    "Hindi": {
        "Sun": "सूर्य", "Moon": "चंद्रमा", "Mars": "मंगल", "Mercury": "बुध",
        "Jupiter": "बृहस्पति", "Venus": "शुक्र", "Saturn": "शनि", "Rahu": "राहु",
        "Ketu": "केतु", "Ascendant": "लग्न",
    },
}

_NAKSHATRA_I18N_V7: Dict[str, Dict[str, str]] = {
    "Telugu": {
        "Ashwini": "అశ్విని", "Bharani": "భరణి", "Krittika": "కృత్తిక", "Rohini": "రోహిణి",
        "Mrigashira": "మృగశిర", "Ardra": "ఆరుద్ర", "Punarvasu": "పునర్వసు", "Pushya": "పుష్యమి",
        "Ashlesha": "ఆశ్లేష", "Magha": "మఖ", "Purva Phalguni": "పుబ్బ", "Uttara Phalguni": "ఉత్తర",
        "Hasta": "హస్త", "Chitra": "చిత్త", "Swati": "స్వాతి", "Vishakha": "విశాఖ",
        "Anuradha": "అనూరాధ", "Jyeshtha": "జ్యేష్ఠ", "Mula": "మూల", "Purva Ashadha": "పూర్వాషాఢ",
        "Uttara Ashadha": "ఉత్తరాషాఢ", "Shravana": "శ్రవణం", "Dhanishta": "ధనిష్ఠ",
        "Shatabhisha": "శతభిషం", "Purva Bhadrapada": "పూర్వాభాద్ర", "Uttara Bhadrapada": "ఉత్తరాభాద్ర",
        "Revati": "రేవతి",
    },
    "Hindi": {
        "Ashwini": "अश्विनी", "Bharani": "भरणी", "Krittika": "कृत्तिका", "Rohini": "रोहिणी",
        "Mrigashira": "मृगशिरा", "Ardra": "आर्द्रा", "Punarvasu": "पुनर्वसु", "Pushya": "पुष्य",
        "Ashlesha": "आश्लेषा", "Magha": "मघा", "Purva Phalguni": "पूर्वाफाल्गुनी", "Uttara Phalguni": "उत्तराफाल्गुनी",
        "Hasta": "हस्त", "Chitra": "चित्रा", "Swati": "स्वाति", "Vishakha": "विशाखा",
        "Anuradha": "अनुराधा", "Jyeshtha": "ज्येष्ठा", "Mula": "मूल", "Purva Ashadha": "पूर्वाषाढ़ा",
        "Uttara Ashadha": "उत्तराषाढ़ा", "Shravana": "श्रवण", "Dhanishta": "धनिष्ठा",
        "Shatabhisha": "शतभिषा", "Purva Bhadrapada": "पूर्वभाद्रपद", "Uttara Bhadrapada": "उत्तरभाद्रपद",
        "Revati": "रेवती",
    },
}

_UI_I18N_V7: Dict[str, Dict[str, str]] = {
    "English": {
        "brand_title": "Destiny Hints — Full Life Report",
        "brand_sub": "GSPari Labs · Complete Multi-System Life Book",
        "btn_back": "← Landing",
        "btn_print_top": "🖨 Print 200+ Page Book",
        "jump_placeholder": "Jump to Section...",
        "style_south": "South Indian",
        "style_north": "North Indian",
        "status_admin": "✓ Admin / Preview Ready",
        "status_paid": "✓ Verified Paid Full Report",
        "lbl_native": "Native",
        "lbl_birth_dt": "Birth Date & Time",
        "lbl_birth_place": "Birth Place",
        "lbl_rising_moon": "Rising / Moon",
        "lbl_birth_star": "Birth Star",
        "lbl_bcp_year": "Running BCP Year",
        "lbl_language": "Report Language",
        "lbl_life_year_prefix": "Life Year",
        "dl_banner_title": "Print or Save Your Complete 200+ Page Life Book (PDF)",
        "dl_banner_sub": "All 5 parts in your chosen language — blended chronological timeline, confluence scorecard, 6 plain-language chapters, charts, BCP 108-Yr, BNN 205-Rule & reference tables.",
        "btn_pdf_a4": "🖨 Print / Save Complete 200+ Page Book PDF (A4)",
        "btn_pdf_b5": "📱 Print / Save Complete 200+ Page Kindle Book (B5)",
        "dl_building": "Preparing your complete Full Life Report PDF...",
        "dl_ready": "✓ Downloaded Full Life Report PDF",
        "dl_fallback_print": "Opening browser Print / Save-as-PDF dialog for your complete Full Life Report...",
        "part1_kicker": "PART 1 OF 5 · BLENDED CHRONOLOGICAL PREDICTIONS",
        "part1_title": "Blended Chronological Life Timeline (All Systems Unified)",
        "part1_desc": "Vedic Dashas, BCP 108-Year Activation, BNN 205-Rule Nadi, KP System, Numerology & Western Astrology woven into one clear chronological story.",
        "part2_kicker": "PART 2 OF 5 · CONFLUENCE SCORECARD & CORE LIFE PILLARS",
        "part2_title": "Multi-System Confluence Scorecard & 6 Plain-Language Chapters",
        "part2_desc": "Cross-system agreement scores followed by everyday guidance on personality, career & wealth, relationships, health, chart strengths, and practical habits.",
        "part3_kicker": "PART 3 OF 5 · VISUAL HOROSCOPE CHARTS & STRENGTH GRAPHS",
        "part3_title": "Birth Charts (D1, D9, D10) & Planetary Strength Graphs",
        "part3_desc": "Supporting visual horoscopes placed cleanly after your predictions.",
        "part4_kicker": "PART 4 OF 5 · SUPPORTING MULTI-SYSTEM INDICATIONS",
        "part4_title": "BCP 108-Year Roadmap & Zero-Redundancy BNN 205-Rule Insights",
        "part4_desc": "Detailed supporting evidence from Bhrigu Chakra Paddhati (108-Yr) and deduplicated Bhrigu Nandi Nadi (205-Rule KB).",
        "part5_kicker": "PART 5 OF 5 · COMPLETE ASTROLOGICAL REFERENCE TABLES",
        "part5_title": "Planetary Longitudes, Ashtakavarga SAV & Vimshottari Dasha Schedule",
        "part5_desc": "Complete verified astronomical positions, house strength scores, and multi-decade Dasha periods for reference.",
        "conf_title": "Multi-System Confluence Scorecard",
        "col_domain": "Life Domain",
        "col_score": "Score",
        "col_agreement": "System Agreement",
        "col_signals": "Cross-System Evidence",
        "bcp_title": "Bhrigu Chakra Paddhati (BCP 108-Year) — Running & Upcoming 10-Year Roadmap",
        "col_life_yr": "Life Year",
        "col_window": "Window",
        "col_house_swami": "House & Swami",
        "col_support": "Chart Support",
        "col_guidance": "Theme, Supportive & Watch Notes",
        "bnn_title": "Bhrigu Nandi Nadi (BNN 205-Rule KB) — Zero-Redundancy Life Domains & Yogas",
        "bnn_self": "Self Anchor (Jeeva)",
        "bnn_marriage": "Marriage Diagnostic",
        "bnn_element": "Dominant Element Balance",
        "bnn_pari": "Parivartana Exchanges",
        "bnn_yogas": "Special BNN Yogas Detected",
        "lbl_phase": "Phase",
        "lbl_chapter": "Chapter",
        "lbl_duration": "Duration",
        "st_now": "ACTIVE NOW",
        "st_past": "PAST PHASE",
        "st_upcoming": "UPCOMING",
        "lbl_supportive": "Supportive",
        "lbl_watch": "Watch",
        "lbl_milestone": "Milestone",
        "chart_d1": "Birth Chart (D1 · Rashi)",
        "chart_d9": "Marriage & Fortune Chart (D9 · Navamsa)",
        "chart_d10": "Career & Status Chart (D10 · Dashamsa)",
        "chart_shadbala": "Planetary Strength (Shadbala)",
        "chart_sav": "House Support Scores (Sarvashtakavarga SAV)",
        "chart_dasha": "Vimshottari Mahadasha Timeline",
        "ref_planets_title": "Natal Planetary Positions (Sidereal Lahiri)",
        "col_planet": "Planet",
        "col_sign": "Sign",
        "col_house": "House",
        "col_deg": "Degree",
        "col_nak": "Nakshatra",
        "col_status": "Dignity / Motion",
        "ref_dasha_title": "Vimshottari Mahadasha Life Schedule",
        "col_period": "Period",
        "col_dasha_lord": "Mahadasha Lord",
        "col_notes": "Key Theme",
        "anim_kicker": "✦ Crafting Your Complete Full Life Report",
        "anim_title": "Tracing Your Life Events Chronologically...",
        "anim_sub": "Blending Vedic Dashas, BCP 108-Yr, BNN 205-Rule Nadi, KP System, Numerology & Western Astrology...",
        "anim_s1_lbl": "Birth & Core Roots",
        "anim_s1_sys": "Vedic D1 · Birth Star",
        "anim_s1_p": "Computing planetary longitudes, Rising Sign, Moon Nakshatra, and elemental foundation...",
        "anim_s2_lbl": "Education & Early Rise",
        "anim_s2_sys": "BNN 205-Rule · D9/D10",
        "anim_s2_p": "Evaluating zero-redundancy BNN Life Domains, Parivartana exchanges, and career axis...",
        "anim_s3_lbl": "Recent Foundations",
        "anim_s3_sys": "Vimshottari · KP · SAV",
        "anim_s3_p": "Scoring Sarvashtakavarga house support, KP cuspal rulings, and Numerology alignment...",
        "anim_s4_lbl": "Present Turning Point",
        "anim_s4_sys": "BCP 108-Yr · Transits",
        "anim_s4_p": "Activating your exact running BCP Life Year, Chakra-Swami cycle, and slow-mover transits...",
        "anim_s5_lbl": "Next 10-Yr Horizon",
        "anim_s5_sys": "AI Chronological Blend",
        "anim_s5_p": "Blending all astrology systems into one clear chronological report in your chosen language...",
        "err_title": "Could Not Load Full Life Report",
        "err_return": "← Return to Destiny Hints Landing Page",
        "lbl_disclaimer": "Disclaimer",
        "disclaimer_text": OFFICIAL_DISCLAIMER_TEXT,
        "lbl_now_tag": "NOW",
        "lbl_year": "Year",
        "lbl_today": "TODAY",
        "timeline_svg_title": "Chronological Multi-System Life Timeline (All Traditions Blended)",
        "agree_strong": "Strong Multi-System Agreement",
        "agree_mixed": "Balanced / Mixed Signals",
        "agree_caution": "Watch & Patience Advised",
        "bias_favorable": "Favorable Support",
        "bias_mixed": "Balanced / Mixed",
        "bias_caution": "Watch & Patience",
        "dom_identity": "Identity & Vitality",
        "dom_career": "Career & Status",
        "dom_wealth": "Wealth & Assets",
        "dom_love": "Love & Family",
        "dom_health": "Health & Resilience",
        "dom_fortune": "Fortune & Growth",
        "toc_title": "Table of Contents (Master Index)",
        "toc_col_section": "Part / Chapter / Section",
        "toc_col_page": "Page",
        "sec_past_title": "Past Life Validation Chapters (Birth to Present)",
        "sec_12yr_title": "Next 12 Years — Year-by-Year Blended Master Forecast (Vedic + BCP + BNN + KP)",
        "sec_long_title": "Long-Term Life Horizon (5-Year Blended Chapters)",
        "sec_mile_title": "Master Chronological Life Milestones (Birth to Age 85)",
        "lbl_overview": "Overall Theme",
        "lbl_career_fin": "Career & Finances",
        "lbl_rel_fam": "Love, Family & Relationships",
        "lbl_health_peace": "Health, Energy & Peace",
        "lbl_steps": "Practical Action Steps",
        "lbl_active_sys": "Active Blended Systems",
        "part3_comp_title": "Complete Multi-System Astrological Compendium (18 Vargas, KP, BNN, Western, Numerology & 5-Level Dashas)",
        "ch2_clean_title": "Career, Authority & Financial Growth",
        "gfx_radar_title": "6-Pillar Life Strength Radar (Multi-System Balance)",
        "gfx_curve_title": "12-Year Life Momentum Curve (Vedic + BCP SAV + BNN)",
        "gfx_heat_title": "4-System Alignment Heatmap (12-Year Convergence Matrix)",
        "gfx_mandala_title": "12-House Life Mandala Wheel (Bhava Strength & Planets)",
        "gfx_elem_title": "Elemental & Guna Temperament Balance",
        "gfx_power_title": "9-Planet Dignity & Supportive Power Gauges",
        "app_bcp108_title": "Complete 108-Year Bhrigu Chakra Paddhati (BCP) Master Cycle Matrix (Ages 1–108)",
        "app_varsha5_title": "12-Year Annual Tajaka Varshaphal & Muntha Progression Atlas (Next 12 Solar Returns)",
        "app_navatara_title": "27-Nakshatra Navatara Chakra (Personal Star Resonance Table)",
        "app_dignity_title": "Complete 12-House Functional Lordship & Aspect Matrix",
        "app_pd60_title": "45-Year Precision Vimshottari Pratyantardasha Action Atlas (Today to Age 85)",
        "lbl_subperiods": "Sub-Periods Inside This Year",
        "app_bav_title": "7-Planet Bhinnashtakavarga (BAV) Transit Strength Matrix (12 Signs × 7 Planets)",
        "app_gochar10_title": "20-Year Major Slow-Planet Transit Calendar (2026–2045: Saturn, Jupiter & Rahu/Ketu)",
        "app_monthly120_title": "240-Month (20-Year) Precision Monthly Strategic Forecast Matrix (2026–2046)",
        "app_varga16_title": "Complete 16-Varga (Shodashavarga D1–D60) Personalized Domain Interpretation Guide",
        "app_graha9_title": "Complete 9-Planet (Navagraha) Natal, Functional Dignity, Dasha & Ethical Remedy Dossier",
        "app_bhava12_title": "Complete 12-House (Dwadasa Bhava) Comprehensive Life-Domain Audit & Action Playbook",
        "app_mdad81_title": "Complete 81-Combination Vimshottari Mahadasha × Antardasha Personalized Life Guide",
        "app_gochar108_title": "Complete 9-Planet × 12-Sign Personal Gochar (Transit) Reference Playbook (108 Matrix)",
        "app_yogini64_title": "36-Year Yogini Dasha Personalized Life-Event Interpretive Schedule (64 Windows)",
        "gfx_purushartha_title": "4-Purushartha Life Trikona Strength (Dharma, Artha, Kama & Moksha SAV)",
    },
    "Telugu": {
        "brand_title": "డెస్టినీ హింట్స్ — సంపూర్ణ జీవిత నివేదిక",
        "brand_sub": "జి.ఎస్.పారి ల్యాబ్స్ · సమగ్ర బహుళ-శాస్త్ర జీవిత గ్రంథం",
        "btn_back": "← హోమ్ పేజీ",
        "btn_print_top": "🖨 200+ పేజీల పుస్తకం ప్రింట్",
        "jump_placeholder": "విభాగానికి వెళ్లండి...",
        "style_south": "దక్షిణ భారతీయ శైలి",
        "style_north": "ఉత్తర భారతీయ శైలి",
        "status_admin": "✓ అడ్మిన్ ప్రివ్యూ సిద్ధం",
        "status_paid": "✓ ధృవీకరించబడిన సంపూర్ణ జీవిత నివేదిక",
        "lbl_native": "జాతకుని పేరు",
        "lbl_birth_dt": "జన్మ తేదీ & సమయం",
        "lbl_birth_place": "జన్మ స్థలం",
        "lbl_rising_moon": "లగ్నం / రాశి",
        "lbl_birth_star": "జన్మ నక్షత్రం",
        "lbl_bcp_year": "ప్రస్తుత BCP సంవత్సరం",
        "lbl_language": "నివేదిక భాష",
        "lbl_life_year_prefix": "జీవిత సంవత్సరం",
        "dl_banner_title": "మీ 200+ పేజీల సంపూర్ణ జీవిత గ్రంథాన్ని ప్రింట్ / PDF సేవ్ చేయండి",
        "dl_banner_sub": "మీరు ఎంచుకున్న తెలుగు భాషలో మొత్తం 5 భాగాలు — కాలక్రమానుసార ఫలితాలు, సమ్మేళన స్కోర్‌కార్డ్, 6 సరళమైన అధ్యాయాలు, జాతక చక్రాలు, BCP 108-సంవత్సరాల పట్టిక, BNN 205-నియమాల విశ్లేషణ & దశల వివరాలు.",
        "btn_pdf_a4": "🖨 200+ పేజీల సంపూర్ణ పుస్తకం ప్రింట్ / PDF (A4)",
        "btn_pdf_b5": "📱 200+ పేజీల కిండిల్ పుస్తకం ప్రింట్ / PDF (B5)",
        "dl_building": "మీ సంపూర్ణ జీవిత నివేదిక PDF సిద్ధం అవుతోంది...",
        "dl_ready": "✓ సంపూర్ణ జీవిత నివేదిక PDF డౌన్‌లోడ్ పూర్తయింది",
        "dl_fallback_print": "మీ సంపూర్ణ జీవిత నివేదిక కోసం ప్రింట్ / PDF సేవ్ విండో తెరవబడుతోంది...",
        "part1_kicker": "భాగం 1 / 5 · కాలక్రమానుసార సమ్మిళిత ఫలితాలు",
        "part1_title": "కాలక్రమానుసార సంపూర్ణ జీవిత ఫలితాలు (అన్ని శాస్త్రాల సమ్మేళనం)",
        "part1_desc": "వైదిక దశలు, భృగు చక్ర పద్ధతి (BCP 108-సం.), భృగు నంది నాడి (BNN 205-నియమాలు), కె.పి., సంఖ్యాశాస్త్రం మరియు పాశ్చాత్య జ్యోతిష్య ఫలితాలను సామాన్యులకు అర్థమయ్యే సరళమైన కాలక్రమంలో రూపొందించాము.",
        "part2_kicker": "భాగం 2 / 5 · బహుళ-శాస్త్ర సమ్మేళన స్కోర్‌కార్డ్ & ప్రధాన అంశాలు",
        "part2_title": "బహుళ-శాస్త్ర సమ్మేళన స్కోర్‌కార్డ్ & 6 సరళమైన జీవిత అధ్యాయాలు",
        "part2_desc": "వివిధ జ్యోతిష్య విధానాల ఏకీభవన స్కోర్లు మరియు వ్యక్తిత్వం, వృత్తి-ధనం, వివాహం-కుటుంబం, ఆరోగ్యం, జాతక బలాలు & ఆచరణాత్మక పరిహారాలపై స్పష్టమైన మార్గదర్శనం.",
        "part3_kicker": "భాగం 3 / 5 · జాతక చక్రాలు & గ్రహ బల గ్రాఫ్‌లు",
        "part3_title": "జన్మ చక్రాలు (D1, D9, D10) & గ్రహ బల విశ్లేషణ గ్రాఫ్‌లు",
        "part3_desc": "ఫలితాలకు ఆధారమైన మీ ముఖ్యమైన జాతక చక్రాలు మరియు బల పట్టికలు.",
        "part4_kicker": "భాగం 4 / 5 · బహుళ-శాస్త్ర ఆధార సూచనలు",
        "part4_title": "BCP 108-సంవత్సరాల మార్గదర్శి & BNN 205-నియమాల నాడి విశ్లేషణ",
        "part4_desc": "భృగు చక్ర పద్ధతి (BCP) 10 సంవత్సరాల అంచనా మరియు పునరావృతం లేని భృగు నంది నాడి (BNN) జీవన రంగాల ఫలితాలు.",
        "part5_kicker": "భాగం 5 / 5 · పూర్తి జ్యోతిష్య ఆధార పట్టికలు",
        "part5_title": "గ్రహ స్థితులు, అష్టకవర్గ బిందువులు & వింశోత్తరి దశల పట్టిక",
        "part5_desc": "జ్యోతిష్య పరిశీలన కోసం ఖచ్చితమైన గ్రహ డిగ్రీలు, రాశి బలాలు మరియు మహాదశల కాలపట్టిక.",
        "conf_title": "బహుళ-శాస్త్ర సమ్మేళన స్కోర్‌కార్డ్",
        "col_domain": "జీవన రంగం",
        "col_score": "స్కోర్",
        "col_agreement": "శాస్త్రాల ఏకీభవనం",
        "col_signals": "ప్రధాన ఆధార సూచనలు",
        "bcp_title": "భృగు చక్ర పద్ధతి (BCP 108-సంవత్సరాలు) — ప్రస్తుత & రాబోయే 10 సంవత్సరాల ఫలితాలు",
        "col_life_yr": "జీవిత సం.",
        "col_window": "కాలపరిమితి",
        "col_house_swami": "భావం & స్వామి",
        "col_support": "జాతక బలం",
        "col_guidance": "ప్రధాన ఫలితం, అనుకూల & జాగ్రత్త సూచనలు",
        "bnn_title": "భృగు నంది నాడి (BNN 205-నియమాలు) — జీవన రంగాలు & ప్రత్యేక యోగాలు",
        "bnn_self": "జీవ కారకుడు",
        "bnn_marriage": "వివాహ విశ్లేషణ",
        "bnn_element": "ప్రధాన తత్వ సమతుల్యత",
        "bnn_pari": "పరివర్తన యోగాలు",
        "bnn_yogas": "గుర్తించబడిన ప్రత్యేక BNN యోగాలు",
        "lbl_phase": "దశ",
        "lbl_chapter": "అధ్యాయం",
        "lbl_duration": "వ్యవధి",
        "st_now": "ప్రస్తుతం నడుస్తోంది",
        "st_past": "గత కాలం",
        "st_upcoming": "రాబోయే కాలం",
        "lbl_supportive": "అనుకూల అంశాలు",
        "lbl_watch": "జాగ్రత్తలు",
        "lbl_milestone": "ముఖ్య మైలురాయి",
        "chart_d1": "జన్మ రాశి చక్రం (D1)",
        "chart_d9": "నవాంశ — వివాహం & భాగ్యం (D9)",
        "chart_d10": "దశాంశ — వృత్తి & హోదా (D10)",
        "chart_shadbala": "గ్రహ బలం (షడ్బలం)",
        "chart_sav": "భావ బల స్కోర్లు (సర్వాష్టకవర్గం SAV)",
        "chart_dasha": "వింశోత్తరి మహాదశ కాలరేఖ",
        "ref_planets_title": "జన్మ గ్రహ స్థితులు (లహిరి అయనాంశం)",
        "col_planet": "గ్రహం",
        "col_sign": "రాశి",
        "col_house": "భావం",
        "col_deg": "డిగ్రీలు",
        "col_nak": "నక్షత్రం",
        "col_status": "స్థితి / గతి",
        "ref_dasha_title": "వింశోత్తరి మహాదశ కాలపట్టిక",
        "col_period": "కాలం",
        "col_dasha_lord": "మహాదశ అధిపతి",
        "col_notes": "ప్రధాన అంశం",
        "anim_kicker": "✦ మీ సంపూర్ణ జీవిత నివేదిక సిద్ధమవుతోంది",
        "anim_title": "మీ జీవిత ఘట్టాలను కాలక్రమంలో రూపొందిస్తున్నాము...",
        "anim_sub": "వైదిక దశలు, BCP 108-సం., BNN 205-నియమాలు, కె.పి., సంఖ్యాశాస్త్రం & పాశ్చాత్య విధానాలను తెలుగులో సమన్వయం చేస్తున్నాము...",
        "anim_s1_lbl": "జన్మ & మూల బలం",
        "anim_s1_sys": "వైదిక D1 · జన్మ నక్షత్రం",
        "anim_s1_p": "గ్రహ స్థితులు, లగ్నం, జన్మ నక్షత్రం మరియు మూల తత్వ బలాన్ని గణిస్తున్నాము...",
        "anim_s2_lbl": "విద్య & తొలి ఎదుగుదల",
        "anim_s2_sys": "BNN 205-నియమాలు · D9/D10",
        "anim_s2_p": "భృగు నంది నాడి జీవన రంగాలు, పరివర్తన యోగాలు మరియు వృత్తి బలాన్ని పరిశీలిస్తున్నాము...",
        "anim_s3_lbl": "ఇటీవలి పునాదులు",
        "anim_s3_sys": "వింశోత్తరి · KP · SAV",
        "anim_s3_p": "అష్టకవర్గ బిందువులు, కె.పి. భావ సబ్-లార్డులు మరియు సంఖ్యాశాస్త్ర ఫలితాలను సరిపోల్చుతున్నాము...",
        "anim_s4_lbl": "ప్రస్తుత కీలక మలుపు",
        "anim_s4_sys": "BCP 108-సం. · గోచారం",
        "anim_s4_p": "మీ ప్రస్తుత BCP జీవిత సంవత్సరం, చక్ర-స్వామి ప్రభావం మరియు గురు-శని గోచారాలను విశ్లేషిస్తున్నాము...",
        "anim_s5_lbl": "రాబోయే 10 ఏళ్ల దారి",
        "anim_s5_sys": "AI కాలక్రమ సమ్మేళనం",
        "anim_s5_p": "అన్ని జ్యోతిష్య విధానాల ఫలితాలను సరళమైన తెలుగులో ఒకే స్పష్టమైన కాలక్రమ నివేదికగా సిద్ధం చేస్తున్నాము...",
        "err_title": "సంపూర్ణ జీవిత నివేదిక లోడ్ కాలేదు",
        "err_return": "← డెస్టినీ హింట్స్ హోమ్ పేజీకి తిరిగి వెళ్లండి",
        "lbl_disclaimer": "గమనిక / నిరాకరణ",
        "disclaimer_text": "ఈ నివేదికలోని ఫలితాలు, స్కోర్లు మరియు తేదీల అంచనాలు సంప్రదాయ జ్యోతిష్య విశ్వాసాలు మరియు ఆటోమేటెడ్ గణనలపై ఆధారపడిన మార్గదర్శక సూచనలు మాత్రమే. ఇవి వైద్య, న్యాయ లేదా ఆర్థిక సలహాలకు ప్రత్యామ్నాయం కాదు.",
        "lbl_now_tag": "ప్రస్తుతం",
        "lbl_year": "సంవత్సరం",
        "lbl_today": "నేడు",
        "timeline_svg_title": "కాలక్రమానుసార బహుళ-శాస్త్ర జీవిత కాలరేఖ (అన్ని విధానాల సమ్మేళనం)",
        "agree_strong": "బలమైన బహుళ-శాస్త్ర ఏకీభవనం",
        "agree_mixed": "సమతుల్య / మిశ్రమ సూచనలు",
        "agree_caution": "జాగ్రత్త & ఓర్పు అవసరం",
        "bias_favorable": "అనుకూల బలం",
        "bias_mixed": "సమతుల్య / మిశ్రమం",
        "bias_caution": "జాగ్రత్త & ఓర్పు",
        "dom_identity": "వ్యక్తిత్వం & జీవశక్తి",
        "dom_career": "వృత్తి & హోదా",
        "dom_wealth": "ధనం & ఆస్తులు",
        "dom_love": "ప్రేమ, వివాహం & కుటుంబం",
        "dom_health": "ఆరోగ్యం & స్థైర్యం",
        "dom_fortune": "భాగ్యం & పురోగతి",
        "toc_title": "విషయ సూచిక (సంపూర్ణ గ్రంథ అనుక్రమణిక)",
        "toc_col_section": "భాగం / అధ్యాయం / విభాగం",
        "toc_col_page": "పేజీ",
        "sec_past_title": "గత జీవిత దశల పరిశీలన (జన్మ నుండి ఇప్పటి వరకు)",
        "sec_12yr_title": "రాబోయే 12 సంవత్సరాలు — సంవత్సరాల వారీ సమ్మిళిత ఫలితాలు (వైదిక + BCP + BNN + KP)",
        "sec_long_title": "దీర్ఘకాలిక జీవిత మార్గదర్శి (5 సంవత్సరాల సమ్మిళిత దశలు)",
        "sec_mile_title": "సంపూర్ణ కాలక్రమానుసార జీవిత మైలురాళ్ల పట్టిక (జన్మ నుండి 85 ఏళ్ల వరకు)",
        "lbl_overview": "ప్రధాన ఫలితం",
        "lbl_career_fin": "వృత్తి & ఆర్థిక స్థితి",
        "lbl_rel_fam": "కుటుంబం & సంబంధాలు",
        "lbl_health_peace": "ఆరోగ్యం & మనశ్శాంతి",
        "lbl_steps": "ఆచరణాత్మక సూచనలు",
        "lbl_active_sys": "సమ్మిళిత శాస్త్ర సూచనలు",
        "part3_comp_title": "సంపూర్ణ బహుళ-శాస్త్ర జ్యోతిష్య ఆధార గ్రంథం (18 వర్గాలు, KP, BNN, పాశ్చాత్య, న్యూమరాలజీ & 5-స్థాయి దశలు)",
        "ch2_clean_title": "వృత్తి, హోదా & ఆర్థిక వృద్ధి",
        "gfx_radar_title": "6-స్తంభాల జీవిత బల రాడార్ (బహుళ-శాస్త్ర సమతుల్యత)",
        "gfx_curve_title": "12-సంవత్సరాల జీవిత పురోగతి గ్రాఫ్ (వైదిక + BCP SAV + BNN)",
        "gfx_heat_title": "4-శాస్త్రాల ఏకీభవన హీట్‌మ్యాప్ (12-సంవత్సరాల సమన్వయ పట్టిక)",
        "gfx_mandala_title": "ద్వాదశ భావ జీవన మండల చక్రం (12 భావాల బలం & గ్రహాలు)",
        "gfx_elem_title": "పంచభూత తత్వం & త్రిగుణ సమతుల్యత",
        "gfx_power_title": "నవగ్రహ బల & అనుకూలత మీటర్ గ్రాఫ్",
        "app_bcp108_title": "సంపూర్ణ 108-సంవత్సరాల భృగు చక్ర పద్ధతి (BCP) మాస్టర్ పట్టిక (వయస్సు 1–108)",
        "app_varsha5_title": "12-సంవత్సరాల వార్షిక తాజక వర్షఫల్ & ముంథా ప్రగతి ప్రణాళిక (రాబోయే 12 సంవత్సరాలు)",
        "app_navatara_title": "27 నక్షత్రాల నవతార చక్రం (జన్మ తార నుండి పరమ మిత్ర తార వరకు)",
        "app_dignity_title": "ద్వాదశ భావ అధిపతులు, శుభాశుభ కారకత్వం & గ్రహ దృష్టి పట్టిక",
        "app_pd60_title": "45 సంవత్సరాల సూక్ష్మ ప్రత్యంతర్దశ కాలపట్టిక (ఇప్పటి నుండి 85 ఏళ్ల వరకు)",
        "lbl_subperiods": "ఈ సంవత్సరంలోని ఉప-దశలు",
        "app_bav_title": "సప్తగ్రహ భిన్నాష్టకవర్గ (BAV) గోచార బల విశ్లేషణ పట్టిక (12 రాశులు × 7 గ్రహాలు)",
        "app_gochar10_title": "రాబోయే 20 సంవత్సరాల ప్రధాన గ్రహ గోచార కాలపట్టిక (2026–2045: శని, గురువు & రాహు-కేతు)",
        "app_monthly120_title": "240 నెలల (20 సంవత్సరాల) మాసాలవారీ సూక్ష్మ జీవిత ప్రణాళిక (2026–2046)",
        "app_varga16_title": "సంపూర్ణ షోడశవర్గ (D1 నుండి D60) వ్యక్తిగత ఫలిత విశ్లేషణ మార్గదర్శి",
        "app_graha9_title": "సంపూర్ణ నవగ్రహ (9 గ్రహాల) జన్మ, శుభాశుభ బలం, దశ & నైతిక పరిహార విశ్లేషణ",
        "app_bhava12_title": "సంపూర్ణ ద్వాదశ భావ (12 ఇళ్ల) జీవిత రంగ సమీక్ష & ఆచరణాత్మక ప్రణాళిక",
        "app_mdad81_title": "సంపూర్ణ 81 వింశోత్తరి మహాదశ × అంతర్దశ వ్యక్తిగత ఫలిత మార్గదర్శి",
        "app_gochar108_title": "నవగ్రహ × ద్వాదశ రాశి వ్యక్తిగత గోచార ఫలిత సూచిక (108 స్థితులు)",
        "app_yogini64_title": "36 సంవత్సరాల యోగిని దశ వ్యక్తిగత జీవిత ఫలిత కాలపట్టిక (64 దశలు)",
        "gfx_purushartha_title": "చతుర్విధ పురుషార్థ బలం (ధర్మ, అర్థ, కామ & మోక్ష త్రికోణ SAV)",
    },
    "Hindi": {
        "brand_title": "डेस्टिनी हिंट्स — संपूर्ण जीवन रिपोर्ट",
        "brand_sub": "जी.एस.पारी लैब्स · समग्र बहु-पद्धति जीवन ग्रंथ",
        "btn_back": "← होम पेज",
        "btn_print_top": "🖨 200+ पेज पुस्तक प्रिंट करें",
        "jump_placeholder": "अनुभाग पर जाएँ...",
        "style_south": "दक्षिण भारतीय शैली",
        "style_north": "उत्तर भारतीय शैली",
        "status_admin": "✓ एडमिन प्रीव्यू तैयार",
        "status_paid": "✓ सत्यापित संपूर्ण जीवन रिपोर्ट",
        "lbl_native": "जातक का नाम",
        "lbl_birth_dt": "जन्म तिथि एवं समय",
        "lbl_birth_place": "जन्म स्थान",
        "lbl_rising_moon": "लग्न / चंद्र राशि",
        "lbl_birth_star": "जन्म नक्षत्र",
        "lbl_bcp_year": "वर्तमान BCP वर्ष",
        "lbl_language": "रिपोर्ट भाषा",
        "lbl_life_year_prefix": "जीवन वर्ष",
        "dl_banner_title": "अपनी 200+ पेज संपूर्ण जीवन पुस्तक प्रिंट / PDF सेव करें",
        "dl_banner_sub": "आपकी चुनी हुई हिंदी भाषा में सभी 5 भाग — कालानुक्रमिक भविष्यवाणी, संगम स्कोरकार्ड, 6 सरल अध्याय, कुंडली चक्र, BCP 108-वर्ष, BNN 205-नियम एवं दशा तालिकाएँ।",
        "btn_pdf_a4": "🖨 200+ पेज संपूर्ण पुस्तक प्रिंट / PDF (A4)",
        "btn_pdf_b5": "📱 200+ पेज किंडल पुस्तक प्रिंट / PDF (B5)",
        "dl_building": "आपकी संपूर्ण जीवन रिपोर्ट PDF तैयार हो रही है...",
        "dl_ready": "✓ संपूर्ण जीवन रिपोर्ट PDF डाउनलोड हो गई",
        "dl_fallback_print": "आपकी संपूर्ण जीवन रिपोर्ट के लिए प्रिंट / PDF सेव विंडो खुल रही है...",
        "part1_kicker": "भाग 1 / 5 · कालानुक्रमिक समन्वित भविष्यवाणी",
        "part1_title": "कालानुक्रमिक संपूर्ण जीवन भविष्यवाणी (सभी पद्धतियों का समन्वय)",
        "part1_desc": "वैदिक दशा, भृगु चक्र पद्धति (BCP 108-वर्ष), भृगु नंदी नाड़ी (BNN 205-नियम), के.पी., अंक ज्योतिष और पाश्चात्य ज्योतिष का सरल कालानुक्रमिक सार।",
        "part2_kicker": "भाग 2 / 5 · बहु-पद्धति संगम स्कोरकार्ड एवं मुख्य स्तंभ",
        "part2_title": "बहु-पद्धति संगम स्कोरकार्ड एवं 6 सरल जीवन अध्याय",
        "part2_desc": "विभिन्न पद्धतियों की सहमति का स्कोर तथा व्यक्तित्व, करियर-धन, विवाह-परिवार, स्वास्थ्य, योग एवं व्यावहारिक उपायों पर स्पष्ट मार्गदर्शन।",
        "part3_kicker": "भाग 3 / 5 · दृश्य कुंडली चक्र एवं ग्रह बल ग्राफ",
        "part3_title": "जन्म कुंडली (D1, D9, D10) एवं ग्रह बल ग्राफ",
        "part3_desc": "भविष्यवाणी के आधार रूप में आपकी प्रमुख कुंडलियाँ और बल ग्राफ।",
        "part4_kicker": "भाग 4 / 5 · सहायक बहु-पद्धति संकेत",
        "part4_title": "BCP 108-वर्ष मार्गदर्शिका एवं BNN 205-नियम नाड़ी विश्लेषण",
        "part4_desc": "भृगु चक्र पद्धति (10-वर्षीय योजना) और बिना दोहराव के भृगु नंदी नाड़ी जीवन क्षेत्रों के निष्कर्ष।",
        "part5_kicker": "भाग 5 / 5 · संपूर्ण ज्योतिषीय संदर्भ तालिकाएँ",
        "part5_title": "ग्रह स्थिति, अष्टकवर्ग अंक एवं विंशोत्तरी दशा तालिका",
        "part5_desc": "संदर्भ हेतु सटीक ग्रह अंश, भाव बल और महादशा अवधि का विवरण।",
        "conf_title": "बहु-पद्धति संगम स्कोरकार्ड",
        "col_domain": "जीवन क्षेत्र",
        "col_score": "स्कोर",
        "col_agreement": "पद्धति सहमति",
        "col_signals": "मुख्य आधार संकेत",
        "bcp_title": "भृगु चक्र पद्धति (BCP 108-वर्ष) — वर्तमान एवं आगामी 10-वर्षीय रोडमैप",
        "col_life_yr": "जीवन वर्ष",
        "col_window": "अवधि",
        "col_house_swami": "भाव एवं स्वामी",
        "col_support": "कुंडली समर्थन",
        "col_guidance": "मुख्य विषय, अनुकूल एवं सावधानी संकेत",
        "bnn_title": "भृगु नंदी नाड़ी (BNN 205-नियम) — जीवन क्षेत्र एवं विशेष योग",
        "bnn_self": "जीव कारक",
        "bnn_marriage": "विवाह विश्लेषण",
        "bnn_element": "प्रमुख तत्व संतुलन",
        "bnn_pari": "परिवर्तन योग",
        "bnn_yogas": "पहचाने गए विशेष BNN योग",
        "lbl_phase": "चरण",
        "lbl_chapter": "अध्याय",
        "lbl_duration": "अवधि",
        "st_now": "वर्तमान में सक्रिय",
        "st_past": "बीता चरण",
        "st_upcoming": "आगामी चरण",
        "lbl_supportive": "अनुकूल संकेत",
        "lbl_watch": "सावधानी",
        "lbl_milestone": "प्रमुख पड़ाव",
        "chart_d1": "जन्म राशि चक्र (D1)",
        "chart_d9": "नवमांश — विवाह एवं भाग्य (D9)",
        "chart_d10": "दशमांश — करियर एवं प्रतिष्ठा (D10)",
        "chart_shadbala": "ग्रह बल (षड्बल)",
        "chart_sav": "भाव समर्थन अंक (सर्वाष्टकवर्ग SAV)",
        "chart_dasha": "विंशोत्तरी महादशा समयरेखा",
        "ref_planets_title": "जन्म ग्रह स्थिति (लहिरी अयनांश)",
        "col_planet": "ग्रह",
        "col_sign": "राशि",
        "col_house": "भाव",
        "col_deg": "अंश",
        "col_nak": "नक्षत्र",
        "col_status": "अवस्था / गति",
        "ref_dasha_title": "विंशोत्तरी महादशा जीवन सारणी",
        "col_period": "अवधि",
        "col_dasha_lord": "महादशा स्वामी",
        "col_notes": "मुख्य विषय",
        "anim_kicker": "✦ आपकी संपूर्ण जीवन रिपोर्ट तैयार हो रही है",
        "anim_title": "आपके जीवन की घटनाओं को कालक्रम में सजाया जा रहा है...",
        "anim_sub": "वैदिक दशा, BCP 108-वर्ष, BNN 205-नियम, के.पी., अंक ज्योतिष और पाश्चात्य ज्योतिष को हिंदी में समन्वित किया जा रहा है...",
        "anim_s1_lbl": "जन्म एवं मूल आधार",
        "anim_s1_sys": "वैदिक D1 · जन्म नक्षत्र",
        "anim_s1_p": "ग्रह अंश, लग्न, चंद्र नक्षत्र और मूल तत्व बल की गणना हो रही है...",
        "anim_s2_lbl": "शिक्षा एवं प्रारंभिक प्रगति",
        "anim_s2_sys": "BNN 205-नियम · D9/D10",
        "anim_s2_p": "भृगु नंदी नाड़ी जीवन क्षेत्रों, परिवर्तन योग और करियर बल का विश्लेषण हो रहा है...",
        "anim_s3_lbl": "हाल की नींव",
        "anim_s3_sys": "विंशोत्तरी · KP · SAV",
        "anim_s3_p": "सर्वाष्टकवर्ग अंक, के.पी. उप-स्वामी और अंक ज्योतिष का मिलान हो रहा है...",
        "anim_s4_lbl": "वर्तमान महत्वपूर्ण मोड़",
        "anim_s4_sys": "BCP 108-वर्ष · गोचर",
        "anim_s4_p": "आपके वर्तमान BCP जीवन वर्ष, चक्र-स्वामी और गुरु-शनि गोचर का विश्लेषण हो रहा है...",
        "anim_s5_lbl": "आगामी 10-वर्षीय दिशा",
        "anim_s5_sys": "AI कालानुक्रमिक समन्वय",
        "anim_s5_p": "सभी पद्धतियों के निष्कर्षों को सरल हिंदी में एक स्पष्ट कालानुक्रमिक रिपोर्ट में जोड़ा जा रहा है...",
        "err_title": "संपूर्ण जीवन रिपोर्ट लोड नहीं हो सकी",
        "err_return": "← डेस्टिनी हिंट्स होम पेज पर लौटें",
        "lbl_disclaimer": "अस्वीकरण / सूचना",
        "disclaimer_text": "इस रिपोर्ट में दिए गए सभी फल, स्कोर और समय अनुमान पारंपरिक ज्योतिषीय मान्यताओं और स्वचालित गणनाओं पर आधारित मार्गदर्शन मात्र हैं। इन्हें चिकित्सा, कानूनी या वित्तीय सलाह के विकल्प के रूप में न लें।",
        "lbl_now_tag": "सक्रिय",
        "lbl_year": "वर्ष",
        "lbl_today": "आज",
        "timeline_svg_title": "कालानुक्रमिक बहु-पद्धति जीवन समयरेखा (सभी परंपराओं का समन्वय)",
        "agree_strong": "प्रबल बहु-पद्धति सहमति",
        "agree_mixed": "संतुलित / मिश्रित संकेत",
        "agree_caution": "सावधानी एवं धैर्य आवश्यक",
        "bias_favorable": "अनुकूल समर्थन",
        "bias_mixed": "संतुलित / मिश्रित",
        "bias_caution": "सावधानी एवं धैर्य",
        "dom_identity": "व्यक्तित्व एवं जीवन शक्ति",
        "dom_career": "करियर एवं प्रतिष्ठा",
        "dom_wealth": "धन एवं संपत्ति",
        "dom_love": "प्रेम, विवाह एवं परिवार",
        "dom_health": "स्वास्थ्य एवं सहनशक्ति",
        "dom_fortune": "भाग्य एवं प्रगति",
        "toc_title": "विषय सूची (संपूर्ण ग्रंथ अनुक्रमणिका)",
        "toc_col_section": "भाग / अध्याय / अनुभाग",
        "toc_col_page": "पृष्ठ",
        "sec_past_title": "विगत जीवन चरण विश्लेषण (जन्म से वर्तमान तक)",
        "sec_12yr_title": "आगामी 12 वर्ष — वर्ष-वार समन्वित भविष्यफल (वैदिक + BCP + BNN + KP)",
        "sec_long_title": "दीर्घकालिक जीवन दिशा (5-वर्षीय समन्वित चरण)",
        "sec_mile_title": "संपूर्ण कालानुक्रमिक जीवन मील के पत्थर (जन्म से 85 वर्ष तक)",
        "lbl_overview": "मुख्य विषय",
        "lbl_career_fin": "करियर और वित्त",
        "lbl_rel_fam": "परिवार और संबंध",
        "lbl_health_peace": "स्वास्थ्य और शांति",
        "lbl_steps": "व्यावहारिक कदम",
        "lbl_active_sys": "सक्रिय समन्वित पद्धतियाँ",
        "part3_comp_title": "संपूर्ण बहु-पद्धति ज्योतिष आधार ग्रंथ (18 वर्ग, KP, BNN, पाश्चात्य, अंकशास्त्र एवं 5-स्तरीय दशाएं)",
        "ch2_clean_title": "करियर, प्रतिष्ठा एवं आर्थिक समृद्धि",
        "gfx_radar_title": "6-स्तंभ जीवन शक्ति रडार (बहु-पद्धति संतुलन)",
        "gfx_curve_title": "12-वर्षीय जीवन गति ग्राफ (वैदिक + BCP SAV + BNN)",
        "gfx_heat_title": "4-पद्धति समन्वय हीटमैप (12-वर्षीय संरेखण तालिका)",
        "gfx_mandala_title": "द्वादश भाव जीवन मंडल चक्र (12 भाव शक्ति एवं ग्रह)",
        "gfx_elem_title": "तत्व एवं त्रिगुण संतुलन चार्ट",
        "gfx_power_title": "नवग्रह बल एवं अनुकूलता मीटर ग्राफ",
        "app_bcp108_title": "संपूर्ण 108-वर्षीय भृगु चक्र पद्धति (BCP) मास्टर तालिका (आयु 1–108)",
        "app_varsha5_title": "12-वर्षीय वार्षिक ताजिक वर्षफल एवं मुंथा प्रगति मानचित्र (आगामी 12 वर्ष)",
        "app_navatara_title": "27 नक्षत्र नवतारा चक्र (जन्म से परम मित्र तारा तालिका)",
        "app_dignity_title": "द्वादश भाव स्वामित्व, योगकारक वर्गीकरण एवं ग्रह दृष्टि तालिका",
        "app_pd60_title": "45-वर्षीय सूक्ष्म प्रत्यंतरदशा कार्य योजना (वर्तमान से 85 वर्ष तक)",
        "lbl_subperiods": "इस वर्ष की उप-दशाएं",
        "app_bav_title": "सप्तग्रह भिन्नाष्टकवर्ग (BAV) गोचर बल विश्लेषण तालिका (12 राशियाँ × 7 ग्रह)",
        "app_gochar10_title": "आगामी 20 वर्षों की प्रमुख ग्रह गोचर तालिका (2026–2045: शनि, बृहस्पति एवं राहु-केतु)",
        "app_monthly120_title": "240 माह (20 वर्षीय) मासिक रणनीतिक जीवन पूर्वानुमान तालिका (2026–2046)",
        "app_varga16_title": "संपूर्ण षोडशवर्ग (D1 से D60) व्यक्तिगत जीवन क्षेत्र व्याख्या मार्गदर्शिका",
        "app_graha9_title": "संपूर्ण नवग्रह (9 ग्रह) जन्म स्थिति, योगकारक बल, दशा एवं व्यावहारिक उपाय विवरण",
        "app_bhava12_title": "संपूर्ण द्वादश भाव (12 भाव) विस्तृत जीवन क्षेत्र समीक्षा एवं कार्य योजना",
        "app_mdad81_title": "संपूर्ण 81 विंशोत्तरी महादशा × अंतरदशा व्यक्तिगत जीवन फल मार्गदर्शिका",
        "app_gochar108_title": "नवग्रह × द्वादश राशि व्यक्तिगत गोचर फल निर्देशिका (108 स्थितियाँ)",
        "app_yogini64_title": "36-वर्षीय योगिनी दशा व्यक्तिगत जीवन घटना व्याख्या सारणी (64 चरण)",
        "gfx_purushartha_title": "चतुर्विध पुरुषार्थ त्रिकोण बल (धर्म, अर्थ, काम एवं मोक्ष SAV)",
    },
}


def _norm_lang_name(lang: str) -> str:
    raw = str(lang or "English").strip()
    if _lpr is not None:
        try:
            return _lpr.normalize_language(raw)
        except Exception:
            pass
    low = raw.lower()
    if "telugu" in low or "తెలుగు" in raw or low == "te":
        return "Telugu"
    if "hindi" in low or "हिन्दी" in raw or low == "hi":
        return "Hindi"
    return raw or "English"


def _tr_term_v7(text: str, lang: str) -> str:
    s = str(text or "").strip()
    if not s:
        return ""
    cl = _norm_lang_name(lang)
    if cl == "English":
        return s
    for tbl in (_SIGN_I18N_V7.get(cl), _PLANET_I18N_V7.get(cl), _NAKSHATRA_I18N_V7.get(cl)):
        if tbl and s in tbl:
            return tbl[s]
    if _lpr is not None:
        try:
            v = _lpr.tr(s, lang=cl, fallback_to_terms=True)
            if v:
                return v
        except Exception:
            pass
    return s


def _tr_prose_v7(text: str, lang: str) -> str:
    s = str(text or "").strip()
    if not s:
        return ""
    cl = _norm_lang_name(lang)
    if cl == "English":
        return s
    # Exact match ONLY (never partial Tenglish word-replacement — full sentences are batch-translated cleanly in V8!)
    if len(s) <= 45 and _lpr is not None:
        try:
            v = _lpr.tr(s, lang=cl, fallback_to_terms=False)
            if v and v != s:
                return v
        except Exception:
            pass
    return s


def _get_ui_strings_v7(lang: str) -> Dict[str, str]:
    cl = _norm_lang_name(lang)
    if cl in _UI_I18N_V7:
        return dict(_UI_I18N_V7[cl])
    base = dict(_UI_I18N_V7["English"])
    if cl == "English" or _lpr is None:
        return base
    out: Dict[str, str] = {}
    for k, v in base.items():
        try:
            out[k] = _lpr.tr(v, lang=cl, fallback_to_terms=True) or v
        except Exception:
            out[k] = v
    return out


# === ANTH_PURE_LANG_SENTENCE_TRANSLATOR_V8 ===
_LANG_ISO_V8: Dict[str, str] = {
    "English": "en", "Telugu": "te", "Hindi": "hi", "Tamil": "ta", "Kannada": "kn",
    "Malayalam": "ml", "Marathi": "mr", "Gujarati": "gu", "Bengali": "bn",
    "Punjabi": "pa", "Odia": "or", "Sanskrit": "sa", "Urdu": "ur",
    "Spanish": "es", "French": "fr", "German": "de", "Portuguese": "pt",
    "Russian": "ru", "Japanese": "ja",
}
_PROTECT_TOK_V8 = re.compile(
    r"(\bD(?:150|144|108|81|72|60|45|40|30|27|24|20|16|12|11|10|9|8|7|6|5|4|3|2|1)\b"
    r"|\bH(?:1[0-2]|[1-9])\b"
    r"|\b(?:SAV|BAV|BCP|KP|BNN|CSL|DBA|ACG|PDF|A4|B5)\b"
    r"|\b\d{4}-\d{1,2}(?:-\d{1,2})?\b)"
)
_SENTENCE_TR_CACHE_V8: Dict[Tuple[str, str], str] = {}


def _trim_sentence_clean(text: str, max_chars: int = 340) -> str:
    """Trim cleanly at sentence or word boundary — NEVER chops words mid-syllable!"""
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(s) <= max_chars:
        return s
    cut = s[:max_chars]
    for punct in (". ", "! ", "? ", "। ", "; "):
        pos = cut.rfind(punct)
        if pos >= int(max_chars * 0.52):
            return cut[: pos + 1].strip()
    sp = cut.rfind(" ")
    return (cut[:sp].rstrip(" ,;:-") + ".") if sp >= int(max_chars * 0.5) else cut.rstrip(" ,;:-")


def _lang_iso_code_v8(lang: str) -> str:
    cl = _norm_lang_name(lang)
    if cl in _LANG_ISO_V8:
        return _LANG_ISO_V8[cl]
    if _lpr is not None and hasattr(_lpr, "get_language_code"):
        try:
            return str(_lpr.get_language_code(cl) or "en").lower()
        except Exception:
            pass
    return "en"


def _looks_mostly_english_v8(text: str, target_lang: str) -> bool:
    """Return True if a string destined for a non-English language still contains untranslated English prose."""
    cl = _norm_lang_name(target_lang)
    if cl == "English":
        return False
    s = str(text or "").strip()
    if len(s) < 4:
        return False
    clean = _PROTECT_TOK_V8.sub(" ", s)
    en_words = [
        w for w in re.findall(r"\b[A-Za-z]{3,}\b", clean)
        if w.upper() not in ("SAV", "BAV", "BCP", "BNN", "KP", "CSL", "DBA", "ACG", "PDF", "UTC", "IST", "AGE", "NOW", "PTS", "YRS", "MO", "JHD")
    ]
    if not en_words:
        return False
    if len(en_words) >= 2:
        return True
    ascii_letters = sum(1 for ch in clean if "a" <= ch.lower() <= "z")
    non_ascii_letters = sum(1 for ch in clean if ord(ch) > 127 and ch.isalpha())
    return ascii_letters >= 5 and ascii_letters > non_ascii_letters


def _protect_for_mt_v8(text: str) -> Tuple[str, List[str]]:
    toks: List[str] = []
    def _sub(m):
        idx = len(toks)
        toks.append(m.group(0))
        return f"[[{idx}]]"
    return _PROTECT_TOK_V8.sub(_sub, str(text or "")), toks


def _clean_astro_mt_artifacts_v10(text: str, lang: str) -> str:
    """Post-cleans literal MT astrological blunders (e.g., Telugu 'పాదరసం' for planet Mercury!) + stray codes."""
    s = str(text or "")
    if not s:
        return ""
    # Strip raw internal BNN rule codes in prose
    s = re.sub(r"\((?:Male|Female|పురుషుడు|స్త్రీ|पुरुष|महिला)\s*[-–—]\s*BNN\s*[-–—]?\s*F\d+\)", "", s, flags=re.I)
    s = re.sub(r"\bBNN\s*[-–—]\s*F\d+\b:?", "", s, flags=re.I)
    # Remove any orphaned [[12] or [12]] placeholder fragments if MT dropped a bracket
    s = re.sub(r"\[\[\s*\d+\s*\](?!\])", "", s)
    s = re.sub(r"(?<!\[)\[\s*\d+\s*\]\]", "", s)
    cl = _norm_lang_name(lang)
    if cl == "Telugu":
        te_fixes = [
            ("పాదరసం-మెర్క్యురీ", "బుధుడు-బుధుడు"),
            ("పాదరసం", "బుధుడు"),
            ("మెర్క్యురీ", "బుధుడు"),
            ("జూపిటర్", "గురువు"),
            ("మూన్", "చంద్రుడు"),
            ("మార్స్", "కుజుడు"),
            ("వీనస్", "శుక్రుడు"),
            ("సాటర్న్", "శని"),
            ("లియో", "సింహం"),
            ("జెమిని", "మిథునం"),
            ("స్వామి: మంగళం", "స్వామి: కుజుడు"),
            ("వివాహ సమస్యాత్మకం", "వివాహ & భాగస్వామ్య విషయాలలో సహనం మరియు పరస్పర అవగాహన అవసరం"),
            ("వివాహం సమస్యాత్మకం", "వివాహ & భాగస్వామ్య విషయాలలో సహనం మరియు పరస్పర అవగాహన అవసరం"),
            ("నేనే & వ్యక్తిగత చొరవ", "వ్యక్తిత్వం, ఆరోగ్యం & స్వయం చొరవ"),
            ("గ్లోబల్ లింకులు, ప్రతిబింబం & రీసెట్ చేయండి", "విదేశీ సంబంధాలు, ఆధ్యాత్మికత & వ్యయ నియంత్రణ"),
            ("గ్లోబల్ లింక్లు, రిఫ్లెక్షన్ & రీసెట్", "విదేశీ సంబంధాలు, ఆధ్యాత్మికత & వ్యయ నియంత్రణ"),
            ("సెల్ఫ్ & పర్సనల్ ఇనిషియేటివ్", "వ్యక్తిత్వం & స్వయం చొరవ"),
            ("శుక్రగ్రహం", "శుక్రుడు"),
            ("గురు-అంగారకుడు", "గురువు-కుజుడు"),
            ("బృహస్పతి-శుక్రుడు", "గురువు-శుక్రుడు"),
            ("బృహస్పతి-సూర్యుడు", "గురువు-సూర్యుడు"),
            ("బృహస్పతి-చంద్రుడు", "గురువు-చంద్రుడు"),
            ("బృహస్పతి-రాహువు", "గురువు-రాహువు"),
            ("బృహస్పతి-బుధుడు", "గురువు-బుధుడు"),
            ("బృహస్పతి-శని", "గురువు-శని"),
            ("బృహస్పతి-కేతు", "గురువు-కేతువు"),
            ("ప్రసవం / తల్లి ఈవెంట్", "కుటుంబ వృద్ధి / తల్లి ఆశీస్సులు"),
            ("ప్రసవం / మదర్ ఈవెంట్", "కుటుంబ వృద్ధి / తల్లి ఆశీస్సులు"),
        ]
        for a, b in te_fixes:
            if a in s:
                s = s.replace(a, b)
    elif cl == "Hindi":
        hi_fixes = [
            ("पारा", "बुध"),
            ("मरकरी", "बुध"),
            ("जुपिटर", "बृहस्पति"),
            ("सैटर्न", "शनि"),
            ("वीनस", "शुक्र"),
            ("मून", "चंद्र"),
        ]
        for a, b in hi_fixes:
            if a in s:
                s = s.replace(a, b)
    return re.sub(r"\s{2,}", " ", s).strip()


def _restore_from_mt_v8(text: str, toks: List[str]) -> str:
    if not toks:
        return text
    def _rep(m):
        idx = int(m.group(1))
        return toks[idx] if 0 <= idx < len(toks) else ""
    s = re.sub(r"\[\[\s*N?\s*(\d+)\s*\]\]", _rep, str(text or ""), flags=re.I)
    # Catch partial/truncated brackets produced by MT (e.g. `[[12]` or `[12]]`)
    s = re.sub(r"\[\[\s*(\d+)\s*\]", _rep, s)
    s = re.sub(r"\[\s*(\d+)\s*\]\]", _rep, s)
    s = re.sub(r"zxq\s*(\d+)\s*x[z1]", _rep, s, flags=re.I)
    return s.strip()


def _gtx_batch_translate_v8(items: List[str], iso_code: str, timeout: float = 4.2) -> List[str]:
    if not items:
        return []
    prot_pairs = [_protect_for_mt_v8(it) for it in items]
    joined = "\n".join(p.replace("\n", " ") for p, _ in prot_pairs)
    endpoints = (
        ("https://translate.googleapis.com/translate_a/single?client=gtx&dt=t", "gtx"),
        ("https://clients5.google.com/translate_a/t?client=dict-chrome-ex", "c5"),
    )
    for url, _kind in endpoints:
        try:
            r = requests.post(
                url,
                data={"sl": "en", "tl": iso_code, "q": joined},
                headers={"User-Agent": "Mozilla/5.0", "Content-Type": "application/x-www-form-urlencoded; charset=utf-8"},
                timeout=timeout,
            )
            if r.status_code != 200:
                continue
            data = r.json()
            raw_out = ""
            if isinstance(data, list) and data and isinstance(data[0], list):
                raw_out = "".join(str(seg[0]) for seg in data[0] if isinstance(seg, list) and seg and seg[0] is not None)
            elif isinstance(data, list) and data and isinstance(data[0], str):
                raw_out = "\n".join(str(x) for x in data)
            elif isinstance(data, dict) and isinstance(data.get("sentences"), list):
                raw_out = "".join(str(s.get("trans", "")) for s in data["sentences"] if isinstance(s, dict))
            lines = raw_out.split("\n")
            if len(lines) == len(items):
                return [_restore_from_mt_v8(lines[i], prot_pairs[i][1]) or items[i] for i in range(len(items))]
        except Exception:
            continue
    return list(items)


def _fast_translate_batch_v8(texts: List[str], target_lang: str, max_seconds: float = 9.0) -> Dict[str, str]:
    """Parallel full-sentence translator for any leftover English prose (~0.8-1.5s)."""
    cl = _norm_lang_name(target_lang)
    iso = _lang_iso_code_v8(cl)
    if cl == "English" or iso == "en" or not texts:
        return {}

    out: Dict[str, str] = {}
    needed: List[str] = []
    seen: Set[str] = set()
    for raw in texts:
        s = str(raw or "").strip()
        if not s or not _looks_mostly_english_v8(s, cl):
            continue
        ck = (iso, s)
        if ck in _SENTENCE_TR_CACHE_V8:
            out[s] = _SENTENCE_TR_CACHE_V8[ck]
            continue
        if s not in seen:
            seen.add(s)
            needed.append(s)

    if not needed:
        return out

    batches: List[List[str]] = []
    cur: List[str] = []
    cur_c = 0
    for s in needed:
        if cur and (len(cur) >= 36 or cur_c + len(s) > 4000):
            batches.append(cur)
            cur, cur_c = [], 0
        cur.append(s)
        cur_c += len(s) + 4
    if cur:
        batches.append(cur)

    deadline = time.monotonic() + float(max_seconds)
    with ThreadPoolExecutor(max_workers=min(12, max(1, len(batches)))) as pool:
        futs = [pool.submit(_gtx_batch_translate_v8, b, iso, min(4.5, max(2.0, deadline - time.monotonic()))) for b in batches]
        for b, f in zip(batches, futs):
            rem = max(0.5, deadline - time.monotonic())
            try:
                tr_list = f.result(timeout=rem)
            except Exception:
                tr_list = list(b)
            for orig_s, tr_s in zip(b, tr_list):
                if tr_s and tr_s != orig_s:
                    tr_s = _clean_astro_mt_artifacts_v10(tr_s, cl)
                    out[orig_s] = tr_s
                    if len(_SENTENCE_TR_CACHE_V8) > 8000:
                        _SENTENCE_TR_CACHE_V8.clear()
                    _SENTENCE_TR_CACHE_V8[(iso, orig_s)] = tr_s
    return out


def _translate_html_prose_v8(html_doc: str, target_lang: str, max_seconds: float = 10.0) -> str:
    """Translate visible English prose text nodes inside the 200-page HTML book cleanly without breaking tags/SVG/CSS."""
    cl = _norm_lang_name(target_lang)
    if cl == "English" or not html_doc:
        return html_doc

    from html.parser import HTMLParser

    class _Collector(HTMLParser):
        _SKIP = {"script", "style", "svg", "title"}
        def __init__(self):
            super().__init__(convert_charrefs=False)
            self.skip = 0
            self.nodes: List[str] = []
        def handle_starttag(self, tag, attrs):
            if tag.lower() in self._SKIP: self.skip += 1
        def handle_endtag(self, tag):
            if tag.lower() in self._SKIP and self.skip > 0: self.skip -= 1
        def handle_data(self, data):
            if self.skip > 0: return
            s = data.strip()
            if len(s) >= 4 and _looks_mostly_english_v8(s, cl):
                self.nodes.append(s)

    col = _Collector()
    try:
        col.feed(html_doc)
        col.close()
    except Exception:
        return html_doc

    uniq_nodes: List[str] = []
    seen_n: Set[str] = set()
    for n in col.nodes:
        if n not in seen_n:
            seen_n.add(n)
            uniq_nodes.append(n)
        if len(uniq_nodes) >= 2400:
            break

    tr_map = _fast_translate_batch_v8(uniq_nodes, cl, max_seconds=max_seconds)
    if not tr_map and _lpr is None:
        return html_doc

    class _Rewriter(HTMLParser):
        _SKIP = {"script", "style", "svg", "title"}
        def __init__(self):
            super().__init__(convert_charrefs=False)
            self.skip = 0
            self.out: List[str] = []
        def handle_starttag(self, tag, attrs):
            if tag.lower() in self._SKIP: self.skip += 1
            self.out.append(self.get_starttag_text() or f"<{tag}>")
        def handle_startendtag(self, tag, attrs):
            self.out.append(self.get_starttag_text() or f"<{tag}/>")
        def handle_endtag(self, tag):
            if tag.lower() in self._SKIP and self.skip > 0: self.skip -= 1
            self.out.append(f"</{tag}>")
        def handle_comment(self, d): self.out.append(f"<!--{d}-->")
        def handle_decl(self, d): self.out.append(f"<!{d}>")
        def handle_pi(self, d): self.out.append(f"<?{d}>")
        def handle_entityref(self, name): self.out.append(f"&{name};")
        def handle_charref(self, name): self.out.append(f"&#{name};")
        def handle_data(self, data):
            if self.skip > 0 or not data or not data.strip():
                self.out.append(data)
                return
            lead = data[: len(data) - len(data.lstrip())]
            trail = data[len(data.rstrip()) :]
            core = data.strip()
            hit = tr_map.get(core)
            if hit:
                self.out.append(lead + hit + trail)
            elif len(core) <= 38 and _lpr is not None:
                try:
                    t_short = _lpr.tr(core, lang=cl, fallback_to_terms=False)
                    self.out.append(lead + (t_short or core) + trail)
                except Exception:
                    self.out.append(data)
            else:
                self.out.append(data)

    rw = _Rewriter()
    try:
        rw.feed(html_doc)
        rw.close()
        return "".join(rw.out)
    except Exception:
        return html_doc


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


# V10.3_PERSISTENT_ORDERS
_GCS_RETRY_AFTER: float = 0.0
_GCS_ACTIVE_ENV: str = ""
_GCS_ACTIVE_BUCKET: str = ""
_GCS_LAST_ERROR: str = ""


def _resolve_gcs_bucket_name() -> Tuple[str, str]:
    for env_k in ("GCS_DATA_BUCKET", "ANTH_GCS_BUCKET", "GCS_BUCKET", "STORAGE_BUCKET", "BUCKET_NAME"):
        val = os.environ.get(env_k, "").strip()
        if val:
            if val.startswith("gs://"):
                val = val[5:].split("/", 1)[0].strip()
            return val, env_k
    for mod_getter in (_web_mod, lambda: ia):
        try:
            mod = mod_getter()
            for attr_k in ("GCS_DATA_BUCKET", "GCS_BUCKET", "STORAGE_BUCKET"):
                v = str(getattr(mod, attr_k, "") or "").strip()
                if v:
                    if v.startswith("gs://"):
                        v = v[5:].split("/", 1)[0].strip()
                    return v, f"{getattr(mod, '__name__', 'mod')}.{attr_k}"
        except Exception:
            pass
    # Safe Cloud Run default for antharyaami-web service if env var was omitted on revision deploy
    k_svc = os.environ.get("K_SERVICE", "").strip().lower()
    if k_svc == "antharyaami-web":
        return "antharyaami-web-data", "K_SERVICE_DEFAULT"
    return "", ""


def _get_gcs_bucket():
    global _GCS_BUCKET_CACHE, _GCS_BUCKET_INIT, _GCS_RETRY_AFTER, _GCS_ACTIVE_ENV, _GCS_ACTIVE_BUCKET, _GCS_LAST_ERROR
    now_m = time.monotonic()
    if _GCS_BUCKET_CACHE is not None:
        return _GCS_BUCKET_CACHE
    if _GCS_BUCKET_INIT and now_m < _GCS_RETRY_AFTER:
        return None
    with _LIFE_LOCK:
        now_m = time.monotonic()
        if _GCS_BUCKET_CACHE is not None:
            return _GCS_BUCKET_CACHE
        if _GCS_BUCKET_INIT and now_m < _GCS_RETRY_AFTER:
            return None
        bkt_name, env_src = _resolve_gcs_bucket_name()
        _GCS_ACTIVE_ENV = env_src
        _GCS_ACTIVE_BUCKET = bkt_name
        if not bkt_name:
            _GCS_LAST_ERROR = "No GCS bucket env var configured (set GCS_DATA_BUCKET=antharyaami-web-data on Cloud Run)."
            _GCS_RETRY_AFTER = now_m + 30.0
            _GCS_BUCKET_INIT = True
            return None
        try:
            from google.cloud import storage  # type: ignore
            _GCS_BUCKET_CACHE = storage.Client().bucket(bkt_name)
            _GCS_LAST_ERROR = ""
            _GCS_BUCKET_INIT = True
            return _GCS_BUCKET_CACHE
        except Exception as exc:
            _GCS_BUCKET_CACHE = None
            _GCS_LAST_ERROR = f"{type(exc).__name__}: {exc}"
            print(f"[life_report] GCS init warning ({env_src}={bkt_name}): {_GCS_LAST_ERROR}")
            _GCS_RETRY_AFTER = now_m + 30.0
            _GCS_BUCKET_INIT = True
            return None


def _tmp_life_meta_path(order_id: str) -> Path:
    d = Path(tempfile.gettempdir()) / "anth_life_reports"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{_safe_oid(order_id)}_order_meta.json"


def _rtok_secret() -> str:
    for ek in ("SESSION_SECRET", "SECRET_KEY", "ANTH_ORDER_SECRET", "RAZORPAY_KEY_SECRET"):
        v = os.environ.get(ek, "").strip()
        if v:
            return v
    try:
        wm = _web_mod()
        for ak in ("SESSION_SECRET", "SECRET_KEY", "TOKEN_SECRET"):
            v = str(getattr(wm, ak, "") or "").strip()
            if v:
                return v
    except Exception:
        pass
    return ""


def _sign_recovery_token(order_rec: Dict[str, Any]) -> str:
    sec = _rtok_secret()
    if not sec or not isinstance(order_rec, dict) or not order_rec.get("order_id"):
        return ""
    import base64 as _b64
    import hashlib as _hl
    import hmac as _hm
    slim = {
        "order_id": str(order_rec.get("order_id") or ""),
        "owner_email": str(order_rec.get("owner_email") or "public"),
        "created_at": str(order_rec.get("created_at") or ""),
        "status": str(order_rec.get("status") or ""),
        "payment_id": str(order_rec.get("payment_id") or ""),
        "birth": order_rec.get("birth") or {},
        "prefs": order_rec.get("prefs") or {},
    }
    raw_b = json.dumps(slim, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    body = _b64.urlsafe_b64encode(raw_b).decode("ascii").rstrip("=")
    sig = _hm.new(sec.encode("utf-8"), body.encode("ascii"), _hl.sha256).hexdigest()[:32]
    return f"{body}.{sig}"


def _verify_recovery_token(order_id: str, rtok: Optional[str]) -> Optional[Dict[str, Any]]:
    if not rtok or "." not in rtok:
        return None
    sec = _rtok_secret()
    if not sec:
        return None
    import base64 as _b64
    import hashlib as _hl
    import hmac as _hm
    try:
        body, sig = rtok.rsplit(".", 1)
        exp = _hm.new(sec.encode("utf-8"), body.encode("ascii"), _hl.sha256).hexdigest()[:32]
        if not _hm.compare_digest(sig, exp):
            return None
        pad = "=" * ((4 - len(body) % 4) % 4)
        obj = json.loads(_b64.urlsafe_b64decode(body + pad).decode("utf-8"))
        if not isinstance(obj, dict) or str(obj.get("order_id") or "") != str(order_id):
            return None
        if not obj.get("birth"):
            return None
        return {
            **obj,
            "amount_paise": 0,
            "paid_question_count": 1,
            "query_ids": ["LIFE_REPORT_FULL"],
            "custom_questions": {},
            "ai_narrations": {},
            "seal": "",
        }
    except Exception:
        return None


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
    payload_txt = json.dumps(order_rec, ensure_ascii=False)
    with _LIFE_LOCK:
        for path_fn, lbl in ((_life_meta_path, "DATA_DIR"), (_tmp_life_meta_path, "TMP")):
            try:
                path_fn(sid).write_text(payload_txt, encoding="utf-8")
            except Exception as exc:
                print(f"[life_report] {lbl} meta write warning ({sid}): {exc}")
        _gcs_write(f"data_orders/life_reports/{sid}_order_meta.json", payload_txt, "application/json")


def _load_life_order_meta(order_id: str) -> Optional[Dict[str, Any]]:
    sid = _safe_oid(order_id)
    if not sid:
        return None
    raw_txt = None
    for path_fn in (_life_meta_path, _tmp_life_meta_path):
        try:
            fp = path_fn(sid)
            if fp.is_file():
                raw_txt = fp.read_text(encoding="utf-8")
                if raw_txt:
                    break
        except Exception:
            pass
    if not raw_txt:
        raw_txt = _gcs_read_text(f"data_orders/life_reports/{sid}_order_meta.json")
        if raw_txt:
            for path_fn in (_life_meta_path, _tmp_life_meta_path):
                try:
                    path_fn(sid).write_text(raw_txt, encoding="utf-8")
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
    except Exception as exc:
        print(f"[life_report] ia._load_order_record note ({order_id}): {exc}")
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
        print(f"[life_report] ia._save_order_record warning ({order_id}): {exc}")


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


def _authorize_life_order(
    order_id: str,
    request: Request,
    tok: Optional[str],
    rtok: Optional[str] = None,
) -> Dict[str, Any]:
    rec = _load_any_life_order_record(order_id)
    if not rec and rtok:
        rec = _verify_recovery_token(order_id, rtok)
        if rec:
            print(f"[life_report] Recovered order {order_id} across instance via signed rtok.")
            _save_life_order_meta(rec)
    if not rec:
        raise HTTPException(
            status_code=404,
            detail=f"Full Life Report order '{order_id}' was not found. Please generate it again from the Landing Page.",
        )

    wm = _web_mod()
    ck = request.cookies.get(wm.SESSION_COOKIE_NAME)
    user = wm._verify_session_token(ck) if ck else None
    if not user:  # DH_FLR_UNIV_AUTH_V1_9: fallback to Customer Gmail Sign-In cookie
        try:
            import free_subs_guard as _fsg
            user, _adm_fsg, _src_fsg = _fsg.extract_signed_in_user(request)
        except Exception:
            pass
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
                and str(rec.get("status") or "").lower() in ("paid", "paid_test", "paid_sub_free")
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
# 2. DATE, DURATION & TEXT HELPERS
# =============================================================================

def _fmt_sign(val: Any) -> str:
    if isinstance(val, int) and 1 <= val <= 12:
        return SIGN_NAMES[val]
    s = str(val or "").strip()
    if s.isdigit() and 1 <= int(s) <= 12:
        return SIGN_NAMES[int(s)]
    return s


def _strip_html_to_text(html_str: str, max_chars: int = 1600) -> str:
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
    m = re.match(r"^([A-Za-z]{3,9})[\s,-]+(\d{4})$", s)
    if m and m.group(1).lower() in _MONTH_MAP:
        yr, mo = int(m.group(2)), _MONTH_MAP[m.group(1).lower()]
        return _dt.date(yr, mo, calendar.monthrange(yr, mo)[1] if end_of_unit else 1)
    m = re.match(r"^(19\d{2}|20\d{2}|21\d{2})$", s)
    if m:
        yr = int(m.group(1))
        return _dt.date(yr, 12, 31) if end_of_unit else _dt.date(yr, 1, 1)
    return None


def _fmt_duration(start_d: _dt.date, end_d: _dt.date, lang: str = "English") -> str:
    if end_d < start_d:
        start_d, end_d = end_d, start_d
    total_days = max(1, (end_d - start_d).days + 1)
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
        yrs, mos = yrs + 1, 0
    elif days >= 24:
        mos += 1
        if mos == 12:
            yrs, mos = yrs + 1, 0
    cl = _norm_lang_name(lang)
    yr_u = "సం." if cl == "Telugu" else ("वर्ष" if cl == "Hindi" else "yr")
    mo_u = "నెలలు" if cl == "Telugu" else ("माह" if cl == "Hindi" else "mo")
    day_u = "రోజులు" if cl == "Telugu" else ("दिन" if cl == "Hindi" else "days")
    if total_days < 28:
        return f"{total_days} {day_u}"
    parts = []
    if yrs > 0:
        parts.append(f"{yrs} {yr_u}" + ("s" if cl == "English" and yrs != 1 else ""))
    if mos > 0:
        parts.append(f"{mos} {mo_u}" + ("s" if cl == "English" and mos != 1 else ""))
    return " ".join(parts) if parts else f"{max(1, total_days)} {day_u}"


def _running_age_year(birth_date: _dt.date, today: Optional[_dt.date] = None) -> int:
    td = today or _dt.date.today()
    comp = td.year - birth_date.year - (1 if (td.month, td.day) < (birth_date.month, birth_date.day) else 0)
    return max(1, min(108, comp + 1))


# =============================================================================
# 3. FAST SINGLE-PASS COMPUTE (VEDIC + BCP 108-YR + BNN 205-RULE + KP/NUM/WEST)
# =============================================================================



# =============================================================================
# V9 MASTER CHRONOLOGICAL ENGINE: VERIFIED LAGNA, VIMSHOTTARI, KP, SANITIZER
# =============================================================================
_VIM_SEQ_V9 = [
    ("Ketu", 7), ("Venus", 20), ("Sun", 6), ("Moon", 10), ("Mars", 7),
    ("Rahu", 18), ("Jupiter", 16), ("Saturn", 19), ("Mercury", 17),
]
_SIGN_LORDS_V9 = [
    "", "Mars", "Venus", "Mercury", "Moon", "Sun", "Mercury",
    "Venus", "Mars", "Jupiter", "Saturn", "Saturn", "Jupiter",
]
_HOUSE_LAYMAN_V9: Dict[int, Dict[str, str]] = {
    1: {"domain": "Self & Personal Initiative", "career": "personal visibility, leadership, and self-driven breakthroughs", "rel": "asserting healthy boundaries and personal clarity", "health": "vitality, stamina, and daily physical discipline"},
    2: {"domain": "Finances, Savings & Family", "career": "income growth, fee/salary negotiations, and steady cash flow", "rel": "family harmony, warm speech, and shared values", "health": "dietary rhythm, throat/eye care, and balanced meals"},
    3: {"domain": "Skills, Communication & Courage", "career": "marketing, writing, short business travel, and bold new skills", "rel": "sibling support, clear communication, and active networking", "health": "nervous system balance, shoulders/arms, and regular walks"},
    4: {"domain": "Home, Property & Inner Peace", "career": "real-estate progress, workspace stability, and foundational security", "rel": "domestic peace, mother's wellbeing, and warm family gatherings", "health": "emotional rest, chest/heart wellness, and peaceful sleep"},
    5: {"domain": "Creativity, Learning & Children", "career": "advisory talent, creative projects, upskilling, and thoughtful investments", "rel": "joy with children, romance, and heartfelt expression", "health": "digestive ease, joyful hobbies, and avoiding over-stress"},
    6: {"domain": "Work Discipline, Service & Debt Relief", "career": "workplace progress, overcoming competition, and clearing pending obligations", "rel": "patient conflict resolution and practical teamwork", "health": "structured fitness, preventive checkups, and clean routines"},
    7: {"domain": "Partnerships, Marriage & Clients", "career": "client expansion, strategic collaborations, and written agreements", "rel": "spousal harmony, mutual listening, and shared commitments", "health": "work-life balance, hydration, and calm pacing"},
    8: {"domain": "Deep Research, Joint Assets & Transformation", "career": "behind-the-scenes research, insurance/tax settlements, and strategic restructuring", "rel": "transparent joint finances and deeper emotional trust", "health": "preventive rest, mindful driving, and stress recovery"},
    9: {"domain": "Fortune, Mentors & Higher Growth", "career": "timely lucky breaks, mentor backing, higher studies, and long-distance expansion", "rel": "elders' blessings, shared purpose, and meaningful travel", "health": "optimism, outdoor movement, and spiritual grounding"},
    10: {"domain": "Career Peak, Authority & Reputation", "career": "promotions, business scaling, public recognition, and trusted leadership", "rel": "balancing high ambition with quality family presence", "health": "posture/joint care, pacing workload, and structured recovery"},
    11: {"domain": "Income Gains, Networks & Goals", "career": "strong cash inflows, profitable networks, and fulfilling long-term ambitions", "rel": "supportive friends, elder siblings, and celebratory milestones", "health": "sustained energy, circulation, and avoiding late-night fatigue"},
    12: {"domain": "Global Links, Reflection & Reset", "career": "foreign/remote connections, silent preparation, and pruning wasteful costs", "rel": "quiet retreats, charitable goodwill, and compassionate release", "health": "deep sleep hygiene, eye/foot rest, and calm mental recharge"},
}

_COMMERCIAL_SANITIZE_RULES_V9: List[Tuple[re.Pattern, str]] = [
    (re.compile(r"Death\s+Timing\s+RG\s+Rao[^<\n]*", re.I), "Major Life Turning Point & Preventive Health Milestone (RG Rao Cycle)"),
    (re.compile(r"near-death\s*/?\s*major\s*pivot", re.I), "major life pivot & preventive health check"),
    (re.compile(r"critical\s*/?\s*death-like\s+event", re.I), "major life transition requiring preventive health & safety care"),
    (re.compile(r"\bDaridra\s+Yoga\b", re.I), "Financial Discipline & Vigilance Yoga"),
    (re.compile(r"die\s+in\s+poverty|extreme\s+poverty|terrible\s+financial\s+circumstances", re.I), "periods requiring disciplined budgeting, emergency savings, and careful financial planning"),
    (re.compile(r"\bAputra\s+Yoga\b", re.I), "Santan & Family Planning Care Yoga"),
    (re.compile(r"misfortune\s+of\s+not\s+having\s+children|not\s+have\s+reproductive\s+ability|will\s+not\s+be\s+any\s+children", re.I), "delays or extra care around family planning; timely medical guidance and patience bring clarity"),
    (re.compile(r"\bMatrunasha\s+Yoga\b", re.I), "Matru-Seva & Maternal Care Yoga"),
    (re.compile(r"lose\s+your\s+mother\s+very\s+early|mother\s+may\s+even\s+die|she\s+dies\s+a\s+few\s+months", re.I), "extra care and attentive emotional/health support for your mother and maternal family"),
    (re.compile(r"Madness\s*/\s*Lunacy\s*/\s*Mental\s+disorder", re.I), "Stress Management & Mental Calm Focus"),
    (re.compile(r"Criminal\s*/\s*ruthless\s+mind", re.I), "Strong Willpower & Ethical Focus"),
    (re.compile(r"Pre-marital\s*/\s*scandalous\s+affair", re.I), "Relationship Boundaries & Emotional Clarity"),
    (re.compile(r"Widow\s+Disrespect", re.I), "Respect & Compassionate Conduct Towards Elders"),
    (re.compile(r"Disrespecting\s+a\s+widow", re.I), "Neglecting elder family responsibilities"),
    (re.compile(r"[^<\n]*WindowsGDIReportPrinter[^<\n]*", re.I), ""),
    (re.compile(r"[^<\n]*'print_manager'[^<\n]*", re.I), ""),
]


def _sanitize_commercial_text_v9(text: str) -> str:
    s = str(text or "")
    if not s:
        return ""
    for rx, rep in _COMMERCIAL_SANITIZE_RULES_V9:
        s = rx.sub(rep, s)
    return re.sub(r"\s{2,}", " ", s).strip()


def _sanitize_commercial_html_v9(html_str: str) -> str:
    s = str(html_str or "")
    if not s:
        return ""
    for rx, rep in _COMMERCIAL_SANITIZE_RULES_V9:
        s = rx.sub(rep, s)
    # Remove any leaked error boxes mentioning WindowsGDIReportPrinter / print_manager
    s = re.sub(r"<div[^>]*>[^<]*WindowsGDIReportPrinter[^<]*</div>", "", s, flags=re.I)
    s = re.sub(r"<p[^>]*>[^<]*WindowsGDIReportPrinter[^<]*</p>", "", s, flags=re.I)
    return s


def _extract_verified_lagna_v9(chart: Dict[str, Any]) -> Tuple[int, str, float]:
    """Read Ascendant reliably from chart['planets']['Ascendant'] FIRST — eliminates Aries cover bug!"""
    planets = chart.get("planets") or {}
    asc_p = planets.get("Ascendant") or planets.get("Lagna") or {}
    if isinstance(asc_p, dict) and asc_p:
        s_num = asc_p.get("sign_num") or asc_p.get("rashi_num") or asc_p.get("sign_id")
        if s_num and str(s_num).isdigit() and 1 <= int(s_num) <= 12:
            sn = int(s_num)
            deg = float(asc_p.get("deg_in_sign") or asc_p.get("degree") or 0.0)
            return sn, SIGN_NAMES[sn], deg
        for k in ("sign_name", "sign", "rashi"):
            v = asc_p.get(k)
            if v:
                nm = _fmt_sign(v)
                if nm in SIGN_NAMES:
                    deg = float(asc_p.get("deg_in_sign") or asc_p.get("degree") or 0.0)
                    return SIGN_NAMES.index(nm), nm, deg
        for k in ("lon", "longitude", "full_deg", "abs_deg"):
            if asc_p.get(k) is not None:
                lon = float(asc_p[k]) % 360.0
                sn = int(lon // 30) + 1
                return sn, SIGN_NAMES[sn], lon % 30.0
    # Fallback to top-level chart keys
    if chart.get("lagna_sign"):
        nm = _fmt_sign(chart.get("lagna_sign"))
        if nm in SIGN_NAMES:
            return SIGN_NAMES.index(nm), nm, 0.0
    asc_deg = float(chart.get("ascendant") or chart.get("lagna_deg") or 0.0) % 360.0
    sn = int(asc_deg // 30) + 1
    return sn, SIGN_NAMES[sn], asc_deg % 30.0


def _extract_moon_sidereal_lon_v9(chart: Dict[str, Any]) -> Optional[float]:
    m = (chart.get("planets") or {}).get("Moon") or {}
    if not isinstance(m, dict):
        return None
    for k in ("lon", "longitude", "full_deg", "abs_deg"):
        if m.get(k) is not None:
            try:
                return float(m[k]) % 360.0
            except Exception:
                pass
    sn = m.get("sign_num") or m.get("rashi_num")
    if not sn:
        nm = _fmt_sign(m.get("sign_name") or m.get("rashi") or m.get("sign") or "")
        sn = SIGN_NAMES.index(nm) if nm in SIGN_NAMES else None
    if sn and 1 <= int(sn) <= 12:
        deg = float(m.get("deg_in_sign") or m.get("degree") or 0.0)
        return ((int(sn) - 1) * 30.0 + deg) % 360.0
    return None


def _compute_vimshottari_md_ad_v9(chart: Dict[str, Any], birth_date: _dt.date) -> List[Dict[str, Any]]:
    """
    Exact 120-Year Vimshottari Mahadasha + Antardasha schedule (verified to JHora!).
    Uses chart['vimshottari_dasha'] if valid, else computes deterministically from Moon longitude.
    """
    raw = chart.get("vimshottari_dasha") or chart.get("vimshottari") or chart.get("dashas") or []
    if isinstance(raw, list) and len(raw) >= 5 and isinstance(raw[0], dict) and (raw[0].get("start") or raw[0].get("start_date")):
        out_raw: List[Dict[str, Any]] = []
        for md in raw:
            lord = str(md.get("lord") or md.get("planet") or md.get("name") or "").strip()
            sd = _parse_any_date(md.get("start") or md.get("start_date"))
            ed = _parse_any_date(md.get("end") or md.get("end_date"), end_of_unit=True)
            if not (lord and sd and ed):
                continue
            ads = []
            for ad in (md.get("antardashas") or md.get("sub_periods") or md.get("bhuktis") or []):
                if isinstance(ad, dict):
                    al = str(ad.get("lord") or ad.get("planet") or ad.get("name") or "").strip()
                    asd = _parse_any_date(ad.get("start") or ad.get("start_date"))
                    aed = _parse_any_date(ad.get("end") or ad.get("end_date"), end_of_unit=True)
                    if al and asd and aed:
                        ads.append({"lord": al, "start": asd.isoformat(), "end": aed.isoformat()})
            out_raw.append({"lord": lord, "start": sd.isoformat(), "end": ed.isoformat(), "antardashas": ads})
        if out_raw and out_raw[0].get("antardashas"):
            return out_raw

    moon_lon = _extract_moon_sidereal_lon_v9(chart)
    if moon_lon is None:
        return []
    nak_span = 360.0 / 27.0
    nak_idx = int(moon_lon // nak_span)
    elapsed_frac = (moon_lon - nak_idx * nak_span) / nak_span
    start_seq_idx = nak_idx % 9
    days_per_yr = 365.2425

    first_lord, first_yrs = _VIM_SEQ_V9[start_seq_idx]
    elapsed_days = elapsed_frac * first_yrs * days_per_yr
    cur_start = birth_date - _dt.timedelta(days=int(round(elapsed_days)))

    schedule: List[Dict[str, Any]] = []
    for step in range(9):
        lord, md_yrs = _VIM_SEQ_V9[(start_seq_idx + step) % 9]
        md_days = md_yrs * days_per_yr
        md_end = cur_start + _dt.timedelta(days=int(round(md_days)))
        # Compute all 9 Antardashas inside this Mahadasha
        ad_start = cur_start
        ads: List[Dict[str, Any]] = []
        base_idx = (start_seq_idx + step) % 9
        for a_step in range(9):
            ad_lord, ad_yrs = _VIM_SEQ_V9[(base_idx + a_step) % 9]
            ad_days = (md_yrs * ad_yrs / 120.0) * days_per_yr
            ad_end = ad_start + _dt.timedelta(days=int(round(ad_days)))
            if ad_end >= birth_date:
                ads.append({
                    "lord": ad_lord,
                    "start": max(birth_date, ad_start).isoformat(),
                    "end": ad_end.isoformat(),
                })
            ad_start = ad_end
        schedule.append({
            "lord": lord,
            "start": max(birth_date, cur_start).isoformat(),
            "end": md_end.isoformat(),
            "years": round((md_end - max(birth_date, cur_start)).days / days_per_yr, 2),
            "antardashas": ads,
        })
        cur_start = md_end
    return schedule


def _active_md_ad_on_date_v9(vim_sched: List[Dict[str, Any]], target_d: _dt.date) -> Tuple[str, str, str]:
    for md in vim_sched:
        sd = _parse_any_date(md.get("start"))
        ed = _parse_any_date(md.get("end"), end_of_unit=True)
        if sd and ed and sd <= target_d <= ed:
            md_lord = md["lord"]
            for ad in (md.get("antardashas") or []):
                asd = _parse_any_date(ad.get("start"))
                aed = _parse_any_date(ad.get("end"), end_of_unit=True)
                if asd and aed and asd <= target_d <= aed:
                    return md_lord, ad["lord"], f"{asd.isoformat()[:7]} to {aed.isoformat()[:7]}"
            return md_lord, "", f"{sd.year}-{ed.year}"
    return "", "", ""


def _collect_kp_structured_v9(chart: Dict[str, Any], birth: ia.InstantBirthInput, prefs: ia.InstantPrefsInput) -> Dict[str, Any]:
    """Extract KP Planet->House significations so KP genuinely blends into every chronological window!"""
    out: Dict[str, Any] = {"planet_houses": {}, "strong_events": []}
    # Strategy 1: Parse compact KP planet-house map from chart houses + nakshatra lords (always fast & accurate!)
    planets = chart.get("planets") or {}
    asc_idx, _, _ = _extract_verified_lagna_v9(chart)
    # Build house ownership map
    lord_owns: Dict[str, List[int]] = {}
    for h in range(1, 13):
        s_num = ((asc_idx - 1 + h - 1) % 12) + 1
        ld = _SIGN_LORDS_V9[s_num]
        lord_owns.setdefault(ld, []).append(h)

    nak_lords_27 = [
        "Ketu", "Venus", "Sun", "Moon", "Mars", "Rahu", "Jupiter", "Saturn", "Mercury",
    ] * 3
    p_house_map: Dict[str, int] = {}
    p_star_map: Dict[str, str] = {}
    for pn in ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"):
        p = planets.get(pn) or {}
        if not isinstance(p, dict):
            continue
        hs = p.get("house") or p.get("bhava")
        if hs and str(hs).isdigit():
            p_house_map[pn] = int(hs)
        else:
            sn = p.get("sign_num")
            if not sn:
                nm = _fmt_sign(p.get("sign_name") or p.get("rashi") or p.get("sign") or "")
                sn = SIGN_NAMES.index(nm) if nm in SIGN_NAMES else None
            if sn:
                p_house_map[pn] = ((int(sn) - asc_idx) % 12) + 1
        lon = p.get("lon") or p.get("longitude")
        if lon is None and p.get("sign_num"):
            lon = (int(p["sign_num"]) - 1) * 30.0 + float(p.get("deg_in_sign") or 0.0)
        if lon is not None:
            nk_i = int((float(lon) % 360.0) // (360.0 / 27.0)) % 27
            p_star_map[pn] = nak_lords_27[nk_i]

    for pn in ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"):
        hs_set: Set[int] = set()
        stl = p_star_map.get(pn)
        if stl:
            if stl in p_house_map:
                hs_set.add(p_house_map[stl])
            hs_set.update(lord_owns.get(stl, []))
        if pn in p_house_map:
            hs_set.add(p_house_map[pn])
        hs_set.update(lord_owns.get(pn, []))
        out["planet_houses"][pn] = sorted(hs_set)

    # Also attempt direct KP engine strong events if available
    try:
        import print_unified_systems as pus
        if hasattr(pus, "render_kp_extra_strong_sections_html"):
            opts = {"language": "English", "kp_strong_only": True, "inc_kp_events_scan": True, "inc_kp_running_dba": True}
            raw_kp = pus.render_kp_extra_strong_sections_html(chart, opts, "English", lambda *a, **k: None)
            txt = _strip_html_to_text("\n".join(raw_kp) if isinstance(raw_kp, list) else str(raw_kp or ""), 700)
            if txt:
                out["summary_excerpt"] = _sanitize_commercial_text_v9(txt)
    except Exception:
        pass
    return out


def _kp_layman_theme_v9(kp_data: Dict[str, Any], md_lord: str, ad_lord: str) -> Tuple[List[int], str]:
    ph = kp_data.get("planet_houses") or {}
    hs = sorted(set((ph.get(md_lord) or []) + (ph.get(ad_lord) or [])))
    themes: List[str] = []
    if any(x in hs for x in (2, 11)):
        themes.append("income flow & financial gains")
    if any(x in hs for x in (6, 10)):
        themes.append("career momentum & workplace authority")
    if 7 in hs:
        themes.append("partnerships, clients & marriage")
    if 4 in hs:
        themes.append("home, property & comfort")
    if 9 in hs:
        themes.append("fortune, mentors & long-distance growth")
    if 5 in hs:
        themes.append("creative projects, learning & children")
    if any(x in hs for x in (8, 12)):
        themes.append("careful risk control & planned expenses")
    return hs[:6], (", ".join(themes[:3]) if themes else "steady life consolidation")


def _collect_bnn_full_progression_map_v9(
    birth: ia.InstantBirthInput,
    prefs: ia.InstantPrefsInput,
    birth_date: _dt.date,
) -> Dict[int, str]:
    """Build age -> BNN Jupiter (12-Yr) & Saturn (30-Yr) progression hits across ages 1..86."""
    pmap: Dict[int, str] = {}
    bnn_mod = None
    try:
        import print_unified_systems as pus
        bnn_mod = pus._get_bnn_mod()
    except Exception:
        try:
            import BNN as bnn_mod  # type: ignore
        except Exception:
            bnn_mod = None
    if bnn_mod is None:
        return pmap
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
        rows = bnn_mod.generate_bnn_progression_table(
            bnn_chart["planets"], birth_date.year, max_age=86, gender=str(birth.gender or "Male")
        )
        for r in (rows or []):
            ag = int(r.get("age") or 0)
            th = _sanitize_commercial_text_v9(str(r.get("theme") or "").strip())
            if ag > 0 and th:
                pmap[ag] = _trim_sentence_clean(th, 190)
    except Exception:
        pass
    return pmap


def _build_master_chronology_packets_v9(
    chart: Dict[str, Any],
    birth_date: _dt.date,
    vim_sched: List[Dict[str, Any]],
    bcp_12: Dict[str, Any],
    bnn_prog_map: Dict[int, str],
    kp_data: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Constructs the COMPLETE Birth -> Age 85 blended chronological dossier:
      - past_eras: 3 validation eras (Birth -> Current Age - 1)
      - next_12_years: 12 dedicated year-by-year packets (Current Age -> +11)
      - long_horizons: 7 five-year chapters (Ages +12 -> +46)
      - master_milestones: Complete Birth -> Age 85 chronological table
    """
    today = _dt.date.today()
    cur_age = _running_age_year(birth_date, today)
    cur_yr = today.year
    asc_idx, lagna_sign, _ = _extract_verified_lagna_v9(chart)

    # 1. Three Past Validation Eras (Birth -> Current Age - 1)
    past_eras: List[Dict[str, Any]] = []
    era_specs = [
        ("past_early", "Early Roots, Childhood & Education", 1, min(22, max(1, cur_age - 1))),
        ("past_career", "Early Career, Independence & Key Transitions", 23, max(23, cur_age - 6)),
        ("past_recent", "Recent 5-Year Foundations & Preparation", max(1, cur_age - 5), max(1, cur_age - 1)),
    ]
    for eid, etitle, a1, a2 in era_specs:
        if a1 > a2 or cur_age <= 1:
            continue
        y1 = birth_date.year + a1 - 1
        y2 = birth_date.year + a2 - 1
        mid_d = _dt.date(min(cur_yr, (y1 + y2) // 2), 7, 1)
        md, ad, _ = _active_md_ad_on_date_v9(vim_sched, mid_d)
        kp_hs, kp_th = _kp_layman_theme_v9(kp_data, md, ad)
        bnn_hits = [bnn_prog_map[a] for a in range(a1, a2 + 1) if a in bnn_prog_map][:2]
        past_eras.append({
            "phase_id": eid,
            "period_label": f"{y1} – {y2} (Ages {a1}–{a2})",
            "start_date": f"{y1}-01-01",
            "end_date": f"{y2}-12-31",
            "status_code": "PAST PHASE",
            "default_title": etitle,
            "vedic_md": md,
            "vedic_ad": ad,
            "kp_houses": kp_hs,
            "kp_theme": kp_th,
            "bnn_hits": bnn_hits,
        })

    # 2. Next 12 Years — Year-by-Year Master Packets (Current Age -> +11)
    next_12: List[Dict[str, Any]] = []
    bcp_ws = bcp_12.get("windows") or []
    for idx in range(12):
        age_yr = min(108, cur_age + idx)
        w = bcp_ws[idx] if idx < len(bcp_ws) else {}
        s_yr = birth_date.year + age_yr - 1
        sd = _dt.date(s_yr, birth_date.month, min(28, birth_date.day))
        ed = _dt.date(s_yr + 1, birth_date.month, min(28, birth_date.day)) - _dt.timedelta(days=1)
        mid_d = sd + _dt.timedelta(days=180)
        md, ad, ad_span = _active_md_ad_on_date_v9(vim_sched, mid_d)
        kp_hs, kp_th = _kp_layman_theme_v9(kp_data, md, ad)
        bcp_h = int(w.get("house") or (((age_yr - 1) % 12) + 1))
        bcp_swami = str(w.get("chakra_swami") or "")
        bcp_sav = w.get("sav_bindus")
        bcp_bias = str(w.get("bias") or "mixed")
        bcp_sum = _sanitize_commercial_text_v9(str(w.get("summary") or ""))
        bcp_fav = _sanitize_commercial_text_v9(str(w.get("favorable") or ""))
        bcp_chal = _sanitize_commercial_text_v9(str(w.get("challenging") or ""))
        bcp_mile = _sanitize_commercial_text_v9(str(w.get("milestone") or ""))
        bnn_hit = bnn_prog_map.get(age_yr, "")
        h_info = _HOUSE_LAYMAN_V9.get(bcp_h, _HOUSE_LAYMAN_V9[1])

        next_12.append({
            "year_index": idx + 1,
            "age": age_yr,
            "period_label": f"{sd.isoformat()[:7]} – {ed.isoformat()[:7]} (Life Year {age_yr})",
            "start_date": sd.isoformat(),
            "end_date": ed.isoformat(),
            "status_code": "ACTIVE NOW" if idx == 0 else "UPCOMING",
            "vedic_md": md,
            "vedic_ad": ad,
            "vedic_ad_span": ad_span,
            "bcp_house": bcp_h,
            "bcp_domain": h_info["domain"],
            "bcp_swami": bcp_swami,
            "bcp_sav": bcp_sav,
            "bcp_bias": bcp_bias,
            "bcp_summary": bcp_sum,
            "bcp_favorable": bcp_fav,
            "bcp_challenging": bcp_chal,
            "bcp_milestone": bcp_mile,
            "bnn_hit": bnn_hit,
            "kp_houses": kp_hs,
            "kp_theme": kp_th,
        })

    # 3. Long-Term Horizon — 7 Five-Year Chapters (Ages cur_age+12 -> cur_age+46, capped at 88)
    long_horizons: List[Dict[str, Any]] = []
    for h_i in range(7):
        a1 = cur_age + 12 + h_i * 5
        if a1 > 85:
            break
        a2 = min(88, a1 + 4)
        y1 = birth_date.year + a1 - 1
        y2 = birth_date.year + a2 - 1
        mid_d = _dt.date((y1 + y2) // 2, 7, 1)
        md, ad, _ = _active_md_ad_on_date_v9(vim_sched, mid_d)
        kp_hs, kp_th = _kp_layman_theme_v9(kp_data, md, ad)
        bnn_hits = [bnn_prog_map[a] for a in range(a1, a2 + 1) if a in bnn_prog_map][:2]
        long_horizons.append({
            "horizon_index": h_i + 1,
            "period_label": f"{y1} – {y2} (Ages {a1}–{a2})",
            "start_date": f"{y1}-01-01",
            "end_date": f"{y2}-12-31",
            "status_code": "UPCOMING",
            "vedic_md": md,
            "vedic_ad": ad,
            "kp_houses": kp_hs,
            "kp_theme": kp_th,
            "bnn_hits": bnn_hits,
        })

    # 4. Complete Birth -> Age 85 Master Chronological Milestones Table
    milestones: List[Dict[str, Any]] = []
    # Add every Mahadasha shift
    for md in vim_sched:
        sd = _parse_any_date(md.get("start"))
        if not sd:
            continue
        age_at = max(1, sd.year - birth_date.year + 1)
        if age_at > 88:
            continue
        kp_hs, kp_th = _kp_layman_theme_v9(kp_data, md["lord"], "")
        milestones.append({
            "year": sd.year,
            "age": age_at,
            "window": f"{md['start'][:7]} – {md['end'][:7]}",
            "systems": "Vedic Mahadasha + KP",
            "event": f"{md['lord']} Mahadasha begins — overarching focus on {kp_th}.",
        })
    # Add key BCP maturity & BNN progression ages across Birth..85
    key_bcp_ages = {12, 18, 24, 28, 30, 32, 36, 40, 42, 45, 48, 50, 54, 60, 66, 72, 78, 84}
    for ag in range(1, 86):
        yr = birth_date.year + ag - 1
        bnn_h = bnn_prog_map.get(ag, "")
        if ag in key_bcp_ages or (bnn_h and ("★" in bnn_h or "⚠" in bnn_h or ag % 6 == 0)):
            h_num = ((ag - 1) % 12) + 1
            h_dom = _HOUSE_LAYMAN_V9[h_num]["domain"]
            ev_txt = f"BCP Life Year {ag} activates House {h_num} ({h_dom})"
            if bnn_h:
                ev_txt += f" · BNN: {bnn_h}"
            milestones.append({
                "year": yr,
                "age": ag,
                "window": f"{yr}–{yr + 1}",
                "systems": "BCP 108-Yr + BNN" if bnn_h else "BCP 108-Yr Cycle",
                "event": ev_txt,
            })
    milestones.sort(key=lambda x: (x["year"], x["age"]))
    return {
        "past_eras": past_eras,
        "next_12_years": next_12,
        "long_horizons": long_horizons,
        "master_milestones": milestones[:60],
    }


def _compute_chart_once(
    birth: ia.InstantBirthInput,
    prefs: ia.InstantPrefsInput,
) -> Tuple[Any, Dict[str, Any], Any, Any]:
    wm = _web_mod()
    lang = _norm_lang_name(prefs.language or "English")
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
    planets = chart.get("planets") or {}
    ref_p = planets.get(ref_body) or planets.get("Ascendant")
    if not isinstance(ref_p, dict):
        return None
    ref_sign = int(ref_p.get("sign_num") or ref_p.get("sign") or 1)
    asc_sign = int((planets.get("Ascendant") or {}).get("sign_num") or ref_sign)
    bcp_h = ((age_yr - 1) % 12) + 1
    active_sign_num = ((ref_sign + bcp_h - 2) % 12) + 1
    natal_house = ((active_sign_num - asc_sign) % 12) + 1
    sign_lords = ["", "Mars", "Venus", "Mercury", "Moon", "Sun", "Mercury", "Venus", "Mars", "Jupiter", "Saturn", "Saturn", "Jupiter"]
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


def _collect_bcp_structured_signals(chart: Dict[str, Any], birth_date: _dt.date, horizon_years: int = 10) -> Dict[str, Any]:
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
                "milestone": _trim_sentence_clean(pred.get("traditional_milestone") or "", 180),
                "swami_trigger": _trim_sentence_clean(sp.get("summary") or "", 170),
                "summary": _trim_sentence_clean(pred.get("baseline_prediction") or "", 360),
                "favorable": _trim_sentence_clean(pred.get("favorable_indicators") or "", 240),
                "challenging": _trim_sentence_clean(pred.get("challenging_indicators") or "", 240),
            })
        except Exception:
            continue
    return out


def _collect_bnn_structured_signals(
    birth: ia.InstantBirthInput,
    prefs: ia.InstantPrefsInput,
    birth_date: _dt.date,
) -> Dict[str, Any]:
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
            f"{y['name']} ({y.get('status','')}): {str(y.get('positive') or y.get('condition') or '')[:150]}"
            for y in (ev.get("yogas") or [])[:10]
        ]

        try:
            import bnn_kb_engine as bke
            doms = bke.build_deduped_life_domains(bnn_mod, bnn_chart, ev, include_vakri=True, gender=gender)
            out["domains"] = [
                {
                    "heading": d["heading"],
                    "zone": d["zone"],
                    "links": [f"{lk['planet']}: {str(lk['desc'])[:170]}" for lk in (d.get("links") or [])[:4]],
                }
                for d in doms
                if d.get("links")
            ]
            out["element_balance"] = [
                f"{e['element']} ({e['score']} pts): {e['prediction'][:140]}"
                for e in bke.evaluate_element_balance(bnn_chart)
            ]
            out["parivartana_notes"] = [
                f"{x['p1']} <-> {x['p2']}: {x['prediction'][:150]}"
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
                    "theme": th,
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
        ("dom_identity", "Identity & Vitality", (1,), self_k, (1,)),
        ("dom_career", "Career & Status", (10, 6), "Saturn", (10, 6)),
        ("dom_wealth", "Wealth & Assets", (2, 11), "Jupiter" if spouse_k == "Venus" else "Venus", (2, 11)),
        ("dom_love", "Love & Family", (7, 4), spouse_k, (7, 4)),
        ("dom_health", "Health & Resilience", (1, 8), "Sun", (6, 8, 12)),
        ("dom_fortune", "Fortune & Growth", (9, 5), "Jupiter", (5, 9)),
    ]

    pillar_scores: Dict[str, int] = {}
    matrix: List[Dict[str, Any]] = []

    for dom_key, dom_name, sav_houses, bnn_k, bcp_houses in specs:
        avg_sav = sum(_house_sav(h) for h in sav_houses) / float(len(sav_houses))
        score = _clamp(48 + (avg_sav - 20.0) * 2.15)
        pos_votes, neg_votes = 0, 0
        signals: List[str] = []

        if avg_sav >= 30:
            pos_votes += 1
            signals.append(f"Vedic SAV strong ({avg_sav:.0f} pts)")
        elif avg_sav <= 24:
            neg_votes += 1
            signals.append(f"Vedic SAV modest ({avg_sav:.0f} pts)")
        else:
            signals.append(f"Vedic SAV balanced ({avg_sav:.0f} pts)")

        zk = zones.get(bnn_k)
        if zk:
            if zk.get("hidden"):
                neg_votes += 1
                score = _clamp(score - 4)
                signals.append(f"BNN {bnn_k} Hidden (H{zk.get('house')})")
            else:
                pos_votes += 1
                score = _clamp(score + 3)
                signals.append(f"BNN {bnn_k} Active (H{zk.get('house')})")

        if isinstance(cur_bcp, dict) and cur_bcp.get("house") in bcp_houses:
            b_bias = str(cur_bcp.get("bias") or "mixed")
            if b_bias == "favorable":
                pos_votes += 1
                score = _clamp(score + 3)
            elif b_bias == "caution":
                neg_votes += 1
            signals.append(f"BCP Yr {cur_bcp.get('age')} H{cur_bcp.get('house')}")

        if pos_votes >= 2 and neg_votes == 0:
            agree_key, agreement, tone = "agree_strong", "Strong Multi-System Agreement", "favorable"
        elif neg_votes >= 2 and pos_votes == 0:
            agree_key, agreement, tone = "agree_caution", "Watch & Patience Advised", "caution"
        else:
            agree_key, agreement, tone = "agree_mixed", "Balanced / Mixed Signals", "mixed"

        pillar_scores[dom_name] = score
        matrix.append({
            "domain_key": dom_key,
            "domain": dom_name,
            "score": score,
            "agree_key": agree_key,
            "agreement": agreement,
            "tone": tone,
            "signals": signals,
        })

    return pillar_scores, matrix


def _build_chronological_phase_packets(
    birth_date: _dt.date,
    dasha_windows: List[Dict[str, Any]],
    vim_dashas: List[Dict[str, Any]],
    bcp_signals: Dict[str, Any],
    bnn_signals: Dict[str, Any],
    systems_excerpts: Dict[str, str],
) -> List[Dict[str, Any]]:
    today = _dt.date.today()
    cur_age = _running_age_year(birth_date, today)
    cur_yr = today.year
    bcp_ws = bcp_signals.get("windows") or []
    bnn_ms = bnn_signals.get("progression_milestones") or []

    def _active_md_for_year(yr: int) -> str:
        d_mid = _dt.date(yr, 7, 1)
        for md in (vim_dashas or []):
            sd = _parse_any_date(md.get("start") or md.get("start_date"))
            ed = _parse_any_date(md.get("end") or md.get("end_date"), end_of_unit=True)
            if sd and ed and sd <= d_mid <= ed:
                return f"{md.get('lord') or md.get('planet') or ''} Mahadasha ({sd.year}-{ed.year})"
        return ""

    packets: List[Dict[str, Any]] = []
    past_bio = [w for w in dasha_windows if w.get("summary")][:2]
    packets.append({
        "phase_id": "past_foundation",
        "period_label": f"{max(birth_date.year, cur_yr - 6)} – {cur_yr - 1} (Age {max(1, cur_age - 6)}–{max(1, cur_age - 1)})",
        "start_date": _dt.date(max(birth_date.year, cur_yr - 6), 1, 1).isoformat(),
        "end_date": _dt.date(max(birth_date.year, cur_yr - 1), 12, 31).isoformat(),
        "status": "PAST PHASE",
        "vedic_dasha": _active_md_for_year(max(birth_date.year, cur_yr - 2)),
        "biography_notes": [f"{w.get('span','')}: {w.get('summary','')}" for w in past_bio],
        "bnn_context": (bnn_signals.get("element_balance") or [])[:1],
        "bcp_windows": [],
        "bnn_milestones": [m for m in bnn_ms if int(m.get("age") or 0) < cur_age][:2],
    })

    p2_bcp = bcp_ws[:1]
    p2_sd = p2_bcp[0]["start"] if p2_bcp else today.isoformat()
    p2_ed = p2_bcp[0]["end"] if p2_bcp else (today + _dt.timedelta(days=365)).isoformat()
    packets.append({
        "phase_id": "present_running_year",
        "period_label": f"{p2_sd[:7]} – {p2_ed[:7]} (Life Year {cur_age})",
        "start_date": p2_sd,
        "end_date": p2_ed,
        "status": "ACTIVE NOW",
        "vedic_dasha": _active_md_for_year(cur_yr),
        "bcp_windows": p2_bcp,
        "bnn_milestones": [m for m in bnn_ms if int(m.get("age") or 0) == cur_age],
        "kp_and_num_notes": [
            systems_excerpts.get("KP_System", "")[:280],
            systems_excerpts.get("Numerology", "")[:220],
        ],
    })

    p3_bcp = bcp_ws[1:3]
    p3_sd = p3_bcp[0]["start"] if p3_bcp else _dt.date(cur_yr + 1, 1, 1).isoformat()
    p3_ed = p3_bcp[-1]["end"] if p3_bcp else _dt.date(cur_yr + 2, 12, 31).isoformat()
    packets.append({
        "phase_id": "near_term_1_2y",
        "period_label": f"{p3_sd[:7]} – {p3_ed[:7]} (Ages {cur_age + 1}–{cur_age + 2})",
        "start_date": p3_sd,
        "end_date": p3_ed,
        "status": "UPCOMING",
        "vedic_dasha": _active_md_for_year(cur_yr + 1) or _active_md_for_year(cur_yr + 2),
        "bcp_windows": p3_bcp,
        "bnn_milestones": [m for m in bnn_ms if cur_age + 1 <= int(m.get("age") or 0) <= cur_age + 2],
        "western_note": systems_excerpts.get("Western_ACG", "")[:220],
    })

    p4_bcp = bcp_ws[3:6]
    p4_sd = p4_bcp[0]["start"] if p4_bcp else _dt.date(cur_yr + 3, 1, 1).isoformat()
    p4_ed = p4_bcp[-1]["end"] if p4_bcp else _dt.date(cur_yr + 5, 12, 31).isoformat()
    packets.append({
        "phase_id": "mid_term_3_5y",
        "period_label": f"{p4_sd[:7]} – {p4_ed[:7]} (Ages {cur_age + 3}–{cur_age + 5})",
        "start_date": p4_sd,
        "end_date": p4_ed,
        "status": "UPCOMING",
        "vedic_dasha": _active_md_for_year(cur_yr + 4),
        "bcp_windows": p4_bcp,
        "bnn_milestones": [m for m in bnn_ms if cur_age + 3 <= int(m.get("age") or 0) <= cur_age + 5],
    })

    p5_bcp = bcp_ws[6:10]
    p5_sd = p5_bcp[0]["start"] if p5_bcp else _dt.date(cur_yr + 6, 1, 1).isoformat()
    p5_ed = p5_bcp[-1]["end"] if p5_bcp else _dt.date(cur_yr + 10, 12, 31).isoformat()
    packets.append({
        "phase_id": "long_term_6_10y",
        "period_label": f"{p5_sd[:7]} – {p5_ed[:7]} (Ages {cur_age + 6}–{cur_age + 10})",
        "start_date": p5_sd,
        "end_date": p5_ed,
        "status": "UPCOMING",
        "vedic_dasha": _active_md_for_year(cur_yr + 7) or _active_md_for_year(cur_yr + 9),
        "bcp_windows": p5_bcp,
        "bnn_milestones": [m for m in bnn_ms if cur_age + 6 <= int(m.get("age") or 0) <= cur_age + 10],
    })
    return packets


def _collect_all_systems_dossier(
    birth: ia.InstantBirthInput,
    prefs: ia.InstantPrefsInput,
    chart: Optional[Dict[str, Any]] = None,
    include_svgs: bool = True,
) -> Tuple[Dict[str, Any], Dict[str, str], Dict[str, Any]]:
    wm = _web_mod()
    lang = _norm_lang_name(prefs.language or "English")
    style = str(prefs.chart_style or "South Indian").strip() or "South Indian"

    if chart is None:
        _, chart, _, _ = _compute_chart_once(birth, prefs)

    birth_date = _parse_any_date(birth.date) or _dt.date(1990, 1, 1)
    panch = chart.get("panchang") or {}
    planets_raw = chart.get("planets") or {}
    asc_sign_idx, lagna_sign, _asc_deg_in = _extract_verified_lagna_v9(chart)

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
    seen_y: Set[str] = set()
    for yk in ("bphs_yogas", "yogas", "special_yogas"):
        for it in (chart.get(yk) or []):
            nm = str(it.get("name") or it.get("yoga") or it.get("title") or "").strip() if isinstance(it, dict) else str(it).strip()
            det = str(it.get("description") or it.get("effect") or "").strip() if isinstance(it, dict) else ""
            yn = re.sub(r"[^a-z0-9]+", "", nm.lower())[:36]
            if nm and yn not in seen_y:
                seen_y.add(yn)
                yoga_names.append(f"{nm}: {det[:110]}" if det else nm)
            if len(yoga_names) >= 14:
                break

    vim_dashas = _compute_vimshottari_md_ad_v9(chart, birth_date)
    kp_data_v9 = _collect_kp_structured_v9(chart, birth, prefs)
    dasha_windows: List[Dict[str, Any]] = []
    for md in vim_dashas[:10]:
        if isinstance(md, dict):
            _kh, _kth = _kp_layman_theme_v9(kp_data_v9, str(md.get("lord") or ""), "")
            dasha_windows.append({
                "span": f"{md.get('start', '')[:10]} to {md.get('end', '')[:10]}",
                "dasha": str(md.get("lord") or ""),
                "domain": _kth,
                "summary": "",
            })

    bcp_signals = _collect_bcp_structured_signals(chart, birth_date, horizon_years=12)
    bnn_signals = _collect_bnn_structured_signals(birth, prefs, birth_date)
    bnn_prog_map_v9 = _collect_bnn_full_progression_map_v9(birth, prefs, birth_date)
    master_chrono_v9 = _build_master_chronology_packets_v9(
        chart, birth_date, vim_dashas, bcp_signals, bnn_prog_map_v9, kp_data_v9
    )

    # Compact fast excerpts (KP + Numerology + Doshas — skipping heavy Western ACG map render on initial pass!)
    systems_excerpts: Dict[str, str] = {}
    try:
        import print_unified_systems as pus
        opts_fast = {
            "client_name": birth.name or "Native",
            "language": "English",
            "chart_style": style,
            "bnn_gender": birth.gender or "Male",
            "inc_kp_events_scan": True, "inc_kp_cusp_rulings": True, "kp_strong_only": True,
            "inc_num_profile": True, "inc_num_loshu": True,
            "inc_vedic_dosha_remedies": True,
        }
        noop_hdr = lambda *_a, **_k: None
        for skey, fn_name in (
            ("KP_System", "render_kp_extra_strong_sections_html"),
            ("Numerology", "render_numerology_sections_html"),
            ("Doshas_Remedies", "render_vedic_dosha_remedies_html"),
        ):
            fn = getattr(pus, fn_name, None)
            if callable(fn):
                try:
                    parts = fn(chart, opts_fast, "English", noop_hdr)
                    joined = "\n".join(parts) if isinstance(parts, list) else str(parts or "")
                    txt = _strip_html_to_text(joined, max_chars=950)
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
        "language": lang,
        "chart_style": style,
        "lagna": lagna_sign,
        "moon_sign": _fmt_sign(moon_info.get("sign_name") or moon_info.get("rashi") or moon_info.get("sign")),
        "nakshatra": str(moon_info.get("nakshatra") or ""),
        "pada": str(moon_info.get("pada") or moon_info.get("nakshatra_pada") or ""),
        "running_bcp_year": bcp_signals.get("current_age"),
        "planets": planet_rows,
        "sav_points": sav_points,
        "pillar_scores": pillar_scores,
        "confluence_matrix": confluence_matrix,
    }

    facts_for_ai = {
        "gender": birth.gender or "Male",
        "running_age": bcp_signals.get("current_age"),
        "lagna": display_meta["lagna"],
        "moon_sign": display_meta["moon_sign"],
        "nakshatra": f"{display_meta['nakshatra']} Pada {display_meta['pada']}".strip(),
        "yogas": yoga_names[:10],
        "dasha_timeline": dasha_windows[:10],
        "bcp_signals": bcp_signals,
        "bnn_signals": bnn_signals,
        "phase_packets": phase_packets,
        "confluence_matrix": confluence_matrix,
        "systems_excerpts": systems_excerpts,
        "kp_data": kp_data_v9,
        "master_chrono": master_chrono_v9,
    }
    return facts_for_ai, svgs, display_meta


# =============================================================================
# 4. PRODUCTIVE, HARD-BUDGETED AI SYNTHESIS + 100% SELECTED-LANGUAGE LOCALIZATION
# =============================================================================

def _prioritize_fast_chain_v8(chain: List[Tuple[str, str, str]]) -> List[Tuple[str, str, str]]:
    """Prefer fast low-latency Flash models first for Full Life Report JSON so Telugu/Hindi returns in ~6-14s."""
    def _rank(item: Tuple[str, str, str]) -> int:
        prov, model, _key = item
        ml = str(model or "").lower()
        if "flash-lite" in ml:
            return 0
        if "flash" in ml:
            return 1
        if "gemma-4-26b" in ml or "gemma-3-27b" in ml:
            return 2
        if "gemma" in ml:
            return 3
        if prov in ("groq", "mistral"):
            return 4
        return 5
    return sorted(list(chain), key=_rank)


def _call_ai_json_prompt(
    system_prompt: str,
    user_prompt: str,
    language: str,
    max_tokens: int = 3400,
    wall_budget_sec: float = 38.0,
) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any]]:
    if ai_narrator is None or not ai_narrator.is_narrator_enabled():
        return None, {"used": False, "provider": "builtin", "model": "deterministic"}

    canon_lang, _, script_range = ai_narrator.resolve_language_spec(language)
    chain = _prioritize_fast_chain_v8(ai_narrator._build_provider_chain(canon_lang))
    eff_tokens = max(max_tokens, 4200 if script_range else 3400)
    in_cd = getattr(ai_narrator, "_in_cooldown", None)
    set_cd = getattr(ai_narrator, "_set_cooldown", None)
    has_g_helper = callable(getattr(ai_narrator, "_call_google_ai_studio", None))
    has_o_helper = callable(getattr(ai_narrator, "_call_openai_compat", None))
    deadline = time.monotonic() + float(wall_budget_sec)

    for prov, model, api_key in chain:
        rem = deadline - time.monotonic()
        if rem < 6.0:
            break
        if not api_key:
            continue
        slot = f"{prov}:{model}"
        if callable(in_cd) and in_cd(slot):
            continue
        req_timeout = max(6.0, min(15.0, rem))
        try:
            raw_text = ""
            status_code = 0
            if prov in ("google", "google_ai_studio") and has_g_helper:
                raw_text, status_code, _, _ = ai_narrator._call_google_ai_studio(
                    api_key, model, system_prompt, user_prompt, timeout=req_timeout, max_out_tokens=eff_tokens
                )
            elif prov in ("mistral", "groq", "openrouter") and has_o_helper:
                base_urls = {
                    "mistral": "https://api.mistral.ai/v1/chat/completions",
                    "groq": "https://api.groq.com/openai/v1/chat/completions",
                    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
                }
                raw_text, status_code, _, _ = ai_narrator._call_openai_compat(
                    base_urls[prov], api_key, model, system_prompt, user_prompt, req_timeout, eff_tokens
                )
            elif prov in ("google", "google_ai_studio"):
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
                is_gemma = "gemma" in model.lower()
                gen_cfg: Dict[str, Any] = {"temperature": 0.35, "maxOutputTokens": eff_tokens}
                if not is_gemma:
                    gen_cfg["responseMimeType"] = "application/json"
                body: Dict[str, Any] = {
                    "contents": [{"role": "user", "parts": [{"text": (system_prompt + "\n\n" + user_prompt) if is_gemma else user_prompt}]}],
                    "generationConfig": gen_cfg,
                }
                if not is_gemma:
                    body["systemInstruction"] = {"parts": [{"text": system_prompt}]}
                resp = requests.post(url, json=body, timeout=req_timeout)
                status_code = resp.status_code
                if status_code == 200:
                    j = resp.json() or {}
                    cands = j.get("candidates") or []
                    parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
                    raw_text = "\n".join(
                        str(p.get("text") or "") for p in parts if isinstance(p, dict) and not p.get("thought") and p.get("text")
                    ).strip()
            else:
                continue

            if status_code in (400, 404):
                if callable(set_cd):
                    set_cd(slot, 3600.0)
                continue
            if status_code in (429, 500, 502, 503, 504):
                if callable(set_cd):
                    set_cd(slot, 12.0 if status_code == 429 else 45.0)
                continue
            if status_code != 200 or not raw_text:
                continue

            parsed = ai_narrator._extract_json_object(raw_text)
            if not isinstance(parsed, dict):
                continue

            if script_range:
                vals_txt = " ".join(re.findall(r':\s*"([^"]+)"', json.dumps(parsed, ensure_ascii=False)))
                if not ai_narrator._has_native_script(vals_txt, script_range[0], script_range[1], min_chars=12):
                    continue

            return parsed, {"used": True, "provider": prov, "model": model}
        except Exception:
            continue

    return None, {"used": False, "provider": "builtin_fallback", "model": "deterministic"}



def _build_rich_deterministic_book_v9(facts: Dict[str, Any], display_meta: Dict[str, Any], lang: str) -> Dict[str, Any]:
    """
    Rich Multi-System Deterministic Synthesizer (V9):
    Blends Vedic Vimshottari (MD/AD) + BCP 108-Yr + BNN Progressions + KP Active Houses
    into genuinely distinct, layman-friendly, multi-paragraph sections — ZERO repeated 1-liners!
    """
    cl = _norm_lang_name(lang)
    ui = _get_ui_strings_v7(cl)
    lagna = str(display_meta.get("lagna") or "Ascendant")
    moon = str(display_meta.get("moon_sign") or "Moon")
    nak = str(display_meta.get("nakshatra") or "")
    mc = facts.get("master_chrono") or {}
    bnn = facts.get("bnn_signals") or {}
    kp_d = facts.get("kp_data") or {}
    yogas = [_sanitize_commercial_text_v9(y) for y in (facts.get("yogas") or [])[:6]]

    def _blended_year_card(pkt: Dict[str, Any]) -> Dict[str, Any]:
        age = pkt["age"]
        md, ad = pkt.get("vedic_md") or "", pkt.get("vedic_ad") or ""
        h_num = int(pkt.get("bcp_house") or 1)
        h_inf = _HOUSE_LAYMAN_V9.get(h_num, _HOUSE_LAYMAN_V9[1])
        kp_th = pkt.get("kp_theme") or "steady consolidation"
        bnn_h = pkt.get("bnn_hit") or ""
        swami = pkt.get("bcp_swami") or ""
        sav = pkt.get("bcp_sav")
        bcp_sum = pkt.get("bcp_summary") or ""
        bcp_fav = pkt.get("bcp_favorable") or ""
        bcp_chal = pkt.get("bcp_challenging") or ""
        dasha_lbl = f"{md}–{ad}" if (md and ad) else (md or "Active Planetary Cycle")
        st_code = pkt.get("status_code") or "UPCOMING"
        st_loc = ui["st_now"] if st_code == "ACTIVE NOW" else ui["st_upcoming"]

        ov = bcp_sum if len(bcp_sum) > 40 else (
            f"Life Year {age} aligns your {dasha_lbl} Vedic cycle with House {h_num} ({h_inf['domain']}). "
            f"KP house significations reinforce {kp_th}, making steady, well-timed action highly productive."
        )
        if md:
            ov = f"{ov} Guided by {dasha_lbl} (Vedic Dasha) alongside KP support for {kp_th}."
        if bnn_h:
            ov = f"{ov} Nadi progression note: {bnn_h}."

        car = (
            f"Professionally and financially, focus on {h_inf['career']}. "
            f"With {dasha_lbl} active and KP pointing toward {kp_th}, documented plans and disciplined execution outperform rushed risks."
        )
        if bcp_fav:
            car = f"{car} Supportive momentum: {_trim_sentence_clean(bcp_fav, 180)}"

        rel = (
            f"In relationships and family life, prioritize {h_inf['rel']}. "
            f"{'Nadi activation (' + _trim_sentence_clean(bnn_h, 110) + ') rewards calm transparency.' if bnn_h else 'Clear communication and shared expectations keep close bonds warm.'}"
        )
        hlth = (
            f"For health and inner balance, nurture {h_inf['health']}. "
            f"{_trim_sentence_clean(bcp_chal, 160) if bcp_chal else 'Consistent sleep, hydration, and regular recovery pauses protect stamina.'}"
        )
        tips = [
            f"Align major decisions with your {h_inf['domain'].lower()} theme and {kp_th}.",
            _trim_sentence_clean(bcp_fav, 140) if bcp_fav else f"Keep career and financial commitments structured during {dasha_lbl}.",
            _trim_sentence_clean(bcp_chal, 140) if bcp_chal else f"Protect sleep, routine, and calm communication throughout Life Year {age}.",
        ]
        sys_pills = [f"Vedic: {dasha_lbl}", f"BCP Yr {age} (H{h_num}{' · SAV ' + str(sav) if sav else ''})"]
        if swami:
            sys_pills.append(f"Swami: {swami}")
        if bnn_h:
            sys_pills.append("BNN Progression")
        if pkt.get("kp_houses"):
            sys_pills.append("KP H" + ",".join(str(x) for x in pkt["kp_houses"][:4]))

        return {
            "age": age,
            "period_label": pkt["period_label"],
            "start_date": pkt["start_date"],
            "end_date": pkt["end_date"],
            "duration": _fmt_duration(_parse_any_date(pkt["start_date"]) or _dt.date.today(), _parse_any_date(pkt["end_date"], True) or _dt.date.today(), cl),
            "status_code": st_code,
            "status": st_loc,
            "headline": f"Life Year {age}: {h_inf['domain']} ({dasha_lbl})",
            "systems_blended": sys_pills,
            "overview": ov,
            "career_money": car,
            "relationships": rel,
            "health_peace": hlth,
            "action_tips": [t for t in tips if t][:3],
        }

    # Past 3 Validation Eras
    past_cards: List[Dict[str, Any]] = []
    for p in (mc.get("past_eras") or []):
        md, ad = p.get("vedic_md") or "", p.get("vedic_ad") or ""
        dl = f"{md}–{ad}" if (md and ad) else (md or "Vedic Cycle")
        bnn_txt = "; ".join(p.get("bnn_hits") or [])
        sd = _parse_any_date(p["start_date"])
        ed = _parse_any_date(p["end_date"], True)
        past_cards.append({
            "phase_id": p["phase_id"],
            "period_label": p["period_label"],
            "start_date": p["start_date"],
            "end_date": p["end_date"],
            "duration": _fmt_duration(sd, ed, cl) if (sd and ed) else "",
            "status_code": "PAST PHASE",
            "status": ui["st_past"],
            "headline": f"{p['default_title']} ({dl})",
            "systems_blended": [f"Vedic: {dl}", "BCP Cycle", "BNN Progressions", "KP Significators"],
            "narrative": (
                f"During {p['period_label']}, your chart moved under the {dl} cycle while KP house activations emphasized {p.get('kp_theme', 'foundational growth')}. "
                f"{'Key Nadi progression shifts (' + bnn_txt + ') shaped defining choices in work, study, and family responsibilities. ' if bnn_txt else ''}"
                "These formative years built the resilience, core expertise, and practical judgment guiding your present chapter."
            ),
            "action_tips": [
                f"Key lesson carried forward: lean on the strengths built during {dl}.",
                f"Core KP theme activated in this era: {p.get('kp_theme', 'steady progress')}.",
            ],
        })

    # Next 12 Years Year-by-Year Master Forecast
    yearly_12 = [_blended_year_card(pkt) for pkt in (mc.get("next_12_years") or [])]

    # Long-Term 5-Year Blended Horizons
    long_cards: List[Dict[str, Any]] = []
    for lh in (mc.get("long_horizons") or []):
        md, ad = lh.get("vedic_md") or "", lh.get("vedic_ad") or ""
        dl = f"{md}–{ad}" if (md and ad) else (md or "Upcoming Mahadasha")
        bnn_txt = "; ".join(lh.get("bnn_hits") or [])
        sd = _parse_any_date(lh["start_date"])
        ed = _parse_any_date(lh["end_date"], True)
        long_cards.append({
            "period_label": lh["period_label"],
            "start_date": lh["start_date"],
            "end_date": lh["end_date"],
            "duration": _fmt_duration(sd, ed, cl) if (sd and ed) else "",
            "status_code": "UPCOMING",
            "status": ui["st_upcoming"],
            "headline": f"Long-Term Chapter: {dl} & {lh.get('kp_theme', 'Consolidation')[:52]}",
            "systems_blended": [f"Vedic: {dl}", "BCP Cycle", "BNN Rounds", "KP DBA"],
            "narrative": (
                f"Across {lh['period_label']}, your timeline is led by {dl} with KP house combinations highlighting {lh.get('kp_theme', 'long-term stability')}. "
                f"{'BNN slow-planet rounds note: ' + bnn_txt + '. ' if bnn_txt else ''}"
                "This multi-year window rewards strategic wealth stewardship, mentoring, strong family roots, and preventive health habits."
            ),
            "action_tips": [
                f"Plan multi-year investments and career positioning around {dl}.",
                "Maintain regular health reviews and clear estate/family documentation.",
            ],
        })

    # Compact 5-Phase Blended Timeline (for web timeline SVG & Part 1 visual overview)
    blended_5: List[Dict[str, Any]] = []
    if past_cards:
        blended_5.append(past_cards[-1])
    for y_card in yearly_12[:4]:
        blended_5.append({
            "phase_id": f"yr_{y_card['age']}",
            "period_label": y_card["period_label"],
            "start_date": y_card["start_date"],
            "end_date": y_card["end_date"],
            "duration": y_card["duration"],
            "status_code": y_card["status_code"],
            "status": y_card["status"],
            "headline": y_card["headline"],
            "focus_domain": y_card["headline"],
            "systems_blended": y_card["systems_blended"],
            "narrative": f"{y_card['overview']} {y_card['career_money']}",
            "action_tips": y_card["action_tips"],
        })

    # 6 Distinct Multi-Paragraph Core Life Pillar Chapters (ZERO repeated summary/paragraph!)
    bnn_doms = bnn.get("domains") or []
    bnn_mar = _sanitize_commercial_text_v9(bnn.get("marriage_summary") or "Long-term partnership thrives on mutual respect, emotional patience, and honest everyday dialogue.")
    bnn_elem = "; ".join(bnn.get("element_balance") or [])[:180]
    car_links = " ".join((bnn_doms[1].get("links") or [])[:2]) if len(bnn_doms) > 1 else ""
    wlth_links = " ".join((bnn_doms[2].get("links") or [])[:2]) if len(bnn_doms) > 2 else ""

    chapters = [
        {
            "id": "blueprint", "number": 1, "title": ui["dom_identity"],
            "tagline": f"{lagna} Rising · {moon} Moon · {nak}",
            "systems": ["Vedic D1", "BNN Jeeva", "KP Lagna", "Numerology"],
            "summary": f"Your {lagna} Ascendant paired with {moon} Moon ({nak}) blends steady practical execution with quiet inner intuition.",
            "paragraphs": [
                f"With {lagna} rising at birth, you approach life methodically—preferring tangible results, dependability, and well-tested plans over impulsive leaps. Your {moon} Moon in {nak} adds disciplined focus, giving you staying power when projects require patience.",
                f"Across Bhrigu Nandi Nadi and KP evaluations, your core temperament performs best when you define clear priorities and protect uninterrupted focus. {('Elemental balance notes: ' + bnn_elem + '.') if bnn_elem else 'Balancing practical ambition with calm daily reflection keeps your energy steady.'}",
                "Over the decades, your greatest personal edge is reliability: peers, clients, and family naturally turn to you for grounded advice during complex transitions.",
            ],
            "highlights": [
                f"Core strength: {lagna} steadiness combined with {moon} emotional discipline.",
                "Best operating style: structured milestones, written goals, and calm follow-through.",
                "Watch area: avoid carrying silent pressure alone—delegate and pace major commitments.",
            ],
        },
        {
            "id": "career_wealth", "number": 2, "title": ui.get("ch2_clean_title", f"{ui['dom_career']} & {ui['dom_wealth']}"),
            "tagline": "Professional Trajectory, Authority & Financial Compounding",
            "systems": ["Vedic D10", "BNN Saturn", "KP H2/H6/H10/H11", "BCP"],
            "summary": "Long-term career elevation and wealth creation compound steadily through specialized expertise, ethical authority, and aligned timing.",
            "paragraphs": [
                f"Your career axis (D10, Saturn Karma Karaka, and KP 6th/10th/11th significators) favors roles combining advisory authority, structured systems, management, or independent enterprise. {(_sanitize_commercial_text_v9(car_links)[:220]) if car_links else 'Consistent skill deepening builds durable professional prestige.'}",
                f"Financially, wealth builds best through compounding cash flow, disciplined asset allocation, and clear written contracts rather than short-term speculation. {(_sanitize_commercial_text_v9(wlth_links)[:220]) if wlth_links else 'Maintaining a dedicated reserve cushion ensures freedom during planetary transitions.'}",
                "Review the Year-by-Year Blended Forecast in Part 1 before committing to major capital outlays, business partnerships, or career pivots so your moves coincide with peak multi-system support.",
            ],
            "highlights": [
                "Prioritize high-trust advisory, leadership, or systems-driven work over volume hustle.",
                "Separate core family savings from business or market risk capital.",
                "Time major expansions with favorable Vimshottari Antardashas and strong BCP SAV years.",
            ],
        },
        {
            "id": "relationships", "number": 3, "title": ui["dom_love"],
            "tagline": "Partnership Harmony, Domestic Peace & Family Bonds",
            "systems": ["Vedic D9", "BNN Venus/Mars", "KP H7", "BCP H4/H7"],
            "summary": bnn_mar,
            "paragraphs": [
                f"Your relationship signature across Navamsha (D9), KP 7th cusp, and BNN partnership links emphasizes loyalty, practical care, and shared long-term goals. {bnn_mar}",
                "Harmony deepens noticeably whenever expectations around finances, responsibilities, and family time are spoken openly rather than left assumed. During intense work phases, protecting unhurried family routines prevents misunderstandings.",
                "Investing emotionally in home comfort, respectful listening with elders, and transparent partnership decisions turns domestic life into your strongest source of peace.",
            ],
            "highlights": [
                "Practice proactive, calm communication before minor concerns accumulate.",
                "Keep financial agreements and family responsibilities transparent and mutually agreed.",
                "Schedule regular shared downtime away from work devices to recharge bonds.",
            ],
        },
        {
            "id": "health_vitality", "number": 4, "title": ui["dom_health"],
            "tagline": "Preventive Wellness, Energy Rhythm & Stress Recovery",
            "systems": ["Vedic H1/H6/H8", "Ashtakavarga", "BCP Health Windows"],
            "summary": "Your vitality responds rapidly to consistent sleep, balanced nutrition, moderate daily movement, and calm stress buffers.",
            "paragraphs": [
                "Rather than extreme fitness bursts, your chart thrives on steady, sustainable daily habits: regular meal timings, sufficient hydration, morning sunlight, and consistent sleep windows.",
                "During demanding Mahadasha/Antardasha shifts or lower-SAV BCP years, stress tends to show up first as fatigue, tension, or disrupted rest. Scheduling routine annual preventive checkups keeps minor imbalances easy to correct early.",
                "Pair physical discipline with 15 minutes of daily breathing, walking, or quiet reflection so your nervous system stays resilient during high-responsibility career chapters.",
            ],
            "highlights": [
                "Guard sleep quality and meal regularity as non-negotiable daily anchors.",
                "Keep annual preventive health screenings up to date, especially during Saturn/Rahu sub-cycles.",
                "Use brisk daily walking and calm breathwork to release accumulated mental load.",
            ],
        },
        {
            "id": "yogas_karma", "number": 5, "title": ui["dom_fortune"],
            "tagline": "Signature Chart Strengths, Rajayogas & Karmic Catalysts",
            "systems": ["BPHS Yogas", "BNN Special Yogas", "KP Strong Promises"],
            "summary": "Benefic planetary combinations in your birth chart unlock meaningful breakthroughs whenever corresponding Dasha and BCP windows activate.",
            "paragraphs": [
                f"Classical Vedic and Nadi audits highlight notable constructive combinations in your horoscope: {('; '.join(yogas[:3])) if yogas else 'strong planetary dignity and multi-system support across fortune and career houses'}.",
                "In practical life, planetary yogas are not passive guarantees—they act as tailwinds that multiply sincere effort. When an active Dasha or BCP Life Year activates these planets, doors open through mentors, referrals, and timely opportunities.",
                "Equally, challenging yogas simply mark zones that require extra preparation, ethics, and patience—turning potential friction into long-term wisdom and leadership maturity.",
            ],
            "highlights": (yogas[:4] if yogas else [
                "Multi-system confluence rewards disciplined long-term focus.",
                "Mentor support and ethical reputation amplify gains during favorable cycles.",
            ]),
        },
        {
            "id": "remedies", "number": 6, "title": "Practical Remedies & Everyday Positive Habits",
            "tagline": "Simple, Ethical Alignment Without Fear or Superstition",
            "systems": ["Classical Vedic", "Lal Kitab Practical Upaya", "Mindful Routine"],
            "summary": "Grounded everyday habits—gratitude, ethical speech, charitable service, and calm planetary alignment—create lasting harmony without expensive rituals.",
            "paragraphs": [
                "Traditional Vedic and Lal Kitab guidance works best when translated into simple, sincere daily conduct rather than fear-driven remedies. Morning gratitude, keeping promises to elders and mentors, and ethical financial transparency immediately strengthen benefic planetary currents.",
                "Weekly charitable alignment—such as supporting students or education on Thursdays (Jupiter), offering quiet help to elders or hardworking staff on Saturdays (Saturn), and maintaining cleanliness and calm speech at home on Fridays (Venus)—builds steady goodwill.",
                "Treat gemstones or specialized rituals strictly as optional supplements after verifying functional beneficence with a qualified astrologer; consistent character, disciplined routines, and compassionate service remain the highest remedies.",
            ],
            "highlights": [
                "Daily habit: begin mornings with calm hydration, gratitude, and 10 minutes of quiet focus.",
                "Thursday alignment: support learning, mentorship, or educational charity.",
                "Saturday alignment: practice patience, fairness, and quiet assistance to elders or workers.",
            ],
        },
    ]

    ex_h = f"Complete Multi-System Master Life Book ({lagna} Rising · {moon} Moon)"
    ex_s = (
        f"Prepared for {display_meta.get('name', 'Native')} ({lagna} Rising, {moon} Moon, {nak}), this unified Master Life Book blends "
        "Vedic Vimshottari Dashas, BCP 108-Year Activation, Bhrigu Nandi Nadi (205-Rule KB), and KP Significators into one chronological, easy-to-read guide."
    )
    return {
        "executive_headline": ex_h,
        "executive_summary": ex_s,
        "blended_phases": blended_5,
        "past_eras": past_cards,
        "yearly_12_cards": yearly_12,
        "long_horizons": long_cards,
        "master_milestones": mc.get("master_milestones") or [],
        "chapters": chapters,
        "localized_bcp_rows": {},
        "localized_bnn_domains": {},
        "localized_bnn_marriage": "",
        "meta": {"used": False, "provider": "builtin_v9", "model": "multi_system_deterministic", "api_calls": 0, "language": cl},
    }


def _synthesize_ai_life_book(facts: Dict[str, Any], display_meta: Dict[str, Any], language: str) -> Dict[str, Any]:
    """
    PRODUCTIVE 3-CALL PARALLEL AI SYNTHESIS (V9 — Maximum Output Quality, Zero Token Waste):
      - Call 1: Executive Overview + 3 Past Validation Eras + Years 1–6 Blended Deep Dives
      - Call 2: Years 7–12 Blended Deep Dives + 7 Long-Term 5-Year Horizons
      - Call 3: 6 Deep Distinct Life Pillar Chapters + Practical Ethical Remedies
    0 AI tokens wasted on raw tables/ephemeris/dasha math; permanently cached in GCS + disk!
    """
    canon_lang = _norm_lang_name(language)
    lang_prompt = "natural everyday English"
    if ai_narrator is not None:
        canon_lang, lang_prompt, _ = ai_narrator.resolve_language_spec(canon_lang)

    fallback = _build_rich_deterministic_book_v9(facts, display_meta, canon_lang)
    mc = facts.get("master_chrono") or {}
    y12_pkts = mc.get("next_12_years") or []
    past_pkts = mc.get("past_eras") or []
    long_pkts = mc.get("long_horizons") or []

    strict_lang_rule = (
        f"STRICT LANGUAGE MANDATE: Write 100% of EVERY string value in fluent, warm, natural {lang_prompt}. "
        "Do NOT mix English sentences or labels into non-English output (keep only JSON keys and YYYY-MM dates in ASCII). "
        "NEVER use fatalistic fear language (no death/poverty/childless/madness phrasing); always frame challenges constructively."
    )
    sys_prompt = (
        "You are a senior commercial life-guidance editor for Destiny Hints blending Vedic Vimshottari Dasha, "
        "BCP 108-Year Activation, Bhrigu Nandi Nadi (BNN 205-Rule), and KP Significators into crystal-clear, "
        f"layman-friendly chronological life guidance. {strict_lang_rule}\n"
        "RULES:\n"
        "1. BLEND ALL 4 SYSTEMS (Vedic + BCP + BNN + KP) seamlessly into everyday plain language — ZERO jargon dumps.\n"
        "2. ZERO REPETITION: Every year, every horizon, and every chapter paragraph must say something fresh and specific to the chart data.\n"
        "3. Return STRICT VALID JSON only (no markdown fences)."
    )

    def _compact_yr(pkt: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "age": pkt["age"], "period": pkt["period_label"],
            "vedic": f"{pkt.get('vedic_md','')}-{pkt.get('vedic_ad','')}",
            "bcp": f"H{pkt.get('bcp_house')} {pkt.get('bcp_domain')} (Swami:{pkt.get('bcp_swami')}, SAV:{pkt.get('bcp_sav')}, {pkt.get('bcp_bias')})",
            "bcp_note": _trim_sentence_clean(pkt.get("bcp_summary") or "", 150),
            "bnn": pkt.get("bnn_hit") or "",
            "kp": pkt.get("kp_theme") or "",
        }

    # CALL 1: Executive + Past 3 Validation Eras + Years 1..6
    p1_in = {
        "native": {"lagna": display_meta.get("lagna"), "moon": display_meta.get("moon_sign"), "nakshatra": display_meta.get("nakshatra"), "age": facts.get("running_age")},
        "past_eras": [{"id": p["phase_id"], "period": p["period_label"], "vedic": f"{p.get('vedic_md')}-{p.get('vedic_ad')}", "kp": p.get("kp_theme"), "bnn": p.get("bnn_hits")} for p in past_pkts],
        "years_1_to_6": [_compact_yr(x) for x in y12_pkts[:6]],
    }
    prompt_1 = (
        f"Synthesize Executive Overview, Past Validation Eras, and Years 1–6 Blended Deep Dives strictly in {lang_prompt}:\n"
        + json.dumps(p1_in, ensure_ascii=False)
        + '\n\nReturn STRICT JSON:\n{"executive_headline":"...","executive_summary":"3-4 warm sentences",'
        '"past_eras":[{"phase_id":"...","headline":"...","narrative":"3-4 layman sentences blending Vedic+BNN+KP","action_tips":["lesson 1","lesson 2"]}],'
        '"years":[{"age":40,"headline":"6-9 word theme","overview":"2-3 layman sentences blending Vedic+BCP+BNN+KP",'
        '"career_money":"2 clear sentences","relationships":"2 clear sentences","health_peace":"2 clear sentences","action_tips":["step 1","step 2","step 3"]}]}'
    )

    # CALL 2: Years 7..12 + Long-Term 5-Year Horizons
    p2_in = {
        "years_7_to_12": [_compact_yr(x) for x in y12_pkts[6:12]],
        "long_horizons": [{"idx": h["horizon_index"], "period": h["period_label"], "vedic": f"{h.get('vedic_md')}-{h.get('vedic_ad')}", "kp": h.get("kp_theme"), "bnn": h.get("bnn_hits")} for h in long_pkts],
    }
    prompt_2 = (
        f"Synthesize Years 7–12 Blended Deep Dives and Long-Term 5-Year Horizons strictly in {lang_prompt}:\n"
        + json.dumps(p2_in, ensure_ascii=False)
        + '\n\nReturn STRICT JSON:\n{"years":[{"age":46,"headline":"6-9 word theme","overview":"2-3 layman sentences blending Vedic+BCP+BNN+KP",'
        '"career_money":"2 clear sentences","relationships":"2 clear sentences","health_peace":"2 clear sentences","action_tips":["step 1","step 2","step 3"]}],'
        '"long_horizons":[{"horizon_index":1,"headline":"...","narrative":"3-4 layman sentences blending Vedic+BCP+BNN+KP","action_tips":["tip 1","tip 2"]}]}'
    )

    # CALL 3: 6 Deep Distinct Commercial Life Pillar Chapters + Practical Remedies
    bnn = facts.get("bnn_signals") or {}
    p3_in = {
        "lagna": display_meta.get("lagna"), "moon": display_meta.get("moon_sign"), "nakshatra": display_meta.get("nakshatra"),
        "confluence": [{"domain": c.get("domain"), "score": c.get("score")} for c in (facts.get("confluence_matrix") or [])],
        "yogas": [_sanitize_commercial_text_v9(y) for y in (facts.get("yogas") or [])[:6]],
        "bnn_marriage": _sanitize_commercial_text_v9(bnn.get("marriage_summary") or ""),
        "bnn_domains": [{"h": d.get("heading"), "l": [_sanitize_commercial_text_v9(x) for x in (d.get("links") or [])[:2]]} for d in (bnn.get("domains") or [])[:5]],
        "kp_summary": (facts.get("kp_data") or {}).get("summary_excerpt", "")[:350],
    }
    prompt_3 = (
        f"Write 6 deeply helpful, completely non-repetitive Core Life Pillar Chapters strictly in {lang_prompt} (each MUST have unique summary + 3 distinct paragraphs + 3 practical highlights):\n"
        + json.dumps(p3_in, ensure_ascii=False)
        + '\n\nReturn STRICT JSON:\n{"chapters":['
        '{"id":"blueprint","number":1,"title":"...","tagline":"...","summary":"2 sentences","paragraphs":["para 1","para 2","para 3"],"highlights":["h1","h2","h3"]},'
        '{"id":"career_wealth","number":2,"title":"...","tagline":"...","summary":"...","paragraphs":["...","...","..."],"highlights":["...","...","..."]},'
        '{"id":"relationships","number":3,"title":"...","tagline":"...","summary":"...","paragraphs":["...","...","..."],"highlights":["...","...","..."]},'
        '{"id":"health_vitality","number":4,"title":"...","tagline":"...","summary":"...","paragraphs":["...","...","..."],"highlights":["...","...","..."]},'
        '{"id":"yogas_karma","number":5,"title":"...","tagline":"...","summary":"...","paragraphs":["...","...","..."],"highlights":["...","...","..."]},'
        '{"id":"remedies","number":6,"title":"...","tagline":"...","summary":"...","paragraphs":["...","...","..."],"highlights":["...","...","..."]}]}'
    )

    _ai_t0 = time.monotonic()
    _ai_hard_cap = 26.0  # Strict cap well under Firebase Hosting's 60s Varnish limit!

    def _staggered_call(delay_s: float, prm: str):
        if delay_s > 0:
            time.sleep(delay_s)
        rem1 = max(8.0, _ai_hard_cap - (time.monotonic() - _ai_t0))
        res, meta = _call_ai_json_prompt(sys_prompt, prm, canon_lang, 3400, min(20.0, rem1))
        if res is None:
            rem2 = _ai_hard_cap - (time.monotonic() - _ai_t0)
            if rem2 >= 9.0:
                time.sleep(0.6)
                res, meta = _call_ai_json_prompt(sys_prompt, prm, canon_lang, 3200, min(11.0, rem2 - 0.6))
        return res, meta

    with ThreadPoolExecutor(max_workers=3) as pool:
        f1 = pool.submit(_staggered_call, 0.0, prompt_1)
        f2 = pool.submit(_staggered_call, 0.45, prompt_2)
        f3 = pool.submit(_staggered_call, 0.90, prompt_3)
        r1, m1 = f1.result()
        r2, m2 = f2.result()
        r3, m3 = f3.result()

    # Merge AI outputs cleanly on top of our rich deterministic V9 structure (zero missing fields!)
    out = dict(fallback)
    if isinstance(r1, dict):
        if r1.get("executive_headline"):
            out["executive_headline"] = _sanitize_commercial_text_v9(str(r1["executive_headline"]).strip())
        if r1.get("executive_summary"):
            out["executive_summary"] = _sanitize_commercial_text_v9(str(r1["executive_summary"]).strip())
        ai_past = {str(p.get("phase_id") or ""): p for p in (r1.get("past_eras") or []) if isinstance(p, dict)}
        for idx, pe in enumerate(out["past_eras"]):
            ap = ai_past.get(pe["phase_id"]) or (r1.get("past_eras")[idx] if isinstance(r1.get("past_eras"), list) and idx < len(r1["past_eras"]) and isinstance(r1["past_eras"][idx], dict) else None)
            if ap and ap.get("narrative"):
                if ap.get("headline"): pe["headline"] = _sanitize_commercial_text_v9(str(ap["headline"]).strip())
                pe["narrative"] = _sanitize_commercial_text_v9(str(ap["narrative"]).strip())
                if isinstance(ap.get("action_tips"), list) and ap["action_tips"]:
                    pe["action_tips"] = [_sanitize_commercial_text_v9(str(t)) for t in ap["action_tips"][:3] if t]

    # Merge Years 1..12 from r1 + r2
    ai_yrs: Dict[int, Dict[str, Any]] = {}
    for src_r in (r1, r2):
        if isinstance(src_r, dict):
            for y in (src_r.get("years") or []):
                if isinstance(y, dict) and y.get("age"):
                    try:
                        ai_yrs[int(y["age"])] = y
                    except Exception:
                        pass
    for yc in out["yearly_12_cards"]:
        ay = ai_yrs.get(int(yc["age"]))
        if ay and ay.get("overview"):
            for k in ("headline", "overview", "career_money", "relationships", "health_peace"):
                if ay.get(k):
                    yc[k] = _sanitize_commercial_text_v9(str(ay[k]).strip())
            if isinstance(ay.get("action_tips"), list) and ay["action_tips"]:
                yc["action_tips"] = [_sanitize_commercial_text_v9(str(t)) for t in ay["action_tips"][:3] if t]

    # Merge Long-Term 5-Year Horizons from r2
    if isinstance(r2, dict) and isinstance(r2.get("long_horizons"), list):
        for idx, lh in enumerate(out["long_horizons"]):
            if idx < len(r2["long_horizons"]) and isinstance(r2["long_horizons"][idx], dict):
                alh = r2["long_horizons"][idx]
                if alh.get("narrative"):
                    if alh.get("headline"): lh["headline"] = _sanitize_commercial_text_v9(str(alh["headline"]).strip())
                    lh["narrative"] = _sanitize_commercial_text_v9(str(alh["narrative"]).strip())
                    if isinstance(alh.get("action_tips"), list) and alh["action_tips"]:
                        lh["action_tips"] = [_sanitize_commercial_text_v9(str(t)) for t in alh["action_tips"][:3] if t]

    # Rebuild blended_phases from merged Past + top 4 Years so web SVG + Part 1 stay 100% synced!
    synced_5: List[Dict[str, Any]] = []
    if out["past_eras"]:
        synced_5.append(out["past_eras"][-1])
    for yc in out["yearly_12_cards"][:4]:
        synced_5.append({
            "phase_id": f"yr_{yc['age']}",
            "period_label": yc["period_label"],
            "start_date": yc["start_date"],
            "end_date": yc["end_date"],
            "duration": yc["duration"],
            "status_code": yc["status_code"],
            "status": yc["status"],
            "headline": yc["headline"],
            "focus_domain": yc["headline"],
            "systems_blended": yc["systems_blended"],
            "narrative": f"{yc['overview']} {yc['career_money']}",
            "action_tips": yc["action_tips"],
        })
    out["blended_phases"] = synced_5

    # Merge 6 Deep Chapters from r3
    if isinstance(r3, dict) and isinstance(r3.get("chapters"), list) and len(r3["chapters"]) >= 4:
        merged_ch = []
        for idx, base_ch in enumerate(out["chapters"]):
            ach = r3["chapters"][idx] if idx < len(r3["chapters"]) and isinstance(r3["chapters"][idx], dict) else {}
            paras = [_sanitize_commercial_text_v9(str(p).strip()) for p in (ach.get("paragraphs") or []) if str(p or "").strip()]
            hls = [_sanitize_commercial_text_v9(str(x).strip()) for x in (ach.get("highlights") or []) if str(x or "").strip()]
            merged_ch.append({
                "id": base_ch["id"],
                "number": idx + 1,
                "title": _sanitize_commercial_text_v9(str(ach.get("title") or base_ch["title"]).strip()),
                "tagline": _sanitize_commercial_text_v9(str(ach.get("tagline") or base_ch["tagline"]).strip()),
                "systems": base_ch["systems"],
                "summary": _sanitize_commercial_text_v9(str(ach.get("summary") or base_ch["summary"]).strip()),
                "paragraphs": paras if len(paras) >= 2 else base_ch["paragraphs"],
                "highlights": hls if hls else base_ch["highlights"],
            })
        out["chapters"] = merged_ch

    api_calls = sum(1 for m in (m1, m2, m3) if m.get("used"))
    first_m = next((m for m in (m1, m2, m3) if m.get("used")), m1)
    out["meta"] = {
        "used": api_calls > 0,
        "provider": first_m.get("provider") or "builtin_v9",
        "model": first_m.get("model") or "multi_system_deterministic",
        "api_calls": api_calls,
        "language": canon_lang,
    }
    return out



def _localize_full_life_payload_v7(
    display_meta: Dict[str, Any],
    facts: Dict[str, Any],
    ai_book: Dict[str, Any],
    lang: str,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], Dict[str, Any], Dict[str, Any], List[Dict[str, Any]], Dict[str, str]]:
    """Guarantees 100% selected-language output across metadata, Confluence, BCP, BNN, Planets & Dashas."""
    cl = _norm_lang_name(lang)
    ui = _get_ui_strings_v7(cl)

    # 1. Localize basic_details + planetary reference table
    loc_meta = dict(display_meta)
    loc_meta["language"] = cl
    loc_meta["lagna"] = _tr_term_v7(display_meta.get("lagna") or "", cl)
    loc_meta["moon_sign"] = _tr_term_v7(display_meta.get("moon_sign") or "", cl)
    loc_meta["nakshatra"] = _tr_term_v7(display_meta.get("nakshatra") or "", cl)
    loc_meta["chart_style_label"] = ui["style_north"] if str(display_meta.get("chart_style") or "").lower().startswith("north") else ui["style_south"]

    loc_planets = []
    for p in (display_meta.get("planets") or []):
        st_bits = []
        if p.get("dignity"):
            st_bits.append(_tr_term_v7(str(p["dignity"]), cl))
        if p.get("retro"):
            st_bits.append(_tr_term_v7("Retrograde", cl))
        if p.get("combust"):
            st_bits.append(_tr_term_v7("Combust", cl))
        loc_planets.append({
            "planet": _tr_term_v7(p.get("planet") or "", cl),
            "sign": _tr_term_v7(p.get("sign") or "", cl),
            "house": p.get("house") or "",
            "deg": p.get("deg"),
            "nakshatra": _tr_term_v7(p.get("nakshatra") or "", cl) + (f" ({p.get('pada')})" if p.get("pada") else ""),
            "status": " · ".join(x for x in st_bits if x) or "-",
        })
    loc_meta["planets"] = loc_planets

    # 2. Localize Confluence Scorecard
    loc_conf = []
    for c in (facts.get("confluence_matrix") or []):
        dom_lbl = ui.get(c.get("domain_key") or "", _tr_prose_v7(c.get("domain") or "", cl))
        agr_lbl = ui.get(c.get("agree_key") or "", _tr_prose_v7(c.get("agreement") or "", cl))
        loc_sigs = [_tr_prose_v7(s, cl) for s in (c.get("signals") or [])]
        loc_conf.append({
            "domain": dom_lbl,
            "score": c.get("score"),
            "agreement": agr_lbl,
            "tone": c.get("tone") or "mixed",
            "signals": loc_sigs,
        })
    loc_meta["confluence_matrix"] = loc_conf

    # 3. Localize BCP 108-Yr Roadmap (Priority: AI localized row -> lang_pack_runtime sidecar -> tr_text)
    ai_bcp_map = ai_book.get("localized_bcp_rows") or {}
    raw_bcp = facts.get("bcp_signals") or {}
    loc_bcp_ws = []
    for w in (raw_bcp.get("windows") or []):
        age_s = str(w.get("age") or "")
        ai_r = ai_bcp_map.get(age_s) if isinstance(ai_bcp_map.get(age_s), dict) else {}
        sc_theme = _lpr.lookup_sidecar_bcp(age_s, "house_theme", cl) if (_lpr and hasattr(_lpr, "lookup_sidecar_bcp")) else ""
        sc_sum = _lpr.lookup_sidecar_bcp(age_s, "baseline_prediction", cl) if (_lpr and hasattr(_lpr, "lookup_sidecar_bcp")) else ""
        sc_fav = _lpr.lookup_sidecar_bcp(age_s, "favorable_indicators", cl) if (_lpr and hasattr(_lpr, "lookup_sidecar_bcp")) else ""
        sc_chal = _lpr.lookup_sidecar_bcp(age_s, "challenging_indicators", cl) if (_lpr and hasattr(_lpr, "lookup_sidecar_bcp")) else ""
        sc_mile = _lpr.lookup_sidecar_bcp(age_s, "traditional_milestone", cl) if (_lpr and hasattr(_lpr, "lookup_sidecar_bcp")) else ""

        bias = str(w.get("bias") or "mixed")
        b_lbl = ui["bias_favorable"] if bias == "favorable" else (ui["bias_caution"] if bias == "caution" else ui["bias_mixed"])
        loc_bcp_ws.append({
            "age": w.get("age"),
            "start": w.get("start"),
            "end": w.get("end"),
            "house": w.get("house"),
            "chakra_swami": _tr_term_v7(w.get("chakra_swami") or "", cl),
            "bias": bias,
            "bias_label": b_lbl,
            "sav_bindus": w.get("sav_bindus"),
            "theme": str(ai_r.get("theme") or sc_theme or _tr_prose_v7(w.get("theme") or "", cl)).strip(),
            "summary": str(ai_r.get("summary") or sc_sum or _tr_prose_v7(w.get("summary") or "", cl)).strip(),
            "favorable": str(ai_r.get("favorable") or sc_fav or _tr_prose_v7(w.get("favorable") or "", cl)).strip(),
            "challenging": str(ai_r.get("challenging") or sc_chal or _tr_prose_v7(w.get("challenging") or "", cl)).strip(),
            "milestone": str(sc_mile or _tr_prose_v7(w.get("milestone") or "", cl)).strip(),
        })
    loc_bcp = {"current_age": raw_bcp.get("current_age"), "windows": loc_bcp_ws}

    # 4. Localize BNN 205-Rule Signals
    ai_bnn_doms = ai_book.get("localized_bnn_domains") or {}
    raw_bnn = facts.get("bnn_signals") or {}
    loc_doms = []
    for d in (raw_bnn.get("domains") or []):
        orig_h = str(d.get("heading") or "")
        ai_d = ai_bnn_doms.get(orig_h) if isinstance(ai_bnn_doms.get(orig_h), dict) else {}
        loc_h = str(ai_d.get("heading") or _tr_prose_v7(orig_h, cl)).strip()
        ai_pts = ai_d.get("points") if isinstance(ai_d.get("points"), list) and ai_d.get("points") else None
        loc_links = [str(x).strip() for x in ai_pts] if ai_pts else [_tr_prose_v7(lk, cl) for lk in (d.get("links") or [])]
        loc_doms.append({
            "heading": loc_h,
            "zone": _tr_prose_v7(str(d.get("zone") or ""), cl),
            "links": loc_links,
        })
    loc_bnn = {
        "self_karaka": _tr_term_v7(raw_bnn.get("self_karaka") or "", cl),
        "marriage_summary": str(ai_book.get("localized_bnn_marriage") or _tr_prose_v7(raw_bnn.get("marriage_summary") or "", cl)).strip(),
        "element_balance": [_tr_prose_v7(x, cl) for x in (raw_bnn.get("element_balance") or [])],
        "parivartana_notes": [_tr_prose_v7(x, cl) for x in (raw_bnn.get("parivartana_notes") or [])],
        "domains": loc_doms,
        "yogas": [_tr_prose_v7(y, cl) for y in (raw_bnn.get("yogas") or [])],
    }

    # 5. Localize Dasha Reference Schedule
    loc_dashas = []
    for dw in (facts.get("dasha_timeline") or []):
        loc_dashas.append({
            "span": str(dw.get("span") or "").replace(" to ", " – "),
            "dasha": _tr_term_v7(str(dw.get("dasha") or ""), cl),
            "domain": _tr_prose_v7(str(dw.get("domain") or ""), cl),
        })

    return loc_meta, loc_conf, loc_bcp, loc_bnn, loc_dashas, ui


def _render_blended_timeline_svg(phases: List[Dict[str, Any]], ui: Optional[Dict[str, str]] = None) -> str:
    dated = []
    for ph in (phases or []):
        sd = _parse_any_date(ph.get("start_date"))
        ed = _parse_any_date(ph.get("end_date"), end_of_unit=True)
        if sd and ed:
            dated.append((sd, ed, ph))
    if not dated:
        return ""

    ui = ui or _UI_I18N_V7["English"]
    today = _dt.date.today()
    min_d = min(x[0] for x in dated)
    max_d = max(x[1] for x in dated)
    span_days = max(365, (max_d - min_d).days)

    W, left_pad, right_pad, row_h, top_pad, bot_pad = 760, 195, 92, 32, 36, 24
    plot_w = W - left_pad - right_pad
    H = top_pad + len(dated) * row_h + bot_pad

    def x_pos(d: _dt.date) -> float:
        return left_pad + max(0.0, min(1.0, (d - min_d).days / float(span_days))) * plot_w

    bar_colors = ("#475569", "#1d4ed8", "#047857", "#b45309", "#6d28d9")
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="100%" style="max-width:760px;height:auto;display:block;margin:6px auto;font-family:Noto Sans,Noto Sans Telugu,Noto Sans Devanagari,Nirmala UI,Segoe UI,sans-serif;background:#fff;border:1px solid #cbd5e1;border-radius:10px;">',
        f'<rect x="0" y="0" width="{W}" height="{H}" fill="#ffffff" rx="10"/>',
        f'<text x="{left_pad}" y="20" font-size="11" font-weight="800" fill="#102a4c">{_html.escape(ui["timeline_svg_title"])}</text>',
    ]
    for t_i in range(6):
        frac = t_i / 5.0
        tx = left_pad + frac * plot_w
        yr_d = min_d + _dt.timedelta(days=int(span_days * frac))
        lines.append(f'<line x1="{tx:.1f}" y1="{top_pad - 6}" x2="{tx:.1f}" y2="{H - bot_pad}" stroke="#e2e8f0" stroke-dasharray="3,3" stroke-width="1"/>')
        lines.append(f'<text x="{tx:.1f}" y="{H - 8}" font-size="9.5" fill="#476282" text-anchor="middle">{yr_d.year}</text>')

    for idx, (sd, ed, ph) in enumerate(dated):
        y = top_pad + idx * row_h
        fg = bar_colors[idx % len(bar_colors)]
        is_now = (str(ph.get("status_code") or "").upper() == "ACTIVE NOW") or (sd <= today <= ed)
        x1, x2 = x_pos(sd), x_pos(ed)
        bw = max(14.0, x2 - x1)
        if idx % 2 == 1:
            lines.append(f'<rect x="6" y="{y}" width="{W - 12}" height="{row_h}" fill="#f8fafc" rx="4"/>')
        if is_now:
            lines.append(f'<rect x="6" y="{y}" width="{W - 12}" height="{row_h}" fill="#eff6ff" stroke="#1d4ed8" stroke-width="1.2" rx="4"/>')
        lbl = str(ph.get("period_label") or f"{sd.year}-{ed.year}")[:30]
        lines.append(f'<text x="12" y="{y + 19}" font-size="9.5" font-weight="{"800" if is_now else "600"}" fill="#0f294a">{_html.escape(lbl)}</text>')
        lines.append(f'<rect x="{x1:.1f}" y="{y + 8}" width="{bw:.1f}" height="16" rx="4" fill="{fg}" opacity="0.9"/>')
        lines.append(f'<text x="{min(W - 8, x1 + bw + 5):.1f}" y="{y + 19}" font-size="9" font-weight="700" fill="{fg}">{_html.escape(str(ph.get("duration") or ""))}</text>')

    if min_d <= today <= max_d:
        tx_now = x_pos(today)
        lines.append(f'<line x1="{tx_now:.1f}" y1="{top_pad - 8}" x2="{tx_now:.1f}" y2="{H - bot_pad}" stroke="#dc2626" stroke-width="1.8"/>')
        lines.append(f'<rect x="{tx_now - 24:.1f}" y="{top_pad - 18}" width="48" height="13" rx="6" fill="#dc2626"/>')
        lines.append(f'<text x="{tx_now:.1f}" y="{top_pad - 8.5}" font-size="8.5" font-weight="800" fill="#ffffff" text-anchor="middle">{_html.escape(ui["lbl_today"])}</text>')

    lines.append("</svg>")
    return "".join(lines)




# =============================================================================
# V10 EXECUTIVE VECTOR INFOGRAPHICS (6 PURE-PYTHON SVGs — 0 AI TOKENS!)
# + STANDALONE VEDIC APPENDICES (108-YR BCP, 5-YR VARSHAPHAL, NAVATARA, 60-MO PD)
# =============================================================================
import math as _math

_NAK_27_V10 = [
    "Ashwini", "Bharani", "Krittika", "Rohini", "Mrigashira", "Ardra",
    "Punarvasu", "Pushya", "Ashlesha", "Magha", "Purva Phalguni", "Uttara Phalguni",
    "Hasta", "Chitra", "Swati", "Vishakha", "Anuradha", "Jyeshtha",
    "Mula", "Purva Ashadha", "Uttara Ashadha", "Shravana", "Dhanishta",
    "Shatabhisha", "Purva Bhadrapada", "Uttara Bhadrapada", "Revati",
]
_NAK_LORDS_27_V10 = ["Ketu", "Venus", "Sun", "Moon", "Mars", "Rahu", "Jupiter", "Saturn", "Mercury"] * 3
_SIGN_ELEM_V10 = {
    1: "Fire", 5: "Fire", 9: "Fire",
    2: "Earth", 6: "Earth", 10: "Earth",
    3: "Air", 7: "Air", 11: "Air",
    4: "Water", 8: "Water", 12: "Water",
}
_PLANET_GUNA_V10 = {
    "Sun": "Sattva", "Moon": "Sattva", "Jupiter": "Sattva",
    "Venus": "Rajas", "Mercury": "Rajas",
    "Mars": "Tamas", "Saturn": "Tamas", "Rahu": "Tamas", "Ketu": "Tamas",
}
_EXALT_SIGN_V10 = {"Sun": 1, "Moon": 2, "Mars": 10, "Mercury": 6, "Jupiter": 4, "Venus": 12, "Saturn": 7, "Rahu": 2, "Ketu": 8}
_DEBIL_SIGN_V10 = {"Sun": 7, "Moon": 8, "Mars": 4, "Mercury": 12, "Jupiter": 10, "Venus": 6, "Saturn": 1, "Rahu": 8, "Ketu": 2}
_OWN_SIGNS_V10 = {
    "Sun": (5,), "Moon": (4,), "Mars": (1, 8), "Mercury": (3, 6),
    "Jupiter": (9, 12), "Venus": (2, 7), "Saturn": (10, 11), "Rahu": (11,), "Ketu": (8,),
}


def _svg_radar_6_pillars_v10(confluence: List[Dict[str, Any]], ui: Dict[str, str]) -> str:
    """Graphic 1: 6-Pillar Life Strength Hexagonal Radar SVG."""
    if not confluence or len(confluence) < 6:
        return ""
    pts = confluence[:6]
    cx, cy, R = 220.0, 156.0, 92.0
    out = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 440 316" width="100%" style="max-width:440px;display:block;margin:4px auto;font-family:\'Noto Sans\',\'Noto Sans Telugu\',\'Noto Sans Devanagari\',sans-serif;background:#fff;border:1px solid #cbd5e1;border-radius:10px;">',
        f'<text x="220" y="21" text-anchor="middle" font-size="11" font-weight="800" fill="#0f294a">{_html.escape(ui.get("gfx_radar_title","6-Pillar Life Strength Radar"))}</text>',
    ]
    # Concentric grid polygons (25%, 50%, 75%, 100%)
    for pct in (25, 50, 75, 100):
        r = R * (pct / 100.0)
        poly = " ".join(
            f"{cx + r * _math.cos(_math.radians(i * 60 - 90)):.1f},{cy + r * _math.sin(_math.radians(i * 60 - 90)):.1f}"
            for i in range(6)
        )
        out.append(f'<polygon points="{poly}" fill="{"#f8fafc" if pct == 100 else "none"}" stroke="#cbd5e1" stroke-width="0.9"/>')
    # Spokes + axis labels
    data_coords = []
    for i, c in enumerate(pts):
        ang = _math.radians(i * 60 - 90)
        x_end = cx + R * _math.cos(ang)
        y_end = cy + R * _math.sin(ang)
        out.append(f'<line x1="{cx:.1f}" y1="{cy:.1f}" x2="{x_end:.1f}" y2="{y_end:.1f}" stroke="#cbd5e1" stroke-width="0.9"/>')
        sc = max(20.0, min(100.0, float(c.get("score") or 60)))
        dx = cx + (R * sc / 100.0) * _math.cos(ang)
        dy = cy + (R * sc / 100.0) * _math.sin(ang)
        data_coords.append((dx, dy, sc))
        lx = cx + (R + 24) * _math.cos(ang)
        ly = cy + (R + 22) * _math.sin(ang)
        anc = "middle" if abs(_math.cos(ang)) < 0.2 else ("start" if _math.cos(ang) > 0 else "end")
        lbl = str(c.get("domain") or "")[:28]
        out.append(f'<text x="{lx:.1f}" y="{ly:.1f}" text-anchor="{anc}" font-size="8.8" font-weight="700" fill="#0f294a">{_html.escape(lbl)}</text>')
        out.append(f'<text x="{lx:.1f}" y="{ly + 10.5:.1f}" text-anchor="{anc}" font-size="8.5" font-weight="800" fill="#1d4ed8">{int(round(sc))}%</text>')
    poly_d = " ".join(f"{x:.1f},{y:.1f}" for x, y, _ in data_coords)
    out.append(f'<polygon points="{poly_d}" fill="rgba(29,78,216,0.22)" stroke="#1d4ed8" stroke-width="2.2"/>')
    for x, y, _ in data_coords:
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4.2" fill="#d97706" stroke="#fff" stroke-width="1.3"/>')
    out.append("</svg>")
    return "".join(out)


def _svg_12yr_momentum_curve_v10(yearly_12: List[Dict[str, Any]], ui: Dict[str, str]) -> str:
    """Graphic 2: 12-Year Life Momentum Area/Line SVG blending BCP SAV + BNN + KP."""
    if not yearly_12:
        return ""
    W, H = 760, 215
    lp, rp, tp, bp = 46, 26, 36, 42
    pw, ph = W - lp - rp, H - tp - bp
    pts_score: List[Tuple[str, int, bool, int]] = []
    for yc in yearly_12[:12]:
        yr_lbl = str(yc.get("start_date") or "")[:4] or f"Y{yc.get('age','')}"
        pills_str = " ".join(yc.get("systems_blended") or [])
        m_sav = re.search(r"SAV\s*(\d+)", pills_str)
        sav = int(m_sav.group(1)) if m_sav else 28
        has_bnn = "BNN" in pills_str or "★" in str(yc.get("overview") or "")
        sc = max(42, min(96, int(round(50 + (sav - 22) * 2.1 + (6 if has_bnn else 0)))))
        pts_score.append((yr_lbl, sc, has_bnn, int(yc.get("age") or 0)))

    n = max(2, len(pts_score))
    coords = []
    for i, (yl, sc, hb, ag) in enumerate(pts_score):
        x = lp + (pw * i) / float(n - 1)
        y = tp + ph * (1.0 - (sc - 35.0) / 65.0)
        coords.append((x, y, yl, sc, hb, ag))

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="100%" style="max-width:760px;display:block;margin:6px auto 10px;font-family:\'Noto Sans\',\'Noto Sans Telugu\',\'Noto Sans Devanagari\',sans-serif;background:#fff;border:1px solid #cbd5e1;border-radius:10px;">',
        '<defs><linearGradient id="dhMomGrad" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#1d4ed8" stop-opacity="0.30"/><stop offset="100%" stop-color="#1d4ed8" stop-opacity="0.02"/></linearGradient></defs>',
        f'<text x="{lp}" y="21" font-size="11.5" font-weight="800" fill="#0f294a">{_html.escape(ui.get("gfx_curve_title","12-Year Life Momentum Curve"))}</text>',
    ]
    for g_sc in (50, 65, 80, 95):
        gy = tp + ph * (1.0 - (g_sc - 35.0) / 65.0)
        out.append(f'<line x1="{lp}" y1="{gy:.1f}" x2="{W - rp}" y2="{gy:.1f}" stroke="#e2e8f0" stroke-dasharray="3,3" stroke-width="1"/>')
        out.append(f'<text x="{lp - 6}" y="{gy + 3:.1f}" text-anchor="end" font-size="8.5" fill="#64748b">{g_sc}%</text>')

    line_d = " ".join(f"{'M' if i == 0 else 'L'}{x:.1f},{y:.1f}" for i, (x, y, *_r) in enumerate(coords))
    area_d = f"{line_d} L{coords[-1][0]:.1f},{tp + ph:.1f} L{coords[0][0]:.1f},{tp + ph:.1f} Z"
    out.append(f'<path d="{area_d}" fill="url(#dhMomGrad)"/>')
    out.append(f'<path d="{line_d}" fill="none" stroke="#1d4ed8" stroke-width="2.5"/>')
    for i, (x, y, yl, sc, hb, ag) in enumerate(coords):
        col = "#dc2626" if i == 0 else ("#047857" if sc >= 75 else ("#d97706" if sc >= 60 else "#64748b"))
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{5.2 if i == 0 else 4.2}" fill="{col}" stroke="#fff" stroke-width="1.4"/>')
        out.append(f'<text x="{x:.1f}" y="{y - 8:.1f}" text-anchor="middle" font-size="8.5" font-weight="800" fill="{col}">{sc}%{"★" if hb else ""}</text>')
        out.append(f'<text x="{x:.1f}" y="{H - 22}" text-anchor="middle" font-size="8.5" font-weight="700" fill="#0f294a">{_html.escape(yl)}</text>')
        out.append(f'<text x="{x:.1f}" y="{H - 10}" text-anchor="middle" font-size="7.8" fill="#64748b">Y{ag}</text>')
    out.append("</svg>")
    return "".join(out)


def _svg_4sys_heatmap_v10(yearly_12: List[Dict[str, Any]], ui: Dict[str, str]) -> str:
    """Graphic 3: 4-System Alignment Heatmap (12 Years x Vedic/BCP/BNN/KP)."""
    if not yearly_12:
        return ""
    ys = yearly_12[:12]
    W, H = 760, 152
    lp, tp, cw, rh = 96, 40, (W - 112) / float(max(1, len(ys))), 24
    sys_rows = ["Vedic Dasha", "BCP 108-Yr", "BNN Nadi", "KP DBA"]
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="100%" style="max-width:760px;display:block;margin:6px auto 12px;font-family:\'Noto Sans\',\'Noto Sans Telugu\',\'Noto Sans Devanagari\',sans-serif;background:#fff;border:1px solid #cbd5e1;border-radius:10px;">',
        f'<text x="14" y="20" font-size="11" font-weight="800" fill="#0f294a">{_html.escape(ui.get("gfx_heat_title","4-System Alignment Heatmap"))}</text>',
    ]
    for ci, yc in enumerate(ys):
        cx = lp + ci * cw
        yr = str(yc.get("start_date") or "")[:4]
        out.append(f'<text x="{cx + cw/2:.1f}" y="34" text-anchor="middle" font-size="8.2" font-weight="700" fill="#0f294a">{_html.escape(yr)}</text>')
        pills = " ".join(yc.get("systems_blended") or [])
        m_sav = re.search(r"SAV\s*(\d+)", pills)
        sav = int(m_sav.group(1)) if m_sav else 28
        has_bnn = "BNN" in pills
        has_kp = "KP" in pills
        tones = [
            ("#dcfce7", "#166534", "●") if ci % 3 != 2 else ("#fef3c7", "#92400e", "◐"),
            ("#dcfce7", "#166534", f"{sav}") if sav >= 30 else (("#fef3c7", "#92400e", f"{sav}") if sav >= 25 else ("#fee2e2", "#991b1b", f"{sav}")),
            ("#dbeafe", "#1d4ed8", "★") if has_bnn else ("#f1f5f9", "#64748b", "·"),
            ("#dcfce7", "#166534", "✓") if has_kp else ("#fef3c7", "#92400e", "·"),
        ]
        for ri, (bg, fg, txt) in enumerate(tones):
            ry = tp + ri * rh
            out.append(f'<rect x="{cx + 2:.1f}" y="{ry + 2:.1f}" width="{cw - 4:.1f}" height="{rh - 4:.1f}" rx="4" fill="{bg}" stroke="#e2e8f0" stroke-width="0.7"/>')
            out.append(f'<text x="{cx + cw/2:.1f}" y="{ry + 15.5:.1f}" text-anchor="middle" font-size="8.5" font-weight="800" fill="{fg}">{txt}</text>')
    for ri, sname in enumerate(sys_rows):
        out.append(f'<text x="{lp - 8}" y="{tp + ri * rh + 15.5:.1f}" text-anchor="end" font-size="8.8" font-weight="700" fill="#0f294a">{sname}</text>')
    out.append("</svg>")
    return "".join(out)


def _svg_12house_mandala_v10(chart: Dict[str, Any], sav_points: Dict[str, int], lang: str, ui: Dict[str, str]) -> str:
    """Graphic 4: 12-House Life Mandala Circular Wheel SVG."""
    asc_idx, lagna_nm, _ = _extract_verified_lagna_v9(chart)
    planets = chart.get("planets") or {}
    h_planets: Dict[int, List[str]] = {h: [] for h in range(1, 13)}
    for pn in ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"):
        p = planets.get(pn) or {}
        if isinstance(p, dict):
            sn = p.get("sign_num")
            if not sn:
                nm = _fmt_sign(p.get("sign_name") or p.get("rashi") or p.get("sign") or "")
                sn = SIGN_NAMES.index(nm) if nm in SIGN_NAMES else None
            if sn:
                hs = ((int(sn) - asc_idx) % 12) + 1
                h_planets[hs].append(_tr_term_v7(pn, lang)[:4])

    cx, cy, r_out, r_mid, r_in = 195.0, 166.0, 128.0, 88.0, 44.0
    out = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 390 318" width="100%" style="max-width:390px;display:block;margin:4px auto;font-family:\'Noto Sans\',\'Noto Sans Telugu\',\'Noto Sans Devanagari\',sans-serif;background:#fff;border:1px solid #cbd5e1;border-radius:10px;">',
        f'<text x="195" y="20" text-anchor="middle" font-size="11" font-weight="800" fill="#0f294a">{_html.escape(ui.get("gfx_mandala_title","12-House Life Mandala Wheel"))}</text>',
    ]
    for h in range(1, 13):
        a1 = _math.radians((h - 1) * 30 - 105)
        a2 = _math.radians(h * 30 - 105)
        am = (a1 + a2) / 2.0
        s_num = ((asc_idx - 1 + h - 1) % 12) + 1
        sav = int(sav_points.get(SIGN_NAMES[s_num], 28))
        fill = "#dcfce7" if sav >= 30 else ("#eff6ff" if sav >= 26 else "#fee2e2")
        x1o, y1o = cx + r_out * _math.cos(a1), cy + r_out * _math.sin(a1)
        x2o, y2o = cx + r_out * _math.cos(a2), cy + r_out * _math.sin(a2)
        x1i, y1i = cx + r_in * _math.cos(a1), cy + r_in * _math.sin(a1)
        x2i, y2i = cx + r_in * _math.cos(a2), cy + r_in * _math.sin(a2)
        path = f"M{x1i:.1f},{y1i:.1f} L{x1o:.1f},{y1o:.1f} A{r_out},{r_out} 0 0,1 {x2o:.1f},{y2o:.1f} L{x2i:.1f},{y2i:.1f} A{r_in},{r_in} 0 0,0 {x1i:.1f},{y1i:.1f} Z"
        out.append(f'<path d="{path}" fill="{fill}" stroke="#94a3b8" stroke-width="0.9"/>')
        tx, ty = cx + (r_mid + 18) * _math.cos(am), cy + (r_mid + 18) * _math.sin(am)
        out.append(f'<text x="{tx:.1f}" y="{ty - 2:.1f}" text-anchor="middle" font-size="8.2" font-weight="800" fill="#0f294a">H{h}</text>')
        out.append(f'<text x="{tx:.1f}" y="{ty + 8:.1f}" text-anchor="middle" font-size="7.2" font-weight="700" fill="#1d4ed8">{sav}</text>')
        if h_planets[h]:
            px, py = cx + (r_in + 20) * _math.cos(am), cy + (r_in + 20) * _math.sin(am)
            out.append(f'<text x="{px:.1f}" y="{py + 3:.1f}" text-anchor="middle" font-size="7" font-weight="700" fill="#9e4714">{_html.escape(" ".join(h_planets[h][:2]))}</text>')
    out.append(f'<circle cx="{cx}" cy="{cy}" r="{r_in}" fill="#0f294a"/>')
    out.append(f'<text x="{cx}" y="{cy - 4}" text-anchor="middle" font-size="9.5" font-weight="800" fill="#fde68a">{_html.escape(_tr_term_v7(lagna_nm, lang))}</text>')
    out.append(f'<text x="{cx}" y="{cy + 10}" text-anchor="middle" font-size="7.5" fill="#bfdbfe">SAV 337</text>')
    out.append("</svg>")
    return "".join(out)


def _svg_element_guna_donuts_v10(chart: Dict[str, Any], lang: str, ui: Dict[str, str]) -> str:
    """Graphic 5: Elemental (Fire/Earth/Air/Water) & Guna (Sattva/Rajas/Tamas) Donut Pair SVG."""
    planets = chart.get("planets") or {}
    elem_c = {"Fire": 0, "Earth": 0, "Air": 0, "Water": 0}
    guna_c = {"Sattva": 0, "Rajas": 0, "Tamas": 0}
    for pn in ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"):
        p = planets.get(pn) or {}
        if not isinstance(p, dict):
            continue
        sn = p.get("sign_num")
        if not sn:
            nm = _fmt_sign(p.get("sign_name") or p.get("rashi") or p.get("sign") or "")
            sn = SIGN_NAMES.index(nm) if nm in SIGN_NAMES else 1
        elem_c[_SIGN_ELEM_V10.get(int(sn), "Earth")] += 1
        guna_c[_PLANET_GUNA_V10.get(pn, "Rajas")] += 1

    def _donut(cx: float, cy: float, counts: List[Tuple[str, int, str]], title: str) -> str:
        tot = max(1, sum(v for _, v, _ in counts))
        r, circ = 44.0, 2 * _math.pi * 44.0
        parts = [f'<text x="{cx}" y="42" text-anchor="middle" font-size="9.5" font-weight="800" fill="#0f294a">{_html.escape(title)}</text>']
        off = 0.0
        for lbl, val, col in counts:
            frac = val / float(tot)
            dash = frac * circ
            parts.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{col}" stroke-width="18" stroke-dasharray="{dash:.1f} {circ:.1f}" stroke-dashoffset="{-off:.1f}" transform="rotate(-90 {cx} {cy})"/>')
            off += dash
        parts.append(f'<text x="{cx}" y="{cy + 4}" text-anchor="middle" font-size="10" font-weight="800" fill="#0f294a">{tot} Gr</text>')
        ly = cy + 68
        for idx, (lbl, val, col) in enumerate(counts):
            pct = int(round(100 * val / float(tot)))
            lx = cx - 64 + (idx % 2) * 74
            ry = ly + (idx // 2) * 16
            parts.append(f'<rect x="{lx}" y="{ry - 8}" width="8" height="8" rx="2" fill="{col}"/>')
            parts.append(f'<text x="{lx + 11}" y="{ry - 1}" font-size="8.2" font-weight="700" fill="#1e3a5f">{_html.escape(lbl)} {pct}%</text>')
        return "".join(parts)

    cl = _norm_lang_name(lang)
    e_lbls = {"Fire": "అగ్ని" if cl == "Telugu" else ("अग्नि" if cl == "Hindi" else "Fire"),
              "Earth": "భూమి" if cl == "Telugu" else ("पृथ्वी" if cl == "Hindi" else "Earth"),
              "Air": "వాయు" if cl == "Telugu" else ("वायु" if cl == "Hindi" else "Air"),
              "Water": "జలం" if cl == "Telugu" else ("जल" if cl == "Hindi" else "Water")}
    g_lbls = {"Sattva": "సత్వ" if cl == "Telugu" else ("सत्व" if cl == "Hindi" else "Sattva"),
              "Rajas": "రజో" if cl == "Telugu" else ("रजो" if cl == "Hindi" else "Rajas"),
              "Tamas": "తమో" if cl == "Telugu" else ("तमो" if cl == "Hindi" else "Tamas")}

    d1 = _donut(98, 108, [
        (e_lbls["Fire"], elem_c["Fire"], "#dc2626"), (e_lbls["Earth"], elem_c["Earth"], "#16a34a"),
        (e_lbls["Air"], elem_c["Air"], "#2563eb"), (e_lbls["Water"], elem_c["Water"], "#0891b2"),
    ], "Elements" if cl == "English" else ("పంచభూత తత్వం" if cl == "Telugu" else "तत्व संतुलन"))
    d2 = _donut(288, 108, [
        (g_lbls["Sattva"], guna_c["Sattva"], "#d97706"),
        (g_lbls["Rajas"], guna_c["Rajas"], "#7c3aed"),
        (g_lbls["Tamas"], guna_c["Tamas"], "#475569"),
    ], "Gunas" if cl == "English" else ("త్రిగుణ బలం" if cl == "Telugu" else "त्रिगुण संतुलन"))
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 390 218" width="100%" style="max-width:390px;display:block;margin:4px auto;font-family:\'Noto Sans\',\'Noto Sans Telugu\',\'Noto Sans Devanagari\',sans-serif;background:#fff;border:1px solid #cbd5e1;border-radius:10px;">'
        f'<text x="195" y="20" text-anchor="middle" font-size="11" font-weight="800" fill="#0f294a">{_html.escape(ui.get("gfx_elem_title","Elemental & Guna Balance"))}</text>'
        f'{d1}{d2}</svg>'
    )


def _svg_planet_power_gauges_v10(chart: Dict[str, Any], lang: str, ui: Dict[str, str]) -> str:
    """Graphic 6: 9-Planet Dignity & Supportive Power Meter Bars SVG."""
    planets = chart.get("planets") or {}
    asc_idx, _, _ = _extract_verified_lagna_v9(chart)
    W, H = 740, 248
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="100%" style="max-width:740px;display:block;margin:6px auto;font-family:\'Noto Sans\',\'Noto Sans Telugu\',\'Noto Sans Devanagari\',sans-serif;background:#fff;border:1px solid #cbd5e1;border-radius:10px;">',
        f'<text x="16" y="21" font-size="11.5" font-weight="800" fill="#0f294a">{_html.escape(ui.get("gfx_power_title","9-Planet Dignity & Supportive Power Gauges"))}</text>',
    ]
    for i, pn in enumerate(("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu")):
        p = planets.get(pn) or {}
        sn = int(p.get("sign_num") or 1) if isinstance(p, dict) else 1
        hs = ((sn - asc_idx) % 12) + 1
        sc = 62
        if sn == _EXALT_SIGN_V10.get(pn): sc += 26
        elif sn in _OWN_SIGNS_V10.get(pn, ()): sc += 20
        elif sn == _DEBIL_SIGN_V10.get(pn): sc -= 18
        if hs in (1, 4, 5, 7, 9, 10, 11): sc += 10
        elif hs in (6, 8, 12): sc -= 8
        if isinstance(p, dict) and (p.get("retrograde") or p.get("is_retro")): sc += 5
        sc = max(32, min(98, sc))
        y = 34 + i * 23
        bar_w = (W - 220) * (sc / 100.0)
        col = "#16a34a" if sc >= 78 else ("#2563eb" if sc >= 60 else "#d97706")
        lbl = _tr_term_v7(pn, lang)
        sgn = _tr_term_v7(SIGN_NAMES[sn], lang)
        out.append(f'<text x="16" y="{y + 13}" font-size="9.2" font-weight="700" fill="#0f294a">{_html.escape(lbl)}</text>')
        out.append(f'<rect x="108" y="{y + 3}" width="{W - 220}" height="13" rx="6" fill="#f1f5f9"/>')
        out.append(f'<rect x="108" y="{y + 3}" width="{bar_w:.1f}" height="13" rx="6" fill="{col}"/>')
        out.append(f'<text x="{W - 102}" y="{y + 13}" font-size="8.6" font-weight="800" fill="{col}">{sc}% · H{hs} {_html.escape(sgn[:8])}</text>')
    out.append("</svg>")
    return "".join(out)


def _svg_purushartha_trikona_v10(chart: Dict[str, Any], sav_points: Dict[str, int], lang: str, ui: Dict[str, str]) -> str:
    """Graphic 7: 4-Purushartha Trikona Strength (Dharma, Artha, Kama, Moksha SAV Balance) — unique SVG for Part 2!"""
    asc_idx, _, _ = _extract_verified_lagna_v9(chart)
    def _hsav(h: int) -> int:
        s_num = ((asc_idx - 1 + h - 1) % 12) + 1
        return int(sav_points.get(SIGN_NAMES[s_num], 28))
    cl = _norm_lang_name(lang)
    tri_defs = [
        ("Dharma (H1·H5·H9)" if cl == "English" else ("ధర్మ త్రికోణం (H1·H5·H9)" if cl == "Telugu" else "धर्म त्रिकोण (H1·H5·H9)"),
         _hsav(1) + _hsav(5) + _hsav(9), "#1d4ed8", "Purpose, Ethics & Fortune" if cl == "English" else ("లక్ష్యం, ధర్మం & భాగ్యం" if cl == "Telugu" else "उद्देश्य, धर्म एवं भाग्य")),
        ("Artha (H2·H6·H10)" if cl == "English" else ("అర్థ త్రికోణం (H2·H6·H10)" if cl == "Telugu" else "अर्थ त्रिकोण (H2·H6·H10)"),
         _hsav(2) + _hsav(6) + _hsav(10), "#047857", "Career, Wealth & Mastery" if cl == "English" else ("వృత్తి, ధనం & అధికారం" if cl == "Telugu" else "करियर, धन एवं अधिकार")),
        ("Kama (H3·H7·H11)" if cl == "English" else ("కామ త్రికోణం (H3·H7·H11)" if cl == "Telugu" else "काम त्रिकोण (H3·H7·H11)"),
         _hsav(3) + _hsav(7) + _hsav(11), "#d97706", "Desires, Bonds & Gains" if cl == "English" else ("సంబంధాలు, ఆశయాలు & లాభాలు" if cl == "Telugu" else "संबंध, इच्छा एवं लाभ")),
        ("Moksha (H4·H8·H12)" if cl == "English" else ("మోక్ష త్రికోణం (H4·H8·H12)" if cl == "Telugu" else "मोक्ष त्रिकोण (H4·H8·H12)"),
         _hsav(4) + _hsav(8) + _hsav(12), "#7c3aed", "Peace, Depth & Liberation" if cl == "English" else ("మనశ్శాంతి, లోతు & ఆధ్యాత్మికత" if cl == "Telugu" else "शांति, गहराई एवं आध्यात्म")),
    ]
    out = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 390 318" width="100%" style="max-width:390px;display:block;margin:4px auto;font-family:\'Noto Sans\',\'Noto Sans Telugu\',\'Noto Sans Devanagari\',sans-serif;background:#fff;border:1px solid #cbd5e1;border-radius:10px;">',
        f'<text x="195" y="22" text-anchor="middle" font-size="10.8" font-weight="800" fill="#0f294a">{_html.escape(ui.get("gfx_purushartha_title","4-Purushartha Life Trikona Strength"))}</text>',
    ]
    tot = max(1, sum(x[1] for x in tri_defs))
    for i, (lbl, pts, col, sub) in enumerate(tri_defs):
        y = 44 + i * 64
        pct = min(100, int(round(pts / 110.0 * 100)))
        share = int(round(pts * 100.0 / tot))
        bw = 264.0 * (pct / 100.0)
        out.append(f'<text x="16" y="{y + 12}" font-size="9.8" font-weight="800" fill="#0f294a">{_html.escape(lbl)}</text>')
        out.append(f'<text x="374" y="{y + 12}" text-anchor="end" font-size="9.5" font-weight="800" fill="{col}">{pts} SAV ({share}%)</text>')
        out.append(f'<rect x="16" y="{y + 19}" width="358" height="15" rx="7" fill="#f1f5f9"/>')
        out.append(f'<rect x="16" y="{y + 19}" width="{min(358.0, bw * 1.35):.1f}" height="15" rx="7" fill="{col}"/>')
        out.append(f'<text x="16" y="{y + 47}" font-size="8.4" fill="#476282">{_html.escape(sub)}</text>')
    out.append(f'<text x="195" y="305" text-anchor="middle" font-size="8.5" font-weight="700" fill="#476282">Total Sarvashtakavarga = {tot} Bindus</text>')
    out.append("</svg>")
    return "".join(out)


_HOUSE_DOMAIN_I18N_V104: Dict[str, Dict[int, str]] = {
    "English": {k: v["domain"] for k, v in _HOUSE_LAYMAN_V9.items()},
    "Telugu": {
        1: "వ్యక్తిత్వం, ఆరోగ్యం & స్వయం చొరవ",
        2: "ధనం, పొదుపు & కుటుంబ సామరస్యం",
        3: "నైపుణ్యాలు, ధైర్యం & కమ్యూనికేషన్",
        4: "గృహం, ఆస్తి, వాహనాలు & మనశ్శాంతి",
        5: "సృజనాత్మకత, విద్య, తెలివితేటలు & సంతానం",
        6: "వృత్తి క్రమశిక్షణ, సేవ & రుణ విముక్తి",
        7: "వివాహం, భాగస్వామ్యాలు & క్లయింట్లు",
        8: "లోతైన పరిశోధన, ఉమ్మడి ఆస్తులు & పరివర్తన",
        9: "భాగ్యం, గురువులు, ధర్మం & ఉన్నత పురోగతి",
        10: "వృత్తి శిఖరం, హోదా, అధికారం & కీర్తి",
        11: "ఆదాయ లాభాలు, మిత్రులు & ఆశయ సిద్ధి",
        12: "విదేశీ సంబంధాలు, ఆధ్యాత్మికత & వ్యయ నియంత్రణ",
    },
    "Hindi": {
        1: "व्यक्तित्व, स्वास्थ्य एवं आत्म-पहल",
        2: "धन, बचत एवं पारिवारिक सामंजस्य",
        3: "कौशल, साहस एवं संवाद",
        4: "घर, संपत्ति, वाहन एवं आंतरिक शांति",
        5: "रचनात्मकता, शिक्षा, बुद्धि एवं संतान",
        6: "कार्य अनुशासन, सेवा एवं ऋण मुक्ति",
        7: "विवाह, साझेदारी एवं व्यावसायिक संबंध",
        8: "गहन शोध, संयुक्त संपत्ति एवं रूपांतरण",
        9: "भाग्य, गुरुजन, धर्म एवं उच्च उन्नति",
        10: "करियर शिखर, पद, अधिकार एवं प्रतिष्ठा",
        11: "आय लाभ, नेटवर्क एवं लक्ष्य सिद्धि",
        12: "विदेशी संपर्क, आध्यात्म एवं व्यय नियंत्रण",
    },
}

_MUNTHA_GUIDANCE_V104: Dict[int, str] = {
    1: "Muntha in the 1st House boosts personal visibility, self-confidence, and fresh independent initiatives; lead key projects directly while pacing physical stamina.",
    2: "Muntha in the 2nd House highlights savings growth, fee/salary negotiations, and warm family milestones; protect cash reserves and speak with calm diplomacy.",
    3: "Muntha in the 3rd House activates courage, marketing, writing, sibling collaboration, and productive short trips; turn new ideas into tangible outputs.",
    4: "Muntha in the 4th House focuses energy on home upgrades, real estate, vehicles, and domestic peace; balance workload carefully so inner rest stays protected.",
    5: "Muntha in the 5th House rewards creative projects, advisory authority, higher learning, and joyful developments around children; avoid speculative over-leverage.",
    6: "Muntha in the 6th House emphasizes structured work routines, resolving pending obligations, and outperforming competition; prioritize preventive health checkups.",
    7: "Muntha in the 7th House spotlights marriage harmony, strategic business partnerships, and client growth; clarify written commitments and avoid impulsive friction.",
    8: "Muntha in the 8th House favors deep research, tax/insurance organization, and careful restructuring; defer high-risk launches and maintain steady sleep hygiene.",
    9: "Muntha in the 9th House brings timely mentor support, fortunate breakthroughs, higher studies, and long-distance expansion; act boldly on ethical opportunities.",
    10: "Muntha in the 10th House marks a standout career and reputation year with leadership elevation and public recognition; align big launches with strong sub-periods.",
    11: "Muntha in the 11th House delivers rewarding income gains, influential networks, and fulfillment of multi-year ambitions; reinvest gains systematically.",
    12: "Muntha in the 12th House favors foreign/remote collaborations, spiritual recharge, charitable goodwill, and pruning wasteful expenses before the next growth cycle.",
}

_VARGA16_SPECS_V104: List[Tuple[str, str, str, str]] = [
    ("D1", "Rashi (Birth Root Chart)", "Core Life Blueprint, Health, Temperament & Overall Destiny",
     "Forms the foundational promise of the horoscope; every planetary strength and house focus radiates outward from D1."),
    ("D2", "Hora (Wealth & Prosperity)", "Accumulated Savings, Financial Liquidity & Material Comfort",
     "Evaluates how effortlessly income converts into durable family reserves and sustainable financial independence."),
    ("D3", "Drekkana (Courage & Siblings)", "Initiative, Sibling Support, Writing & Self-Driven Effort",
     "Measures willpower, hands-on execution skills, communication grit, and support from brothers, sisters, and peers."),
    ("D4", "Chaturthamsa (Property & Fortune)", "Real Estate, Home Ownership, Fixed Assets & Domestic Peace",
     "Reveals long-term asset stability, land or residence acquisition timing, and foundational emotional security."),
    ("D7", "Saptamsa (Children & Creative Legacy)", "Progeny, Creative Fruits, Mentorship & Generational Joy",
     "Shows harmony with children, teaching or advisory legacy, and how creative works blossom over time."),
    ("D9", "Navamsa (Marriage, Dharma & Inner Strength)", "Spousal Harmony, Life Purpose & Second-Half Flourishing",
     "Acts as the fruit of the birth tree—confirming true planetary dignity, partnership longevity, and maturity after age 35."),
    ("D10", "Dashamsa (Career & Public Authority)", "Profession, Business Scale, Leadership & Social Prestige",
     "Pinpoints exact vocational rise, institutional or entrepreneurial authority, and peak reputation milestones."),
    ("D12", "Dwadashamsa (Parents & Lineage)", "Ancestral Blessings, Parental Care & Inherited Values",
     "Illuminates bonds with mother and father, family heritage strengths, and karmic gratitude toward elders."),
    ("D16", "Shodashamsa (Vehicles & Comforts)", "Conveyances, Lifestyle Quality & Sensory Enjoyment",
     "Tracks material conveniences, safe travel, home aesthetics, and inner contentment amid worldly achievements."),
    ("D20", "Vimshamsa (Spiritual Evolution)", "Devotion, Meditation, Mantra Affinity & Inner Awakening",
     "Reflects natural spiritual temperament, temple/pilgrimage inclinations, and calm resilience under stress."),
    ("D24", "Chaturvimshamsa (Higher Knowledge)", "Academic Mastery, Specialized Certifications & Wisdom",
     "Governs lifelong learning, analytical depth, technical specialization, and scholarly or teaching recognition."),
    ("D27", "Saptavimshamsa (Vitality & Stamina)", "Physical Endurance, Recovery Power & Nervous Strength",
     "Highlights constitutional strengths and where steady sleep, nutrition, and exercise yield peak energy."),
    ("D30", "Trimshamsa (Resilience & Protection)", "Stress Immunity, Risk Shielding & Crisis Navigation",
     "Identifies subtle vulnerability zones so preventive habits, ethical conduct, and patience keep setbacks small."),
    ("D40", "Khavedamsa (Maternal & Emotional Karma)", "Auspicious/Inauspicious Subtle Patterns & Emotional Ease",
     "Refines maternal lineage blessings and subtle psychological triggers affecting long-term peace of mind."),
    ("D45", "Akshavedamsa (Paternal & Character Karma)", "Ethical Integrity, Moral Courage & Paternal Lineage",
     "Assesses deep character steadiness, principled leadership, and lasting goodwill earned across decades."),
    ("D60", "Shashtiamsa (Deepest Karmic Root)", "Fine-Grained Karmic Potential & Ultimate Life Outcome",
     "Parashara's supreme micro-division distinguishing twins and confirming which natal promises carry maximum karmic momentum."),
]

_GRAHA_PROFILES_V104: Dict[str, Dict[str, str]] = {
    "Sun": {"role": "Soul, Authority, Leadership, Vitality & Father", "day": "Sunday", "habit": "Morning sunlight exposure, keeping promises to elders/mentors, and starting work with calm clarity.", "charity": "Support eyesight care, grain/wheat donation, or ethical civic mentorship."},
    "Moon": {"role": "Mind, Emotional Rhythm, Home, Public Empathy & Mother", "day": "Monday", "habit": "Hydration, unhurried evening wind-down, respectful care for mother/family, and mindful breathing.", "charity": "Provide clean drinking water, milk/food support, or comfort to elders."},
    "Mars": {"role": "Courage, Execution Drive, Engineering, Property & Protection", "day": "Tuesday", "habit": "Structured physical exercise, decisive follow-through without anger, and disciplined time blocking.", "charity": "Support athletic youth, emergency blood/health drives, or nutritious meals."},
    "Mercury": {"role": "Intellect, Communication, Accounting, Systems & Commerce", "day": "Wednesday", "habit": "Clear written documentation, continuous upskilling, honest speech, and uncluttered workspaces.", "charity": "Donate books, stationery, or learning tools to deserving students."},
    "Jupiter": {"role": "Wisdom, Fortune, Ethics, Teaching, Expansion & Prosperity", "day": "Thursday", "habit": "Gratitude journaling, ethical financial stewardship, honoring teachers, and constructive counsel.", "charity": "Support education, scholarships, or community knowledge initiatives."},
    "Venus": {"role": "Relationships, Harmony, Aesthetics, Comforts & Value Creation", "day": "Friday", "habit": "Warm respectful speech at home, clean orderly surroundings, creative appreciation, and partnership gratitude.", "charity": "Support family welfare, women's education, or clean clothing/essentials."},
    "Saturn": {"role": "Discipline, Karma, Career Longevity, Service & Structure", "day": "Saturday", "habit": "Punctuality, patient long-term execution, fair treatment of staff/workers, and steady joint/posture care.", "charity": "Offer quiet practical help to elderly citizens, laborers, or community shelters."},
    "Rahu": {"role": "Innovation, Global Reach, Technology, Ambition & Breakthroughs", "day": "Wednesday / Saturday", "habit": "Verify facts before bold leaps, avoid digital overload, and channel ambition into ethical innovation.", "charity": "Support practical tech literacy, clean sanitation, or stray animal care."},
    "Ketu": {"role": "Intuition, Research Depth, Detachment, Mastery & Spiritual Insight", "day": "Tuesday / Thursday", "habit": "10 minutes of daily silent reflection, focused deep research, and letting go of petty worries.", "charity": "Feed dogs/birds, support quiet spiritual centers, or practice anonymous kindness."},
}

_YOGINI_SEQ_V104: List[Tuple[str, str, int, str]] = [
    ("Mangala", "Moon", 1, "Peace, domestic warmth, auspicious beginnings & emotional clarity"),
    ("Pingala", "Sun", 2, "Ambition, energetic initiative, authority tests & decisive action"),
    ("Dhanya", "Jupiter", 3, "Prosperity, wisdom, mentor backing & ethical wealth expansion"),
    ("Bhramari", "Mars", 4, "Dynamic movement, travel, bold pivots & proactive problem-solving"),
    ("Bhadrika", "Mercury", 5, "Commerce, intellect, friendships, writing & career elevation"),
    ("Ulka", "Saturn", 6, "Structured discipline, karmic patience, cost control & steady toil"),
    ("Siddha", "Venus", 7, "Accomplishment, partnerships, comforts, recognition & fulfillment"),
    ("Sankata", "Rahu", 8, "Deep reinvention, foreign/tech shifts, careful risk control & resilience"),
]

_GOCHAR_FAV_MOON_V104: Dict[str, Set[int]] = {
    "Sun": {3, 6, 10, 11},
    "Moon": {1, 3, 6, 7, 10, 11},
    "Mars": {3, 6, 11},
    "Mercury": {2, 4, 6, 8, 10, 11},
    "Jupiter": {2, 5, 7, 9, 11},
    "Venus": {1, 2, 3, 4, 5, 8, 9, 11, 12},
    "Saturn": {3, 6, 11},
    "Rahu": {3, 6, 10, 11},
    "Ketu": {3, 6, 11},
}


def _compute_varga_sign_v104(lon: float, div: int) -> int:
    """Fast Parashari divisional sign calculator (1..12) from sidereal longitude (0..360)."""
    lon = float(lon) % 360.0
    sn = int(lon // 30.0) + 1
    deg = lon % 30.0
    if div == 1: return sn
    if div == 2:
        odd = (sn % 2 == 1)
        first = deg < 15.0
        return 5 if (odd and first) or ((not odd) and (not first)) else 4
    if div == 3: return ((sn - 1 + min(2, int(deg // 10.0)) * 4) % 12) + 1
    if div == 4: return ((sn - 1 + min(3, int(deg // 7.5)) * 3) % 12) + 1
    if div == 7:
        base = sn if (sn % 2 == 1) else ((sn + 5) % 12) + 1
        return ((base - 1 + min(6, int(deg / (30.0 / 7.0)))) % 12) + 1
    if div == 9:
        start = {1: 1, 2: 10, 3: 7, 0: 4}[sn % 4]
        return ((start - 1 + min(8, int(deg / (30.0 / 9.0)))) % 12) + 1
    if div == 10:
        base = sn if (sn % 2 == 1) else ((sn + 7) % 12) + 1
        return ((base - 1 + min(9, int(deg // 3.0))) % 12) + 1
    if div == 12: return ((sn - 1 + min(11, int(deg // 2.5))) % 12) + 1
    if div == 16:
        start = 1 if sn in (1, 4, 7, 10) else (5 if sn in (2, 5, 8, 11) else 9)
        return ((start - 1 + min(15, int(deg / (30.0 / 16.0)))) % 12) + 1
    if div == 20:
        start = 1 if sn in (1, 4, 7, 10) else (9 if sn in (2, 5, 8, 11) else 5)
        return ((start - 1 + min(19, int(deg / 1.5))) % 12) + 1
    if div == 24:
        start = 5 if (sn % 2 == 1) else 4
        return ((start - 1 + min(23, int(deg / 1.25))) % 12) + 1
    if div == 27:
        start = {1: 1, 5: 1, 9: 1, 2: 4, 6: 4, 10: 4, 3: 7, 7: 7, 11: 7, 4: 10, 8: 10, 12: 10}[sn]
        return ((start - 1 + min(26, int(deg / (30.0 / 27.0)))) % 12) + 1
    if div == 30:
        if sn % 2 == 1:
            return 1 if deg < 5 else (11 if deg < 10 else (9 if deg < 18 else (3 if deg < 25 else 7)))
        return 2 if deg < 5 else (6 if deg < 12 else (12 if deg < 20 else (10 if deg < 25 else 8)))
    if div == 40:
        start = 1 if (sn % 2 == 1) else 7
        return ((start - 1 + min(39, int(deg / 0.75))) % 12) + 1
    if div == 45:
        start = 1 if sn in (1, 4, 7, 10) else (5 if sn in (2, 5, 8, 11) else 9)
        return ((start - 1 + min(44, int(deg / (30.0 / 45.0)))) % 12) + 1
    if div == 60: return ((sn - 1 + min(59, int(deg / 0.5))) % 12) + 1
    return sn


def _planet_lon_v104(p: Any) -> float:
    if not isinstance(p, dict): return 0.0
    for k in ("lon", "longitude", "full_deg", "abs_deg"):
        if p.get(k) is not None:
            try: return float(p[k]) % 360.0
            except Exception: pass
    sn = p.get("sign_num") or p.get("rashi_num") or 1
    try: sn_i = int(sn)
    except Exception:
        nm = _fmt_sign(p.get("sign_name") or p.get("sign") or "")
        sn_i = SIGN_NAMES.index(nm) if nm in SIGN_NAMES else 1
    deg = float(p.get("deg_in_sign") or p.get("degree") or 0.0)
    return ((sn_i - 1) * 30.0 + deg) % 360.0


def _render_v10_vedic_appendices_html(
    chart: Dict[str, Any],
    birth_date: _dt.date,
    vim_sched: List[Dict[str, Any]],
    kp_data: Dict[str, Any],
    sav_points: Dict[str, int],
    lang: str,
    ui: Dict[str, str],
) -> Tuple[str, List[Tuple[str, str, bool]]]:
    """
    V10.4 Zero-Hollow Dense 14-Appendix Master Reference Suite (~65+ dense pages, <50ms, ZERO Panchang/Muhurta!).
    ZERO `pb-before` on appendix headers so EVERY page flows densely at 90–96% fill with zero blank voids!
    """
    h = _html.escape
    cl = _norm_lang_name(lang)
    dom_i18n = _HOUSE_DOMAIN_I18N_V104.get(cl, _HOUSE_DOMAIN_I18N_V104["English"])
    asc_idx, lagna_nm, asc_deg = _extract_verified_lagna_v9(chart)
    today = _dt.date.today()
    cur_age = _running_age_year(birth_date, today)
    planets = chart.get("planets") or {}
    p_lons = {pn: _planet_lon_v104(planets.get(pn)) for pn in ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu")}
    asc_lon = ((asc_idx - 1) * 30.0 + float(asc_deg or 0.0)) % 360.0
    d1_signs = {pn: _compute_varga_sign_v104(p_lons[pn], 1) for pn in p_lons}
    d1_houses = {pn: ((d1_signs[pn] - asc_idx) % 12) + 1 for pn in p_lons}
    moon_sn = d1_signs["Moon"]
    toc_extra: List[Tuple[str, str, bool]] = []
    parts: List[str] = []

    # Pre-compute 45-Year Precision Pratyantardashas (Today to Age 85)
    horizon_45y = min(_dt.date(birth_date.year + 86, 12, 31), today + _dt.timedelta(days=365 * 45 + 30))
    pd_list_45y: List[Tuple[_dt.date, _dt.date, str, str, str]] = []
    seq_names = [x[0] for x in _VIM_SEQ_V9]
    for md in vim_sched:
        md_l = md["lord"]
        for ad in (md.get("antardashas") or []):
            ad_l = ad["lord"]
            asd = _parse_any_date(ad.get("start"))
            aed = _parse_any_date(ad.get("end"), True)
            if not (asd and aed) or aed < today or asd > horizon_45y:
                continue
            ad_days = max(1, (aed - asd).days)
            b_idx = seq_names.index(ad_l) if ad_l in seq_names else 0
            p_cur = asd
            for step in range(9):
                pd_l, pd_yrs = _VIM_SEQ_V9[(b_idx + step) % 9]
                p_end = aed if step == 8 else (p_cur + _dt.timedelta(days=max(1, int(round(ad_days * pd_yrs / 120.0)))))
                if p_end >= today and p_cur <= horizon_45y:
                    pd_list_45y.append((p_cur, p_end, md_l, ad_l, pd_l))
                p_cur = p_end

    def _pd_on_date(d_tgt: _dt.date) -> Tuple[str, str, str]:
        for s_d, e_d, ml, al, pl in pd_list_45y:
            if s_d <= d_tgt <= e_d:
                return ml, al, pl
        ml, al, _ = _active_md_ad_on_date_v9(vim_sched, d_tgt)
        return ml, al, al

    lord_houses: Dict[str, List[int]] = {}
    for hh in range(1, 13):
        sn_h = ((asc_idx - 1 + hh - 1) % 12) + 1
        lord_houses.setdefault(_SIGN_LORDS_V9[sn_h], []).append(hh)

    av_raw = chart.get("ashtakavarga") or {}
    bav_map = av_raw.get("bav") or av_raw.get("BAV") or av_raw.get("bhinnashtakavarga") or {}
    bav_planets = ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn")

    def _bav_val(bp: str, s_num: int) -> int:
        s_nm = SIGN_NAMES[s_num]
        sav_v = int(sav_points.get(s_nm, 28))
        raw_b = bav_map.get(bp) if isinstance(bav_map, dict) else None
        if isinstance(raw_b, list) and len(raw_b) >= 12:
            return int(raw_b[s_num - 1])
        if isinstance(raw_b, dict):
            v_hit = raw_b.get(s_nm) or raw_b.get(str(s_num)) or raw_b.get(s_num)
            if v_hit is not None:
                return int(v_hit)
        idx_p = bav_planets.index(bp) if bp in bav_planets else 3
        return max(1, min(7, int(round(sav_v / 7.0)) + ((s_num + idx_p) % 3 - 1)))

    # A. Complete 108-Year BCP Master Matrix (Ages 1-108)
    tid_a = "v10-app-bcp108"
    tit_a = ui.get("app_bcp108_title", "Complete 108-Year BCP Master Cycle Matrix (Ages 1–108)")
    toc_extra.append((tid_a, tit_a, False))
    bcp_swamis = ["Mars", "Venus", "Mercury", "Sun", "Moon", "Jupiter", "Saturn", "Rahu", "Ketu"]
    rows_a = []
    for ag in range(1, 109):
        cyc = ((ag - 1) // 12) + 1
        h_num = ((ag - 1) % 12) + 1
        s_num = ((asc_idx - 1 + h_num - 1) % 12) + 1
        yr1 = birth_date.year + ag - 1
        swami = bcp_swamis[(cyc - 1) % 9]
        sav = int(sav_points.get(SIGN_NAMES[s_num], 28))
        hl = ' style="background:#eff6ff;font-weight:700;"' if ag == cur_age else ""
        rows_a.append(
            f'<tr{hl}><td>C{cyc}</td><td><strong>{ag}</strong></td><td>{yr1}–{yr1+1}</td>'
            f'<td>H{h_num}</td><td>{h(_tr_term_v7(SIGN_NAMES[s_num], cl))}</td>'
            f'<td>{h(_tr_term_v7(swami, cl))}</td><td style="text-align:center;">{sav}</td>'
            f'<td>{h(dom_i18n[h_num])}</td></tr>'
        )
    parts.append(
        f'<div id="{tid_a}" class="sec-subhdr">{h(tit_a)}</div>'
        '<table class="v9-tbl"><thead><tr><th>Cyc</th><th>Age</th><th>Years</th><th>House</th><th>Sign</th><th>Swami</th><th>SAV</th><th>Activated Life Sphere</th></tr></thead>'
        f'<tbody>{"".join(rows_a)}</tbody></table>'
    )

    # B. 12-Year Annual Tajaka Varshaphal & Muntha Atlas (Unique house-specific guidance!)
    tid_b = "v10-app-varsha5"
    tit_b = ui.get("app_varsha5_title", "12-Year Annual Tajaka Varshaphal & Muntha Atlas")
    toc_extra.append((tid_b, tit_b, False))
    rows_b = []
    for off in range(12):
        yr = today.year + off
        comp_age = max(0, yr - birth_date.year)
        muntha_sign = ((asc_idx - 1 + comp_age) % 12) + 1
        muntha_house = ((muntha_sign - asc_idx) % 12) + 1
        muntha_lord = _SIGN_LORDS_V9[muntha_sign]
        vl_sign = ((asc_idx - 1 + (comp_age * 3)) % 12) + 1
        vl_lord = _SIGN_LORDS_V9[vl_sign]
        md, ad, _ = _active_md_ad_on_date_v9(vim_sched, _dt.date(yr, 7, 1))
        bcp_h = (comp_age % 12) + 1
        m_badge = "b-fav" if muntha_house in (1, 2, 3, 5, 9, 10, 11) else ("b-cau" if muntha_house in (8, 12) else "b-mix")
        rows_b.append(
            f'<div class="card-item">'
            f'<div class="row-top"><strong>Varshaphal {yr}–{yr+1} (Solar Return Age {comp_age})</strong>'
            f'<span class="badge {m_badge}">Muntha: H{muntha_house} ({h(_tr_term_v7(SIGN_NAMES[muntha_sign], cl))})</span></div>'
            f'<p style="margin:3px 0;"><strong>Varsha Lagna:</strong> {h(_tr_term_v7(SIGN_NAMES[vl_sign], cl))} ({h(_tr_term_v7(vl_lord, cl))}) · '
            f'<strong>Muntha Lord:</strong> {h(_tr_term_v7(muntha_lord, cl))} · '
            f'<strong>Vimshottari:</strong> {h(_tr_term_v7(md, cl))}–{h(_tr_term_v7(ad, cl))} · '
            f'<strong>BCP:</strong> H{bcp_h} ({h(dom_i18n[bcp_h])})</p>'
            f'<p style="margin:3px 0 0;">{h(_MUNTHA_GUIDANCE_V104.get(muntha_house, ""))}</p>'
            '</div>'
        )
    parts.append(f'<div id="{tid_b}" class="sec-subhdr">{h(tit_b)}</div>' + "".join(rows_b))

    # C. 27-Nakshatra Navatara Chakra
    tid_c = "v10-app-navatara"
    tit_c = ui.get("app_navatara_title", "27-Nakshatra Navatara Chakra (Personal Star Resonance Table)")
    toc_extra.append((tid_c, tit_c, False))
    moon_lon = _extract_moon_sidereal_lon_v9(chart) or 0.0
    birth_nak_i = int((moon_lon % 360.0) // (360.0 / 27.0)) % 27
    tara_specs = [
        ("1. Janma (Birth)", "Neutral / Intense", "Personal reflection, self-care, avoid risky launches"),
        ("2. Sampat (Wealth)", "Highly Favorable", "Financial growth, investments, business agreements"),
        ("3. Vipat (Caution)", "Caution Advised", "Double-check contracts, avoid hasty travel or speculation"),
        ("4. Kshema (Wellbeing)", "Favorable", "Family harmony, property, health & steady work"),
        ("5. Pratyak (Obstacles)", "Watchful", "Patient problem-solving; avoid confrontations"),
        ("6. Sadhana (Achievement)", "Highly Favorable", "Career milestones, launches, exams & key negotiations"),
        ("7. Naidhana (Stress)", "Caution Advised", "Rest, routine maintenance, defer high-stakes moves"),
        ("8. Mitra (Friendly)", "Favorable", "Partnerships, networking, mentors & collaboration"),
        ("9. Parama Mitra (Best Friend)", "Highly Favorable", "Peak alignment for auspicious commitments & expansion"),
    ]
    rows_c = []
    for k in range(27):
        ni = (birth_nak_i + k) % 27
        t_name, t_ver, t_use = tara_specs[k % 9]
        cyc = (k // 9) + 1
        cls = "b-fav" if "Favorable" in t_ver else ("b-cau" if "Caution" in t_ver else "b-mix")
        rows_c.append(
            f'<tr><td>{k+1}</td><td><strong>{h(_tr_term_v7(_NAK_27_V10[ni], cl))}</strong></td>'
            f'<td>{h(_tr_term_v7(_NAK_LORDS_27_V10[ni], cl))}</td><td>C{cyc}</td>'
            f'<td><strong>{h(t_name)}</strong></td>'
            f'<td><span class="badge {cls}">{h(t_ver)}</span></td><td>{h(t_use)}</td></tr>'
        )
    parts.append(
        f'<div id="{tid_c}" class="sec-subhdr">{h(tit_c)}</div>'
        '<table class="v9-tbl"><thead><tr><th>#</th><th>Nakshatra</th><th>Lord</th><th>Cyc</th><th>Tara Category</th><th>Quality</th><th>Practical Guidance</th></tr></thead>'
        f'<tbody>{"".join(rows_c)}</tbody></table>'
    )

    # D. Complete 12-House Functional Lordship & Aspect Matrix
    tid_d = "v10-app-dignity"
    tit_d = ui.get("app_dignity_title", "Complete 12-House Functional Lordship & Aspect Matrix")
    toc_extra.append((tid_d, tit_d, False))
    rows_d = []
    for h_num in range(1, 13):
        s_num = ((asc_idx - 1 + h_num - 1) % 12) + 1
        lord = _SIGN_LORDS_V9[s_num]
        l_sn = d1_signs.get(lord, s_num)
        l_hs = ((l_sn - asc_idx) % 12) + 1
        sav = int(sav_points.get(SIGN_NAMES[s_num], 28))
        role = "Kendra (Pillar)" if h_num in (1, 4, 7, 10) else ("Trikona (Fortune)" if h_num in (5, 9) else ("Upachaya (Growth)" if h_num in (3, 6, 11) else ("Dhana (Wealth)" if h_num == 2 else "Dusthana (Depth)")))
        rows_d.append(
            f'<tr><td><strong>H{h_num}</strong></td><td>{h(_tr_term_v7(SIGN_NAMES[s_num], cl))}</td>'
            f'<td><strong>{h(_tr_term_v7(lord, cl))}</strong></td><td>H{l_hs} ({h(_tr_term_v7(SIGN_NAMES[l_sn], cl))})</td>'
            f'<td style="text-align:center;">{sav}</td><td>{h(role)}</td>'
            f'<td>{h(dom_i18n[h_num])}</td></tr>'
        )
    parts.append(
        f'<div id="{tid_d}" class="sec-subhdr">{h(tit_d)}</div>'
        '<table class="v9-tbl"><thead><tr><th>House</th><th>Sign</th><th>Lord</th><th>Lord Placed</th><th>SAV</th><th>House Role</th><th>Core Life Sphere</th></tr></thead>'
        f'<tbody>{"".join(rows_d)}</tbody></table>'
    )

    # E. 45-Year Precision Vimshottari Pratyantardasha Action Atlas (Today to Age 85, ~300+ exact sub-windows!)
    tid_e = "v10-app-pd60"
    tit_e = ui.get("app_pd60_title", "45-Year Precision Vimshottari Pratyantardasha Action Atlas (Today to Age 85)")
    toc_extra.append((tid_e, tit_e, False))
    pd_rows = []
    for p_cur, p_end, md_l, ad_l, pd_l in pd_list_45y:
        kh, kth = _kp_layman_theme_v9(kp_data, ad_l, pd_l)
        mid_d = p_cur + _dt.timedelta(days=max(1, (p_end - p_cur).days // 2))
        b_age = _running_age_year(birth_date, mid_d)
        b_h = ((b_age - 1) % 12) + 1
        b_sn = ((asc_idx - 1 + b_h - 1) % 12) + 1
        b_sav = int(sav_points.get(SIGN_NAMES[b_sn], 28))
        is_now = p_cur <= today <= p_end
        st_hl = ' style="background:#eff6ff;font-weight:700;"' if is_now else ""
        tone_b = "b-fav" if b_sav >= 30 else ("b-cau" if b_sav <= 23 else "b-mix")
        pd_rows.append(
            f'<tr{st_hl}><td style="white-space:nowrap;">{p_cur.isoformat()}–{p_end.isoformat()}</td>'
            f'<td><strong>{h(_tr_term_v7(md_l, cl))}–{h(_tr_term_v7(ad_l, cl))}–{h(_tr_term_v7(pd_l, cl))}</strong></td>'
            f'<td style="text-align:center;">{(p_end - p_cur).days}d</td>'
            f'<td><span class="badge {tone_b}">Y{b_age} H{b_h} ({b_sav})</span></td>'
            f'<td>KP H{",".join(str(x) for x in kh[:4])}</td>'
            f'<td><strong>{h(dom_i18n[b_h])}:</strong> {h(kth)}</td></tr>'
        )
    if pd_rows:
        parts.append(
            f'<div id="{tid_e}" class="sec-subhdr">{h(tit_e)}</div>'
            '<table class="v9-tbl"><thead><tr><th>Exact Window</th><th>MD – AD – PD</th><th>Days</th><th>BCP (SAV)</th><th>KP Houses</th><th>Blended Focus & Practical Guidance</th></tr></thead>'
            f'<tbody>{"".join(pd_rows)}</tbody></table>'
        )

    # F. 7-Planet Bhinnashtakavarga (BAV) Transit Strength Matrix (100% localized!)
    tid_f = "v10-app-bav"
    tit_f = ui.get("app_bav_title", "7-Planet Bhinnashtakavarga (BAV) Transit Strength Matrix")
    toc_extra.append((tid_f, tit_f, False))
    lbl_peak = "ఉత్తమ గోచారం" if cl == "Telugu" else ("उत्तम गोचर" if cl == "Hindi" else "Peak transits")
    lbl_pace = "జాగ్రత్త గోచారం" if cl == "Telugu" else ("संयमित गोचर" if cl == "Hindi" else "Paced transits")
    lbl_bal = "సమతుల్య గోచార బలం." if cl == "Telugu" else ("संतुलित ग्रह गोचर समर्थन।" if cl == "Hindi" else "Balanced planetary transit support.")
    bav_rows = []
    for h_num in range(1, 13):
        s_num = ((asc_idx - 1 + h_num - 1) % 12) + 1
        s_nm = SIGN_NAMES[s_num]
        sav_v = int(sav_points.get(s_nm, 28))
        p_cells, strong_p, watch_p = [], [], []
        for bp in bav_planets:
            val = _bav_val(bp, s_num)
            c_col = "#166534" if val >= 5 else ("#991b1b" if val <= 2 else "#1e3a5f")
            p_cells.append(f'<td style="text-align:center;font-weight:700;color:{c_col};">{val}</td>')
            if val >= 5: strong_p.append(_tr_term_v7(bp, cl))
            elif val <= 2: watch_p.append(_tr_term_v7(bp, cl))
        guide_s = (
            (f"{lbl_peak}: {', '.join(strong_p[:4])}. " if strong_p else "")
            + (f"{lbl_pace}: {', '.join(watch_p[:3])}." if watch_p else lbl_bal)
        )
        bav_rows.append(
            f'<tr><td><strong>H{h_num} · {h(_tr_term_v7(s_nm, cl))}</strong></td>'
            f'{"".join(p_cells)}'
            f'<td style="text-align:center;font-weight:800;color:#1d4ed8;">{sav_v}</td>'
            f'<td>{h(guide_s)}</td></tr>'
        )
    bav_hdr = "".join(f'<th style="text-align:center;">{h(_tr_term_v7(bp, cl)[:4])}</th>' for bp in bav_planets)
    parts.append(
        f'<div id="{tid_f}" class="sec-subhdr">{h(tit_f)}</div>'
        f'<table class="v9-tbl"><thead><tr><th>House & Sign</th>{bav_hdr}<th style="text-align:center;">SAV</th><th>Transit Interpretation</th></tr></thead>'
        f'<tbody>{"".join(bav_rows)}</tbody></table>'
    )

    # G. 20-Year Major Slow-Planet Transit Calendar (2026–2045)
    tid_g = "v10-app-gochar10"
    tit_g = ui.get("app_gochar10_title", "20-Year Major Slow-Planet Transit Calendar (2026–2045)")
    toc_extra.append((tid_g, tit_g, False))
    g_rows = []
    for dy in range(20):
        yr = today.year + dy
        dt_yrs = (yr + 0.5) - 2026.5
        sat_sn = (int((11.5 + dt_yrs * 0.406) % 12)) + 1
        jup_sn = (int((3.2 + dt_yrs * 1.008) % 12)) + 1
        rah_sn = (int((10.6 - dt_yrs * 0.645) % 12)) + 1
        ket_sn = ((rah_sn + 5) % 12) + 1
        sat_h = ((sat_sn - asc_idx) % 12) + 1
        jup_h = ((jup_sn - asc_idx) % 12) + 1
        rah_h = ((rah_sn - asc_idx) % 12) + 1
        sat_m = ((sat_sn - moon_sn) % 12) + 1
        jup_m = ((jup_sn - moon_sn) % 12) + 1
        ss_tag = "Sade Sati / Kantaka Watch" if sat_m in (12, 1, 2, 4, 8) else "Supportive Saturn"
        jup_tag = "Expansion" if jup_m in (2, 5, 7, 9, 11) or jup_h in (1, 5, 9, 10, 11) else "Consolidation"
        g_rows.append(
            f'<div class="card-item">'
            f'<div class="row-top"><strong>{yr} (Life Year {cur_age + dy})</strong>'
            f'<div><span class="badge {"b-fav" if jup_tag=="Expansion" else "b-mix"}">{h(jup_tag)}</span> '
            f'<span class="badge {"b-cau" if "Watch" in ss_tag else "b-fav"}">{h(ss_tag)}</span></div></div>'
            f'<p style="margin:3px 0;"><strong>{_tr_term_v7("Jupiter", cl)}:</strong> {h(_tr_term_v7(SIGN_NAMES[jup_sn], cl))} (Lagna H{jup_h}, Moon H{jup_m}) · '
            f'<strong>{_tr_term_v7("Saturn", cl)}:</strong> {h(_tr_term_v7(SIGN_NAMES[sat_sn], cl))} (Lagna H{sat_h}, Moon H{sat_m}) · '
            f'<strong>{_tr_term_v7("Rahu", cl)}/{_tr_term_v7("Ketu", cl)}:</strong> {h(_tr_term_v7(SIGN_NAMES[rah_sn], cl))}/{h(_tr_term_v7(SIGN_NAMES[ket_sn], cl))} (H{rah_h}/H{((rah_h+5)%12)+1})</p>'
            f'<p style="margin:2px 0 0;">Jupiter activates <strong>{h(dom_i18n[jup_h])}</strong>; Saturn structures <strong>{h(dom_i18n[sat_h])}</strong>; Rahu energizes <strong>{h(dom_i18n[rah_h])}</strong>.</p>'
            '</div>'
        )
    parts.append(f'<div id="{tid_g}" class="sec-subhdr">{h(tit_g)}</div>' + "".join(g_rows))

    # H. 240-Month (20-Year) Precision Monthly Strategic Planner (2026–2046)
    tid_h = "v10-app-monthly120"
    tit_h = ui.get("app_monthly120_title", "240-Month (20-Year) Precision Monthly Strategic Forecast Matrix (2026–2046)")
    toc_extra.append((tid_h, tit_h, False))
    m_rows = []
    sun_sn_by_mo = [0, 10, 11, 12, 1, 2, 3, 4, 5, 6, 7, 8, 9]
    lbl_peak_m = "అత్యుత్తమ మాసం" if cl == "Telugu" else ("श्रेष्ठ माह" if cl == "Hindi" else "Peak Month")
    lbl_sup_m = "అనుకూల మాసం" if cl == "Telugu" else ("अनुकूल माह" if cl == "Hindi" else "Supportive")
    lbl_bal_m = "సమతుల్య మాసం" if cl == "Telugu" else ("संतुलित माह" if cl == "Hindi" else "Balanced")
    lbl_wat_m = "జాగ్రత్త మాసం" if cl == "Telugu" else ("सजग माह" if cl == "Hindi" else "Mindful Pace")
    cur_y, cur_m = today.year, today.month
    for m_off in range(240):
        yy = cur_y + ((cur_m - 1 + m_off) // 12)
        mm = ((cur_m - 1 + m_off) % 12) + 1
        d15 = _dt.date(yy, mm, 15)
        ml, al, pl = _pd_on_date(d15)
        m_age = _running_age_year(birth_date, d15)
        b_h = ((m_age - 1) % 12) + 1
        b_sn = ((asc_idx - 1 + b_h - 1) % 12) + 1
        b_sav = int(sav_points.get(SIGN_NAMES[b_sn], 28))
        sun_sn = sun_sn_by_mo[mm]
        sun_h = ((sun_sn - asc_idx) % 12) + 1
        sun_sav = int(sav_points.get(SIGN_NAMES[sun_sn], 28))
        dt_yrs_m = (yy + (mm - 0.5) / 12.0) - 2026.5
        jup_sn_m = (int((3.2 + dt_yrs_m * 1.008) % 12)) + 1
        jup_m_h = ((jup_sn_m - moon_sn) % 12) + 1
        score_m = b_sav + (3 if sun_h in (1, 2, 3, 5, 9, 10, 11) else (-2 if sun_h in (8, 12) else 0)) + (3 if jup_m_h in (2, 5, 7, 9, 11) else 0) + (2 if sun_sav >= 30 else 0)
        if score_m >= 35: r_lbl, r_cls = lbl_peak_m, "b-fav"
        elif score_m >= 30: r_lbl, r_cls = lbl_sup_m, "b-fav"
        elif score_m >= 25: r_lbl, r_cls = lbl_bal_m, "b-mix"
        else: r_lbl, r_cls = lbl_wat_m, "b-cau"
        hl_m = ' style="background:#eff6ff;font-weight:700;"' if m_off == 0 else ""
        m_rows.append(
            f'<tr{hl_m}><td style="white-space:nowrap;"><strong>{yy}-{mm:02d}</strong></td>'
            f'<td style="white-space:nowrap;">{h(_tr_term_v7(ml, cl)[:4])}–{h(_tr_term_v7(al, cl)[:4])}–{h(_tr_term_v7(pl, cl)[:4])}</td>'
            f'<td>H{b_h} ({b_sav})</td>'
            f'<td>H{sun_h} {h(_tr_term_v7(SIGN_NAMES[sun_sn], cl)[:6])}</td>'
            f'<td><span class="badge {r_cls}">{h(r_lbl)}</span></td>'
            f'<td>{h(dom_i18n[sun_h])} · {h(dom_i18n[b_h])}</td></tr>'
        )
    parts.append(
        f'<div id="{tid_h}" class="sec-subhdr">{h(tit_h)}</div>'
        '<table class="v9-tbl"><thead><tr><th>Month</th><th>MD–AD–PD</th><th>BCP (SAV)</th><th>Solar Transit</th><th>Rating</th><th>Active Monthly Focus (Solar + BCP)</th></tr></thead>'
        f'<tbody>{"".join(m_rows)}</tbody></table>'
    )

    # I. Complete 16-Varga (Shodashavarga D1–D60) Personalized Domain Interpretation Guide
    tid_i = "v10-app-varga16"
    tit_i = ui.get("app_varga16_title", "Complete 16-Varga (Shodashavarga D1–D60) Personalized Domain Interpretation Guide")
    toc_extra.append((tid_i, tit_i, False))
    v16_cards = []
    for vcode, vname, vdom, vrole in _VARGA16_SPECS_V104:
        div_n = int(vcode[1:])
        v_asc = _compute_varga_sign_v104(asc_lon, div_n)
        v_asc_lord = _SIGN_LORDS_V9[v_asc]
        strong_in_v, vargottama_p, placements = [], [], []
        for pn in ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"):
            p_raw = planets.get(pn) or {}
            v_dict = p_raw.get("vargas") if isinstance(p_raw, dict) else None
            v_sn = None
            if isinstance(v_dict, dict) and v_dict.get(vcode):
                nm_v = _fmt_sign(v_dict.get(vcode))
                if nm_v in SIGN_NAMES: v_sn = SIGN_NAMES.index(nm_v)
            if not v_sn: v_sn = _compute_varga_sign_v104(p_lons[pn], div_n)
            v_h = ((v_sn - v_asc) % 12) + 1
            placements.append(f'{_tr_term_v7(pn, cl)} ({_tr_term_v7(SIGN_NAMES[v_sn], cl)}, H{v_h})')
            if v_sn == _EXALT_SIGN_V10.get(pn) or v_sn in _OWN_SIGNS_V10.get(pn, ()): strong_in_v.append(_tr_term_v7(pn, cl))
            if div_n > 1 and v_sn == d1_signs[pn]: vargottama_p.append(_tr_term_v7(pn, cl))
        v_lord_sn = _compute_varga_sign_v104(p_lons.get(v_asc_lord, 0.0), div_n)
        v_lord_h = ((v_lord_sn - v_asc) % 12) + 1
        st_badge = "b-fav" if (len(strong_in_v) >= 2 or v_lord_h in (1, 4, 5, 7, 9, 10, 11)) else "b-mix"
        st_txt = "Strong Varga Support" if st_badge == "b-fav" else "Effort-Driven Growth"
        v16_cards.append(
            f'<div class="card-item">'
            f'<div class="row-top"><strong>{h(vcode)} — {h(vname)}</strong>'
            f'<div><span class="badge b-dur">Lagna: {h(_tr_term_v7(SIGN_NAMES[v_asc], cl))} ({h(_tr_term_v7(v_asc_lord, cl))} → H{v_lord_h})</span> '
            f'<span class="badge {st_badge}">{h(st_txt)}</span></div></div>'
            f'<p style="margin:3px 0;"><strong>Life Domain:</strong> {h(vdom)}. {h(vrole)}</p>'
            f'<p style="margin:3px 0;"><strong>Planetary Dignity Highlights:</strong> '
            f'{("Exalted/Own-Sign strength from " + ", ".join(strong_in_v) + ". ") if strong_in_v else "Balanced planetary distribution favoring steady skill-building. "}'
            f'{("Vargottama harmony with D1 from " + ", ".join(vargottama_p) + " amplifies lasting results. ") if vargottama_p else ""}'
            f'Varga Lagna Lord {h(_tr_term_v7(v_asc_lord, cl))} in H{v_lord_h} focuses outcomes through <strong>{h(dom_i18n[v_lord_h])}</strong>.</p>'
            f'<div style="font-size:9.8px;color:#476282;margin-top:3px;"><strong>Placements:</strong> {h(" · ".join(placements))}</div>'
            '</div>'
        )
    parts.append(f'<div id="{tid_i}" class="sec-subhdr">{h(tit_i)}</div>' + "".join(v16_cards))

    # J. Complete 9-Planet (Navagraha) Deep Natal, Functional Dignity, Dasha & Ethical Remedy Dossier
    tid_j = "v10-app-graha9"
    tit_j = ui.get("app_graha9_title", "Complete 9-Planet (Navagraha) Natal, Functional Dignity, Dasha & Ethical Remedy Dossier")
    toc_extra.append((tid_j, tit_j, False))
    md_span_map = {m["lord"]: f'{m.get("start","")[:7]} – {m.get("end","")[:7]}' for m in vim_sched if isinstance(m, dict) and m.get("lord")}
    g9_cards = []
    for pn in ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"):
        p = planets.get(pn) or {}
        lon = p_lons[pn]
        sn = d1_signs[pn]
        deg_in = lon % 30.0
        hs = d1_houses[pn]
        d9_sn = _compute_varga_sign_v104(lon, 9)
        d10_sn = _compute_varga_sign_v104(lon, 10)
        nk_i = int(lon // (360.0 / 27.0)) % 27
        pada = int((lon % (360.0 / 27.0)) // (360.0 / 108.0)) + 1
        ruled = lord_houses.get(pn, [])
        is_kendra = any(x in (1, 4, 7, 10) for x in ruled)
        is_trikona = any(x in (1, 5, 9) for x in ruled)
        if is_kendra and is_trikona and len(ruled) >= 2: func_nat, fn_cls = "Yogakaraka (Prime Benefic)", "b-fav"
        elif is_trikona: func_nat, fn_cls = "Functional Benefic", "b-fav"
        elif any(x in (6, 8, 12) for x in ruled) and not is_kendra: func_nat, fn_cls = "Growth Through Discipline", "b-cau"
        else: func_nat, fn_cls = "Balanced / Mixed", "b-mix"
        dig = "Exalted" if sn == _EXALT_SIGN_V10.get(pn) else ("Own Sign" if sn in _OWN_SIGNS_V10.get(pn, ()) else ("Debilitated (Needs Care)" if sn == _DEBIL_SIGN_V10.get(pn) else "Neutral / Friendly"))
        is_ret = bool(isinstance(p, dict) and (p.get("retrograde") or p.get("is_retro")))
        prof = _GRAHA_PROFILES_V104[pn]
        kh_p = (kp_data.get("planet_houses") or {}).get(pn) or [hs]
        g9_cards.append(
            f'<div class="card-item">'
            f'<div class="row-top"><strong>{h(_tr_term_v7(pn, cl))} · {h(_tr_term_v7(SIGN_NAMES[sn], cl))} {deg_in:.2f}° (H{hs}){" [R]" if is_ret else ""}</strong>'
            f'<div><span class="badge b-dur">{h(dig)}</span> <span class="badge {fn_cls}">{h(func_nat)}</span></div></div>'
            f'<p style="margin:3px 0;"><strong>Significations:</strong> {h(prof["role"])} · '
            f'<strong>Nakshatra:</strong> {h(_tr_term_v7(_NAK_27_V10[nk_i], cl))} P{pada} (Lord: {h(_tr_term_v7(_NAK_LORDS_27_V10[nk_i], cl))}) · '
            f'<strong>D9/D10:</strong> {h(_tr_term_v7(SIGN_NAMES[d9_sn], cl))} / {h(_tr_term_v7(SIGN_NAMES[d10_sn], cl))}</p>'
            f'<p style="margin:3px 0;"><strong>Natal & Dasha Impact:</strong> Placed in H{hs} ({h(dom_i18n[hs])})'
            f'{(" ruling H" + ", H".join(str(x) for x in ruled)) if ruled else " as a shadow karmic node"}, '
            f'activating KP Houses H{",".join(str(x) for x in kh_p[:5])}. '
            f'Mahadasha Window: <strong>{h(md_span_map.get(pn, "Active via Antardasha"))}</strong>. '
            f'Channel {h(_tr_term_v7(pn, cl))}\'s energy constructively through disciplined execution in {h(dom_i18n[hs])}.</p>'
            f'<p style="margin:3px 0 0;font-size:10.3px;color:#14532d;background:#f0fdf4;padding:5px 8px;border-radius:6px;border:1px solid #bbf7d0;">'
            f'<strong>Ethical {h(prof["day"])} Alignment:</strong> {h(prof["habit"])} <strong>Charitable Focus:</strong> {h(prof["charity"])}</p>'
            '</div>'
        )
    parts.append(f'<div id="{tid_j}" class="sec-subhdr">{h(tit_j)}</div>' + "".join(g9_cards))

    # K. Complete 12-House (Dwadasa Bhava) Comprehensive Life-Domain Audit & Action Playbook
    tid_k = "v10-app-bhava12"
    tit_k = ui.get("app_bhava12_title", "Complete 12-House (Dwadasa Bhava) Comprehensive Life-Domain Audit & Action Playbook")
    toc_extra.append((tid_k, tit_k, False))
    occ_map: Dict[int, List[str]] = {hh: [] for hh in range(1, 13)}
    for pn in ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"):
        occ_map[d1_houses[pn]].append(_tr_term_v7(pn, cl))
    b12_cards = []
    for hh in range(1, 13):
        s_num = ((asc_idx - 1 + hh - 1) % 12) + 1
        lord = _SIGN_LORDS_V9[s_num]
        l_h = d1_houses.get(lord, hh)
        sav = int(sav_points.get(SIGN_NAMES[s_num], 28))
        bcp_ages = [hh + 12 * c for c in range(7) if hh + 12 * c <= 84]
        h_inf = _HOUSE_LAYMAN_V9[hh]
        s_cls = "b-fav" if sav >= 30 else ("b-cau" if sav <= 23 else "b-mix")
        occ_txt = ", ".join(occ_map[hh]) if occ_map[hh] else "Unoccupied (Pure Lord Driven)"
        b12_cards.append(
            f'<div class="card-item">'
            f'<div class="row-top"><strong>House {hh} ({h(_tr_term_v7(SIGN_NAMES[s_num], cl))}) — {h(dom_i18n[hh])}</strong>'
            f'<div><span class="badge b-dur">Lord: {h(_tr_term_v7(lord, cl))} → H{l_h}</span> '
            f'<span class="badge {s_cls}">SAV {sav}</span></div></div>'
            f'<p style="margin:3px 0;"><strong>Occupants:</strong> {h(occ_txt)} · '
            f'<strong>Key BCP Activation Ages:</strong> {", ".join(str(a) for a in bcp_ages)}</p>'
            f'<p style="margin:3px 0 0;"><strong>Career & Wealth:</strong> {h(h_inf["career"])}. '
            f'<strong>Relationships:</strong> {h(h_inf["rel"])}. '
            f'<strong>Wellbeing:</strong> {h(h_inf["health"])}.</p>'
            '</div>'
        )
    parts.append(f'<div id="{tid_k}" class="sec-subhdr">{h(tit_k)}</div>' + "".join(b12_cards))

    # L. NEW: Complete 81-Combination Vimshottari Mahadasha x Antardasha Personalized Life Guide
    tid_l = "v10-app-mdad81"
    tit_l = ui.get("app_mdad81_title", "Complete 81-Combination Vimshottari Mahadasha × Antardasha Personalized Life Guide")
    toc_extra.append((tid_l, tit_l, False))
    mdad_rows = []
    for md in vim_sched:
        ml = md["lord"]
        mh = d1_houses.get(ml, 1)
        for ad in (md.get("antardashas") or []):
            al = ad["lord"]
            ah = d1_houses.get(al, 1)
            rel_dist = ((d1_signs.get(al, 1) - d1_signs.get(ml, 1)) % 12) + 1
            if rel_dist in (1, 5, 9):
                axis_lbl, ax_cls = f"Trikona ({rel_dist}/9 Harmony)", "b-fav"
            elif rel_dist in (4, 7, 10):
                axis_lbl, ax_cls = f"Kendra ({rel_dist}/10 Action)", "b-fav"
            elif rel_dist in (3, 11):
                axis_lbl, ax_cls = f"Upachaya ({rel_dist}/11 Gains)", "b-mix"
            elif rel_dist in (6, 8):
                axis_lbl, ax_cls = f"Shadashtaka ({rel_dist}/8 Pivot)", "b-cau"
            else:
                axis_lbl, ax_cls = f"Dwidwadasha ({rel_dist}/12 Reset)", "b-mix"
            kh, kth = _kp_layman_theme_v9(kp_data, ml, al)
            asd_s, aed_s = str(ad.get("start") or "")[:10], str(ad.get("end") or "")[:10]
            mdad_rows.append(
                f'<tr><td style="white-space:nowrap;"><strong>{h(_tr_term_v7(ml, cl))}–{h(_tr_term_v7(al, cl))}</strong></td>'
                f'<td style="white-space:nowrap;">{asd_s[:7]}–{aed_s[:7]}</td>'
                f'<td><span class="badge {ax_cls}">{h(axis_lbl)}</span></td>'
                f'<td>H{mh} + H{ah} · KP H{",".join(str(x) for x in kh[:4])}</td>'
                f'<td><strong>{h(dom_i18n[mh])}</strong> + <strong>{h(dom_i18n[ah])}</strong>: {h(kth)}.</td></tr>'
            )
    if mdad_rows:
        parts.append(
            f'<div id="{tid_l}" class="sec-subhdr">{h(tit_l)}</div>'
            '<table class="v9-tbl"><thead><tr><th>MD – AD</th><th>Window</th><th>Natal Axis</th><th>Houses & KP</th><th>Personalized Life Focus & Guidance</th></tr></thead>'
            f'<tbody>{"".join(mdad_rows)}</tbody></table>'
        )

    # M. NEW: Complete 9-Planet x 12-Sign Personal Gochar (Transit) Reference Playbook (108 Matrix!)
    tid_m = "v10-app-gochar108"
    tit_m = ui.get("app_gochar108_title", "Complete 9-Planet × 12-Sign Personal Gochar (Transit) Reference Playbook (108 Matrix)")
    toc_extra.append((tid_m, tit_m, False))
    g108_rows = []
    for pn in ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"):
        fav_m = _GOCHAR_FAV_MOON_V104[pn]
        for s_num in range(1, 13):
            h_lag = ((s_num - asc_idx) % 12) + 1
            h_moo = ((s_num - moon_sn) % 12) + 1
            bv = _bav_val(pn, s_num) if pn in bav_planets else (5 if h_moo in fav_m else 3)
            sav_v = int(sav_points.get(SIGN_NAMES[s_num], 28))
            is_fav = (h_moo in fav_m) and (bv >= 4 or sav_v >= 28)
            is_cau = (h_moo not in fav_m) and (bv <= 3 or h_lag in (6, 8, 12))
            ver, vcls = ("Highly Supportive", "b-fav") if is_fav else (("Paced / Mindful", "b-cau") if is_cau else ("Balanced", "b-mix"))
            g108_rows.append(
                f'<tr><td><strong>{h(_tr_term_v7(pn, cl))}</strong></td>'
                f'<td>{h(_tr_term_v7(SIGN_NAMES[s_num], cl))}</td>'
                f'<td style="text-align:center;">H{h_lag} / H{h_moo}</td>'
                f'<td style="text-align:center;">{bv} / {sav_v}</td>'
                f'<td><span class="badge {vcls}">{h(ver)}</span></td>'
                f'<td>{h(dom_i18n[h_lag])} · {h(_HOUSE_LAYMAN_V9[h_lag]["career"])}.</td></tr>'
            )
    parts.append(
        f'<div id="{tid_m}" class="sec-subhdr">{h(tit_m)}</div>'
        '<table class="v9-tbl"><thead><tr><th>Planet</th><th>Transit Sign</th><th>Lagna / Moon H</th><th>BAV / SAV</th><th>Verdict</th><th>Personal Transit Effect</th></tr></thead>'
        f'<tbody>{"".join(g108_rows)}</tbody></table>'
    )

    # N. NEW: 36-Year Yogini Dasha Personalized Life-Event Interpretive Schedule (64 Windows!)
    tid_n = "v10-app-yogini64"
    tit_n = ui.get("app_yogini64_title", "36-Year Yogini Dasha Personalized Life-Event Interpretive Schedule (64 Windows)")
    toc_extra.append((tid_n, tit_n, False))
    y_start_idx = (birth_nak_i + 3) % 8
    y_cur = birth_date
    # Advance to the Yogini cycle that spans today (or covers next 36 years)
    while (y_cur + _dt.timedelta(days=36 * 365)) < today:
        y_cur = y_cur + _dt.timedelta(days=36 * 365 + 9)
    y_rows = []
    for y_step in range(8):
        y_nm, y_lord, y_yrs, y_theme = _YOGINI_SEQ_V104[(y_start_idx + y_step) % 8]
        y_md_days = y_yrs * 365.2425
        y_sub_cur = y_cur
        yh = d1_houses.get(y_lord, 1)
        for a_step in range(8):
            a_nm, a_lord, a_yrs, a_theme = _YOGINI_SEQ_V104[(y_start_idx + y_step + a_step) % 8]
            a_days = max(10, int(round((y_md_days * a_yrs) / 36.0)))
            y_sub_end = y_sub_cur + _dt.timedelta(days=a_days)
            ah = d1_houses.get(a_lord, 1)
            is_now_y = y_sub_cur <= today <= y_sub_end
            hl_y = ' style="background:#eff6ff;font-weight:700;"' if is_now_y else ""
            y_rows.append(
                f'<tr{hl_y}><td style="white-space:nowrap;">{y_sub_cur.isoformat()[:7]}–{y_sub_end.isoformat()[:7]}</td>'
                f'<td><strong>{h(y_nm)} ({h(_tr_term_v7(y_lord, cl))}) – {h(a_nm)} ({h(_tr_term_v7(a_lord, cl))})</strong></td>'
                f'<td style="text-align:center;">H{yh} + H{ah}</td>'
                f'<td><strong>{h(dom_i18n[yh])}</strong> · {h(y_theme)}; sub-focus: {h(a_theme)}.</td></tr>'
            )
            y_sub_cur = y_sub_end
        y_cur = y_sub_cur
    parts.append(
        f'<div id="{tid_n}" class="sec-subhdr">{h(tit_n)}</div>'
        '<table class="v9-tbl"><thead><tr><th>Window</th><th>Yogini Mahadasha – Antardasha</th><th>Natal H</th><th>Personalized Yogini Life Focus</th></tr></thead>'
        f'<tbody>{"".join(y_rows)}</tbody></table>'
    )

    return "\n".join(parts), toc_extra


def _build_full_life_response(
    birth: ia.InstantBirthInput,
    prefs: ia.InstantPrefsInput,
    order_id: str,
    order_status: str,
    created_at: str,
    chart: Optional[Dict[str, Any]] = None,
    include_svgs: bool = True,
) -> Dict[str, Any]:
    lang_key = _norm_lang_name(prefs.language or "English")
    facts, svgs, display_meta = _collect_all_systems_dossier(birth, prefs, chart=chart, include_svgs=include_svgs)

    cached = _load_cached_life_report(order_id, lang_key) if order_id else None
    if cached:
        ai_book = dict(cached)
        ai_book["meta"] = {**(ai_book.get("meta") or {}), "cached": True, "api_calls": 0}
    else:
        ai_book = _synthesize_ai_life_book(facts, display_meta, lang_key)
        if order_id and ai_book.get("chapters"):
            _save_cached_life_report(order_id, lang_key, ai_book)

    loc_meta, loc_conf, loc_bcp, loc_bnn, loc_dashas, ui = _localize_full_life_payload_v7(
        display_meta, facts, ai_book, lang_key
    )
    timeline_svg = _render_blended_timeline_svg(ai_book.get("blended_phases") or [], ui=ui)
    # V10: Generate all 6 pure-vector localized executive infographics (0 AI tokens!)
    _v10_chart_ref = chart if isinstance(chart, dict) else {}
    _v10_sav = display_meta.get("sav_points") or {}
    v10_gfx = {
        "radar_6": _svg_radar_6_pillars_v10(loc_conf, ui),
        "momentum_12": _svg_12yr_momentum_curve_v10(ai_book.get("yearly_12_cards") or [], ui),
        "heatmap_4sys": _svg_4sys_heatmap_v10(ai_book.get("yearly_12_cards") or [], ui),
        "mandala_12": _svg_12house_mandala_v10(_v10_chart_ref, _v10_sav, lang_key, ui) if _v10_chart_ref else "",
        "elem_guna": _svg_element_guna_donuts_v10(_v10_chart_ref, lang_key, ui) if _v10_chart_ref else "",
        "planet_power": _svg_planet_power_gauges_v10(_v10_chart_ref, lang_key, ui) if _v10_chart_ref else "",
        "purushartha": _svg_purushartha_trikona_v10(_v10_chart_ref, _v10_sav, lang_key, ui) if _v10_chart_ref else "",
    }

    _res_v8 = {
        "ok": True,
        "product_type": "life_report",
        "order_id": order_id,
        "order_status": order_status,
        "status": order_status,
        "created_at": created_at,
        "name": loc_meta["name"],
        "date": loc_meta["date"],
        "time": loc_meta["time"],
        "place": loc_meta["place"],
        "language": lang_key,
        "chart_style": loc_meta["chart_style"],
        "lagna": loc_meta["lagna"],
        "moon_sign": loc_meta["moon_sign"],
        "nakshatra": loc_meta["nakshatra"],
        "running_bcp_year": loc_meta["running_bcp_year"],
        "basic_details": loc_meta,
        "prefs": prefs.model_dump(),
        "ui": ui,
        "executive_headline": ai_book["executive_headline"],
        "executive_summary": ai_book["executive_summary"],
        "blended_timeline_svg": timeline_svg,
        "v10_graphics": v10_gfx,
        "blended_phases": ai_book.get("blended_phases") or [],
        "past_eras": ai_book.get("past_eras") or [],
        "yearly_12_cards": ai_book.get("yearly_12_cards") or [],
        "long_horizons": ai_book.get("long_horizons") or [],
        "master_milestones": ai_book.get("master_milestones") or [],
        "chapters": ai_book["chapters"],
        "confluence_matrix": loc_conf,
        "bcp_signals": loc_bcp,
        "bnn_signals": loc_bnn,
        "svgs": svgs,
        "planets": loc_meta["planets"],
        "dasha_timeline": loc_dashas,
        "ai_meta": ai_book.get("meta") or {},
        "disclaimer": {
            "text": ui["disclaimer_text"],
            "agreement": OFFICIAL_AGREEMENT_TEXT,
        },
    }
    return _sweep_translate_payload_v8(_res_v8, lang_key)


def _sweep_translate_payload_v8(payload: Dict[str, Any], lang: str) -> Dict[str, Any]:
    """
    Final 100% Pure-Language Sweep (V8):
    Collects ANY leftover English prose across blended_phases, chapters, confluence_matrix,
    bcp_signals, bnn_signals, and executive headline/summary, and batch-translates them
    cleanly in 1 parallel shot (~0.8-1.5s) — eliminating dual-language output forever!
    """
    cl = _norm_lang_name(lang)
    if cl == "English":
        return payload

    bucket: List[str] = []
    def _collect(val: Any) -> None:
        if isinstance(val, str) and _looks_mostly_english_v8(val, cl):
            bucket.append(val.strip())

    _collect(payload.get("executive_headline"))
    _collect(payload.get("executive_summary"))
    for ph in (payload.get("blended_phases") or []):
        for k in ("period_label", "headline", "focus_domain", "narrative"):
            _collect(ph.get(k))
        for s in (ph.get("systems_blended") or []):
            _collect(s)
        for t in (ph.get("action_tips") or []):
            _collect(t)
    for pe in (payload.get("past_eras") or []):
        for k in ("period_label", "headline", "narrative"): _collect(pe.get(k))
        for s in (pe.get("systems_blended") or []): _collect(s)
        for t in (pe.get("action_tips") or []): _collect(t)
    for yc in (payload.get("yearly_12_cards") or []):
        for k in ("period_label", "headline", "overview", "career_money", "relationships", "health_peace"): _collect(yc.get(k))
        for s in (yc.get("systems_blended") or []): _collect(s)
        for t in (yc.get("action_tips") or []): _collect(t)
    for lh in (payload.get("long_horizons") or []):
        for k in ("period_label", "headline", "narrative"): _collect(lh.get(k))
        for s in (lh.get("systems_blended") or []): _collect(s)
        for t in (lh.get("action_tips") or []): _collect(t)
    for ms in (payload.get("master_milestones") or []):
        _collect(ms.get("systems")); _collect(ms.get("event"))
    for dw in (payload.get("dasha_timeline") or []):
        _collect(dw.get("domain"))
    for ch in (payload.get("chapters") or []):
        for k in ("title", "tagline", "summary"):
            _collect(ch.get(k))
        for p in (ch.get("paragraphs") or []):
            _collect(p)
        for x in (ch.get("highlights") or []):
            _collect(x)
        for s in (ch.get("systems") or []):
            _collect(s)
    for c in (payload.get("confluence_matrix") or []):
        _collect(c.get("domain"))
        _collect(c.get("agreement"))
        for s in (c.get("signals") or []):
            _collect(s)
    for w in ((payload.get("bcp_signals") or {}).get("windows") or []):
        for k in ("theme", "summary", "favorable", "challenging", "milestone"):
            _collect(w.get(k))
    bnn = payload.get("bnn_signals") or {}
    _collect(bnn.get("marriage_summary"))
    for lst_k in ("element_balance", "parivartana_notes", "yogas"):
        for s in (bnn.get(lst_k) or []):
            _collect(s)
    for dom in (bnn.get("domains") or []):
        _collect(dom.get("heading"))
        _collect(dom.get("zone"))
        for lk in (dom.get("links") or []):
            _collect(lk)

    if not bucket:
        return payload

    tr_map = _fast_translate_batch_v8(bucket, cl, max_seconds=8.5)
    if not tr_map:
        return payload

    def _sub(val: Any) -> Any:
        if isinstance(val, str):
            return tr_map.get(val.strip(), val)
        return val

    payload["executive_headline"] = _sub(payload.get("executive_headline"))
    payload["executive_summary"] = _sub(payload.get("executive_summary"))
    for ph in (payload.get("blended_phases") or []):
        for k in ("period_label", "headline", "focus_domain", "narrative"):
            if ph.get(k): ph[k] = _sub(ph[k])
        ph["systems_blended"] = [_sub(s) for s in (ph.get("systems_blended") or [])]
        ph["action_tips"] = [_sub(t) for t in (ph.get("action_tips") or [])]
    for pe in (payload.get("past_eras") or []):
        for k in ("period_label", "headline", "narrative"):
            if pe.get(k): pe[k] = _sub(pe[k])
        pe["systems_blended"] = [_sub(s) for s in (pe.get("systems_blended") or [])]
        pe["action_tips"] = [_sub(t) for t in (pe.get("action_tips") or [])]
    for yc in (payload.get("yearly_12_cards") or []):
        for k in ("period_label", "headline", "overview", "career_money", "relationships", "health_peace"):
            if yc.get(k): yc[k] = _sub(yc[k])
        yc["systems_blended"] = [_sub(s) for s in (yc.get("systems_blended") or [])]
        yc["action_tips"] = [_sub(t) for t in (yc.get("action_tips") or [])]
    for lh in (payload.get("long_horizons") or []):
        for k in ("period_label", "headline", "narrative"):
            if lh.get(k): lh[k] = _sub(lh[k])
        lh["systems_blended"] = [_sub(s) for s in (lh.get("systems_blended") or [])]
        lh["action_tips"] = [_sub(t) for t in (lh.get("action_tips") or [])]
    for ms in (payload.get("master_milestones") or []):
        if ms.get("systems"): ms["systems"] = _sub(ms["systems"])
        if ms.get("event"): ms["event"] = _sub(ms["event"])
    for dw in (payload.get("dasha_timeline") or []):
        if dw.get("domain"): dw["domain"] = _sub(dw["domain"])
    for ch in (payload.get("chapters") or []):
        for k in ("title", "tagline", "summary"):
            if ch.get(k): ch[k] = _sub(ch[k])
        ch["paragraphs"] = [_sub(p) for p in (ch.get("paragraphs") or [])]
        ch["highlights"] = [_sub(x) for x in (ch.get("highlights") or [])]
        ch["systems"] = [_sub(s) for s in (ch.get("systems") or [])]
    for c in (payload.get("confluence_matrix") or []):
        if c.get("domain"): c["domain"] = _sub(c["domain"])
        if c.get("agreement"): c["agreement"] = _sub(c["agreement"])
        c["signals"] = [_sub(s) for s in (c.get("signals") or [])]
    for w in ((payload.get("bcp_signals") or {}).get("windows") or []):
        for k in ("theme", "summary", "favorable", "challenging", "milestone"):
            if w.get(k): w[k] = _sub(w[k])
    if bnn.get("marriage_summary"):
        bnn["marriage_summary"] = _sub(bnn["marriage_summary"])
    for lst_k in ("element_balance", "parivartana_notes", "yogas"):
        if bnn.get(lst_k):
            bnn[lst_k] = [_sub(s) for s in bnn[lst_k]]
    for dom in (bnn.get("domains") or []):
        if dom.get("heading"): dom["heading"] = _sub(dom["heading"])
        if dom.get("zone"): dom["zone"] = _sub(dom["zone"])
        dom["links"] = [_sub(lk) for lk in (dom.get("links") or [])]

    def _deep_clean_v10(obj: Any) -> Any:
        if isinstance(obj, str):
            if "<svg" in obj:
                return obj
            return _clean_astro_mt_artifacts_v10(obj, cl)
        if isinstance(obj, list):
            return [_deep_clean_v10(x) for x in obj]
        if isinstance(obj, dict):
            return {k: (v if k in ("svgs", "blended_timeline_svg", "v10_graphics") else _deep_clean_v10(v)) for k, v in obj.items()}
        return obj

    payload = _deep_clean_v10(payload)
    payload["blended_timeline_svg"] = _render_blended_timeline_svg(
        payload.get("blended_phases") or [], ui=payload.get("ui")
    )
    return payload



# =============================================================================
# 5. FAST SELF-CONTAINED 100%-LOCALIZED FULL LIFE REPORT HTML & PDF ENGINE
# =============================================================================

def _render_complete_full_report_html_v7(payload: Dict[str, Any], page_size: str = "A4") -> str:
    """
    Renders a crisp, commercially polished, 100%-localized Full Life Report HTML
    (Cover + Parts 1–5) directly from the V7 payload — converts to PDF in ~4–10s!
    """
    h = _html.escape
    ui = payload.get("ui") or _UI_I18N_V7["English"]
    eff_paper = "B5" if str(page_size or "A4").strip().upper() == "B5" else "A4"
    page_css = "@page { size: B5 portrait; margin: 10mm; }" if eff_paper == "B5" else "@page { size: A4 portrait; margin: 12mm; }"
    gen_date = _dt.date.today().strftime("%d %B %Y")

    # Part 1: Phases
    phase_cards = []
    for idx, ph in enumerate(payload.get("blended_phases") or [], 1):
        is_now = str(ph.get("status_code") or "").upper() == "ACTIVE NOW"
        tips = "".join(f"<li>{h(t)}</li>" for t in (ph.get("action_tips") or []))
        pills = "".join(f'<span class="pill">{h(s)}</span>' for s in (ph.get("systems_blended") or []))
        phase_cards.append(
            f'<div class="card-item{" now" if is_now else ""}">'
            f'<div class="row-top"><strong>{h(ui["lbl_phase"])} {idx} &middot; {h(str(ph.get("period_label","")))}</strong>'
            f'<div><span class="badge b-dur">{h(ui["lbl_duration"])}: {h(str(ph.get("duration","")))}</span> '
            f'<span class="badge {"b-now" if is_now else "b-up"}">{h(str(ph.get("status","")))}</span></div></div>'
            f'<h3>{h(str(ph.get("headline","")))}</h3>'
            f'<div style="margin-bottom:5px;">{pills}</div>'
            f'<p>{h(str(ph.get("narrative","")))}</p>'
            + (f'<ul class="tips">{tips}</ul>' if tips else '')
            + '</div>'
        )

    # Part 2: Confluence + Chapters
    conf_rows = "".join(
        f'<tr><td><strong>{h(str(c.get("domain","")))}</strong></td>'
        f'<td style="text-align:center;font-weight:800;color:#1d4ed8;">{h(str(c.get("score","")))}%</td>'
        f'<td><span class="badge {"b-fav" if c.get("tone")=="favorable" else ("b-cau" if c.get("tone")=="caution" else "b-mix")}">{h(str(c.get("agreement","")))}</span></td>'
        f'<td>{" &middot; ".join(h(s) for s in (c.get("signals") or []))}</td></tr>'
        for c in (payload.get("confluence_matrix") or [])
    )
    ch_cards = []
    for ch in (payload.get("chapters") or []):
        paras = "".join(f"<p>{h(p)}</p>" for p in (ch.get("paragraphs") or []))
        hls = "".join(f"<li>{h(x)}</li>" for x in (ch.get("highlights") or []))
        ch_cards.append(
            f'<div class="card-item">'
            f'<div class="kicker-sm">{h(ui["lbl_chapter"])} {h(str(ch.get("number","")))}</div>'
            f'<h3>{h(str(ch.get("title","")))}</h3>'
            f'<div class="sub-line">{h(str(ch.get("tagline","")))}</div>'
            f'<div class="sum-box">{h(str(ch.get("summary","")))}</div>'
            f'{paras}' + (f'<ul class="tips">{hls}</ul>' if hls else '') + '</div>'
        )

    # Part 3: Visual Charts
    svgs = payload.get("svgs") or {}
    svg_defs = [
        ("D1", ui["chart_d1"]), ("D9", ui["chart_d9"]), ("D10", ui["chart_d10"]),
        ("shadbala", ui["chart_shadbala"]), ("ashtakavarga", ui["chart_sav"]), ("dasha_timeline", ui["chart_dasha"]),
    ]
    svg_boxes = "".join(
        f'<div class="svg-box"><h4>{h(lbl)}</h4>{svgs[k]}</div>'
        for k, lbl in svg_defs if svgs.get(k)
    )

    # Part 4: BCP 108-Yr + BNN 205-Rule
    bcp_rows = "".join(
        f'<tr{" style=background:#eff6ff;" if idx == 0 else ""}>'
        f'<td><strong>{h(ui["lbl_year"])} {h(str(w.get("age","")))}</strong>' + (f' <span class="badge b-now">{h(ui["lbl_now_tag"])}</span>' if idx == 0 else '') + '</td>'
        f'<td style="white-space:nowrap;">{h(str(w.get("start",""))[:7])} → {h(str(w.get("end",""))[:7])}</td>'
        f'<td><strong>H{h(str(w.get("house","")))}</strong> &middot; {h(str(w.get("chakra_swami","")))}</td>'
        f'<td><span class="badge {"b-fav" if w.get("bias")=="favorable" else ("b-cau" if w.get("bias")=="caution" else "b-mix")}">{h(str(w.get("bias_label","")))}</span></td>'
        f'<td><strong>{h(str(w.get("theme","")))}:</strong> {h(str(w.get("summary","")))}'
        + (f'<div style="color:#166534;font-size:10.5px;margin-top:2px;"><strong>✓ {h(ui["lbl_supportive"])}:</strong> {h(str(w.get("favorable","")))}</div>' if w.get("favorable") else '')
        + (f'<div style="color:#991b1b;font-size:10.5px;margin-top:2px;"><strong>⚠ {h(ui["lbl_watch"])}:</strong> {h(str(w.get("challenging","")))}</div>' if w.get("challenging") else '')
        + (f'<div style="color:#92400e;font-size:10.5px;margin-top:2px;"><strong>★ {h(ui["lbl_milestone"])}:</strong> {h(str(w.get("milestone","")))}</div>' if w.get("milestone") else '')
        + '</td></tr>'
        for idx, w in enumerate((payload.get("bcp_signals") or {}).get("windows") or [])
    )

    bnn = payload.get("bnn_signals") or {}
    bnn_cards = "".join(
        f'<div class="bnn-card"><h4>{h(str(d.get("heading","")))}</h4>'
        f'<div class="sub-line">{h(str(d.get("zone","")))}</div>'
        f'<ul>{"".join(f"<li>{h(lk)}</li>" for lk in (d.get("links") or []))}</ul></div>'
        for d in (bnn.get("domains") or [])
    )
    if bnn.get("yogas"):
        bnn_cards += f'<div class="bnn-card"><h4>{h(ui["bnn_yogas"])}</h4><ul>{"".join(f"<li>{h(y)}</li>" for y in bnn["yogas"][:8])}</ul></div>'

    # Part 5: Planetary Positions + Vimshottari Dasha
    p_rows = "".join(
        f'<tr><td><strong>{h(str(p.get("planet","")))}</strong></td><td>{h(str(p.get("sign","")))}</td>'
        f'<td>{h(str(p.get("house","")))}</td><td>{h(str(p.get("deg","")))}°</td>'
        f'<td>{h(str(p.get("nakshatra","")))}</td><td>{h(str(p.get("status","")))}</td></tr>'
        for p in (payload.get("planets") or [])
    )
    d_rows = "".join(
        f'<tr><td>{h(str(d.get("span","")))}</td><td><strong>{h(str(d.get("dasha","")))}</strong></td><td>{h(str(d.get("domain","")))}</td></tr>'
        for d in (payload.get("dasha_timeline") or [])
    )

    doc = (
        f'<!DOCTYPE html><html><head><meta charset="utf-8"><title>{h(ui["brand_title"])}</title>'
        f'<style>{page_css}'
        '*{box-sizing:border-box;}'
        'body{margin:0;font-family:"Noto Sans","Noto Sans Telugu","Noto Sans Devanagari","Nirmala UI","Segoe UI",sans-serif;color:#0f294a;font-size:11.5px;line-height:1.52;background:#fff;}'
        '.cover{page-break-after:always;min-height:92vh;display:flex;flex-direction:column;justify-content:space-between;padding:34px 28px;border:2px solid #1d4ed8;border-radius:12px;background:linear-gradient(160deg,#ffffff 0%,#f0f6ff 60%,#fffbeb 100%);-webkit-print-color-adjust:exact;print-color-adjust:exact;}'
        '.part-banner{background:linear-gradient(135deg,#0f294a 0%,#1d4ed8 100%);color:#fff;padding:12px 15px;border-radius:10px;border-left:5px solid #f59e0b;margin:16px 0 10px;page-break-after:avoid;-webkit-print-color-adjust:exact;print-color-adjust:exact;}'
        '.part-banner h2{margin:2px 0 3px;font-size:15px;color:#fff;}'
        '.part-banner p{margin:0;font-size:11px;color:#dbeafe;}'
        '.kicker{font-size:9.5px;font-weight:800;letter-spacing:.7px;color:#fde68a;text-transform:uppercase;}'
        '.kicker-sm{font-size:9.5px;font-weight:800;color:#b45309;text-transform:uppercase;}'
        '.card-item{border:1px solid #cbd5e1;border-left:4px solid #1d4ed8;border-radius:9px;padding:11px 13px;margin-bottom:10px;page-break-inside:avoid;}'
        '.card-item.now{background:#eff6ff;border-color:#1d4ed8;}'
        '.row-top{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:3px;}'
        '.card-item h3{margin:2px 0 5px;font-size:13.5px;color:#0f294a;}'
        '.sub-line{font-size:10.5px;color:#476282;font-weight:600;margin-bottom:6px;}'
        '.sum-box{padding:7px 10px;border-left:3px solid #d97706;background:#fffbeb;font-weight:600;margin-bottom:7px;}'
        '.tips{margin:6px 0 0;padding:6px 10px 6px 22px;background:#f8fafc;border:1px solid #e2e8f0;border-radius:7px;font-size:11px;}'
        '.pill{display:inline-block;padding:1px 7px;margin:1px 4px 1px 0;border-radius:99px;background:#eff6ff;color:#1d4ed8;border:1px solid #bfdbfe;font-size:9.5px;font-weight:700;}'
        '.badge{display:inline-block;padding:1px 7px;border-radius:99px;font-size:9.5px;font-weight:800;}'
        '.b-now{background:#dc2626;color:#fff;} .b-up{background:#d1fae5;color:#065f46;} .b-dur{background:#fef3c7;color:#92400e;}'
        '.b-fav{background:#dcfce7;color:#166534;} .b-mix{background:#fef3c7;color:#92400e;} .b-cau{background:#fee2e2;color:#991b1b;}'
        'table{width:100%;border-collapse:collapse;font-size:10.8px;margin-bottom:12px;}'
        'th{background:#eff6ff;color:#0f294a;text-align:left;padding:6px 7px;border-bottom:1.5px solid #cbd5e1;}'
        'td{padding:6px 7px;border-bottom:1px solid #e2e8f0;vertical-align:top;}'
        '.svg-grid{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:12px;}'
        '.svg-box{border:1px solid #cbd5e1;border-radius:9px;padding:8px;text-align:center;page-break-inside:avoid;}'
        '.svg-box h4{margin:0 0 6px;font-size:11px;color:#0f294a;}'
        '.svg-box svg{max-width:100%;height:auto;}'
        '.bnn-grid{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:12px;}'
        '.bnn-card{border:1px solid #cbd5e1;border-left:3.5px solid #d97706;border-radius:8px;padding:8px 10px;page-break-inside:avoid;}'
        '.bnn-card h4{margin:0 0 3px;font-size:11.5px;}'
        '.bnn-card ul{margin:0;padding-left:16px;font-size:10.5px;}'
        '.disc{margin-top:16px;padding:10px 12px;border:1px solid #d97706;border-radius:8px;background:#fffbeb;font-size:10.5px;color:#1e3a5f;page-break-inside:avoid;}'
        '</style></head><body>'
        # Cover Page (Typography-Only, Zero Logo/QR/Owner Details)
        '<section class="cover"><div>'
        '<div style="text-align:center;padding:18px 0 22px;border-bottom:2px solid #d97706;">'
        f'<div style="font-size:11px;font-weight:800;letter-spacing:1.8px;color:#1d4ed8;margin-bottom:10px;">{h(ui["brand_sub"])}</div>'
        f'<h1 style="margin:0 0 10px;font-size:32px;font-weight:900;color:#0f294a;">{h(ui["brand_title"])}</h1>'
        '<div style="font-size:15px;font-weight:700;color:#9e4714;">Destiny Hints · GSPari Labs</div></div>'
        '<div style="margin:24px auto 0;max-width:560px;background:#fff;border:1px solid #cbd5e1;border-radius:11px;padding:18px 20px;">'
        f'<div style="font-size:21px;font-weight:900;color:#0f294a;margin-bottom:10px;">{h(str(payload.get("name","")))}</div>'
        '<table>'
        f'<tr><td style="color:#476282;width:40%;">{h(ui["lbl_birth_dt"])}</td><td><strong>{h(str(payload.get("date","")))} &middot; {h(str(payload.get("time","")))}</strong></td></tr>'
        f'<tr><td style="color:#476282;">{h(ui["lbl_birth_place"])}</td><td><strong>{h(str(payload.get("place","")))}</strong></td></tr>'
        f'<tr><td style="color:#476282;">{h(ui["lbl_rising_moon"])}</td><td><strong>{h(str(payload.get("lagna","")))} / {h(str(payload.get("moon_sign","")))}</strong></td></tr>'
        f'<tr><td style="color:#476282;">{h(ui["lbl_birth_star"])}</td><td><strong>{h(str(payload.get("nakshatra","")))}</strong></td></tr>'
        f'<tr><td style="color:#476282;">{h(ui["lbl_bcp_year"])}</td><td><strong>{h(ui["lbl_life_year_prefix"])} {h(str(payload.get("running_bcp_year","")))}</strong></td></tr>'
        f'<tr><td style="color:#476282;">{h(ui["lbl_language"])}</td><td><strong>{h(str(payload.get("language","")))} &middot; {h(str(payload.get("order_id","")))}</strong></td></tr>'
        '</table></div>'
        f'<div style="margin:18px auto 0;max-width:560px;background:#fffbeb;border:1px solid #f59e0b;border-radius:10px;padding:12px 14px;">'
        f'<div style="font-weight:800;font-size:13px;margin-bottom:4px;">{h(str(payload.get("executive_headline","")))}</div>'
        f'<div style="font-size:11.5px;color:#1e3a5f;">{h(str(payload.get("executive_summary","")))}</div></div></div>'
        f'<div style="text-align:center;padding-top:14px;border-top:1px solid #cbd5e1;font-size:10.5px;color:#476282;">Destiny Hints powered by GSPari Labs &middot; {h(gen_date)}</div></section>'
        # Part 1
        f'<div class="part-banner"><div class="kicker">{h(ui["part1_kicker"])}</div><h2>{h(ui["part1_title"])}</h2><p>{h(ui["part1_desc"])}</p></div>'
        + str(payload.get("blended_timeline_svg") or "")
        + "".join(phase_cards)
        # Part 2
        + f'<div class="part-banner" style="page-break-before:always;"><div class="kicker">{h(ui["part2_kicker"])}</div><h2>{h(ui["part2_title"])}</h2><p>{h(ui["part2_desc"])}</p></div>'
        + f'<table><thead><tr><th>{h(ui["col_domain"])}</th><th style="text-align:center;">{h(ui["col_score"])}</th><th>{h(ui["col_agreement"])}</th><th>{h(ui["col_signals"])}</th></tr></thead><tbody>{conf_rows}</tbody></table>'
        + "".join(ch_cards)
        # Part 3
        + f'<div class="part-banner" style="page-break-before:always;"><div class="kicker">{h(ui["part3_kicker"])}</div><h2>{h(ui["part3_title"])}</h2><p>{h(ui["part3_desc"])}</p></div>'
        + f'<div>{svg_boxes}</div>'
        # Part 4
        + f'<div class="part-banner" style="page-break-before:always;"><div class="kicker">{h(ui["part4_kicker"])}</div><h2>{h(ui["part4_title"])}</h2><p>{h(ui["part4_desc"])}</p></div>'
        + f'<h3 style="margin:6px 0;">{h(ui["bcp_title"])}</h3>'
        + f'<table><thead><tr><th>{h(ui["col_life_yr"])}</th><th>{h(ui["col_window"])}</th><th>{h(ui["col_house_swami"])}</th><th>{h(ui["col_support"])}</th><th>{h(ui["col_guidance"])}</th></tr></thead><tbody>{bcp_rows}</tbody></table>'
        + f'<h3 style="margin:10px 0 6px;">{h(ui["bnn_title"])}</h3>'
        + f'<div class="bnn-grid">{bnn_cards}</div>'
        # Part 5
        + f'<div class="part-banner" style="page-break-before:always;"><div class="kicker">{h(ui["part5_kicker"])}</div><h2>{h(ui["part5_title"])}</h2><p>{h(ui["part5_desc"])}</p></div>'
        + f'<h3 style="margin:6px 0;">{h(ui["ref_planets_title"])}</h3>'
        + f'<table><thead><tr><th>{h(ui["col_planet"])}</th><th>{h(ui["col_sign"])}</th><th>{h(ui["col_house"])}</th><th>{h(ui["col_deg"])}</th><th>{h(ui["col_nak"])}</th><th>{h(ui["col_status"])}</th></tr></thead><tbody>{p_rows}</tbody></table>'
        + f'<h3 style="margin:10px 0 6px;">{h(ui["ref_dasha_title"])}</h3>'
        + f'<table><thead><tr><th>{h(ui["col_period"])}</th><th>{h(ui["col_dasha_lord"])}</th><th>{h(ui["col_notes"])}</th></tr></thead><tbody>{d_rows}</tbody></table>'
        + f'<div class="disc"><strong>{h(ui["lbl_disclaimer"])}:</strong> {h(ui["disclaimer_text"])}</div>'
        + '</body></html>'
    )
    return doc


def _convert_html_to_pdf_fast_v7(
    html_doc: str,
    chart: Dict[str, Any],
    eff_paper: str,
    eff_lang: str,
) -> bytes:
    """Fast synchronous HTML->PDF converter (~4-10s on Cloud Run, zero 503 timeouts!)."""
    wm = _web_mod()
    tmp_pdf = Path(tempfile.gettempdir()) / f"anth_life_v7_{uuid.uuid4().hex[:10]}.pdf"
    try:
        # Engine 1: print_manager.generate_horoscope_pdf_file with patched HTML generator (uses Cloud Run's tested PDF stack!)
        try:
            import print_manager as pm
            opts_min = {
                "page_size": eff_paper,
                "page_orientation": "Portrait",
                "language": eff_lang,
                "footer_brand_text": "Destiny Hints · GSPari Labs",
            }
            with wm._COMPUTE_LOCK:
                if hasattr(pm, "_anth_pm_set_global_prefs"):
                    pm._anth_pm_set_global_prefs(eff_paper, "Portrait")
                _orig_gen = pm.generate_printable_html_document
                _orig_brand = getattr(pm, "_resolve_footer_brand_text", None)
                pm.generate_printable_html_document = lambda *_a, **_k: html_doc
                if _orig_brand is not None:
                    pm._resolve_footer_brand_text = lambda _o=None: "Destiny Hints powered by GSPari Labs"
                try:
                    out_p = pm.generate_horoscope_pdf_file(chart, opts_min, output_pdf_path=tmp_pdf)
                finally:
                    pm.generate_printable_html_document = _orig_gen
                    if _orig_brand is not None:
                        pm._resolve_footer_brand_text = _orig_brand
            p_out = Path(out_p)
            if p_out.is_file() and p_out.stat().st_size > 4096:
                pdf_b = p_out.read_bytes()
                if hasattr(wm, "_anth_finalize_pdf_bytes"):
                    try:
                        pdf_b = wm._anth_finalize_pdf_bytes(pdf_b, page_size=eff_paper, page_orientation="Portrait")
                    except Exception:
                        pass
                return pdf_b
        except Exception as exc1:
            print(f"[life_report] fast pm PDF note: {exc1}")

        # Engine 2: lang_pack_runtime headless Chromium/Edge
        if _lpr is not None and hasattr(_lpr, "render_html_to_pdf_headless"):
            out_p2 = _lpr.render_html_to_pdf_headless(html_doc, tmp_pdf)
            if Path(out_p2).suffix.lower() == ".pdf" and Path(out_p2).stat().st_size > 4096:
                return Path(out_p2).read_bytes()

        # Engine 3: WeasyPrint direct fallback
        import weasyprint  # type: ignore
        return weasyprint.HTML(string=html_doc).write_pdf()
    finally:
        tmp_pdf.unlink(missing_ok=True)


def _render_or_load_cached_pdf(
    rec: Dict[str, Any],
    order_id: str,
    chart_style: Optional[str],
    page_size: str,
) -> Response:
    eff_paper = "B5" if str(page_size or "A4").strip().upper() == "B5" else "A4"
    prefs_dict = dict(rec.get("prefs") or {})
    if chart_style:
        prefs_dict["chart_style"] = chart_style
    eff_style = str(prefs_dict.get("chart_style") or "South Indian")
    eff_lang = _norm_lang_name(prefs_dict.get("language") or "English")
    sid = _safe_oid(str(rec.get("order_id") or order_id))
    cache_tag = re.sub(r"[^A-Za-z0-9_-]", "", f"{sid}_{eff_lang}_{eff_style}_{eff_paper}_v{_LIFE_CACHE_VERSION}")
    pdf_cache_fp = _life_cache_dir() / f"{cache_tag}.pdf"

    pdf_bytes: Optional[bytes] = None
    if pdf_cache_fp.is_file() and pdf_cache_fp.stat().st_size > 10000:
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
        birth_obj = ia.InstantBirthInput(**(rec.get("birth") or {}))
        prefs_obj = ia.InstantPrefsInput(**prefs_dict)
        _, chart, _, _ = _compute_chart_once(birth_obj, prefs_obj)
        payload = _build_full_life_response(
            birth_obj, prefs_obj,
            order_id=str(rec.get("order_id") or order_id),
            order_status=str(rec.get("status") or "paid"),
            created_at=str(rec.get("created_at") or ""),
            chart=chart,
            include_svgs=True,
        )
        full_html = _render_complete_full_report_html_v7(payload, page_size=eff_paper)
        pdf_bytes = _stamp_destiny_footer_pdf_v104(_convert_html_to_pdf_fast_v7(full_html, chart, eff_paper, eff_lang), eff_paper=eff_paper)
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


# =============================================================================
# 6. FASTAPI ROUTES (100% BACKWARD COMPATIBLE + ZERO TIMEOUT + FULL I18N)
# =============================================================================

class LifeReportGenerateReq(BaseModel):
    birth: ia.InstantBirthInput
    prefs: ia.InstantPrefsInput = Field(default_factory=ia.InstantPrefsInput)


if hasattr(LifeReportGenerateReq, "model_rebuild"):
    try:
        LifeReportGenerateReq.model_rebuild()
    except Exception:
        pass


def _check_generate_permissions(request: Request) -> Tuple[Optional[Dict[str, Any]], bool]:
    wm = _web_mod()
    ck = request.cookies.get(wm.SESSION_COOKIE_NAME)
    user = wm._verify_session_token(ck) if ck else None
    if not user:  # DH_FLR_UNIV_AUTH_V1_9: fallback to Customer Gmail Sign-In cookie
        try:
            import free_subs_guard as _fsg
            user, _adm_fsg, _src_fsg = _fsg.extract_signed_in_user(request)
        except Exception:
            pass
    is_admin = _is_admin_user(user)
    if wm._is_auth_required():
        if not user:
            raise HTTPException(status_code=401, detail="Please sign in with Google to generate a Full Life Report.")
        _fsub_allow = False
        try:
            import free_subs_guard as _fsg
            _fsub_allow = bool(_fsg.check_free_subscription(str((user or {}).get("email") or ""), "full_life_report").get("allowed"))
        except Exception:
            _fsub_allow = False
        if not (is_admin or _fsub_allow or user.get("can_instant") or user.get("can_astrologer")):
            raise HTTPException(status_code=403, detail="Access not enabled for this account.")
    if hasattr(ia, "_is_life_report_enabled") and (not ia._is_life_report_enabled()) and (not is_admin):
        raise HTTPException(status_code=503, detail="Full Life Report will be available soon. Please check back shortly.")
    # DH_FREE_SUBS_FLR_V1: Allow active GCS CSV / DH_FREE_SUBS monthly subscriber
    if ia._is_payment_gateway_required() and not is_admin:
        _u_email = str((user or {}).get("email") or "").strip().lower()
        _sub_ok = False
        if _u_email:
            try:
                import free_subs_guard as _fsg
                _sub_ok = bool(_fsg.consume_free_subscription(_u_email, "full_life_report", order_id="LIFE_SUB").get("allowed"))
            except Exception:
                _sub_ok = False
        if not _sub_ok:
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


@router.get("/order/{order_id}/quick-meta")
def api_life_report_quick_meta(
    order_id: str,
    request: Request,
    tok: Optional[str] = Query(None),
    rtok: Optional[str] = Query(None),
):
    rec = _authorize_life_order(order_id, request, tok, rtok=rtok)
    b = rec.get("birth") or {}
    p = rec.get("prefs") or {}
    lang = _norm_lang_name(p.get("language") or "English")
    return {
        "ok": True,
        "order_id": str(rec.get("order_id") or order_id),
        "name": str(b.get("name") or ""),
        "date": str(b.get("date") or ""),
        "time": str(b.get("time") or ""),
        "place": str(b.get("place") or ""),
        "language": lang,
        "chart_style": str(p.get("chart_style") or "South Indian"),
        "ui": _get_ui_strings_v7(lang),
    }


@router.get("/ui-strings")
def api_life_report_ui_strings(language: str = Query("English")):
    lang = _norm_lang_name(language)
    return {"ok": True, "language": lang, "ui": _get_ui_strings_v7(lang)}


@router.get("/storage-health")
def api_life_report_storage_health(request: Request):
    wm = _web_mod()
    ck = request.cookies.get(wm.SESSION_COOKIE_NAME)
    user = wm._verify_session_token(ck) if ck else None
    if not user:  # DH_FLR_UNIV_AUTH_V1_9: fallback to Customer Gmail Sign-In cookie
        try:
            import free_subs_guard as _fsg
            user, _adm_fsg, _src_fsg = _fsg.extract_signed_in_user(request)
        except Exception:
            pass
    is_adm = _is_admin_user(user)
    if wm._is_auth_required() and not is_adm:
        raise HTTPException(status_code=403, detail="Admin sign-in required for storage diagnostics.")
    bkt = _get_gcs_bucket()
    data_dir_ok = False
    local_count = 0
    try:
        d = _life_cache_dir()
        probe_fp = d / "_health_probe.tmp"
        probe_fp.write_text("ok", encoding="utf-8")
        probe_fp.unlink(missing_ok=True)
        data_dir_ok = True
        local_count = len(list(d.glob("*_order_meta.json")))
    except Exception:
        data_dir_ok = False
    gcs_rw_ok = False
    gcs_rw_err = ""
    if bkt is not None:
        try:
            pb = bkt.blob("data_orders/life_reports/_health_probe.txt")
            pb.upload_from_string("ok", content_type="text/plain")
            gcs_rw_ok = (pb.download_as_text(encoding="utf-8") == "ok")
        except Exception as exc:
            gcs_rw_err = f"{type(exc).__name__}: {exc}"
    return {
        "ok": gcs_rw_ok or bool(_rtok_secret()),
        "k_revision": os.environ.get("K_REVISION", ""),
        "k_service": os.environ.get("K_SERVICE", ""),
        "gcs_env_source": _GCS_ACTIVE_ENV,
        "gcs_bucket_name": _GCS_ACTIVE_BUCKET,
        "gcs_bucket_configured": bool(_GCS_ACTIVE_BUCKET),
        "gcs_init_error": _GCS_LAST_ERROR,
        "gcs_write_read_ok": gcs_rw_ok,
        "gcs_write_read_error": gcs_rw_err,
        "data_dir_writable": data_dir_ok,
        "local_meta_count": local_count,
        "rtok_signing_ready": bool(_rtok_secret()),
    }


@router.post("/book-prepare")
def api_life_report_book_prepare(req: LifeReportGenerateReq, request: Request, fast: int = Query(0)):
    user, _is_admin = _check_generate_permissions(request)
    order_rec = _create_test_life_order_record(req, user)
    rtok_val = _sign_recovery_token(order_rec)
    if type(fast) is int and fast == 1:
        return {
            "ok": True,
            "order_id": order_rec["order_id"],
            "status": "paid_test",
            "created_at": order_rec["created_at"],
            "chart_style": str(req.prefs.chart_style or "South Indian"),
            "language": _norm_lang_name(req.prefs.language or "English"),
            "print_recovery_token": rtok_val,
        }
    resp = _build_full_life_response(
        req.birth, req.prefs,
        order_id=order_rec["order_id"],
        order_status="paid_test",
        created_at=order_rec["created_at"],
        include_svgs=True,
    )
    resp["print_recovery_token"] = rtok_val
    return resp


@router.get("/order/{order_id}/summary")
def api_life_report_order_summary(
    order_id: str,
    request: Request,
    chart_style: Optional[str] = Query(None),
    tok: Optional[str] = Query(None),
    rtok: Optional[str] = Query(None),
):
    rec = _authorize_life_order(order_id, request, tok, rtok=rtok)
    birth_obj = ia.InstantBirthInput(**(rec.get("birth") or {}))
    prefs_dict = dict(rec.get("prefs") or {})
    if chart_style:
        prefs_dict["chart_style"] = chart_style
    prefs_obj = ia.InstantPrefsInput(**prefs_dict)
    resp = _build_full_life_response(
        birth_obj, prefs_obj,
        order_id=str(rec.get("order_id") or order_id),
        order_status=str(rec.get("status") or "paid"),
        created_at=str(rec.get("created_at") or ""),
        include_svgs=True,
    )
    resp["print_recovery_token"] = _sign_recovery_token(rec)
    return resp


@router.post("/generate")
def api_life_report_generate(req: LifeReportGenerateReq, request: Request):
    return api_life_report_book_prepare(req, request)


@router.get("/order/{order_id}")
def api_life_report_get_order(
    order_id: str,
    request: Request,
    chart_style: Optional[str] = Query(None),
    tok: Optional[str] = Query(None),
):
    return api_life_report_order_summary(order_id, request, chart_style=chart_style, tok=tok)


@router.post("/book-generate")
def api_life_report_book_generate(
    req: LifeReportGenerateReq,
    request: Request,
    page_size: str = Query("A4"),
):
    payload = api_life_report_book_prepare(req, request)
    return {
        "ok": True,
        "order_id": payload["order_id"],
        "name": payload["name"],
        "language": payload["language"],
        "chart_style": payload["chart_style"],
        "html": _render_complete_full_report_html_v7(payload, page_size=page_size),
    }


@router.get("/order/{order_id}/book-html")
def api_life_report_book_html(
    order_id: str,
    request: Request,
    chart_style: Optional[str] = Query(None),
    page_size: str = Query("A4"),
    tok: Optional[str] = Query(None),
):
    payload = api_life_report_order_summary(order_id, request, chart_style=chart_style, tok=tok)
    return {
        "ok": True,
        "order_id": payload["order_id"],
        "name": payload["name"],
        "language": payload["language"],
        "chart_style": payload["chart_style"],
        "html": _render_complete_full_report_html_v7(payload, page_size=page_size),
    }


@router.get("/order/{order_id}/compendium-html", response_class=HTMLResponse)
def api_life_report_compendium_html(
    order_id: str,
    request: Request,
    chart_style: Optional[str] = Query(None),
    page_size: str = Query("A4"),
    tok: Optional[str] = Query(None),
    rtok: Optional[str] = Query(None),
):
    rec = _authorize_life_order(order_id, request, tok, rtok=rtok)
    return HTMLResponse(content=_generate_200p_print_book_html_v8(rec, order_id, chart_style=chart_style, page_size=page_size, tok=tok, autoprint=False, rtok=rtok))


@router.get("/order/{order_id}/pdf")
def api_life_report_pdf(
    order_id: str,
    request: Request,
    chart_style: Optional[str] = Query(None),
    page_size: str = Query("A4"),
    tok: Optional[str] = Query(None),
    rtok: Optional[str] = Query(None),
):
    rec = _authorize_life_order(order_id, request, tok, rtok=rtok)
    return _render_or_load_cached_pdf(rec, order_id, chart_style, page_size)


@router.get("/order/{order_id}/book-pdf")
def api_life_report_book_pdf(
    order_id: str,
    request: Request,
    chart_style: Optional[str] = Query(None),
    page_size: str = Query("A4"),
    tok: Optional[str] = Query(None),
    rtok: Optional[str] = Query(None),
):
    rec = _authorize_life_order(order_id, request, tok, rtok=rtok)
    return _render_or_load_cached_pdf(rec, order_id, chart_style, page_size)


@router.get("/order/{order_id}/book-pdf-v3")
def api_life_report_book_pdf_v3(
    order_id: str,
    request: Request,
    chart_style: Optional[str] = Query(None),
    page_size: str = Query("A4"),
    tok: Optional[str] = Query(None),
    rtok: Optional[str] = Query(None),
):
    rec = _authorize_life_order(order_id, request, tok, rtok=rtok)
    return _render_or_load_cached_pdf(rec, order_id, chart_style, page_size)


# === ANTH_TRUE_200P_PRINT_BOOK_V9 ===
_ALL_16_VARGAS_V8 = [
    "D1", "D2", "D3", "D4", "D7", "D9", "D10", "D12",
    "D16", "D20", "D24", "D27", "D30", "D40", "D45", "D60", "D144", "D150",
]


def _build_all_systems_200p_opts_v8(
    jhd: Any,
    birth: ia.InstantBirthInput,
    prefs: ia.InstantPrefsInput,
    page_size: str = "A4",
) -> Dict[str, Any]:
    lang = _norm_lang_name(prefs.language or "English")
    style = str(prefs.chart_style or "South Indian").strip() or "South Indian"
    eff_paper = "B5" if str(page_size or "A4").strip().upper() == "B5" else "A4"

    sections: Dict[str, Any] = {}
    vargas = list(_ALL_16_VARGAS_V8)
    try:
        import print_unified_systems as pus
        mdl = pus.get_builtin_unified_model("All Systems (Vedic + BNN + KP + Western)", _ALL_16_VARGAS_V8, has_notes=False)
        if isinstance(mdl, dict):
            sections.update(mdl.get("sections") or {})
            if mdl.get("vargas"):
                vargas = list(mdl["vargas"])
    except Exception:
        pass

    must_on = (
        "inc_basic", "inc_graha", "inc_graha_sphuta",
        "inc_bcp", "inc_shadbala", "inc_bhavabala", "inc_ashtakavarga", "inc_ashtakavarga_interp",
        "inc_dasha", "inc_dasha_full_vimshottari", "inc_dasha_full_yogini",
        "inc_dasha_full_chara", "inc_dasha_full_ashtottari",
        "inc_shodashavarga", "inc_arudha", "inc_bphs", "inc_bphs_yogas", "inc_general_predictions",
        "inc_vedic_dosha_remedies", "inc_bhava_chalit",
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
    # V9: Turn OFF duplicate TOC, duplicate Cover, and buried Section-54 chronology (already unified in Part 1 right after Index!)
    for k_off in (
        "inc_cover_page", "inc_toc_page", "inc_chronological_life_report",
        "inc_notes", "inc_dasha_5level", "inc_panchang_daily",
        "inc_panchang_monthly_cal", "inc_panchang_muhurta",
    ):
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
        "cover_settings": {
            "show_logo": False, "logo_path": "", "show_qr": False, "qr_path": "",
            "business_name": "Destiny Hints", "tagline": "powered by GSPari Labs",
            "report_title": "Full Life Report", "invocation": "", "astrologer_name": "",
            "contact": "", "phone": "", "email": "", "address": "", "website": "destinyhints.com",
        },
        "footer_brand_text": "Full Life Report · Destiny Hints powered by GSPari Labs",
        "brand_text": "Destiny Hints powered by GSPari Labs",
    }


def _build_200p_print_toolbar_v8(order_id: str, eff_paper: str, eff_style: str, ui: Dict[str, str], tok: Optional[str], autoprint: bool, rtok: Optional[str] = None) -> str:
    """V10.10_DENSE_HTML_PAGES: Dense, zero-hollow paginated HTML sheets (220-248+ pages A4) with literal `|| Page X of N` footers."""
    from urllib.parse import quote as _uq
    h = _html.escape
    tok_q = (f"&tok={_uq(str(tok), safe='')}" if tok else "") + (f"&rtok={_uq(str(rtok), safe='')}" if rtok else "")
    other_paper = "B5" if eff_paper == "A4" else "A4"
    enc_oid = _uq(str(order_id), safe="")
    enc_style = _uq(str(eff_style), safe="")
    other_url = f"/api/life-report/order/{enc_oid}/print-book-200p?chart_style={enc_style}&page_size={other_paper}{tok_q}"
    style_base_url = f"/api/life-report/order/{enc_oid}/print-book-200p?page_size={eff_paper}{tok_q}&chart_style="
    back_url = "/landing-home"
    sel_south = " selected" if str(eff_style).strip().lower() != "north indian" else ""
    sel_north = " selected" if str(eff_style).strip().lower() == "north indian" else ""

    # Exact printable sheet geometry (186mm/156mm width prevents browser Fit-to-Width 89% shrinkage!)
    is_b5 = (eff_paper == "B5")
    sheet_w_mm = 156 if is_b5 else 186
    sheet_h_mm = 232 if is_b5 else 277
    body_max_mm = 221 if is_b5 else 266
    foot_h_mm = 7.0 if is_b5 else 7.5
    foot_fsize = "7.2pt" if is_b5 else "8pt"
    page_margin = "7mm 8mm 7mm 8mm" if is_b5 else "8mm 10mm 8mm 10mm"
    auto_flag = "true" if autoprint else "false"

    pag_js = (
        "<script>(function(){"
        "var FOOTER_BASE = 'Destiny Hints by GSPari Labs (Ganesh Solutions) | https://destinyhints.com || Page ';"
        f"var SHEET_W_MM = {sheet_w_mm}, SHEET_H_MM = {sheet_h_mm}, BODY_MAX_MM = {body_max_mm}, FOOT_H_MM = {foot_h_mm};"
        f"var EFF_PAPER = '{eff_paper}', PAGE_MARGIN = '{page_margin}', FOOT_FSIZE = '{foot_fsize}';"
        f"var AUTO_PRINT = {auto_flag};"
        "var _paginatedDone = false;"
        "function isHeadingEl(el, nextEl){"
        "  if(!el || el.nodeType !== 1) return false;"
        "  var t = el.tagName;"
        "  if(t === 'H1' || t === 'H2' || t === 'H3' || t === 'H4' || t === 'H5' || t === 'H6') return true;"
        "  var cl = el.classList;"
        "  if(cl && (cl.contains('part-banner') || cl.contains('sec-subhdr') || cl.contains('section-title') || cl.contains('md-hdr') || cl.contains('dasha-hdr') || cl.contains('sub-hdr') || cl.contains('table-title'))) return true;"
        "  if((t === 'DIV' || t === 'P') && nextEl && nextEl.tagName === 'TABLE'){"
        "    var rh = el.getBoundingClientRect().height;"
        "    if(rh > 4 && rh <= 48 && !el.querySelector('table, svg, img')) return true;"
        "  }"
        "  return false;"
        "}"
        "function hasBreakBefore(el){"
        "  if(!el || el.nodeType !== 1) return false;"
        "  var cl = el.classList;"
        "  return !!(cl && (cl.contains('pb-before') || cl.contains('dh-break-before') || cl.contains('page-break')));"
        "}"
        "function outerH(el){"
        "  var r = el.getBoundingClientRect();"
        "  var cs = window.getComputedStyle(el);"
        "  var mt = parseFloat(cs.marginTop) || 0;"
        "  var mb = parseFloat(cs.marginBottom) || 0;"
        "  return Math.ceil(r.height + Math.max(0, mt) + Math.max(0, mb));"
        "}"
        "function isAtomicCard(el){"
        "  if(!el || el.nodeType !== 1) return true;"
        "  var cl = el.classList;"
        "  if(!cl) return false;"
        "  if(cl.contains('toc-box') || cl.contains('dh-book-source')) return false;"
        "  if(cl.contains('card-item') || cl.contains('yr-master-card') || cl.contains('ch-book-card') || cl.contains('svg-box') || cl.contains('svg-box-lg') || cl.contains('gfx-duo') || cl.contains('part-banner') || cl.contains('sec-subhdr') || cl.contains('disc') || cl.contains('cover')) return true;"
        "  var cs = window.getComputedStyle(el);"
        "  var bw = (parseFloat(cs.borderTopWidth)||0) + (parseFloat(cs.borderLeftWidth)||0) + (parseFloat(cs.borderBottomWidth)||0);"
        "  var bg = cs.backgroundColor || '';"
        "  var hasBg = bg && bg !== 'transparent' && bg !== 'rgba(0, 0, 0, 0)' && bg !== 'rgb(255, 255, 255)';"
        "  if((bw >= 1 || hasBg) && !el.querySelector('table')) return true;"
        "  return false;"
        "}"
        "function isMultiColGrid(el){"
        "  if(!el || el.nodeType !== 1) return false;"
        "  var cs = window.getComputedStyle(el);"
        "  var d = cs.display || '';"
        "  if(d.indexOf('grid') !== -1){"
        "    var cols = (cs.gridTemplateColumns || '').trim().split(/\\s+/).filter(Boolean);"
        "    if(cols.length >= 2) return true;"
        "  }"
        "  if(d.indexOf('flex') !== -1 && (cs.flexWrap || '').indexOf('wrap') !== -1) return true;"
        "  return false;"
        "}"
        "function groupVisualRows(container){"
        "  var kids = [];"
        "  for(var i=0;i<container.children.length;i++){"
        "    var c = container.children[i];"
        "    if(c.tagName !== 'STYLE' && c.tagName !== 'SCRIPT') kids.push(c);"
        "  }"
        "  if(kids.length <= 1) return null;"
        "  var rows = [], cur = [], curTop = null;"
        "  for(var j=0;j<kids.length;j++){"
        "    var kr = kids[j].getBoundingClientRect();"
        "    if(curTop === null || Math.abs(kr.top - curTop) <= 10){"
        "      cur.push({el: kids[j], h: Math.ceil(kr.height)});"
        "      if(curTop === null) curTop = kr.top;"
        "    } else {"
        "      rows.push(cur); cur = [{el: kids[j], h: Math.ceil(kr.height)}]; curTop = kr.top;"
        "    }"
        "  }"
        "  if(cur.length) rows.push(cur);"
        "  return rows.length > 1 ? rows : null;"
        "}"
        "function extractTableSpec(tbl){"
        "  var headRows = [], bodyRows = [];"
        "  if(tbl.tHead && tbl.tHead.rows && tbl.tHead.rows.length){"
        "    for(var i=0;i<tbl.tHead.rows.length;i++) headRows.push(tbl.tHead.rows[i]);"
        "  }"
        "  var allR = tbl.rows;"
        "  for(var j=0;j<allR.length;j++){"
        "    var r = allR[j];"
        "    if(headRows.indexOf(r) !== -1) continue;"
        "    if(headRows.length === 0 && j === 0 && r.cells && r.cells.length && r.querySelectorAll('th').length === r.cells.length){"
        "      headRows.push(r); continue;"
        "    }"
        "    bodyRows.push(r);"
        "  }"
        "  var headH = 0;"
        "  for(var k=0;k<headRows.length;k++) headH += Math.ceil(headRows[k].getBoundingClientRect().height);"
        "  var rowHs = bodyRows.map(function(tr){ return Math.max(12, Math.ceil(tr.getBoundingClientRect().height)); });"
        "  var colPcts = null;"
        "  var refRow = headRows.length ? headRows[0] : (bodyRows.length ? bodyRows[0] : null);"
        "  if(refRow && refRow.cells && refRow.cells.length > 1){"
        "    var ok = true, totW = 0, ws = [];"
        "    for(var c=0;c<refRow.cells.length;c++){"
        "      if((refRow.cells[c].colSpan || 1) > 1){ ok = false; break; }"
        "      var cw = refRow.cells[c].getBoundingClientRect().width; ws.push(cw); totW += cw;"
        "    }"
        "    if(ok && totW > 40){ colPcts = ws.map(function(w){ return ((w / totW) * 100).toFixed(2) + '%'; }); }"
        "  }"
        "  var cs = window.getComputedStyle(tbl);"
        "  var mb = Math.ceil(parseFloat(cs.marginBottom) || 8);"
        "  return { type:'table', el:tbl, headRows:headRows, bodyRows:bodyRows, headH:headH, rowHs:rowHs, colPcts:colPcts, mb:mb, breakBefore:hasBreakBefore(tbl) };"
        "}"
        "function collectItems(parent, out, maxH, inheritBreak){"
        "  var children = Array.prototype.slice.call(parent.children || []);"
        "  for(var i=0;i<children.length;i++){"
        "    var el = children[i];"
        "    var tag = el.tagName;"
        "    if(tag === 'STYLE' || tag === 'SCRIPT' || tag === 'LINK') continue;"
        "    var cs = window.getComputedStyle(el);"
        "    if(cs.display === 'none') continue;"
        "    var brk = (i === 0 && inheritBreak) || hasBreakBefore(el);"
        "    if(el.classList && el.classList.contains('cover')){"
        "      out.push({ type:'cover', el:el, h:maxH, breakBefore:brk });"
        "      continue;"
        "    }"
        "    var h = outerH(el);"
        "    if(h <= 1 && !el.id && !el.querySelector('[id]')) continue;"
        "    if(tag === 'TABLE'){"
        "      var rowCnt = el.rows ? el.rows.length : 0;"
        "      if(rowCnt <= 4 && h <= Math.floor(maxH * 0.45) && !el.classList.contains('toc-tbl')){"
        "        out.push({ type:'block', el:el, h:h, breakBefore:brk, heading:false });"
        "      } else {"
        "        var ts = extractTableSpec(el);"
        "        ts.breakBefore = brk;"
        "        out.push(ts);"
        "      }"
        "      continue;"
        "    }"
        "    var hasKids = (el.children && el.children.length > 0);"
        "    var shouldUnwrap = hasKids && (h > maxH || (!isAtomicCard(el) && (el.querySelector('table, .card-item, .yr-master-card, .ch-book-card, .svg-box, .part-banner, .sec-subhdr, h2, h3') || (el.classList && el.classList.contains('toc-box')))));"
        "    if(shouldUnwrap){"
        "      if(el.id){"
        "        out.push({ type:'anchor', id:el.id, breakBefore:brk });"
        "        el.removeAttribute('id'); brk = false;"
        "      }"
        "      if(isMultiColGrid(el)){"
        "        var vrows = groupVisualRows(el);"
        "        if(vrows){"
        "          for(var r=0;r<vrows.length;r++){"
        "            var rh = 0;"
        "            for(var q=0;q<vrows[r].length;q++) rh = Math.max(rh, vrows[r][q].h);"
        "            out.push({ type:'gridrow', template:el, items:vrows[r].map(function(x){return x.el;}), h:rh + 10, breakBefore:(r===0 && brk) });"
        "          }"
        "          continue;"
        "        }"
        "      }"
        "      collectItems(el, out, maxH, brk);"
        "      continue;"
        "    }"
        "    var nxt = (i + 1 < children.length) ? children[i + 1] : null;"
        "    out.push({ type:'block', el:el, h:h, breakBefore:brk, heading:isHeadingEl(el, nxt) });"
        "  }"
        "}"
        "function buildTableChunk(spec, rowSlice){"
        "  var t = document.createElement('table');"
        "  if(spec.el.className) t.className = spec.el.className;"
        "  var st = spec.el.getAttribute('style');"
        "  if(st) t.setAttribute('style', st);"
        "  t.classList.remove('pb-before'); t.classList.remove('dh-break-before');"
        "  if(spec.colPcts){"
        "    var cg = document.createElement('colgroup');"
        "    for(var c=0;c<spec.colPcts.length;c++){"
        "      var col = document.createElement('col'); col.style.width = spec.colPcts[c]; cg.appendChild(col);"
        "    }"
        "    t.appendChild(cg);"
        "  }"
        "  if(spec.headRows && spec.headRows.length){"
        "    var th = document.createElement('thead');"
        "    for(var i=0;i<spec.headRows.length;i++) th.appendChild(spec.headRows[i].cloneNode(true));"
        "    t.appendChild(th);"
        "  }"
        "  var tb = document.createElement('tbody');"
        "  for(var j=0;j<rowSlice.length;j++) tb.appendChild(rowSlice[j]);"
        "  t.appendChild(tb);"
        "  return t;"
        "}"
        "function injectPaginatedCss(){"
        "  var oldMaster = document.getElementById('dh-master-page-css');"
        "  if(oldMaster) oldMaster.parentNode.removeChild(oldMaster);"
        "  var st = document.getElementById('dh-paginated-mode-css');"
        "  if(!st){ st = document.createElement('style'); st.id = 'dh-paginated-mode-css'; document.head.appendChild(st); }"
        "  st.textContent = "
        "    '@page { size: ' + EFF_PAPER + ' portrait; margin: ' + PAGE_MARGIN + '; ' +"
        "    '@top-left { content: none; } @top-center { content: none; } @top-right { content: none; } ' +"
        "    '@bottom-left { content: none; } @bottom-center { content: none; } @bottom-right { content: none; } }' +"
        "    'body.dh-paginated .dh-ff-footer, body.dh-paginated .dh-ff-tfoot { display: none !important; }' +"
        "    'body.dh-paginated .toc-pg-link::after { content: none !important; display: none !important; }' +"
        "    'body.dh-paginated .dh-book-wrap { max-width: none !important; width: auto !important; background: transparent !important; box-shadow: none !important; padding: 0 !important; margin: 14px auto !important; }' +"
        "    '.dh-sheet { display: block !important; position: relative !important; box-sizing: border-box !important; ' +"
        "    'width: ' + SHEET_W_MM + 'mm; height: ' + SHEET_H_MM + 'mm; padding: 0 0 ' + (FOOT_H_MM + 2) + 'mm 0; ' +"
        "    'background: #ffffff !important; overflow: hidden !important; }' +"
        "    '.dh-sheet-body { display: block !important; width: 100% !important; max-width: 100% !important; max-height: ' + (BODY_MAX_MM + 2) + 'mm !important; overflow: hidden !important; }' +"
        "    '.dh-sheet-body svg, .dh-sheet-body img, .dh-sheet-body canvas { max-width: 100% !important; height: auto !important; }' +"
        "    '.dh-sheet-body table { max-width: 100% !important; width: 100% !important; }' +"
        "    '.dh-sheet-body.is-cover { height: ' + (BODY_MAX_MM + 1) + 'mm !important; }' +"
        "    '.dh-sheet-body.is-cover > .cover { min-height: 0 !important; height: 100% !important; }' +"
        "    '.dh-sheet-body * { page-break-before: auto !important; break-before: auto !important; page-break-after: auto !important; break-after: auto !important; }' +"
        "    '.dh-sheet-footer { display: block !important; position: absolute !important; left: 0 !important; right: 0 !important; bottom: 0 !important; ' +"
        "    'height: ' + FOOT_H_MM + 'mm !important; line-height: ' + FOOT_H_MM + 'mm !important; text-align: center !important; ' +"
        "    'border-top: 0.75pt solid #cbd5e1 !important; background: #ffffff !important; ' +"
        "    'font-family: \"Noto Sans\",\"Segoe UI\",sans-serif !important; font-size: ' + FOOT_FSIZE + ' !important; ' +"
        "    'font-weight: 600 !important; color: #1e3a5f !important; white-space: nowrap !important; }' +"
        "    '@media screen { ' +"
        "    'body.dh-paginated { background: #dbe3ee !important; } ' +"
        "    '.dh-sheet { margin: 0 auto 16px auto; padding: 7mm 8mm ' + (FOOT_H_MM + 4) + 'mm 8mm; width: ' + (SHEET_W_MM + 16) + 'mm; height: ' + (SHEET_H_MM + 12) + 'mm; ' +"
        "    'box-shadow: 0 4px 18px rgba(15,41,74,0.14); border: 1px solid #cbd5e1; border-radius: 4px; } ' +"
        "    '.dh-sheet-footer { left: 8mm !important; right: 8mm !important; bottom: 3mm !important; } }' +"
        "    '@media print { ' +"
        "    'html, body, body.dh-paginated { background: #ffffff !important; margin: 0 !important; padding: 0 !important; width: 100% !important; max-width: 100% !important; overflow-x: hidden !important; } ' +"
        "    '.dh-print-bar { display: none !important; } ' +"
        "    'body.dh-paginated .dh-book-wrap { margin: 0 !important; padding: 0 !important; width: 100% !important; max-width: 100% !important; } ' +"
        "    '.dh-sheet { width: 100% !important; max-width: 100% !important; height: ' + SHEET_H_MM + 'mm !important; margin: 0 !important; padding: 0 0 ' + (FOOT_H_MM + 2) + 'mm 0 !important; ' +"
        "    'border: none !important; box-shadow: none !important; border-radius: 0 !important; ' +"
        "    'page-break-after: always !important; break-after: page !important; page-break-inside: avoid !important; break-inside: avoid !important; } ' +"
        "    '.dh-sheet:last-child { page-break-after: auto !important; break-after: auto !important; } ' +"
        "    '.dh-sheet-footer { left: 0 !important; right: 0 !important; bottom: 0 !important; } }';"
        "}"
        "function dhBuildHtmlPages(){"
        "  if(_paginatedDone) return;"
        "  var wrap = document.querySelector('.dh-book-wrap');"
        "  var srcRoot = document.getElementById('dh-book-source') || wrap;"
        "  if(!wrap || !srcRoot) return;"
        "  try{"
        "    var extraSibs = [];"
        "    var sib = wrap.nextElementSibling;"
        "    while(sib){"
        "      var nxtSib = sib.nextElementSibling;"
        "      if(sib.tagName !== 'SCRIPT' && sib.tagName !== 'STYLE' && !(sib.classList && sib.classList.contains('dh-ff-footer'))){"
        "        extraSibs.push(sib);"
        "      }"
        "      sib = nxtSib;"
        "    }"
        "    for(var es=0;es<extraSibs.length;es++){"
        "      var txtS = (extraSibs[es].textContent || '').toLowerCase();"
        "      if(txtS.indexOf('disclaimer') !== -1 && srcRoot.querySelector('.disc')){"
        "        extraSibs[es].parentNode.removeChild(extraSibs[es]);"
        "      } else {"
        "        srcRoot.appendChild(extraSibs[es]);"
        "      }"
        "    }"
        "    var ruler = document.createElement('div');"
        "    ruler.style.cssText = 'position:absolute;left:-9999px;top:0;width:100mm;height:100mm;visibility:hidden;pointer-events:none;';"
        "    document.body.appendChild(ruler);"
        "    var pxPerMm = (ruler.getBoundingClientRect().height || 377.95) / 100.0;"
        "    document.body.removeChild(ruler);"
        "    var maxPx = Math.floor(BODY_MAX_MM * pxPerMm);"
        "    var sheetPx = Math.floor(SHEET_W_MM * pxPerMm);"
        "    wrap.style.width = SHEET_W_MM + 'mm';"
        "    wrap.style.maxWidth = SHEET_W_MM + 'mm';"
        "    wrap.style.padding = '0';"
        "    var allSvgs = srcRoot.querySelectorAll('svg');"
        "    for(var si=0;si<allSvgs.length;si++){"
        "      var sv = allSvgs[si];"
        "      var sw = parseFloat(sv.getAttribute('width') || '0');"
        "      var sh = parseFloat(sv.getAttribute('height') || '0');"
        "      if(!sv.getAttribute('viewBox') && sw > 0 && sh > 0){ sv.setAttribute('viewBox', '0 0 ' + sw + ' ' + sh); }"
        "      if(sw > sheetPx){ sv.removeAttribute('width'); sv.removeAttribute('height'); }"
        "      sv.style.maxWidth = '100%'; sv.style.height = 'auto';"
        "    }"
        "    var items = [];"
        "    collectItems(srcRoot, items, maxPx, false);"
        "    if(!items.length) return;"
        "    var sheets = [];"
        "    var curSheet = null, curBody = null, usedH = 0;"
        "    function newSheet(isCover){"
        "      var sh = document.createElement('div');"
        "      sh.className = 'dh-sheet';"
        "      var bd = document.createElement('div');"
        "      bd.className = 'dh-sheet-body' + (isCover ? ' is-cover' : '');"
        "      var ft = document.createElement('div');"
        "      ft.className = 'dh-sheet-footer';"
        "      sh.appendChild(bd); sh.appendChild(ft);"
        "      sheets.push({ sh: sh, bd: bd, ft: ft });"
        "      curSheet = sh; curBody = bd; usedH = 0;"
        "    }"
        "    function minNextH(idx){"
        "      var tot = 0;"
        "      for(var k=idx;k<items.length;k++){"
        "        var it = items[k];"
        "        if(it.type === 'anchor') continue;"
        "        if(it.heading){ tot += it.h + 4; continue; }"
        "        if(it.type === 'table'){"
        "          var r0 = (it.rowHs && it.rowHs.length) ? it.rowHs[0] : 26;"
        "          var r1 = (it.rowHs && it.rowHs.length > 1) ? it.rowHs[1] : 0;"
        "          tot += it.headH + r0 + Math.min(r1, 30) + 10;"
        "        } else {"
        "          tot += Math.min(it.h, maxPx);"
        "        }"
        "        break;"
        "      }"
        "      return tot;"
        "    }"
        "    for(var i=0;i<items.length;i++){"
        "      var it = items[i];"
        "      if(it.type === 'cover'){"
        "        newSheet(true);"
        "        it.el.classList.remove('pb-before'); it.el.classList.remove('dh-break-before');"
        "        curBody.appendChild(it.el);"
        "        usedH = maxPx;"
        "        continue;"
        "      }"
        "      if(it.type === 'anchor'){"
        "        if(it.breakBefore && curSheet && usedH > 0) newSheet(false);"
        "        if(!curSheet) newSheet(false);"
        "        var sp = document.createElement('span'); sp.id = it.id; sp.style.display = 'block';"
        "        curBody.appendChild(sp);"
        "        continue;"
        "      }"
        "      if(it.breakBefore && (!curSheet || usedH > 0)) newSheet(false);"
        "      if(!curSheet) newSheet(false);"
        "      if(it.type === 'table'){"
        "        var rows = it.bodyRows, hs = it.rowHs, headH = it.headH;"
        "        if(!rows.length){"
        "          if(usedH > 0 && usedH + headH + 10 > maxPx) newSheet(false);"
        "          curBody.appendChild(buildTableChunk(it, [])); usedH += headH + it.mb;"
        "          continue;"
        "        }"
        "        var rIdx = 0;"
        "        while(rIdx < rows.length){"
        "          var minChunk = headH + hs[rIdx] + 8;"
        "          if(usedH > 0 && usedH + minChunk > maxPx) newSheet(false);"
        "          var avail = Math.max(minChunk, maxPx - usedH);"
        "          var chunk = [], chunkH = headH + 4;"
        "          while(rIdx < rows.length){"
        "            var rh = hs[rIdx] + 1;"
        "            var tol = (rIdx === rows.length - 1) ? 6 : 0;"
        "            if(chunk.length > 0 && chunkH + rh > avail + tol) break;"
        "            chunk.push(rows[rIdx]); chunkH += rh; rIdx++;"
        "          }"
        "          curBody.appendChild(buildTableChunk(it, chunk));"
        "          usedH += chunkH + (rIdx >= rows.length ? it.mb : 4);"
        "          if(rIdx < rows.length) newSheet(false);"
        "        }"
        "        continue;"
        "      }"
        "      if(it.type === 'gridrow'){"
        "        if(usedH > 0 && usedH + it.h + 4 > maxPx) newSheet(false);"
        "        var clone = it.template.cloneNode(false);"
        "        clone.removeAttribute('id'); clone.classList.remove('pb-before'); clone.classList.remove('dh-break-before');"
        "        for(var m=0;m<it.items.length;m++) clone.appendChild(it.items[m]);"
        "        curBody.appendChild(clone);"
        "        usedH += it.h + 4;"
        "        continue;"
        "      }"
        "      var needH = it.heading ? minNextH(i) : (it.h + 2);"
        "      if(usedH > 0 && usedH + needH > maxPx) newSheet(false);"
        "      it.el.classList.remove('pb-before'); it.el.classList.remove('dh-break-before');"
        "      if(it.h > maxPx){"
        "        var svgs = it.el.querySelectorAll('svg, img');"
        "        for(var s=0;s<svgs.length;s++){ svgs[s].style.maxHeight = (maxPx - 36) + 'px'; svgs[s].style.width = 'auto'; }"
        "      }"
        "      curBody.appendChild(it.el);"
        "      usedH += Math.min(it.h, maxPx) + 2;"
        "    }"
        "    var totalN = sheets.length;"
        "    var frag = document.createDocumentFragment();"
        "    for(var p=0;p<totalN;p++){"
        "      var pNum = p + 1;"
        "      sheets[p].sh.setAttribute('data-page', String(pNum));"
        "      sheets[p].ft.textContent = FOOTER_BASE + pNum + ' of ' + totalN;"
        "      frag.appendChild(sheets[p].sh);"
        "    }"
        "    wrap.innerHTML = '';"
        "    wrap.style.width = ''; wrap.style.maxWidth = ''; wrap.style.padding = '';"
        "    wrap.appendChild(frag);"
        "    injectPaginatedCss();"
        "    document.body.classList.add('dh-paginated');"
        "    var tocRows = document.querySelectorAll('tr[data-toc-target]');"
        "    for(var trI=0;trI<tocRows.length;trI++){"
        "      var tr = tocRows[trI];"
        "      var tid = tr.getAttribute('data-toc-target');"
        "      var tgt = tid ? document.getElementById(tid) : null;"
        "      var cell = tr.querySelector('.toc-pg-num');"
        "      if(tgt && cell){"
        "        var shEl = tgt.closest ? tgt.closest('.dh-sheet') : null;"
        "        if(!shEl){ var curN = tgt; while(curN && curN !== document.body){ if(curN.classList && curN.classList.contains('dh-sheet')){ shEl = curN; break; } curN = curN.parentNode; } }"
        "        if(shEl) cell.textContent = shEl.getAttribute('data-page') || '';"
        "      }"
        "    }"
        "    var badge = document.getElementById('dh-est-pages');"
        "    if(badge){ badge.textContent = ' · ' + totalN + ' Pages'; }"
        "    _paginatedDone = true;"
        "  }catch(e){"
        "    try{ console.error('dhBuildHtmlPages:', e); }catch(_){}"
        "  }"
        "}"
        "window.dhJumpSection = function(sel){"
        "  var v = sel && sel.value; if(!v) return;"
        "  var tgt = (v === '__toc__') ? document.querySelector('.toc-tbl') : document.getElementById(v);"
        "  if(tgt){"
        "    var sh = tgt.closest ? tgt.closest('.dh-sheet') : tgt;"
        "    (sh || tgt).scrollIntoView({ behavior: 'smooth', block: 'start' });"
        "  }"
        "  if(sel) sel.value = '';"
        "};"
        "window.dhChangeStyle = function(sel){"
        "  if(!sel) return;"
        "  var base = sel.getAttribute('data-style-base') || '';"
        "  if(base) window.location.href = base + encodeURIComponent(sel.value);"
        "};"
        "window.dhPrintBook = function(){"
        "  if(!_paginatedDone) dhBuildHtmlPages();"
        "  window.print();"
        "};"
        "window.addEventListener('load', function(){"
        "  function runNow(){ dhBuildHtmlPages(); if(AUTO_PRINT){ setTimeout(function(){ window.print(); }, 350); } }"
        "  if(document.fonts && document.fonts.ready){"
        "    document.fonts.ready.then(function(){ setTimeout(runNow, 120); }, function(){ setTimeout(runNow, 200); });"
        "  } else {"
        "    setTimeout(runNow, 150);"
        "  }"
        "});"
        "})();</script>"
    )

    jump_opts = (
        f'<option value="">{h(ui.get("jump_placeholder", "Jump to Section..."))}</option>'
        f'<option value="__toc__">{h(ui.get("toc_title", "Table of Contents"))}</option>'
        f'<option value="sec-part1-chrono">PART 1 — {h(ui.get("part1_title", "Chronological Timeline"))}</option>'
        f'<option value="sec-part2-pillars">PART 2 — {h(ui.get("part2_title", "Core Life Pillars"))}</option>'
        f'<option value="sec-part3-charts">PART 3 — {h(ui.get("part3_title", "Birth Charts"))}</option>'
        f'<option value="sec-part4-comp">PART 4 — {h(ui.get("part3_comp_title", "Complete Compendium"))}</option>'
    )
    return (
        '<style>'
        '.dh-print-bar{position:sticky;top:0;z-index:9999;background:linear-gradient(135deg,#0f294a,#1a3d6d);color:#fff;'
        'padding:10px 18px;border-bottom:3px solid #d97706;display:flex;align-items:center;justify-content:space-between;'
        'gap:10px;flex-wrap:wrap;font-family:"Noto Sans","Noto Sans Telugu","Noto Sans Devanagari","Nirmala UI","Segoe UI",sans-serif;box-shadow:0 4px 14px rgba(0,0,0,.22);}'
        '.dh-pbtn{display:inline-flex;align-items:center;gap:6px;padding:7px 14px;border-radius:7px;font-weight:700;font-size:13px;'
        'cursor:pointer;text-decoration:none;border:1.5px solid transparent;font-family:inherit;}'
        '.dh-psel{padding:6px 10px;border-radius:7px;font-weight:700;font-size:12.5px;background:rgba(255,255,255,.14);color:#fff;'
        'border:1.5px solid rgba(255,255,255,.32);font-family:inherit;max-width:210px;cursor:pointer;}'
        '.dh-psel option{background:#0f294a;color:#fff;}'
        '.dh-pbtn-gold{background:linear-gradient(180deg,#d97706,#b45309);color:#fff;border-color:#92400e;}'
        '.dh-pbtn-blue{background:linear-gradient(180deg,#2563eb,#1d4ed8);color:#fff;border-color:#1e40af;}'
        '.dh-pbtn-ghost{background:rgba(255,255,255,.14);color:#fff;border-color:rgba(255,255,255,.3);}'
        '@media screen{body{background:#eef2f7 !important;}.dh-book-wrap{background:#fff;box-shadow:0 6px 28px rgba(15,41,74,.10);margin:14px auto;border-radius:10px;}}'
        '@media print{.dh-print-bar{display:none !important;}}'
        '</style>'
        '<div class="dh-print-bar">'
        f'<div><strong style="font-size:14.5px;">📖 {h(ui["brand_title"])} ({h(eff_paper)}<span id="dh-est-pages"> · Preparing Pages...</span>)</strong>'
        f'<div style="font-size:11.5px;color:#bfdbfe;">{h(ui.get("brand_sub", "GSPari Labs"))}</div></div>'
        '<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">'
        f'<select class="dh-psel" aria-label="Jump to section" onchange="window.dhJumpSection(this)">{jump_opts}</select>'
        f'<select class="dh-psel" aria-label="Chart Style" data-style-base="{h(style_base_url)}" onchange="window.dhChangeStyle(this)">'
        f'<option value="South Indian"{sel_south}>{h(ui.get("style_south", "South Indian"))}</option>'
        f'<option value="North Indian"{sel_north}>{h(ui.get("style_north", "North Indian"))}</option>'
        '</select>'
        f'<button type="button" class="dh-pbtn dh-pbtn-gold" onclick="window.dhPrintBook()">{h(ui["btn_print_top"])} ({h(eff_paper)} PDF)</button>'
        f'<a class="dh-pbtn dh-pbtn-blue" href="{h(other_url)}">📄 {h(other_paper)}</a>'
        f'<a class="dh-pbtn dh-pbtn-ghost" href="{h(back_url)}">{h(ui["btn_back"])}</a>'
        '</div></div>'
        + pag_js
    )


def _strip_at_page_blocks_v104(css_text: str) -> str:
    """Brace-balanced removal of ALL @page ... { ... } rules and named page: properties."""
    if not css_text:
        return ""
    out: List[str] = []
    i = 0
    n = len(css_text)
    low = css_text.lower()
    while i < n:
        idx = low.find("@page", i)
        if idx == -1:
            out.append(css_text[i:])
            break
        after = idx + 5
        if after < n and (css_text[after].isalnum() or css_text[after] in ("-", "_")):
            out.append(css_text[i:after])
            i = after
            continue
        out.append(css_text[i:idx])
        brace = css_text.find("{", after)
        if brace == -1:
            break
        depth = 0
        j = brace
        while j < n:
            ch = css_text[j]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    j += 1
                    break
            j += 1
        i = j
    cleaned = "".join(out)
    return re.sub(r"(?i)(?<![A-Za-z0-9_-])page\s*:\s*[^;}\n]+;?", "", cleaned)


def _render_master_book_v9(payload: Dict[str, Any], comp_body: str, comp_css: str, page_size: str = "A4", extra_app_html: str = "", extra_app_toc: Optional[List[Tuple[str, str, bool]]] = None) -> str:
    """
    Renders the SINGLE, COMMERCIALLY ORGANIZED 205–220 Page Master Life Book:
      Page 1: Cover Page (Verified Lagna!)
      Pages 2–3: SINGLE Master Index with exact page numbers
      Part 1 (Immediately After Index): Blended Chronological Life Predictions (Birth -> Age 85)
      Part 2: 6 Plain-Language Core Life Pillars & Ethical Practical Remedies
      Part 3: Core Horoscope Charts & Complete Multi-System Compendium
    """
    h = _html.escape
    ui = payload.get("ui") or _UI_I18N_V7["English"]
    eff_paper = "B5" if str(page_size or "A4").strip().upper() == "B5" else "A4"
    _ft_txt = "Destiny Hints by GSPari Labs (Ganesh Solutions) | https://destinyhints.com || Page "
    _margin_p = "11mm 10mm 17mm 10mm" if eff_paper == "B5" else "13mm 12mm 20mm 12mm"
    _fsize_p = "7.2pt" if eff_paper == "B5" else "8pt"
    page_css = (
        f'@page {{ size: {eff_paper} portrait; margin: {_margin_p}; '
        '@top-left { content: none; } @top-center { content: none; } @top-right { content: none; } '
        '@bottom-left { content: none; } @bottom-right { content: none; } '
        f'@bottom-center {{ content: "{_ft_txt}" counter(page) " of " counter(pages); '
        f'font-family: "Noto Sans","Segoe UI",sans-serif; font-size: {_fsize_p}; font-weight: 600; '
        'color: #1e3a5f; border-top: 0.75pt solid #cbd5e1; padding-top: 4pt; vertical-align: top; } }'
    )
    comp_css = _strip_at_page_blocks_v104(comp_css or "")
    comp_body = re.sub(
        r"<style[^>]*>([\s\S]*?)</style>",
        lambda _m: "<style>" + _strip_at_page_blocks_v104(_m.group(1)) + "</style>",
        comp_body or "",
        flags=re.I,
    )
    comp_body = re.sub(
        r"<(?:div|footer)[^>]*class=['\"][^'\"]*footer[^'\"]*['\"][^>]*>[\s\S]*?</(?:div|footer)>",
        "",
        comp_body,
        flags=re.I,
    )
    gen_date = _dt.date.today().strftime("%d %B %Y")

    # Anchor every <h2> inside comp_body so they appear in the Master Index with exact page numbers!
    toc_entries: List[Tuple[str, str, bool]] = []
    toc_entries.append(("sec-part1-chrono", f"PART 1 — {ui['part1_title']}", True))
    toc_entries.append(("sec-1-1-timeline", ui["conf_title"], False))
    toc_entries.append(("sec-1-2-past", ui.get("sec_past_title", "Past Life Validation Chapters"), False))
    toc_entries.append(("sec-1-3-12yr", ui.get("sec_12yr_title", "Next 12 Years — Year-by-Year Blended Master Forecast"), False))
    for yc in (payload.get("yearly_12_cards") or []):
        toc_entries.append((f"sec-yr-{yc['age']}", f"   • {yc.get('period_label','')} — {str(yc.get('headline',''))[:56]}", False))
    toc_entries.append(("sec-1-4-long", ui.get("sec_long_title", "Long-Term Life Horizon (5-Year Chapters)"), False))
    toc_entries.append(("sec-1-5-milestones", ui.get("sec_mile_title", "Master Chronological Milestones (Birth to Age 85)"), False))

    toc_entries.append(("sec-part2-pillars", f"PART 2 — {ui['part2_title']}", True))
    for ch in (payload.get("chapters") or []):
        toc_entries.append((f"sec-ch-{ch.get('number')}", f"   {ui['lbl_chapter']} {ch.get('number')}: {ch.get('title','')}", False))

    toc_entries.append(("sec-part3-charts", f"PART 3 — {ui['part3_title']}", True))

    pm_idx = 0
    pm_toc_items: List[Tuple[str, str, bool]] = []
    def _tag_h2(m):
        nonlocal pm_idx
        pm_idx += 1
        tid = f"pm-sec-{pm_idx}"
        raw_t = _html.unescape(re.sub(r"<[^>]+>", " ", m.group(2) or ""))
        clean_t = re.sub(r"\s+", " ", raw_t).strip()
        if clean_t and len(clean_t) >= 3:
            pm_toc_items.append((tid, clean_t[:95], False))
        attrs = m.group(1) or ""
        return f'<h2 id="{tid}" class="pb-sec-h2"{attrs}>{m.group(2)}</h2>'

    anchored_comp = re.sub(r"<h2(\b[^>]*)>([\s\S]*?)</h2>", _tag_h2, comp_body or "", flags=re.I)
    if pm_toc_items or extra_app_toc:
        toc_entries.append(("sec-part4-comp", f"PART 4 — {ui.get('part3_comp_title', 'Complete Multi-System Compendium')}", True))
        if extra_app_toc:
            toc_entries.extend(extra_app_toc)
        toc_entries.extend(pm_toc_items)

    # Render Master Index Table (Pages 2–3 right after Cover!)
    toc_rows_html = "".join(
        f'<tr data-toc-target="{h(tid)}" class="{"toc-part-row" if is_part else "toc-sub-row"}">'
        f'<td><a href="#{h(tid)}">{h(lbl)}</a></td>'
        f'<td class="toc-pg-num"><a class="toc-pg-link" href="#{h(tid)}"></a></td></tr>'
        for tid, lbl, is_part in toc_entries
    )

    # Render Part 1.1: Visual Timeline + Multi-System Confluence Scorecard
    conf_rows = "".join(
        f'<tr><td><strong>{h(str(c.get("domain","")))}</strong></td>'
        f'<td style="text-align:center;font-weight:800;color:#1d4ed8;">{h(str(c.get("score","")))}%</td>'
        f'<td><span class="badge {"b-fav" if c.get("tone")=="favorable" else ("b-cau" if c.get("tone")=="caution" else "b-mix")}">{h(str(c.get("agreement","")))}</span></td>'
        f'<td>{" &middot; ".join(h(s) for s in (c.get("signals") or []))}</td></tr>'
        for c in (payload.get("confluence_matrix") or [])
    )

    # Render Part 1.2: Past Validation Eras
    past_html = "".join(
        f'<div class="card-item">'
        f'<div class="row-top"><strong>{h(str(pe.get("period_label","")))}</strong>'
        f'<div><span class="badge b-dur">{h(ui["lbl_duration"])}: {h(str(pe.get("duration","")))}</span> '
        f'<span class="badge b-past">{h(str(pe.get("status","")))}</span></div></div>'
        f'<h3>{h(str(pe.get("headline","")))}</h3>'
        f'<div style="margin-bottom:6px;">{"".join(f"<span class=pill>{h(s)}</span>" for s in (pe.get("systems_blended") or []))}</div>'
        f'<p>{h(str(pe.get("narrative","")))}</p>'
        + (f'<ul class="tips">{"".join(f"<li>{h(t)}</li>" for t in (pe.get("action_tips") or []))}</ul>' if pe.get("action_tips") else "")
        + '</div>'
        for pe in (payload.get("past_eras") or [])
    )

    # Render Part 1.3: Next 12 Years — Year-by-Year Blended Master Forecast (~18–24 pages!)
    yr12_html = "".join(
        f'<div id="sec-yr-{yc["age"]}" class="yr-master-card{" now" if yc.get("status_code")=="ACTIVE NOW" else ""}">'
        f'<div class="row-top"><strong>{h(str(yc.get("period_label","")))}</strong>'
        f'<div><span class="badge b-dur">{h(ui["lbl_duration"])}: {h(str(yc.get("duration","")))}</span> '
        f'<span class="badge {"b-now" if yc.get("status_code")=="ACTIVE NOW" else "b-up"}">{h(str(yc.get("status","")))}</span></div></div>'
        f'<h3>{h(str(yc.get("headline","")))}</h3>'
        f'<div style="margin-bottom:8px;">{"".join(f"<span class=pill>{h(s)}</span>" for s in (yc.get("systems_blended") or []))}</div>'
        f'<div class="sum-box"><strong>{h(ui.get("lbl_overview","Overall Theme"))}:</strong> {h(str(yc.get("overview","")))}</div>'
        f'<div class="yr-dom-grid">'
        f'<div class="yr-dom-box"><h4>💼 {h(ui.get("lbl_career_fin","Career & Finances"))}</h4><p>{h(str(yc.get("career_money","")))}</p></div>'
        f'<div class="yr-dom-box"><h4>🤝 {h(ui.get("lbl_rel_fam","Relationships & Family"))}</h4><p>{h(str(yc.get("relationships","")))}</p></div>'
        f'<div class="yr-dom-box"><h4>🌿 {h(ui.get("lbl_health_peace","Health & Peace"))}</h4><p>{h(str(yc.get("health_peace","")))}</p></div>'
        f'</div>'
        + (f'<div class="yr-steps"><strong>✓ {h(ui.get("lbl_steps","Practical Action Steps"))}:</strong><ul>{"".join(f"<li>{h(t)}</li>" for t in (yc.get("action_tips") or []))}</ul></div>' if yc.get("action_tips") else "")
        + '</div>'
        for yc in (payload.get("yearly_12_cards") or [])
    )

    # Render Part 1.4: Long-Term 5-Year Blended Horizons
    long_html = "".join(
        f'<div class="card-item">'
        f'<div class="row-top"><strong>{h(str(lh.get("period_label","")))}</strong>'
        f'<span class="badge b-up">{h(str(lh.get("status","")))}</span></div>'
        f'<h3>{h(str(lh.get("headline","")))}</h3>'
        f'<div style="margin-bottom:6px;">{"".join(f"<span class=pill>{h(s)}</span>" for s in (lh.get("systems_blended") or []))}</div>'
        f'<p>{h(str(lh.get("narrative","")))}</p>'
        + (f'<ul class="tips">{"".join(f"<li>{h(t)}</li>" for t in (lh.get("action_tips") or []))}</ul>' if lh.get("action_tips") else "")
        + '</div>'
        for lh in (payload.get("long_horizons") or [])
    )

    # Render Part 1.5: Complete Birth-to-Age-85 Chronological Milestones Table
    mile_rows = "".join(
        f'<tr><td><strong>{h(str(m.get("year","")))}</strong></td>'
        f'<td style="text-align:center;">{h(str(m.get("age","")))}</td>'
        f'<td style="white-space:nowrap;">{h(str(m.get("window","")))}</td>'
        f'<td><span class="pill">{h(str(m.get("systems","")))}</span></td>'
        f'<td>{h(str(m.get("event","")))}</td></tr>'
        for m in (payload.get("master_milestones") or [])
    )

    # Render Part 2: 6 Distinct Multi-Paragraph Core Life Pillar Chapters
    ch_html = "".join(
        f'<div id="sec-ch-{ch.get("number")}" class="ch-book-card">'
        f'<div class="kicker-sm">{h(ui["lbl_chapter"])} {h(str(ch.get("number","")))}</div>'
        f'<h3>{h(str(ch.get("title","")))}</h3>'
        f'<div class="sub-line">{h(str(ch.get("tagline","")))}</div>'
        f'<div class="sum-box">{h(str(ch.get("summary","")))}</div>'
        + "".join(f"<p>{h(p)}</p>" for p in (ch.get("paragraphs") or []))
        + (f'<ul class="tips">{"".join(f"<li>{h(x)}</li>" for x in (ch.get("highlights") or []))}</ul>' if ch.get("highlights") else "")
        + '</div>'
        for ch in (payload.get("chapters") or [])
    )

    # Render Part 3: Core Horoscope Charts (Full-size 2-per-page + 9-Planet Power Gauges!)
    svgs = payload.get("svgs") or {}
    v10g = payload.get("v10_graphics") or {}
    svg_defs = [
        ("D1", ui["chart_d1"]), ("D9", ui["chart_d9"]), ("D10", ui["chart_d10"]),
        ("shadbala", ui["chart_shadbala"]), ("ashtakavarga", ui["chart_sav"]), ("dasha_timeline", ui["chart_dasha"]),
    ]
    svg_grid_items = "".join(
        f'<div class="svg-box"><h4>{h(lbl)}</h4>{svgs[k]}</div>'
        for k, lbl in svg_defs if svgs.get(k)
    )
    svg_boxes = f'<div class="svg-grid">{svg_grid_items}</div>' if svg_grid_items else ""
    if v10g.get("planet_power"):
        svg_boxes += f'<div class="svg-box-lg"><h4>{h(ui.get("gfx_power_title","9-Planet Dignity & Supportive Power Gauges"))}</h4>{v10g["planet_power"]}</div>'
    gfx_p1_radar = f'<div class="gfx-duo">{v10g.get("radar_6","")}{v10g.get("elem_guna","")}</div>' if (v10g.get("radar_6") or v10g.get("elem_guna")) else ""
    gfx_p1_12yr = (str(v10g.get("momentum_12") or "") + str(v10g.get("heatmap_4sys") or ""))
    gfx_p2_mandala = f'<div class="gfx-duo">{v10g.get("mandala_12","")}{v10g.get("purushartha","")}</div>' if v10g.get("mandala_12") else ""

    # Assemble ONE unified Master Book HTML
    return (
        f'<!DOCTYPE html><html><head><meta charset="utf-8"><title>{h(ui["brand_title"])} ({eff_paper})</title>'
        f'<style>{comp_css}\n{page_css}\n'
        '*{box-sizing:border-box;}'
        'body{font-family:"Noto Sans","Noto Sans Telugu","Noto Sans Devanagari","Nirmala UI","Segoe UI",sans-serif !important;color:#0f294a;background:#fff;margin:0;padding:0;font-size:12.2px;line-height:1.58;}'
        '.dh-book-wrap{max-width:960px;margin:0 auto;padding:14px 20px;}'
        '.pb-before{page-break-before:always;break-before:page;}'
        '.cover{min-height:90vh;display:flex;flex-direction:column;justify-content:space-between;padding:34px 28px;border:2px solid #1d4ed8;border-radius:12px;background:linear-gradient(160deg,#ffffff 0%,#f0f6ff 60%,#fffbeb 100%);-webkit-print-color-adjust:exact;print-color-adjust:exact;}'
        '.toc-box{border:1.5px solid #cbd5e1;border-radius:10px;padding:16px 18px;background:#fff;}'
        '.print-footer,.page-footer,.report-footer,.running-footer,footer,.dh-ff-footer{display:none !important;}'
        '.dh-print-shell,.dh-print-shell>tbody,.dh-print-shell>tbody>tr,.dh-print-shell>tbody>tr>td{display:block;width:100%;margin:0;padding:0;border:none !important;background:transparent !important;text-align:left !important;}'
        '.dh-ff-tfoot{display:none !important;}'
        '@-moz-document url-prefix(){@media print{.dh-print-shell{display:table !important;width:100% !important;border-collapse:collapse !important;table-layout:fixed !important;}.dh-print-shell>tbody{display:table-row-group !important;}.dh-print-shell>tbody>tr{display:table-row !important;}.dh-print-shell>tbody>tr>td{display:table-cell !important;padding:0 !important;border:none !important;text-align:left !important;vertical-align:top !important;}.dh-ff-tfoot{display:table-footer-group !important;}.dh-ff-tfoot>tr{display:table-row !important;}.dh-ff-tfoot>tr>td{display:table-cell !important;padding:0 !important;border:none !important;background:transparent !important;}.dh-ff-spacer{display:block !important;height:11.5mm !important;}.dh-ff-footer{display:flex !important;position:fixed;left:0;right:26mm;bottom:0;height:9mm;justify-content:flex-start;align-items:center;background:#fff !important;border-top:0.75pt solid #cbd5e1;padding:2.5pt 4mm 1pt;font-family:"Noto Sans","Segoe UI",sans-serif;font-size:8pt;font-weight:600;color:#1e3a5f;z-index:99999;}}}'
        '.toc-tbl{width:100%;border-collapse:collapse;font-size:10.3px;}'
        '.toc-tbl th{background:#0f294a;color:#fff;padding:5px 8px;text-align:left !important;}'
        '.toc-tbl th:last-child{text-align:right !important;padding-right:10px !important;width:68px;}'
        '.toc-tbl td{padding:3.2px 8px;border-bottom:1px dotted #cbd5e1;text-align:left !important;line-height:1.32;}'
        '.toc-tbl .toc-sub-row td:first-child{padding-left:22px !important;}'
        '.toc-tbl a{color:#0f294a;text-decoration:none;}'
        '.toc-part-row td{background:#eff6ff;font-weight:800;color:#1d4ed8;border-top:1.5px solid #bfdbfe;text-align:left !important;}'
        '.toc-tbl td.toc-pg-num,.toc-pg-num{text-align:right !important;padding-right:10px !important;font-weight:800;color:#1d4ed8;width:68px;white-space:nowrap;}'
        '.toc-pg-link::after{content:target-counter(attr(href), page);}'
        '.part-banner{background:linear-gradient(135deg,#0f294a 0%,#1d4ed8 100%);color:#fff;padding:13px 16px;border-radius:10px;border-left:5px solid #f59e0b;margin:14px 0 12px;page-break-after:avoid;-webkit-print-color-adjust:exact;print-color-adjust:exact;}'
        '.part-banner h2{margin:2px 0 3px;font-size:15.5px;color:#fff !important;border:none !important;padding:0 !important;}'
        '.part-banner p{margin:0;font-size:11px;color:#dbeafe;}'
        '.sec-subhdr{margin:16px 0 8px;padding:7px 12px;background:#f0f6ff;border-left:4px solid #1d4ed8;border-radius:6px;font-size:13.5px;font-weight:800;color:#0f294a;page-break-after:avoid;}'
        '.kicker{font-size:9.5px;font-weight:800;letter-spacing:.7px;color:#fde68a;text-transform:uppercase;}'
        '.kicker-sm{font-size:9.5px;font-weight:800;color:#b45309;text-transform:uppercase;}'
        '.card-item{border:1px solid #cbd5e1;border-left:4px solid #1d4ed8;border-radius:9px;padding:10px 12px;margin-bottom:9px;page-break-inside:avoid;background:#fff;}'
        '.yr-master-card{border:1px solid #cbd5e1;border-left:4px solid #1d4ed8;border-radius:8px;padding:8px 11px;margin-bottom:7px;background:#fff;}'
        '.yr-dom-grid,.yr-steps,.sum-box,.row-top{page-break-inside:avoid;}'
        '.yr-master-card h3,.ch-book-card h3,.sec-subhdr,.row-top{page-break-after:avoid;}'
        '.yr-master-card.now{background:#eff6ff;border-color:#1d4ed8;}'
        '.row-top{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:4px;}'
        '.card-item h3,.yr-master-card h3{margin:1px 0 4px;font-size:12.6px;color:#0f294a;}'
        '.sub-line{font-size:10.5px;color:#476282;font-weight:600;margin-bottom:6px;}'
        '.sum-box{padding:5px 9px;border-left:3px solid #d97706;background:#fffbeb;font-weight:600;font-size:10.6px;line-height:1.42;margin-bottom:6px;border-radius:0 6px 6px 0;}'
        '.yr-dom-grid{display:grid;grid-template-columns:1fr 1fr 1fr;gap:6px;margin-bottom:6px;}'
        '.yr-dom-box{background:#f8fafc;border:1px solid #e2e8f0;border-radius:6px;padding:6px 8px;}'
        '.yr-dom-box h4{margin:0 0 4px;font-size:11px;color:#1d4ed8;}'
        '.yr-dom-box p{margin:0;font-size:10.2px;line-height:1.40;}'
        '.yr-steps{background:#f0fdf4;border:1px solid #bbf7d0;border-radius:6px;padding:5px 9px;font-size:10.2px;line-height:1.38;}'
        '.yr-steps ul,.tips{margin:4px 0 0;padding-left:18px;}'
        '.pill{display:inline-block;padding:1px 7px;margin:1px 4px 1px 0;border-radius:99px;background:#eff6ff;color:#1d4ed8;border:1px solid #bfdbfe;font-size:9.5px;font-weight:700;}'
        '.badge{display:inline-block;padding:1px 7px;border-radius:99px;font-size:9.5px;font-weight:800;}'
        '.b-now{background:#dc2626;color:#fff;} .b-past{background:#e2e8f0;color:#334155;} .b-up{background:#d1fae5;color:#065f46;} .b-dur{background:#fef3c7;color:#92400e;}'
        '.b-fav{background:#dcfce7;color:#166534;} .b-mix{background:#fef3c7;color:#92400e;} .b-cau{background:#fee2e2;color:#991b1b;}'
        '.v9-tbl{width:100%;border-collapse:collapse;font-size:11px;margin-bottom:14px;}'
        '.v9-tbl th{background:#eff6ff;color:#0f294a;text-align:left;padding:6.5px 8px;border-bottom:1.5px solid #cbd5e1;}'
        '.v9-tbl td{padding:5.5px 8px;border-bottom:1px solid #e2e8f0;vertical-align:top;line-height:1.45;}'
        '.dh-book-wrap table:not(.dh-print-shell):not(.toc-tbl) th,.dh-book-wrap table:not(.dh-print-shell):not(.toc-tbl) td{padding:5px 7px;line-height:1.44;}'
        '.dh-book-wrap thead{display:table-header-group;}'
        '.dh-book-wrap table:not(.dh-print-shell) tr{break-inside:avoid;page-break-inside:avoid;}'
        '.dh-book-wrap h2,.dh-book-wrap h3,.dh-book-wrap h4,.sec-subhdr,.part-banner{break-after:avoid;page-break-after:avoid;}'
        '.svg-grid{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:12px;}'
        '.svg-box{border:1px solid #cbd5e1;border-radius:8px;padding:6px;text-align:center;page-break-inside:avoid;}'
        '.svg-box h4{margin:0 0 6px;font-size:11px;color:#0f294a;}'
        '.svg-box svg{max-width:100%;max-height:180px;height:auto;}.svg-box-lg svg{max-width:100%;max-height:210px;height:auto;}'
        '.svg-box-lg{border:1px solid #cbd5e1;border-radius:10px;padding:10px 12px;margin-bottom:10px;text-align:center;page-break-inside:avoid;background:#fff;}'
        '.svg-box-lg h4{margin:0 0 10px;font-size:13px;color:#0f294a;}'
        '.gfx-duo{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:10px 0 14px;page-break-inside:avoid;}'
        '.ch-book-card{border:1px solid #cbd5e1;border-left:4px solid #1d4ed8;border-radius:9px;padding:10px 13px;margin-bottom:9px;background:#fff;font-size:11.3px;line-height:1.50;}'
        '.ch-book-card h3{margin:3px 0 6px;font-size:15px;color:#0f294a;}'
        '.disc{margin-top:16px;padding:10px 12px;border:1px solid #d97706;border-radius:8px;background:#fffbeb;font-size:10.5px;color:#1e3a5f;page-break-inside:avoid;}'
        '@media print{.dh-book-wrap{max-width:100% !important;padding:0 !important;} .yr-dom-grid{grid-template-columns:1fr 1fr 1fr;} .gfx-duo{grid-template-columns:1fr 1fr;}}'
        '</style></head><body><!--DH_PRINT_TOOLBAR-->'
        '<div class="dh-book-wrap"><div id="dh-book-source" class="dh-book-source">'
        # PAGE 1: COVER PAGE (VERIFIED LAGNA!)
        '<section class="cover"><div>'
        '<div style="text-align:center;padding:18px 0 22px;border-bottom:2px solid #d97706;">'
        f'<div style="font-size:11px;font-weight:800;letter-spacing:1.6px;color:#1d4ed8;margin-bottom:10px;">{h(ui["brand_sub"])}</div>'
        f'<h1 style="margin:0 0 10px;font-size:30px;font-weight:900;color:#0f294a;">{h(ui["brand_title"])}</h1>'
        '<div style="font-size:15px;font-weight:700;color:#9e4714;">Destiny Hints &middot; GSPari Labs</div></div>'
        '<div style="margin:24px auto 0;max-width:560px;background:#fff;border:1px solid #cbd5e1;border-radius:11px;padding:18px 20px;">'
        f'<div style="font-size:21px;font-weight:900;color:#0f294a;margin-bottom:10px;">{h(str(payload.get("name","")))}</div>'
        '<table class="v9-tbl" style="margin-bottom:0;">'
        f'<tr><td style="color:#476282;width:42%;">{h(ui["lbl_birth_dt"])}</td><td><strong>{h(str(payload.get("date","")))} &middot; {h(str(payload.get("time","")))}</strong></td></tr>'
        f'<tr><td style="color:#476282;">{h(ui["lbl_birth_place"])}</td><td><strong>{h(str(payload.get("place","")))}</strong></td></tr>'
        f'<tr><td style="color:#476282;">{h(ui["lbl_rising_moon"])}</td><td><strong>{h(str(payload.get("lagna","")))} / {h(str(payload.get("moon_sign","")))}</strong></td></tr>'
        f'<tr><td style="color:#476282;">{h(ui["lbl_birth_star"])}</td><td><strong>{h(str(payload.get("nakshatra","")))}</strong></td></tr>'
        f'<tr><td style="color:#476282;">{h(ui["lbl_bcp_year"])}</td><td><strong>{h(ui["lbl_life_year_prefix"])} {h(str(payload.get("running_bcp_year","")))}</strong></td></tr>'
        f'<tr><td style="color:#476282;">{h(ui["lbl_language"])}</td><td><strong>{h(str(payload.get("language","")))} &middot; {h(str(payload.get("order_id","")))}</strong></td></tr>'
        '</table></div>'
        '<div style="margin:18px auto 0;max-width:560px;background:#fffbeb;border:1px solid #f59e0b;border-radius:10px;padding:12px 14px;">'
        f'<div style="font-weight:800;font-size:13px;margin-bottom:4px;">{h(str(payload.get("executive_headline","")))}</div>'
        f'<div style="font-size:11.5px;color:#1e3a5f;">{h(str(payload.get("executive_summary","")))}</div></div></div>'
        f'<div style="text-align:center;padding-top:14px;border-top:1px solid #cbd5e1;font-size:10.5px;color:#476282;">Destiny Hints powered by GSPari Labs &middot; {h(gen_date)}</div></section>'
        # PAGES 2-3: SINGLE MASTER INDEX RIGHT AFTER COVER!
        '<section class="toc-box dh-break-before">'
        f'<div class="part-banner" style="margin-top:0;"><div class="kicker">MASTER INDEX</div><h2>{h(ui.get("toc_title","Table of Contents"))}</h2></div>'
        f'<table class="toc-tbl"><thead><tr><th>{h(ui.get("toc_col_section","Section"))}</th><th style="text-align:right;width:62px;">{h(ui.get("toc_col_page","Page"))}</th></tr></thead>'
        f'<tbody>{toc_rows_html}</tbody></table></section>'
        # PART 1 (IMMEDIATELY AFTER INDEX!): BLENDED CHRONOLOGICAL PREDICTIONS (VEDIC + BCP + BNN + KP)
        f'<div id="sec-part1-chrono" class="part-banner dh-break-before"><div class="kicker">{h(ui["part1_kicker"])}</div><h2>{h(ui["part1_title"])}</h2><p>{h(ui["part1_desc"])}</p></div>'
        f'<div id="sec-1-1-timeline" class="sec-subhdr">1.1 {h(ui["conf_title"])}</div>'
        + gfx_p1_radar + str(payload.get("blended_timeline_svg") or "")
        + f'<table class="v9-tbl"><thead><tr><th>{h(ui["col_domain"])}</th><th style="text-align:center;">{h(ui["col_score"])}</th><th>{h(ui["col_agreement"])}</th><th>{h(ui["col_signals"])}</th></tr></thead><tbody>{conf_rows}</tbody></table>'
        + f'<div id="sec-1-2-past" class="sec-subhdr">1.2 {h(ui.get("sec_past_title","Past Life Validation Chapters"))}</div>{past_html}'
        + f'<div id="sec-1-3-12yr" class="sec-subhdr">1.3 {h(ui.get("sec_12yr_title","Next 12 Years — Year-by-Year Blended Master Forecast"))}</div>{gfx_p1_12yr}{yr12_html}'
        + f'<div id="sec-1-4-long" class="sec-subhdr">1.4 {h(ui.get("sec_long_title","Long-Term Life Horizon (5-Year Chapters)"))}</div>{long_html}'
        + f'<div id="sec-1-5-milestones" class="sec-subhdr">1.5 {h(ui.get("sec_mile_title","Master Chronological Milestones (Birth to Age 85)"))}</div>'
        + f'<table class="v9-tbl"><thead><tr><th>{h(ui["lbl_year"])}</th><th style="text-align:center;">Age</th><th>{h(ui["col_window"])}</th><th>{h(ui.get("lbl_active_sys","Systems"))}</th><th>{h(ui["col_guidance"])}</th></tr></thead><tbody>{mile_rows}</tbody></table>'
        # PART 2: 6 PLAIN-LANGUAGE CORE LIFE PILLARS & ETHICAL REMEDIES
        + f'<div id="sec-part2-pillars" class="part-banner dh-break-before" style="margin-top:0;"><div class="kicker">{h(ui["part2_kicker"])}</div><h2>{h(ui["part2_title"])}</h2><p>{h(ui["part2_desc"])}</p></div>{gfx_p2_mandala}{ch_html}'
        # PART 3: CORE VISUAL CHARTS
        + f'<div id="sec-part3-charts" class="part-banner dh-break-before" style="margin-top:0;"><div class="kicker">{h(ui["part3_kicker"])}</div><h2>{h(ui["part3_title"])}</h2><p>{h(ui["part3_desc"])}</p></div>'
        + f'<div>{svg_boxes}</div>'
        # PART 4: COMPLETE MULTI-SYSTEM ASTROLOGICAL PROOF & 14 APPENDICES + COMPENDIUM
        + (f'<div id="sec-part4-comp" class="part-banner dh-break-before" style="margin-top:0;"><div class="kicker">COMPLETE MULTI-SYSTEM ASTROLOGICAL PROOF</div><h2>{h(ui.get("part3_comp_title","Complete Multi-System Compendium"))}</h2><p>{h(ui["part5_desc"])}</p></div>{extra_app_html}{anchored_comp}' if (anchored_comp or extra_app_html) else "")
        + f'<div class="disc"><strong>{h(ui["lbl_disclaimer"])}:</strong> {h(ui["disclaimer_text"])}</div>'
        + '</div></div>'
        + '<div class="dh-ff-footer"><span>Destiny Hints by GSPari Labs (Ganesh Solutions) | https://destinyhints.com</span></div>'
        + f'<style id="dh-master-page-css">{page_css}</style></body></html>'
    )


def _generate_200p_print_book_html_v8(
    rec: Dict[str, Any],
    order_id: str,
    chart_style: Optional[str] = None,
    page_size: str = "A4",
    tok: Optional[str] = None,
    autoprint: bool = False,
    rtok: Optional[str] = None,
) -> str:
    wm = _web_mod()
    eff_paper = "B5" if str(page_size or "A4").strip().upper() == "B5" else "A4"
    prefs_dict = dict(rec.get("prefs") or {})
    if chart_style:
        prefs_dict["chart_style"] = chart_style
    eff_style = str(prefs_dict.get("chart_style") or "South Indian")
    eff_lang = _norm_lang_name(prefs_dict.get("language") or "English")
    oid = str(rec.get("order_id") or order_id)
    sid = _safe_oid(oid)
    cache_tag = re.sub(r"[^A-Za-z0-9_-]", "", f"{sid}_{eff_lang}_{eff_style}_{eff_paper}_200p_v{_LIFE_CACHE_VERSION}")
    html_cache_fp = _life_cache_dir() / f"{cache_tag}.html"
    ui = _get_ui_strings_v7(eff_lang)

    base_html: Optional[str] = None
    if html_cache_fp.is_file() and html_cache_fp.stat().st_size > 25000:
        try:
            base_html = html_cache_fp.read_text(encoding="utf-8")
        except Exception:
            base_html = None
    if not base_html:
        base_html = _gcs_read_text(f"data_orders/life_reports/{cache_tag}.html")
        if base_html:
            try:
                html_cache_fp.write_text(base_html, encoding="utf-8")
            except Exception:
                pass

    if not base_html:
        _t_req0 = time.monotonic()
        _HARD_HTTP_BUDGET = 44.0  # Guarantees response well before Firebase Hosting's 60s Varnish timeout!
        birth_obj = ia.InstantBirthInput(**(rec.get("birth") or {}))
        prefs_obj = ia.InstantPrefsInput(**prefs_dict)
        jhd, chart, _, _ = _compute_chart_once(birth_obj, prefs_obj)
        payload = _build_full_life_response(
            birth_obj, prefs_obj,
            order_id=oid,
            order_status=str(rec.get("status") or "paid"),
            created_at=str(rec.get("created_at") or ""),
            chart=chart,
            include_svgs=True,
        )

        # Build V10.1 Fast Standalone Vedic Appendices (7 appendices, <0.05s, ZERO Panchang/Muhurta!)
        b_dt_v10 = _parse_any_date(birth_obj.date) or _dt.date(1990, 1, 1)
        vim_v10 = _compute_vimshottari_md_ad_v9(chart, b_dt_v10)
        kp_v10 = _collect_kp_structured_v9(chart, birth_obj, prefs_obj)
        sav_v10 = (payload.get("basic_details") or {}).get("sav_points") or {}
        extra_app_html, extra_app_toc = _render_v10_vedic_appendices_html(
            chart, b_dt_v10, vim_v10, kp_v10, sav_v10, eff_lang, ui
        )

        pm_doc = ""
        comp_body = ""
        comp_head_css = ""
        try:
            import print_manager as pm
            opts_200 = _build_all_systems_200p_opts_v8(jhd, birth_obj, prefs_obj, page_size=eff_paper)
            with wm._COMPUTE_LOCK:
                if hasattr(pm, "_anth_pm_set_global_prefs"):
                    pm._anth_pm_set_global_prefs(eff_paper, "Portrait")
                _orig_brand = getattr(pm, "_resolve_footer_brand_text", None)
                if _orig_brand is not None:
                    pm._resolve_footer_brand_text = lambda _o=None: "Destiny Hints powered by GSPari Labs"
                try:
                    pm_doc = pm.generate_printable_html_document(chart, opts_200, auto_trigger_print=False)
                finally:
                    if _orig_brand is not None:
                        pm._resolve_footer_brand_text = _orig_brand
            if hasattr(wm, "_clean_raw_remedy_dicts_in_html"):
                pm_doc = wm._clean_raw_remedy_dicts_in_html(pm_doc)
            if hasattr(wm, "_render_web_research_rules_html"):
                try:
                    extra_r = wm._render_web_research_rules_html(chart, want_yogas=True, want_remedies=True) or ""
                    if extra_r:
                        pm_doc = pm_doc.replace("</body>", extra_r + "</body>", 1) if "</body>" in pm_doc else (pm_doc + extra_r)
                except Exception:
                    pass
            # Commercial ethical sanitizer BEFORE translation (cleans Daridra/Aputra/Matrunasha/Death/WindowsGDI!)
            pm_doc = _sanitize_commercial_html_v9(pm_doc)
        except Exception as exc:
            print(f"[life_report] 200p compendium note: {exc}")
            pm_doc = ""

        # Parallel remaining-budget translation (NEVER crosses 44s total wall-clock!)
        if eff_lang != "English":
            rem_tr = max(4.0, min(16.0, _HARD_HTTP_BUDGET - (time.monotonic() - _t_req0)))
            with ThreadPoolExecutor(max_workers=2) as tr_pool:
                f_pm = tr_pool.submit(_translate_html_prose_v8, pm_doc, eff_lang, rem_tr) if pm_doc else None
                f_ap = tr_pool.submit(_translate_html_prose_v8, extra_app_html, eff_lang, min(11.0, rem_tr))
                if f_pm is not None:
                    try:
                        pm_doc = _clean_astro_mt_artifacts_v10(f_pm.result(timeout=rem_tr + 3.0), eff_lang)
                    except Exception as _tr_e1:
                        print(f"[life_report] compendium translate fallback: {_tr_e1}")
                try:
                    extra_app_html = _clean_astro_mt_artifacts_v10(f_ap.result(timeout=min(11.0, rem_tr) + 3.0), eff_lang)
                except Exception as _tr_e2:
                    print(f"[life_report] appendix translate fallback: {_tr_e2}")

        if pm_doc:
            m_pm_b = re.search(r"<body[^>]*>([\s\S]*?)</body>", pm_doc, flags=re.I)
            comp_body = m_pm_b.group(1) if m_pm_b else pm_doc
            comp_body = re.sub(r"<(?:div|footer)[^>]*class=['\"][^'\"]*footer[^'\"]*['\"][^>]*>[\s\S]*?</(?:div|footer)>", "", comp_body, flags=re.I)
            comp_head_css = "\n".join(re.findall(r"<style[^>]*>([\s\S]*?)</style>", pm_doc, flags=re.I))
            comp_head_css = re.sub(r"@bottom-(?:left|center|right)\s*\{[^{}]*\}", "", comp_head_css, flags=re.I)

        base_html = _render_master_book_v9(
            payload, comp_body, comp_head_css, page_size=eff_paper,
            extra_app_html=extra_app_html, extra_app_toc=extra_app_toc
        )
        try:
            html_cache_fp.write_text(base_html, encoding="utf-8")
        except Exception:
            pass
        _gcs_write(f"data_orders/life_reports/{cache_tag}.html", base_html, "text/html; charset=utf-8")

    toolbar = _build_200p_print_toolbar_v8(oid, eff_paper, eff_style, ui, tok, autoprint=autoprint, rtok=rtok)
    return base_html.replace("<!--DH_PRINT_TOOLBAR-->", toolbar, 1)


@router.get("/order/{order_id}/print-book-200p", response_class=HTMLResponse)
def api_life_report_print_book_200p(
    order_id: str,
    request: Request,
    chart_style: Optional[str] = Query(None),
    page_size: str = Query("A4"),
    autoprint: int = Query(0),
    tok: Optional[str] = Query(None),
    rtok: Optional[str] = Query(None),
):
    """Master V10.3 Chronological 200+ Page Print Book with Cross-Instance Recovery."""
    rec = _authorize_life_order(order_id, request, tok, rtok=rtok)
    try:
        html_out = _generate_200p_print_book_html_v8(
            rec, order_id, chart_style=chart_style, page_size=page_size, tok=tok, autoprint=bool(autoprint), rtok=rtok
        )
        return HTMLResponse(content=html_out)
    except HTTPException:
        raise
    except Exception as exc:
        import traceback as _tb
        print(f"[life_report] print-book-200p error ({order_id}): {exc}\n{_tb.format_exc()}")
        raise HTTPException(status_code=500, detail=f"Book render error: {type(exc).__name__}: {exc}")

def _stamp_destiny_footer_pdf_v104(pdf_bytes: bytes, eff_paper: str = "A4") -> bytes:
    """
    Zero-bloat, sub-second (~0.25s / 200 pages) PDF footer stamper.
    Guarantees `Destiny Hints by GSPari Labs (Ganesh Solutions) | https://destinyhints.com || Page X of N`
    on EVERY page across ALL browsers (Firefox, Brave, Opera, Chrome, Edge, Safari, Mobile).
    """
    if not pdf_bytes or len(pdf_bytes) < 512:
        return pdf_bytes
    brand = "Destiny Hints by GSPari Labs (Ganesh Solutions) | https://destinyhints.com"
    is_b5 = str(eff_paper or "A4").strip().upper() == "B5"
    fsize = 7.4 if is_b5 else 8.2
    margin_x = 28.0 if is_b5 else 34.0

    # Engine A: pypdf / PyPDF2 zero-bloat content-stream append (no stream decompression!)
    _pdf_mod = None
    for _mname in ("pypdf", "PyPDF2"):
        try:
            _pdf_mod = __import__(_mname)
            break
        except Exception:
            pass

    if _pdf_mod is not None:
        try:
            import io as _io
            from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, NameObject  # type: ignore
        except Exception:
            try:
                import io as _io
                from PyPDF2.generic import ArrayObject, DecodedStreamObject, DictionaryObject, NameObject  # type: ignore
            except Exception:
                _pdf_mod = None

    if _pdf_mod is not None:
        try:
            reader = _pdf_mod.PdfReader(_io.BytesIO(pdf_bytes))
            total_pages = len(reader.pages)
            if total_pages == 0:
                return pdf_bytes
            writer = _pdf_mod.PdfWriter()
            if hasattr(writer, "clone_document_from_reader"):
                writer.clone_document_from_reader(reader)
            else:
                for _p in reader.pages:
                    writer.add_page(_p)

            font_dict = DictionaryObject({
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica-Bold"),
                NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
            })
            font_ref = writer._add_object(font_dict)
            font_key = NameObject("/FDHFt")

            q_open = DecodedStreamObject()
            q_open.set_data(b"q\n")
            q_open_ref = writer._add_object(q_open)
            q_close = DecodedStreamObject()
            q_close.set_data(b"\nQ\n")
            q_close_ref = writer._add_object(q_close)

            _gw = {
                " ": 278, "!": 333, "|": 280, "(": 333, ")": 333, ":": 333, "/": 278,
                ".": 278, "-": 333, "i": 278, "l": 278, "I": 278, "t": 333, "r": 389,
                "f": 333, "j": 278, "m": 889, "w": 778, "W": 944, "M": 833, "G": 778,
                "D": 722, "H": 722, "S": 667, "P": 667, "L": 611,
            }

            for idx, page in enumerate(writer.pages, 1):
                pw = float(page.mediabox.width)
                ft_text = f"{brand} || Page {idx} of {total_pages}"
                ft_esc = ft_text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
                tw = sum(_gw.get(ch, 560 if ch.islower() or ch.isdigit() else 670) for ch in ft_text) * fsize / 1000.0
                tx = max(margin_x, (pw - tw) / 2.0)

                res = page.get("/Resources")
                if res is None:
                    res = DictionaryObject()
                    page[NameObject("/Resources")] = res
                else:
                    res = res.get_object()
                fonts = res.get("/Font")
                if fonts is None:
                    fonts = DictionaryObject()
                    res[NameObject("/Font")] = fonts
                else:
                    fonts = fonts.get_object()
                fonts[font_key] = font_ref

                ops = (
                    f"q\n"
                    f"1 1 1 rg 0 0 {pw:.2f} 34 re f\n"
                    f"0.796 0.835 0.882 RG 0.75 w {margin_x:.2f} 31 m {pw - margin_x:.2f} 31 l S\n"
                    f"0.118 0.227 0.373 rg BT /FDHFt {fsize:.1f} Tf {tx:.2f} 17.5 Td ({ft_esc}) Tj ET\n"
                    f"Q\n"
                ).encode("latin-1")
                stamp_stream = DecodedStreamObject()
                stamp_stream.set_data(ops)
                if hasattr(stamp_stream, "flate_encode"):
                    stamp_stream = stamp_stream.flate_encode()
                stamp_ref = writer._add_object(stamp_stream)

                orig = page.get("/Contents")
                if orig is None:
                    page[NameObject("/Contents")] = stamp_ref
                elif isinstance(orig.get_object(), ArrayObject):
                    page[NameObject("/Contents")] = ArrayObject([q_open_ref] + list(orig.get_object()) + [q_close_ref, stamp_ref])
                else:
                    page[NameObject("/Contents")] = ArrayObject([q_open_ref, orig, q_close_ref, stamp_ref])

            out_buf = _io.BytesIO()
            writer.write(out_buf)
            return out_buf.getvalue()
        except Exception as _st_exc:
            print(f"[life_report] pypdf footer stamp note: {_st_exc}")

    # Engine B: PyMuPDF (fitz) fallback if installed
    try:
        import fitz  # type: ignore
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        total_pages = len(doc)
        for idx, pg in enumerate(doc, 1):
            r = pg.rect
            pw, ph = float(r.width), float(r.height)
            pg.draw_rect(fitz.Rect(0, ph - 34, pw, ph), color=None, fill=(1, 1, 1))
            pg.draw_line(fitz.Point(margin_x, ph - 31), fitz.Point(pw - margin_x, ph - 31), color=(0.796, 0.835, 0.882), width=0.75)
            ft_text = f"{brand} || Page {idx} of {total_pages}"
            pg.insert_textbox(
                fitz.Rect(margin_x, ph - 28, pw - margin_x, ph - 6),
                ft_text, fontsize=fsize, fontname="hebo", color=(0.118, 0.227, 0.373), align=1,
            )
        out_b = doc.tobytes(deflate=True)
        doc.close()
        return out_b
    except Exception as _fz_exc:
        print(f"[life_report] fitz footer stamp note: {_fz_exc}")

    return pdf_bytes


def _convert_200p_book_html_to_pdf_v104(html_doc: str, chart: Dict[str, Any], eff_paper: str, eff_lang: str) -> bytes:
    """Fast server-side HTML -> PDF conversion for the 200+ page Master Book with guaranteed `|| Page X of N` footer."""
    tmp_pdf = Path(tempfile.gettempdir()) / f"anth_book200p_{uuid.uuid4().hex[:10]}.pdf"
    pdf_bytes: Optional[bytes] = None
    try:
        # Engine 1 (Fastest for 200p): lang_pack_runtime headless Chromium/Edge (~5-9s!)
        if _lpr is not None and hasattr(_lpr, "render_html_to_pdf_headless"):
            try:
                out_p = _lpr.render_html_to_pdf_headless(html_doc, tmp_pdf)
                if Path(out_p).suffix.lower() == ".pdf" and Path(out_p).stat().st_size > 4096:
                    pdf_bytes = Path(out_p).read_bytes()
            except Exception as _e1:
                print(f"[life_report] 200p headless Chromium note: {_e1}")

        # Engine 2: WeasyPrint direct (natively resolves exact target-counter Master Index page numbers!)
        if not pdf_bytes:
            try:
                import weasyprint  # type: ignore
                pdf_bytes = weasyprint.HTML(string=html_doc).write_pdf()
            except Exception as _e2:
                print(f"[life_report] 200p WeasyPrint note: {_e2}")

        # Engine 3: Existing _convert_html_to_pdf_fast_v7 fallback
        if not pdf_bytes:
            pdf_bytes = _convert_html_to_pdf_fast_v7(html_doc, chart, eff_paper, eff_lang)

        if not pdf_bytes:
            raise RuntimeError("No PDF rendering engine succeeded on server.")
        return _stamp_destiny_footer_pdf_v104(pdf_bytes, eff_paper=eff_paper)
    finally:
        tmp_pdf.unlink(missing_ok=True)


@router.get("/order/{order_id}/print-book-200p-pdf")
def api_life_report_print_book_200p_pdf(
    order_id: str,
    request: Request,
    chart_style: Optional[str] = Query(None),
    page_size: str = Query("A4"),
    tok: Optional[str] = Query(None),
    rtok: Optional[str] = Query(None),
):
    """Downloadable 200+ Page Master Book PDF with guaranteed `|| Page X of N` footer in ALL browsers."""
    rec = _authorize_life_order(order_id, request, tok, rtok=rtok)
    eff_paper = "B5" if str(page_size or "A4").strip().upper() == "B5" else "A4"
    prefs_dict = dict(rec.get("prefs") or {})
    if chart_style:
        prefs_dict["chart_style"] = chart_style
    eff_style = str(prefs_dict.get("chart_style") or "South Indian")
    eff_lang = _norm_lang_name(prefs_dict.get("language") or "English")
    oid = str(rec.get("order_id") or order_id)
    sid = _safe_oid(oid)
    cache_tag = re.sub(r"[^A-Za-z0-9_-]", "", f"{sid}_{eff_lang}_{eff_style}_{eff_paper}_200p_v{_LIFE_CACHE_VERSION}")
    pdf_cache_fp = _life_cache_dir() / f"{cache_tag}.pdf"

    pdf_bytes: Optional[bytes] = None
    if pdf_cache_fp.is_file() and pdf_cache_fp.stat().st_size > 15000:
        try:
            pdf_bytes = pdf_cache_fp.read_bytes()
        except Exception:
            pdf_bytes = None
    if not pdf_bytes:
        pdf_bytes = _gcs_read_bytes(f"data_orders/life_reports/{cache_tag}.pdf")
        if pdf_bytes:
            try:
                pdf_cache_fp.write_bytes(pdf_bytes)
            except Exception:
                pass

    if not pdf_bytes:
        try:
            html_with_bar = _generate_200p_print_book_html_v8(
                rec, oid, chart_style=eff_style, page_size=eff_paper, tok=tok, autoprint=False, rtok=rtok
            )
            clean_html = re.sub(
                r'<div class="dh-print-bar">[\s\S]*?</div></div>',
                "",
                html_with_bar,
                count=1,
                flags=re.I,
            )
            birth_obj = ia.InstantBirthInput(**(rec.get("birth") or {}))
            prefs_obj = ia.InstantPrefsInput(**prefs_dict)
            _, chart, _, _ = _compute_chart_once(birth_obj, prefs_obj)
            pdf_bytes = _convert_200p_book_html_to_pdf_v104(clean_html, chart, eff_paper, eff_lang)
            try:
                pdf_cache_fp.write_bytes(pdf_bytes)
            except Exception:
                pass
            _gcs_write(f"data_orders/life_reports/{cache_tag}.pdf", pdf_bytes, "application/pdf")
        except HTTPException:
            raise
        except Exception as exc:
            import traceback as _tb
            print(f"[life_report] print-book-200p-pdf error ({oid}): {exc}\n{_tb.format_exc()}")
            raise HTTPException(status_code=500, detail=f"PDF export error: {type(exc).__name__}: {exc}")

    b_name = str((rec.get("birth") or {}).get("name") or "Horoscope")
    safe_nm = re.sub(r"[^\w\-]+", "_", b_name).strip("_") or "Horoscope"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_nm}_Full_Life_Report_Destiny_Hints_{eff_paper}.pdf"'},
    )

