# -*- coding: utf-8 -*-
"""خادم موحّد لأداتَي الحل: الثقافة المالية (SPX) + Qureo.

- التشغيل من جذر المشروع: bash backend/scripts/run.sh (أو: python backend/server.py)
- يفتح صفحة محلية فيها اختيار ثقافة/كيريو، أكواد متعددة، تقدم وسجل مباشر.
من إعداد أحمد نادي.
"""
import json
import hashlib
import hmac
import ipaddress
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlsplit
from dotenv import load_dotenv

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.dirname(BACKEND_DIR)
DATA_DIR = os.path.join(BACKEND_DIR, "data")

if os.environ.get("QUIZORA_TEST_MODE") != "1":
    load_dotenv(os.path.join(APP_DIR, ".env"))

if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from queue_store import (
    PostgresQueue,
    QueueCapacityError,
    QueueStoreError,
    SubscriptionError,
)
from account_auth import (
    AccountExistsError,
    AccountBlockedError,
    AccountManagementConflictError,
    AccountNotFoundError,
    AuthStoreError,
    PostgresAuthStore,
    SESSION_TTL_SECONDS,
    hash_password,
    verify_firebase_credential,
)

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

_ORIG_STDOUT = sys.stdout

PORT_BASE = int(os.environ.get("PORT", "8700"))
_server_port = PORT_BASE
VERSION = "2.4.23"
MAX_ACCOUNTS = 5000
MAX_LOG_LINES = 800
STATUS_LOG_LINES = 120
DEFAULT_CONCURRENCY = 8
MAX_JOB_RUNTIME_SECONDS = int(os.environ.get("QUIZORA_MAX_JOB_RUNTIME_SECONDS", "14400"))
MAX_JOB_STALL_SECONDS = int(os.environ.get("QUIZORA_MAX_JOB_STALL_SECONDS", "1800"))
START_RATE_LIMIT = 500
START_RATE_WINDOW_SECONDS = 60
MAX_JSON_BODY_BYTES = 256 * 1024
WEB_PORT = int(os.environ.get("QUIZORA_WEB_PORT", "8080"))
HEADLESS = os.environ.get("HEADLESS", "1") == "1"
ADMIN_SETTINGS_PATH = os.path.join(APP_DIR, ".local-run", "admin_settings.json")
SITE_STATUS_PATH = os.path.join(APP_DIR, ".local-run", "site_status.json")
SOLVED_COUNT_PATH = os.path.join(APP_DIR, ".local-run", "solved_count.json")
SOLVED_HISTORY_VERSION = 1
DATABASE_URL = ""
APP_ENCRYPTION_KEY = ""
_queue_store = None
_auth_store = None
FIREBASE_PROJECT_ID = (
    os.environ.get("FIREBASE_PROJECT_ID", "").strip() or "quizora-auth-105be"
)
AUTH_REQUIRED = False
AUTH_DISABLED_MESSAGE = "تسجيل الدخول غير مستخدم في وضع التشغيل المحلي."
COOKIE_SECURE = os.environ.get(
    "QUIZORA_COOKIE_SECURE",
    "1"
    if os.environ.get("QUIZORA_REQUIRE_DATABASE") == "1"
    or os.environ.get("RAILWAY_ENVIRONMENT")
    or os.environ.get("FIREBASE_PROJECT_ID")
    else "0",
) == "1"
_worker_shutdown = threading.Event()

# ─── كاش حالة الموقع (فتح/قفل) في الذاكرة ───
# =========================================================================================
# تنبيه هام جداً للمطور الذي سيعمل من بعدي (Developer Warning - Root Cause Analysis):
# =========================================================================================
# مكان حدوث المشكلة: _get_site_enabled_cached() و _set_site_enabled_cached() وتزامنها مع public/index.php.
#
# سبب المشكلة الجذري:
# كان زر التبديل في لوحة الإدارة (127.0.0.1:8080/admin) يرسل الطلب إلى خادم PHP الذي يكتب
# في الملف ثم يحاول إبلاغ بايثون (8700) بمهلة ثانية واحدة، وإذا فشل الإبلاغ أو تأخر،
# كان خادم بايثون (الذي يخدم النفق العام ngrok -> quizora.movb.workers.dev) يظل محتفظاً بقيمة
# قديمة أو يقرأ حالة مختلفة، فتظهر لوحة الإدارة أن الموقع "متاح للزوار" بينما الزوار يرون صفحة الصيانة!
#
# القاعدة الصارمة للمطور القادم:
# 1. اقرأ دائماً حالة الإتاحة مباشرة من القرص (.local-run/site_status.json أو public/site_status.json)
#    ولا تعتمد أبداً على كاش ذاكرة قديم قد يختلف عما كتبه خادم PHP على المنفذ 8080.
# 2. عند الحفظ، اكتب في الملفين (.local-run/site_status.json و public/site_status.json) بشكل ذري (atomic).
# 3. القيمة الافتراضية الآمنة عند غياب الملف أو تلفه هي True (الموقع متاح) وليس False.
# =========================================================================================
_site_enabled_cache = None          # None = لم تُقرأ بعد
_site_enabled_lock = threading.Lock()


def _get_site_enabled_cached():
    """Return the locally persisted site availability setting from disk directly."""
    global _site_enabled_cache
    for candidate_path in (SITE_STATUS_PATH, os.path.join(APP_DIR, "public", "site_status.json")):
        try:
            if os.path.isfile(candidate_path):
                with open(candidate_path, encoding="utf-8") as settings_file:
                    settings = json.load(settings_file)
                if isinstance(settings, dict) and type(settings.get("enabled")) is bool:
                    _site_enabled_cache = settings["enabled"]
                    return _site_enabled_cache
        except Exception:
            pass
    if _queue_store:
        try:
            val = _queue_store.get_site_enabled()
            if type(val) is bool:
                _site_enabled_cache = val
                return val
        except Exception:
            pass
    if _site_enabled_cache is not None:
        return _site_enabled_cache
    return True


def _set_site_enabled_cached(enabled):
    """Persist the site availability setting locally when no database is used."""
    global _site_enabled_cache
    if type(enabled) is not bool:
        raise ValueError("Site availability must be a boolean.")
    with _site_enabled_lock:
        os.makedirs(os.path.dirname(SITE_STATUS_PATH), exist_ok=True)
        status_data = {}
        try:
            if os.path.isfile(SITE_STATUS_PATH):
                with open(SITE_STATUS_PATH, "r", encoding="utf-8") as existing_file:
                    status_data = json.load(existing_file) or {}
        except Exception:
            status_data = {}
        status_data["enabled"] = enabled
        status_data["version"] = VERSION
        temporary_path = SITE_STATUS_PATH + ".tmp"
        with open(temporary_path, "w", encoding="utf-8") as settings_file:
            json.dump(status_data, settings_file, indent=2, ensure_ascii=False)
            settings_file.flush()
            os.fsync(settings_file.fileno())
        os.replace(temporary_path, SITE_STATUS_PATH)
        _site_enabled_cache = enabled

        try:
            pub_status = os.path.join(APP_DIR, "public", "site_status.json")
            os.makedirs(os.path.dirname(pub_status), exist_ok=True)
            with open(pub_status, "w", encoding="utf-8") as f:
                json.dump(status_data, f, indent=2, ensure_ascii=False)
        except Exception:
            pass

        if _queue_store:
            def _persist():
                try:
                    _queue_store.set_site_enabled(enabled)
                except QueueStoreError as error:
                    _ORIG_STDOUT.write(
                        "[site-status] تعذّر حفظ الحالة في قاعدة البيانات: %s\n"
                        % error
                    )

            threading.Thread(target=_persist, daemon=True).start()

# ─── كاش وضع الحل بلا حدود (إلغاء قيد الـ 24 ساعة - هدية الإدارة 🎁) ───
_unlimited_mode_cache = None

def _get_unlimited_mode():
    """فحص إن كان الحل بلا حدود مفعلاً (محلياً أو في قاعدة البيانات) كهدية من الإدارة."""
    global _unlimited_mode_cache
    try:
        if os.path.isfile(SITE_STATUS_PATH):
            with open(SITE_STATUS_PATH, encoding="utf-8") as settings_file:
                settings = json.load(settings_file)
            if isinstance(settings, dict) and type(settings.get("unlimited")) is bool:
                _unlimited_mode_cache = settings["unlimited"]
                return _unlimited_mode_cache
    except Exception:
        pass
    if _queue_store:
        try:
            val = _queue_store.get_public_unlimited()
            if type(val) is bool:
                _unlimited_mode_cache = val
                return val
        except Exception:
            pass
    if _unlimited_mode_cache is not None:
        return _unlimited_mode_cache
    return False

def _has_user_unlimited_gift(user):
    if not isinstance(user, dict):
        return False
    if type(user.get("unlimited_gift")) is bool:
        return user["unlimited_gift"]
    if not user.get("unlimited_quota"):
        return False
    legacy_subscription_fields = (
        "subscription_active",
        "subscription_status",
        "subscription_plan",
        "subscription_started_at",
        "subscription_solves",
        "subscription_remaining",
        "subscription_used",
    )
    return not any(user.get(field) for field in legacy_subscription_fields)

def _check_unlimited_confirmation(password):
    configured_password = os.environ.get("QUIZORA_UNLIMITED_CONFIRM_PASSWORD", "")
    if not configured_password:
        return False, "لم يتم إعداد كلمة مرور تفعيل بلا حدود على الخادم."
    if not isinstance(password, str) or not hmac.compare_digest(
        password.encode("utf-8"),
        configured_password.encode("utf-8"),
    ):
        return False, "كلمة مرور تفعيل بلا حدود غير صحيحة."
    return True, ""

def _set_unlimited_mode(enabled):
    """حفظ وضع الحل بلا حدود محلياً وقاعدة البيانات فوراً."""
    global _unlimited_mode_cache
    if type(enabled) is not bool:
        raise ValueError("Unlimited mode setting must be a boolean.")
    with _site_enabled_lock:
        data = {}
        try:
            if os.path.isfile(SITE_STATUS_PATH):
                with open(SITE_STATUS_PATH, encoding="utf-8") as f:
                    data = json.load(f)
        except Exception:
            data = {}
        data["unlimited"] = enabled
        data["enabled"] = bool(data.get("enabled", True))
        os.makedirs(os.path.dirname(SITE_STATUS_PATH), exist_ok=True)
        tmp = SITE_STATUS_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, SITE_STATUS_PATH)
        _unlimited_mode_cache = enabled

        try:
            pub_status = os.path.join(APP_DIR, "public", "site_status.json")
            with open(pub_status, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        except Exception:
            pass

        if _queue_store:
            try:
                _queue_store.set_public_unlimited(enabled)
            except Exception:
                pass

# ─── تخزين المستخدمين المحليين (الهاتف / كلمة السر / الاسم) ───
AUTH_USERS_PATH = os.path.join(APP_DIR, ".local-run", "users.json")
SUCCESS_QUOTA_PATH = os.path.join(APP_DIR, ".local-run", "success_quota.json")
_auth_users_lock = threading.RLock()
_success_quota_lock = threading.RLock()
_login_failed_lock = threading.Lock()
_login_failed_attempts = {}  # phone -> {"count": int, "locked_until": float}

def _load_auth_users():
    with _auth_users_lock:
        if not os.path.isfile(AUTH_USERS_PATH):
            return {}
        try:
            with open(AUTH_USERS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, dict) else {}
        except Exception:
            return {}

def _save_auth_users(users_dict):
    with _auth_users_lock:
        os.makedirs(os.path.dirname(AUTH_USERS_PATH), exist_ok=True)
        tmp = AUTH_USERS_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(users_dict, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, AUTH_USERS_PATH)


# ─── تخزين جلسات عناوين الشبكة (Network IP) لتسجيل الدخول التلقائي لكافة أجهزة نفس الواي فاي ───
NETWORK_IP_SESSIONS_PATH = os.path.join(APP_DIR, ".local-run", "network_ip_sessions.json")
_network_ip_lock = threading.RLock()

def _load_network_ip_sessions():
    with _network_ip_lock:
        if not os.path.isfile(NETWORK_IP_SESSIONS_PATH):
            return {}
        try:
            with open(NETWORK_IP_SESSIONS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, dict) else {}
        except Exception:
            return {}

def _normalize_ip_keys(ip_address):
    if not ip_address:
        return []
    raw = str(ip_address).strip()
    keys = [raw]
    try:
        parsed = ipaddress.ip_address(raw)
        if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped:
            parsed = parsed.ipv4_mapped
            keys.append(str(parsed))
        if isinstance(parsed, ipaddress.IPv4Address):
            keys.append(str(parsed))
            try:
                net = ipaddress.ip_network(f"{parsed}/24", strict=False)
                keys.append(f"sub4_{net.network_address}")
            except Exception:
                pass
        elif isinstance(parsed, ipaddress.IPv6Address):
            keys.append(str(parsed))
            try:
                net = ipaddress.ip_network(f"{parsed}/64", strict=False)
                keys.append(f"sub6_{net.network_address}")
            except Exception:
                pass
    except Exception:
        pass
    seen = set()
    res = []
    for k in keys:
        if k and k not in seen:
            seen.add(k)
            res.append(k)
    return res

def _save_network_ip_session(ip_address, phone):
    if not ip_address or not phone:
        return
    clean_p = _normalize_quota_phone(phone)
    if not clean_p:
        return
    ip_keys = _normalize_ip_keys(ip_address)
    if not ip_keys:
        return
    now_ts = time.time()
    now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with _network_ip_lock:
        sessions = _load_network_ip_sessions()
        for k in ip_keys:
            sessions[k] = {
                "phone": clean_p,
                "updated_at": now_ts,
                "updated_iso": now_iso,
            }
        try:
            os.makedirs(os.path.dirname(NETWORK_IP_SESSIONS_PATH), exist_ok=True)
            tmp = NETWORK_IP_SESSIONS_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(sessions, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, NETWORK_IP_SESSIONS_PATH)
        except Exception:
            pass

def _get_network_ip_user(ip_address):
    if not ip_address:
        return None
    ip_keys = _normalize_ip_keys(ip_address)
    if not ip_keys:
        return None
    with _network_ip_lock:
        sessions = _load_network_ip_sessions()
        phone = None
        for k in ip_keys:
            entry = sessions.get(k)
            if entry and isinstance(entry, dict) and entry.get("phone"):
                phone = entry.get("phone")
                break
        if not phone:
            return None
        users = _load_auth_users()
        u = users.get(phone)
        if not u:
            clean_p = _normalize_quota_phone(phone)
            u = users.get(clean_p)
        if not u:
            for k, val in users.items():
                if _normalize_quota_phone(val.get("phone")) == _normalize_quota_phone(phone):
                    u = val
                    break
        if u and not u.get("banned"):
            return u
    return None


# ─── تخزين وإدارة أكواد الاشتراكات المحلية ───
SUBSCRIPTION_CODES_PATH = os.path.join(APP_DIR, ".local-run", "subscription_codes.json")
_subscription_codes_lock = threading.RLock()

LOCAL_SUBSCRIPTION_PLANS = {
    "standard_1": {"key": "standard_1", "name": "باقة طالب واحد — 15 جنيه", "price_egp": 15, "solves": 1, "vip": False},
    "standard_3": {"key": "standard_3", "name": "باقة 3 طلاب — 25 جنيه", "price_egp": 25, "solves": 3, "vip": False},
    "standard_5": {"key": "standard_5", "name": "باقة 5 طلاب — 40 جنيه", "price_egp": 40, "solves": 5, "vip": False},
    "standard_10": {"key": "standard_10", "name": "باقة 10 طلاب — 70 جنيه", "price_egp": 70, "solves": 10, "vip": False},
    "vip_1": {"key": "vip_1", "name": "VIP — طالب واحد (بدون دور) — 25 جنيه", "price_egp": 25, "solves": 1, "vip": True},
    "vip_5": {"key": "vip_5", "name": "VIP — 5 طلاب (بدون دور) — 50 جنيه", "price_egp": 50, "solves": 5, "vip": True},
    "vip_10": {"key": "vip_10", "name": "VIP — 10 طلاب (بدون دور) — 80 جنيه", "price_egp": 80, "solves": 10, "vip": True},
    "vip_35": {"key": "vip_35", "name": "VIP — 35 طالب (بدون دور) — 250 جنيه", "price_egp": 250, "solves": 35, "vip": True},
}

def _load_subscription_codes():
    with _subscription_codes_lock:
        if not os.path.isfile(SUBSCRIPTION_CODES_PATH):
            return []
        try:
            with open(SUBSCRIPTION_CODES_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, list) else []
        except Exception:
            return []

def _save_subscription_codes(codes_list):
    with _subscription_codes_lock:
        os.makedirs(os.path.dirname(SUBSCRIPTION_CODES_PATH), exist_ok=True)
        tmp = SUBSCRIPTION_CODES_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(codes_list, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, SUBSCRIPTION_CODES_PATH)


def _normalize_quota_phone(phone):
    digits = re.sub(r"\D", "", str(phone or ""))
    if digits.startswith("20") and len(digits) == 12:
        digits = digits[2:]
    elif not digits.startswith("0") and len(digits) == 10 and digits[0] == "1":
        digits = "0" + digits
    return digits


def _load_success_quota():
    with _success_quota_lock:
        if not os.path.isfile(SUCCESS_QUOTA_PATH):
            return {}
        try:
            with open(SUCCESS_QUOTA_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, dict) else {}
        except Exception:
            return {}


def _save_success_quota(phone, completed_at, acct=None):
    digits = _normalize_quota_phone(phone)
    if not digits:
        return
    with _success_quota_lock:
        data = _load_success_quota()
        data[digits] = {
            "last_successful_solve_at": float(completed_at),
            "last_successful_solve_iso": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(completed_at)),
            "last_successful_solve_mode": str(acct.get("mode") or "") if acct else "",
            "last_successful_solve_detail": str(acct.get("detail") or "") if acct else "",
            "last_successful_solve_code": str(acct.get("code") or "") if acct else "",
        }
        os.makedirs(os.path.dirname(SUCCESS_QUOTA_PATH), exist_ok=True)
        tmp = SUCCESS_QUOTA_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, SUCCESS_QUOTA_PATH)


def _clear_success_quota(phone):
    digits = _normalize_quota_phone(phone)
    if not digits:
        return
    with _success_quota_lock:
        data = _load_success_quota()
        if digits in data:
            data.pop(digits, None)
            os.makedirs(os.path.dirname(SUCCESS_QUOTA_PATH), exist_ok=True)
            tmp = SUCCESS_QUOTA_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, SUCCESS_QUOTA_PATH)


def _get_success_solve(phone, user_record=None):
    digits = _normalize_quota_phone(phone)
    if not digits:
        return None
    persistent = _load_success_quota().get(digits) or {}
    persistent_at = persistent.get("last_successful_solve_at")
    if isinstance(persistent_at, (int, float)):
        return {
            "last_successful_solve_at": float(persistent_at),
            "last_successful_solve_iso": persistent.get("last_successful_solve_iso") or "",
            "last_successful_solve_mode": persistent.get("last_successful_solve_mode") or "",
            "last_successful_solve_detail": persistent.get("last_successful_solve_detail") or "",
            "last_successful_solve_code": persistent.get("last_successful_solve_code") or "",
        }
    if isinstance(user_record, dict):
        legacy_at = user_record.get("last_successful_solve_at")
        if isinstance(legacy_at, (int, float)):
            return {
                "last_successful_solve_at": float(legacy_at),
                "last_successful_solve_iso": user_record.get("last_successful_solve_iso") or "",
                "last_successful_solve_mode": user_record.get("last_successful_solve_mode") or "",
                "last_successful_solve_detail": user_record.get("last_successful_solve_detail") or "",
                "last_successful_solve_code": user_record.get("last_successful_solve_code") or "",
            }
    return None

def _hash_user_pw(pw):
    salt = "quizora_secure_2026"
    return "sha256$" + hashlib.sha256((salt + str(pw)).encode("utf-8")).hexdigest()

def _verify_user_pw(pw, stored):
    if not isinstance(pw, str) or not isinstance(stored, str):
        return False
    if stored.startswith("pbkdf2:sha256:"):
        try:
            parts = stored.split("$")
            if len(parts) == 3:
                iterations = int(parts[0].split(":")[-1])
                salt = parts[1]
                expected = parts[2]
                calc = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt.encode("utf-8"), iterations).hex()
                return hmac.compare_digest(calc, expected)
        except Exception:
            return False
    if stored.startswith("pbkdf2_sha256$"):
        try:
            return verify_password(pw, stored)
        except Exception:
            return False
    salt = "quizora_secure_2026"
    expected = "sha256$" + hashlib.sha256((salt + pw).encode("utf-8")).hexdigest()
    return hmac.compare_digest(stored, expected)

QUREO_BANK_PATH = os.path.join(DATA_DIR, "qureo_answers.json")
PORTAL_LOGIN = "https://me-portal.qureo.education/oauth2/password-login"
PORTAL_USERINFO = "https://me-portal.qureo.education/oauth2/userinfo"
CORS_ALLOWED_ORIGINS = {
    "https://quizora.online",
    "https://api.quizora.online",
    "http://localhost:8700",
    "http://127.0.0.1:8700",
    "http://localhost:8080",
    "http://127.0.0.1:8080",
    "https://quizora.movb.workers.dev",
    "https://api.quizora.online",
}

STATIC_ROUTES = {
    "/": ("public/index.html", "text/html; charset=utf-8"),
    "/index.html": ("public/index.html", "text/html; charset=utf-8"),
    "/login": ("public/login.html", "text/html; charset=utf-8"),
    "/login.html": ("public/login.html", "text/html; charset=utf-8"),
    "/account": ("public/index.html", "text/html; charset=utf-8"),
    "/account.html": ("public/index.html", "text/html; charset=utf-8"),
    "/admin": ("backend/admin.html", "text/html; charset=utf-8"),
    "/admin.html": ("backend/admin.html", "text/html; charset=utf-8"),
    "/maintenance": ("public/maintenance.html", "text/html; charset=utf-8"),
    "/maintenance.html": ("public/maintenance.html", "text/html; charset=utf-8"),
    "/site_status.json": ("public/site_status.json", "application/json; charset=utf-8"),
    "/manifest.json": ("public/manifest.json", "application/manifest+json; charset=utf-8"),
    "/sw.js": ("public/sw.js", "application/javascript; charset=utf-8"),
    "/config.js": ("public/config.js", "application/javascript; charset=utf-8"),
    "/three.min.js": ("public/assets/three.min.js", "application/javascript; charset=utf-8"),
    "/qureo_top.png": ("public/assets/qureo_top.png", "image/png"),
    "/spx_mascot.png": ("public/assets/spx_mascot.png", "image/png"),
    "/icon-192.png": ("public/assets/icon-192.png", "image/png"),
    "/icon-512.png": ("public/assets/icon-512.png", "image/png"),
    "/icon-maskable-512.png": ("public/assets/icon-maskable-512.png", "image/png"),
    "/apple-touch-icon.png": ("public/assets/apple-touch-icon.png", "image/png"),
    "/quizora-logo.png": ("public/assets/quizora-logo.png", "image/png"),
}
STATIC_ROUTES.update({
    "/assets/three.min.js": STATIC_ROUTES["/three.min.js"],
    "/assets/qureo_top.png": STATIC_ROUTES["/qureo_top.png"],
    "/assets/spx_mascot.png": STATIC_ROUTES["/spx_mascot.png"],
    "/assets/icon-192.png": STATIC_ROUTES["/icon-192.png"],
    "/assets/icon-512.png": STATIC_ROUTES["/icon-512.png"],
    "/assets/icon-maskable-512.png": STATIC_ROUTES["/icon-maskable-512.png"],
    "/assets/apple-touch-icon.png": STATIC_ROUTES["/apple-touch-icon.png"],
    "/assets/quizora-logo.png": STATIC_ROUTES["/quizora-logo.png"],
})

_lock = threading.Lock()
_stop = threading.Event()
_accounts = []
_local_queue_sequence = 0
_tls = threading.local()
_start_rate_lock = threading.Lock()
_start_requests = {}
_browser_settings_lock = threading.Lock()
_solved_count_lock = threading.Lock()


def _load_browser_visible():
    try:
        with open(ADMIN_SETTINGS_PATH, encoding="utf-8") as settings_file:
            settings = json.load(settings_file)
    except FileNotFoundError:
        return not HEADLESS
    except (OSError, json.JSONDecodeError) as error:
        return not HEADLESS
    if not isinstance(settings, dict):
        return not HEADLESS
    val = settings.get("browser_visible")
    return bool(val) if isinstance(val, bool) else (not HEADLESS)


_browser_visible = _load_browser_visible()
_instant_mode_lock = threading.Lock()


def _load_instant_mode():
    try:
        with open(ADMIN_SETTINGS_PATH, encoding="utf-8") as settings_file:
            settings = json.load(settings_file)
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return False
    return bool(isinstance(settings, dict) and settings.get("instant_mode") is True)


_instant_mode = _load_instant_mode()


def _get_instant_mode():
    if _queue_store:
        try:
            getter = getattr(_queue_store, "get_instant_mode", None)
            return bool(getter()) if getter else False
        except QueueStoreError:
            return _instant_mode
    with _instant_mode_lock:
        return _instant_mode


def _set_instant_mode(enabled):
    global _instant_mode
    if type(enabled) is not bool:
        raise ValueError("instant_mode must be a boolean.")
    if _queue_store:
        _queue_store.set_instant_mode(enabled)
    with _instant_mode_lock:
        os.makedirs(os.path.dirname(ADMIN_SETTINGS_PATH), exist_ok=True)
        temporary_path = ADMIN_SETTINGS_PATH + ".tmp"
        settings = {}
        try:
            with open(ADMIN_SETTINGS_PATH, encoding="utf-8") as settings_file:
                saved = json.load(settings_file)
                if isinstance(saved, dict):
                    settings = saved
        except (FileNotFoundError, OSError, json.JSONDecodeError):
            pass
        settings["instant_mode"] = enabled
        with open(temporary_path, "w", encoding="utf-8") as settings_file:
            json.dump(settings, settings_file, ensure_ascii=False)
        os.replace(temporary_path, ADMIN_SETTINGS_PATH)
        _instant_mode = enabled


def _get_browser_visible():
    with _browser_settings_lock:
        return _browser_visible


def _load_local_solved_history():
    try:
        with open(SOLVED_COUNT_PATH, encoding="utf-8") as count_file:
            data = json.load(count_file)
    except FileNotFoundError:
        return [], False
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError("تعذّرت قراءة سجل الحسابات التي تم حلها.") from error
    if not isinstance(data, dict):
        raise RuntimeError("سجل الحسابات التي تم حلها غير صالح.")
    version = data.get("history_version")
    if version is None:
        return [], True
    if type(version) is not int or version > SOLVED_HISTORY_VERSION:
        raise RuntimeError("إصدار سجل الحلول المحفوظ غير مدعوم.")
    if version < SOLVED_HISTORY_VERSION:
        return [], True

    events = data.get("solved_events")
    if not isinstance(events, list) or any(
        not isinstance(event, dict)
        or not isinstance(event.get("code"), str)
        or not event["code"].strip()
        or not isinstance(event.get("mode"), str)
        or not isinstance(event.get("detail"), str)
        or type(event.get("duration_seconds")) is not int
        or event["duration_seconds"] < 0
        or not isinstance(event.get("solved_at"), str)
        or not event["solved_at"]
        for event in events
    ):
        raise RuntimeError("سجل عمليات الحل المحفوظ غير صالح.")
    if (
        type(data.get("solved_count")) is not int
        or data["solved_count"] != len(events)
    ):
        raise RuntimeError("عدد عمليات الحل لا يطابق السجل المحفوظ.")
    events = [
        {
            "code": event["code"].strip(),
            "mode": event["mode"],
            "detail": event["detail"],
            "duration_seconds": event["duration_seconds"],
            "solved_at": event["solved_at"],
        }
        for event in events
    ]
    return events, False


def _save_local_solved_history(events):
    os.makedirs(os.path.dirname(SOLVED_COUNT_PATH), exist_ok=True)
    temporary_path = SOLVED_COUNT_PATH + ".tmp"
    with open(temporary_path, "w", encoding="utf-8") as history_file:
        json.dump({
            "history_version": SOLVED_HISTORY_VERSION,
            "solved_count": len(events),
            "solved_events": events,
        }, history_file, ensure_ascii=False)
        history_file.flush()
        os.fsync(history_file.fileno())
    os.replace(temporary_path, SOLVED_COUNT_PATH)


_local_solved_events, _reset_legacy_solved_history = _load_local_solved_history()
_local_solved_count = len(_local_solved_events)
if _reset_legacy_solved_history:
    _save_local_solved_history([])


def _record_local_solved_event(acct, completed_at, duration_seconds):
    global _local_solved_count, _local_solved_events
    code = acct.get("code")
    if not isinstance(code, str) or not code.strip():
        raise ValueError("A solved account must have a code.")
    event = {
        "code": code.strip(),
        "mode": str(acct.get("mode") or ""),
        "detail": str(acct.get("detail") or ""),
        "duration_seconds": max(0, int(duration_seconds)),
        "solved_at": time.strftime(
            "%Y-%m-%dT%H:%M:%SZ",
            time.gmtime(completed_at),
        ),
    }
    with _solved_count_lock:
        events = list(_local_solved_events)
        events.append(event)
        _save_local_solved_history(events)
        _local_solved_events = events
        _local_solved_count = len(events)


def _web_port_running():
    try:
        with socket.create_connection(("127.0.0.1", WEB_PORT), timeout=0.5):
            return True
    except OSError:
        return False


def _ensure_web_server():
    if _web_port_running():
        return True
    public_dir = os.path.join(APP_DIR, "public")
    command = [
        "php",
        "-S",
        "127.0.0.1:%d" % WEB_PORT,
        "-t",
        public_dir,
        os.path.join(public_dir, "index.php"),
    ]
    subprocess.Popen(
        command,
        cwd=APP_DIR,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        creationflags=(subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0),
    )
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        if _web_port_running():
            return True
        time.sleep(0.1)
    return False


def _set_browser_visible(visible):
    global _browser_visible
    if not isinstance(visible, bool):
        raise ValueError("browser_visible must be a boolean.")
    with _browser_settings_lock:
        os.makedirs(os.path.dirname(ADMIN_SETTINGS_PATH), exist_ok=True)
        temporary_path = ADMIN_SETTINGS_PATH + ".tmp"
        settings = {}
        try:
            with open(ADMIN_SETTINGS_PATH, encoding="utf-8") as settings_file:
                saved = json.load(settings_file)
                if isinstance(saved, dict):
                    settings = saved
        except (FileNotFoundError, OSError, json.JSONDecodeError):
            pass
        settings["browser_visible"] = visible
        with open(temporary_path, "w", encoding="utf-8") as settings_file:
            json.dump(settings, settings_file, ensure_ascii=False)
        os.replace(temporary_path, ADMIN_SETTINGS_PATH)
        _browser_visible = visible

_concurrency_lock = threading.Condition()
_current_concurrency = 1 if os.environ.get("QUIZORA_TEST_MODE") == "1" else DEFAULT_CONCURRENCY
_active_workers = 0


def _set_concurrency(_val):
    global _current_concurrency
    test_mode = os.environ.get("QUIZORA_TEST_MODE") == "1"
    safe_limit = 6 if test_mode else 8
    try:
        requested = int(_val)
    except (TypeError, ValueError):
        requested = 3 if test_mode else 8
    requested = max(1, min(requested, safe_limit))
    with _concurrency_lock:
        _current_concurrency = requested
        _concurrency_lock.notify_all()
    return _current_concurrency


def _acquire_worker_slot(acct):
    global _active_workers
    stop_evt = acct.get("_stop_event")
    with _concurrency_lock:
        while True:
            if _stop.is_set() or (stop_evt and stop_evt.is_set()):
                return False
            # إذا ضغط الأدمن على بدأ الحل فوراً أو تم تفعيل وضع البدء الفوري: يبدأ الحل مباشرة بالتوازي دون انتظار انتهاء الأول
            if acct.get("_force_start") or _get_instant_mode():
                _active_workers += 1
                acct["_slot_acquired"] = True
                return True

            # التحقق من توفر سعة تشغيل + الالتزام الصارم بترتيب الدور (FIFO)
            if _active_workers < _current_concurrency:
                with _lock:
                    my_order = acct.get("_queue_order", 0)
                    waiting = [
                        a for a in _accounts
                        if a.get("running") and not a.get("_slot_acquired") and not a.get("_force_start")
                    ]
                    # هل هذا الحساب هو صاحب أقدم دور في الطابور حالياً؟
                    is_next = True
                    if waiting:
                        min_order = min(a.get("_queue_order", float("inf")) for a in waiting)
                        if my_order > min_order:
                            is_next = False

                if is_next:
                    _active_workers += 1
                    acct["_slot_acquired"] = True
                    return True

            _concurrency_lock.wait(timeout=0.2)


def _release_worker_slot():
    global _active_workers
    with _concurrency_lock:
        _active_workers = max(0, _active_workers - 1)
        _concurrency_lock.notify_all()

_spx_bank = None
_spx_bank_lock = threading.Lock()

_qur_answers = None
_qur_answers_lock = threading.Lock()
_qur_installed = False

_spx_mod = None
_qur_mod = None
_gfq_mod = None
_import_lock = threading.RLock()


# --------------------------------------------------------------------- حسابات
def _new_acct(code, mode, detail):
    return {
        "id": str(uuid.uuid4()),
        "code": code,
        "mode": mode,
        "detail": detail,
        "running": True,
        "finished": False,
        "success": False,
        "message": "",
        "phase": "في الانتظار...",
        "progress": {"done": 0, "total": 0, "pct": 0, "title": ""},
        "lines": [],
        "_created_at": time.time(),
        "_started_at": None,
        "_heartbeat_at": None,
        "_stop_event": threading.Event(),
        "_force_start": False,
        "_slot_acquired": False,
        "_thread": None,
        "_finalizing": False,
        "_finalized": False,
    }


def _log(acct, msg, level="info"):
    line = {
        "t": time.strftime("%H:%M:%S"),
        "level": level,
        "msg": str(msg)[:500],
    }
    with _lock:
        acct["_heartbeat_at"] = time.monotonic()
        acct["_last_phase"] = acct.get("phase")
    with _lock:
        lines = acct["lines"]
        lines.append(line)
        # حد أقصى للسجل لكل حساب — من غير كده السجل بيكبر بلا نهاية
        # والـ /api/status بينقل كل السطور كل 0.9 ثانية.
        if len(lines) > MAX_LOG_LINES:
            del lines[: len(lines) - MAX_LOG_LINES]
    job_id = acct.get("_queue_job_id")
    if job_id and _queue_store:
        _queue_store.append_log(job_id, line["msg"], level, MAX_LOG_LINES)


def _set_progress(acct, done, total, title, chapters=None, course=None):
    with _lock:
        previous_chapters = (acct.get("progress") or {}).get("chapters")
        previous_course = (acct.get("progress") or {}).get("course")
        done = int(done or 0)
        total = int(total or 0)
        pct = round(done / total * 100) if total else 0
        acct["_heartbeat_at"] = time.monotonic()
        acct["progress"] = {
            "done": done,
            "total": total,
            "pct": pct,
            "title": str(title or "")[:80],
        }
        retained_chapters = chapters if chapters is not None else previous_chapters
        if isinstance(retained_chapters, list):
            acct["progress"]["chapters"] = retained_chapters
        retained_course = course if course is not None else previous_course
        if retained_course:
            acct["progress"]["course"] = str(retained_course)[:80]
        completion_confirmed = (
            pct >= 100
            and "اكتمل الحل بالكامل" in str(title or "")
        )
    _persist_progress(acct)
    if completion_confirmed and not acct.get("_finalized"):
        try:
            _finalize(
                acct,
                True,
                "اكتمل الحل بنجاح.",
                "انتهى",
            )
        except Exception as error:
            _ORIG_STDOUT.write(
                "[completion] تعذّر إنهاء العملية المؤكدة نهائيًا: %s\n" % error
            )


def _set_phase(acct, phase):
    with _lock:
        acct["phase"] = str(phase)
        acct["_heartbeat_at"] = time.monotonic()
    job_id = acct.get("_queue_job_id")
    if job_id and _queue_store:
        _queue_store.update_phase(job_id, acct["phase"])


def _persist_progress(acct):
    job_id = acct.get("_queue_job_id")
    if job_id and _queue_store:
        _queue_store.update_progress(job_id, acct["progress"])


# ------------------------------------------------------- التقاط مخرجات Qureo
class _StdoutSink:
    """يحوّل print() القادمة من محرّك Qureo إلى سجل الحساب المسؤول (حسب الثريد)."""

    encoding = "utf-8"

    def __init__(self):
        self._buf = {}
        self._lock = threading.Lock()

    def reconfigure(self, **kwargs):
        pass

    def write(self, s):
        tid = threading.get_ident()
        with self._lock:
            buf = self._buf.get(tid, "") + s
            parts = buf.split("\n")
            self._buf[tid] = parts.pop()
            for line in parts:
                self._route(line.rstrip())

    def flush(self):
        tid = threading.get_ident()
        with self._lock:
            line = self._buf.get(tid, "")
            self._buf[tid] = ""
        if line.strip():
            self._route(line.rstrip())

    def _route(self, line):
        if not line:
            return
        acct = getattr(_tls, "acct", None)
        if acct is None:
            try:
                _ORIG_STDOUT.write(line + "\n")
            except Exception:
                pass
            return
        level = "info"
        if ("❌" in line) or ("خطأ" in line) or ("فشل" in line):
            level = "error"
        elif "⚠️" in line:
            level = "warning"
        elif ("✅" in line) or ("✨" in line) or ("تم " in line):
            level = "success"
        _log(acct, line, level)


# ------------------------------------------------------------------- التحميل
def _load_spx():
    global _spx_mod
    with _import_lock:
        if _spx_mod is None:
            import spx_solver
            _spx_mod = spx_solver
        return _spx_mod


def _load_qureo():
    global _qur_mod
    with _import_lock:
        if _qur_mod is None:
            import qureo_solver
            _qur_mod = qureo_solver
        return _qur_mod


def _load_gfq():
    global _gfq_mod
    with _import_lock:
        if _gfq_mod is None:
            import gfq_solver
            _gfq_mod = gfq_solver
        return _gfq_mod


def _get_spx_bank():
    global _spx_bank
    with _spx_bank_lock:
        if _spx_bank is None:
            mod = _load_spx()
            _spx_bank = mod.BankStore()
        return _spx_bank


def _load_qureo_bank():
    """تحميل ودمج بنوك الإجابات الكاملة لـ QUIZORA (جافاسكريبت، بايثون، الثقافة المالية، والتحديات داخل الشرح).
    
    ملاحظة معمارية هامة للمطورين:
    بنك الإجابات ليس مقتصراً على qureo_answers.json فقط؛ بل تتواجد الإجابات النموذجية التفصيلية
    لتحديات ومحادثات الدروس (talks & in-lecture challenges) داخل ملفات data/answers/*.json
    (مثل javascript_grade1.json و python_grade2.json). تم دمجها جميعاً هنا لضمان توفر حلول
    كافة الأسئلة والتحديات البرمجية داخل الشرح.
    """
    global _qur_answers
    with _qur_answers_lock:
        if _qur_answers is None:
            merged = {}
            # 1. بنك qureo_answers.json الأساسي
            legacy_paths = [
                QUREO_BANK_PATH,
                os.path.join(APP_DIR, "data", "qureo_answers.json"),
                os.path.join(BACKEND_DIR, "data", "qureo_answers.json"),
            ]
            for p in legacy_paths:
                if os.path.isfile(p):
                    try:
                        with open(p, encoding="utf-8") as f:
                            disk = json.load(f)
                            if isinstance(disk, dict):
                                for k, v in disk.items():
                                    merged[str(k)] = v
                    except Exception:
                        pass
            # 2. بنوك إجابات PHP الأصلية الشاملة لجميع الفصول والتحديات داخل الدروس
            answer_dir = os.path.join(APP_DIR, "data", "answers")
            if os.path.isdir(answer_dir):
                for filename in os.listdir(answer_dir):
                    if filename.endswith(".json"):
                        filepath = os.path.join(answer_dir, filename)
                        try:
                            with open(filepath, encoding="utf-8") as f:
                                disk = json.load(f)
                                if isinstance(disk, dict):
                                    for k, v in disk.items():
                                        if k == "_meta":
                                            continue
                                        k_str = str(k)
                                        if k_str not in merged:
                                            merged[k_str] = v
                                        elif isinstance(v, dict) and isinstance(merged[k_str], dict):
                                            merged[k_str].update(v)
                        except Exception:
                            pass
            _qur_answers = merged
        return _qur_answers




def _qureo_progress(course, done, total, label):
    acct = getattr(_tls, "acct", None)
    if acct is None:
        return
    title = " ".join(x for x in (course, label) if x).strip()
    previous = acct.get("progress") or {}
    chapters = list(previous.get("chapters") or [])
    course_name = str(course or "")
    previous_course = acct.get("_progress_course")
    previous_done = (
        int(previous.get("done") or 0)
        if previous_course == course_name
        else 0
    )
    done = int(done or 0)
    if done < previous_done:
        previous_done = 0
    if course_name:
        acct["_progress_course"] = course_name
    if total and label and done > previous_done:
        for chapter_number in range(previous_done + 1, done + 1):
            chapter = {
                "course": course_name,
                "number": chapter_number,
                "title": str(label)[:120],
                "completed": True,
            }
            if not any(
                item.get("course") == course_name
                and item.get("number") == chapter_number
                for item in chapters
                if isinstance(item, dict)
            ):
                chapters.append(chapter)
    _set_progress(acct, done, total, title, chapters, course_name)


def _make_fast_login(mod, native):
    def _fast(self_, student_id=None, password=None):
        sid = student_id or getattr(mod, "STUDENT_ID", "") or ""
        pwd = password or getattr(mod, "PASSWORD", "") or ""
        if not (sid and pwd):
            return native(self_, sid, pwd)
        print("🔐 جاري التحقق من تسجيل الدخول...", flush=True)
        if getattr(self_, "turbo", False):
            # دخول سريع مباشر لمنصة me-tp (نفس بيانات بوابة المدرسة — من غير متصفح)
            login_err = getattr(mod, "LoginError", RuntimeError)
            try:
                r = self_.context.request.post(
                    mod.TP_LOGIN,
                    headers={"Content-Type": "application/json"},
                    data=json.dumps({"student_id": sid, "password": pwd}),
                )
            except Exception:
                r = None
            if r is not None and r.status in (200, 201, 204, 302):
                self_._authenticated = True
                print("✅ تم تأكيد تسجيل الدخول السريع وتجهيز الجلسة بنجاح.", flush=True)
                return
            if r is not None and r.status == 403:
                print("❌ رفضت منصة Qureo تسجيل الدخول برمز HTTP 403.", flush=True)
                denied_error = getattr(mod, "AccessDeniedError", RuntimeError)
                raise denied_error(
                    "منصة Qureo رفضت طلب تسجيل الدخول (HTTP 403). "
                    "اطلب من منصة Qureo أو مزود الخدمة مراجعة الوصول."
                )
            if r is not None and r.status in (400, 401, 422):
                raise login_err("فشل تسجيل الدخول — تحقق من الكود وكلمة المرور.")
            raise RuntimeError("فشل تسجيل الدخول السريع — تحقق من الكود وكلمة المرور (أو جرّب الوضع العادي).")
        try:
            r = self_.context.request.post(
                PORTAL_LOGIN,
                headers={"Content-Type": "application/json"},
                data=json.dumps({"student_id": sid, "password": pwd}),
            )
            if r.status in (200, 201, 204):
                ru = self_.context.request.get(PORTAL_USERINFO)
                if ru.status in (200, 201, 204):
                    self_._authenticated = True
                    print("✅ تم تأكيد تسجيل الدخول والجلسة.", flush=True)
                    return
        except Exception:
            pass
        return native(self_, sid, pwd)

    return _fast


def _install_qureo():
    """يجهّز محرّك Qureo مرة واحدة: بنك مشترك + قفل حفظ آمن + خطّافات + دخول سريع."""
    global _qur_installed
    with _import_lock:
        if _qur_installed:
            return _qur_mod
        mod = _load_qureo()
        mod.ANSWER_FILE = QUREO_BANK_PATH

        def _noop(self_):
            return None

        def _safe_save_key(self_, cid, key):
            if not key:
                return
            global _qur_answers
            with _qur_answers_lock:
                if _qur_answers is None:
                    _qur_answers = {}
                bank = _qur_answers
                # دمج أي إضافات خارجية اتحفظت في الملف (مثل تدريب/عملية أخرى)
                # قبل الكتابة — عشان لا نضيّع إجابات اتعلمتها جلسة تانية.
                try:
                    with open(QUREO_BANK_PATH, encoding="utf-8") as f:
                        disk = json.load(f)
                    if isinstance(disk, dict):
                        for _cid, _qs in disk.items():
                            if _cid not in bank:
                                bank[_cid] = _qs
                            elif isinstance(_qs, dict):
                                for _q, _kv in _qs.items():
                                    bank[_cid].setdefault(_q, _kv)
                except Exception:
                    pass
                merged = bank.get(str(cid), {})
                if not isinstance(merged, dict):
                    merged = {}
                synthetic = getattr(self_, "_last_synthetic_keys", set()) or set()
                for q, pair in key.items():
                    q_str = str(q)
                    if (
                        q_str.startswith("_obj_")
                        or q_str in synthetic
                        or re.search(r"_(?:step_)?\d+$", q_str)
                        or not isinstance(pair, (tuple, list))
                        or len(pair) != 2
                    ):
                        continue
                    merged[q_str] = [pair[0], pair[1]]
                bank[str(cid)] = merged
                try:
                    tmp = QUREO_BANK_PATH + ".tmp"
                    with open(tmp, "w", encoding="utf-8") as f:
                        json.dump(bank, f, ensure_ascii=False, indent=1)
                    os.replace(tmp, QUREO_BANK_PATH)
                except Exception:
                    pass

        cls = mod.QureoSolver
        if hasattr(cls, "_save_key"):
            cls._save_key = _safe_save_key
        if hasattr(cls, "_store_key"):
            cls._store_key = _safe_save_key
        cls._save_answers = _noop
        cls.login = _make_fast_login(mod, cls.login)

        mod.PROGRESS = _qureo_progress
        def _qureo_stop_check():
            if _stop.is_set():
                return True
            acct = getattr(_tls, "acct", None)
            if acct:
                se = acct.get("_stop_event")
                if se and se.is_set():
                    return True
            return False
        mod.SHOULD_STOP = _qureo_stop_check
        _qur_installed = True
        return mod


# ------------------------------------------------------------------ التشغيل
def _run_spx(acct, code, password, subject, turbo=False, headless=None):
    mod = _load_spx()
    bank = _get_spx_bank()
    stop_evt = acct.get("_stop_event")
    sol = mod.Solver(
        log=lambda m, lvl="info": _log(acct, m, lvl),
        stop=lambda: _stop.is_set() or (stop_evt and stop_evt.is_set()),
        shared=bank,
        subject_id=subject,
        turbo=turbo,
        headless=HEADLESS if headless is None else bool(headless),
    )
    sol.on_progress = lambda d, t, title: _set_progress(acct, d, t, title)
    ok, msg = sol.run(code, password, subject=subject)
    return bool(ok), msg


def _run_qureo(acct, code, password, courses, turbo=False, lang=None, headless=None, max_chapters=None):
    mod = _install_qureo()
    bank = _load_qureo_bank()
    _tls.acct = acct
    stop_evt = acct.get("_stop_event")
    try:
        solver = mod.QureoSolver(
            headless=HEADLESS if headless is None else bool(headless),
            courses=courses,
            turbo=turbo,
            lang=lang,
            max_chapters=max_chapters,
        )
        solver.answers = bank
        completed = solver.run(code, password, courses, close_pause=0)
        if not completed:
            return False, "لم يؤكد محرك Qureo اكتمال المسارات المطلوبة."
        previous_progress = acct.get("progress") or {}
        completed_chapters = [
            chapter
            for chapter in previous_progress.get("chapters", [])
            if isinstance(chapter, dict) and chapter.get("completed") is True
        ]
        completed_count = len(completed_chapters)
        total_count = completed_count
        if not total_count:
            total_count = int(previous_progress.get("total") or 0)
            completed_count = min(
                int(previous_progress.get("done") or 0),
                total_count,
            )
        if not total_count:
            completed_count = total_count = 1
        _set_progress(
            acct,
            completed_count,
            total_count,
            "اكتمل الحل بالكامل 100%",
            chapters=previous_progress.get("chapters"),
        )
        return True, "اكتمل حل المسارات: " + "، ".join(courses) + "."
    finally:
        _tls.acct = None


def _run_gfq(acct, code, password, start_new=True):
    mod = _load_gfq()
    stop_evt = acct.get("_stop_event")
    sol = mod.GFQSolver(
        log=lambda m, lvl="info": _log(acct, m, lvl),
        stop=lambda: _stop.is_set() or (stop_evt and stop_evt.is_set()),
        on_progress=lambda d, t, title: _set_progress(acct, d, t, title),
    )
    ok, msg = sol.run(code, password, start_new=start_new)
    return bool(ok), msg


def _record_user_successful_solve(acct, completed_at):
    """تسجيل العملية الناجحة لحساب المستخدم والخصم من الباقة أو بدء عداد الـ 24 ساعة للمرة المجانية"""
    phone = acct.get("_owner_phone") or acct.get("_owner_key")
    if not phone:
        return
    clean_phone = re.sub(r"[^\d+]", "", str(phone))
    digits = re.sub(r"\D", "", clean_phone)
    if digits.startswith("20") and len(digits) == 12:
        digits = digits[2:]
    elif not digits.startswith("0") and len(digits) == 10 and digits[0] == "1":
        digits = "0" + digits
    if not digits:
        return

    with _auth_users_lock:
        try:
            users = _load_auth_users()
            u = users.get(digits)
            if not u:
                for k, val in users.items():
                    if val.get("id") == phone or val.get("token") == phone or val.get("phone") == digits:
                        digits = k
                        u = val
                        break
            if u:
                u["last_successful_solve_at"] = float(completed_at)
                u["last_successful_solve_iso"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(completed_at))
                u["last_successful_solve_mode"] = str(acct.get("mode") or "")
                u["last_successful_solve_detail"] = str(acct.get("detail") or "")
                u["last_successful_solve_code"] = str(acct.get("code") or "")
                u["solves_count"] = int(u.get("solves_count", 0)) + 1

                # فحص هل المستخدم يستخدم باقة مدفوعة بها رصيد متبقي
                sub_status = str(u.get("subscription_status") or "")
                is_sub_active = bool(u.get("subscription_active")) and (sub_status != "cancelled") and (sub_status != "expired")
                rem_solves = int(u.get("subscription_remaining", 0)) if is_sub_active else 0

                if is_sub_active and rem_solves > 0:
                    # خصم حل واحد من رصيد الباقة
                    new_rem = rem_solves - 1
                    u["subscription_used"] = int(u.get("subscription_used", 0)) + 1
                    u["subscription_remaining"] = new_rem
                    if new_rem > 0:
                        _ORIG_STDOUT.write(f"[subscription] تم استهلاك حل ناجح للمستخدم {digits}. المتبقي: {new_rem} حلول.\n")
                    else:
                        u["subscription_remaining"] = 0
                        u["subscription_active"] = False
                        u["subscription_status"] = "expired"
                        _ORIG_STDOUT.write(f"[subscription] اكتمل استهلاك باقة المستخدم {digits}. تم إنهاء الباقة.\n")
                    # ملاحظة هامة: لا نسجل في success_quota لكي تبقى التجربة المجانية محفوظة ولا تُحظر الباقة بعد حل واحد
                else:
                    # المستخدم يستخدم المرة المجانية (التجربة المجانية كل 24 ساعة)
                    _save_success_quota(digits, completed_at, acct)
                    _ORIG_STDOUT.write(f"[solve-quota] تم تسجيل استهلاك المرة المجانية للمستخدم {digits}. بدء عداد الـ 24 ساعة.\n")

                users[digits] = u
                _save_auth_users(users)
        except Exception as err:
            _ORIG_STDOUT.write(f"[solve-quota] خطأ أثناء حفظ حل المستخدم: {err}\n")


def _finalize(acct, ok, msg, phase):
    with _lock:
        if acct.get("_finalizing") or acct.get("_finalized"):
            return
        acct["_finalizing"] = True
        # اطهر حالة الواجهة أولًا، قبل أي قراءة/كتابة أقراص أو قاعدة بيانات.
        # هذا يمنع بقاء العملية "شغالة" لو تعطل سجل المستخدم أو الخيوط بعد الحل.
        acct["running"] = False
        acct["finished"] = True
        acct["success"] = bool(ok)
        acct["message"] = msg
        acct["phase"] = phase

    try:
        if not ok and msg:
            last_message = acct["lines"][-1]["msg"] if acct["lines"] else ""
            if str(msg) != last_message:
                _log(acct, msg, "error")
        completed_at = time.time()
        started_at = acct.get("_started_at")
        duration_seconds = (
            max(0, int(completed_at - started_at))
            if isinstance(started_at, (int, float))
            else 0
        )
        job_id = acct.get("_queue_job_id")
        if job_id and _queue_store:
            stop_event = acct.get("_stop_event")
            cancelled = bool(
                not ok and ((stop_event and stop_event.is_set()) or _stop.is_set())
            )
            _queue_store.finish_job(
                job_id,
                ok,
                cancelled,
                msg,
                phase,
                duration_seconds=duration_seconds,
                mode=str(acct.get("mode") or ""),
                detail=str(acct.get("detail") or ""),
            )
        elif ok:
            try:
                _record_local_solved_event(acct, completed_at, duration_seconds)
            except (OSError, ValueError) as error:
                _log(
                    acct,
                    "تم الحل لكن تعذّر حفظ سجل الحسابات: %s" % str(error)[:120],
                    "error",
                )
        if ok:
            try:
                _record_user_successful_solve(acct, completed_at)
            except Exception as error:
                _ORIG_STDOUT.write(
                    f"[solve-quota] خطأ غير متوقع في حفظ حل المستخدم: {error}\n"
                )
    except BaseException:
        with _lock:
            acct["_finalizing"] = False
        raise

    with _lock:
        acct["running"] = False
        acct["finished"] = True
        acct["success"] = bool(ok)
        acct["message"] = msg
        acct["phase"] = phase
        acct["_finalizing"] = False
        acct["_finalized"] = True


def _worker(acct, code, password, mode, opts):
    persisted_job = bool(acct.get("_queue_job_id"))
    watch_stop = None
    if not persisted_job:
        _set_phase(acct, "في قائمة الانتظار...")
    got_slot = _acquire_worker_slot(acct)
    if not got_slot:
        _finalize(acct, False, "أُوقف قبل البدء.", "متوقّف")
        return
    try:
        # أي استثناء مهما كان نوعه (حتى SystemExit/أخطاء Playwright الداخلية)
        # لازم ينهي الحساب — وإلا يظل "جاري التشغيل" للأبد ويرفض أي "ابدأ" لاحقًا.
        try:
            stop_evt = acct.get("_stop_event")
            is_stopped = lambda: _stop.is_set() or (stop_evt and stop_evt.is_set())
            if is_stopped():
                _finalize(acct, False, "أُوقف قبل البدء.", "متوقّف")
                return
            with _lock:
                acct["_started_at"] = time.time()
                acct["_heartbeat_at"] = time.monotonic()
            watch_stop = threading.Event()

            def watchdog():
                while not watch_stop.wait(1):
                    with _lock:
                        started_mono = acct.get("_heartbeat_at")
                        running = acct.get("running")
                        elapsed = time.monotonic() - (
                            acct.get("_heartbeat_at") or time.monotonic()
                        )
                        started_at = acct.get("_started_at")
                        overall_elapsed = (
                            time.time() - started_at
                            if isinstance(started_at, (int, float))
                            else 0
                        )
                        should_stop = (
                            running
                            and (
                                elapsed >= MAX_JOB_STALL_SECONDS
                                or overall_elapsed >= MAX_JOB_RUNTIME_SECONDS
                            )
                        )
                    if not should_stop:
                        continue
                    stop_evt = acct.get("_stop_event")
                    if stop_evt:
                        stop_evt.set()
                    _log(
                        acct,
                        "توقف المحرك عن التقدم — تم إيقاف العملية تلقائيًا.",
                        "error",
                    )
                    _finalize(
                        acct,
                        False,
                        "تعطّلت العملية لعدم التقدم — تم إيقافها تلقائيًا.",
                        "فشل",
                    )
                    return

            watchdog_thread = threading.Thread(
                target=watchdog,
                name="quizora-job-watchdog",
                daemon=True,
            )
            watchdog_thread.start()
            _set_phase(acct, "جاري التشغيل...")
            _set_progress(acct, 0, 1, "جارٍ تجهيز الجلسة والتحقق من الحساب...")
            _log(acct, "بدء تنفيذ العملية — جارٍ تجهيز الجلسة.", "info")
            browser_visible = _get_browser_visible()
            headless = not browser_visible
            try:
                turbo = not browser_visible
                if mode == "spx":
                    ok, msg = _run_spx(
                        acct,
                        code,
                        password,
                        opts.get("subject") or "7",
                        turbo,
                        headless=headless,
                    )
                elif mode == "game":
                    ok, msg = _run_gfq(acct, code, password, bool(opts.get("start_new", True)))
                elif mode == "qureo2":
                    lang = str(opts.get("lang") or "ar").lower()
                    max_ch = opts.get("max_chapters")
                    ok, msg = _run_qureo(
                        acct,
                        code,
                        password,
                        ["JavaScript"],
                        turbo,
                        lang=lang,
                        headless=headless,
                        max_chapters=max_ch,
                    )
                    if ok:
                        lang_name = "عربي" if lang == "ar" else "لغات"
                        scope_note = f" (حتى الفصل {max_ch})" if max_ch else " كاملة"
                        msg = f"اكتمل حل JavaScript ({lang_name}){scope_note} — أولى بكالوريا."
                else:
                    max_ch = opts.get("max_chapters")
                    ok, msg = _run_qureo(
                        acct,
                        code,
                        password,
                        opts.get("courses") or ["Python", "JavaScript"],
                        turbo,
                        lang=opts.get("lang"),
                        headless=headless,
                        max_chapters=max_ch,
                    )
            except Exception as e:
                m = str(e)
                if "إيقاف" in m:
                    ok, msg = False, "تم الإيقاف — حُفظ ما اكتمل."
                else:
                    import traceback
                    traceback.print_exc()
                    ok, msg = False, "خطأ: " + m[:180]
            _finalize(acct, ok, msg, "انتهى" if ok else "توقّف/فشل")
        except BaseException as e:
            m = str(e) if str(e) else type(e).__name__
            try:
                _log(acct, "تعطّلت العملية فجأة: " + m[:200], "error")
            except Exception:
                pass
            _finalize(acct, False, "خطأ غير متوقع: " + m[:150], "فشل")
            raise
    finally:
        if watch_stop is not None:
            watch_stop.set()
        _release_worker_slot()


def _reconcile_confirmed_local_successes():
    """حوّل مهام الوضع المحلي المتأخرة إلى نجاح نهائي عند وجود علامة اكتمال مؤكدة."""
    with _lock:
        accounts = list(_accounts)
    for acct in accounts:
        with _lock:
            running = bool(acct.get("running"))
            finalized = bool(acct.get("_finalized"))
            progress = dict(acct.get("progress") or {})
        pct = int(progress.get("pct") or 0)
        title = str(progress.get("title") or "")
        if (
            running
            and not finalized
            and pct >= 100
            and "اكتمل الحل بالكامل" in title
        ):
            _finalize(
                acct,
                True,
                "اكتمل الحل بنجاح.",
                "انتهى",
            )


def _running_count():
    with _lock:
        return sum(1 for a in _accounts if a["running"])


def _prune_dead_accounts():
    """يبحث عن عمليات "عالقة": ظاهرة كشغّالة لكن خيطها انتهى فعليًا (مات فجأة/قُتل).

    من دونها كانت أي ضغطة "ابدأ" جديدة ترفض للأبد لأن counter العمليات يظل > 0.
    """
    pruned = 0
    with _lock:
        for a in _accounts:
            th = a.get("_thread")
            if a["running"] and (th is None or not th.is_alive()):
                progress = dict(a.get("progress") or {})
                pct = int(progress.get("pct") or 0)
                title = str(progress.get("title") or "")
                if pct >= 100 and "اكتمل الحل بالكامل" in title:
                    a["_prune_confirmed"] = True
                    continue
                a["running"] = False
                a["finished"] = True
                a["success"] = False
                a["message"] = "تعطّلت العملية فجأة — أعد المحاولة."
                a["phase"] = "فشل"
                pruned += 1
    return pruned


def _normalize_accounts(items):
    out = []
    seen = set()
    for it in items or []:
        if not isinstance(it, dict):
            continue
        code = str(it.get("code", "")).strip()
        pwd = str(it.get("password", "")).strip()
        if code and pwd and code not in seen:
            seen.add(code)
            out.append((code, pwd))
    return out


def _validate_bulk_accounts(items, verify_qureo):
    accounts = []
    account_errors = []
    seen_codes = set()
    for row_index, item in enumerate(items):
        if not isinstance(item, dict):
            account_errors.append({
                "row_index": row_index,
                "code": "",
                "message": "بيانات هذا الصف غير صالحة.",
            })
            continue
        code = str(item.get("code") or "").strip()
        password = str(item.get("password") or "").strip()
        if not code or not password:
            account_errors.append({
                "row_index": row_index,
                "code": code,
                "message": "أدخل كود الطالب وكلمة المرور لهذا الصف.",
            })
            continue
        if code in seen_codes:
            account_errors.append({
                "row_index": row_index,
                "code": code,
                "message": "هذا الكود مكرر في القائمة.",
            })
            continue
        seen_codes.add(code)
        if verify_qureo:
            valid, message = _verify_qureo_credentials(code, password)
            if not valid:
                account_errors.append({
                    "row_index": row_index,
                    "code": code,
                    "message": message,
                })
                continue
        accounts.append((code, password))
    return accounts, account_errors


def _verify_qureo_credentials(student_id, password):
    """التحقق السريع في الخلفية من صحة كود الطالب وكلمة المرور على منصة Qureo قبل وضعه في الدور."""
    import urllib.request
    import urllib.error

    url = "https://me-tp.qureo.education/oauth2/password-login"
    payload = json.dumps({"student_id": str(student_id), "password": str(password)}).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Origin": "https://me-tp.qureo.education",
        "Referer": "https://me-tp.qureo.education/",
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        ),
    }
    req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            if resp.status in (200, 201, 204, 302):
                return True, ""
    except urllib.error.HTTPError as err:
        if err.code in (400, 401, 422):
            return False, "كود الطالب أو كلمة المرور غير صحيحة في منصة Qureo! تأكد من البيانات ثم حاول مرة أخرى."
        # في حال 403 أو 5xx نسمح بالمتابعة حتى لا نمنع الطالب بسبب بطء أو تقييد مؤقت من المنصة
        return True, ""
    except Exception:
        # في حال تعذر الوصول اللحظي أو انتهاء المهلة، نسمح بالدخول للدور ليعالج المحرك المحاولة
        return True, ""
    return True, ""


def _normalize_client_id(value):
    if value is None or value == "":
        return None
    try:
        return str(uuid.UUID(str(value)))
    except (AttributeError, TypeError, ValueError):
        return None


def _allow_public_start(client_ip):
    now = time.monotonic()
    cutoff = now - START_RATE_WINDOW_SECONDS
    with _start_rate_lock:
        recent = [
            timestamp
            for timestamp in _start_requests.get(client_ip, [])
            if timestamp > cutoff
        ]
        if len(recent) >= START_RATE_LIMIT:
            _start_requests[client_ip] = recent
            retry_after = max(1, int(recent[0] + START_RATE_WINDOW_SECONDS - now))
            return False, retry_after
        recent.append(now)
        _start_requests[client_ip] = recent
        for address, timestamps in list(_start_requests.items()):
            if not any(timestamp > cutoff for timestamp in timestamps):
                del _start_requests[address]
        return True, 0


def _local_queue_metrics(accounts, client_id, owner_key=None):
    active = [account for account in accounts if account["running"]]
    owner_active = (
        [
            account for account in active
            if account.get("_owner_key") == owner_key
        ]
        if owner_key
        else active
    )
    client_accounts = [
        account for account in accounts
        if (
            account.get("_owner_key") == owner_key
            if owner_key
            else client_id is None or account.get("_client_id") == client_id
        )
    ]
    client_active = [account for account in client_accounts if account["running"]]
    if any(account["phase"] == "جاري التشغيل..." for account in client_active):
        queue_state = "running"
        queue_ahead = 0
        queue_position = 1
    elif client_active:
        waiting_accounts = sorted(
            (
                account for account in owner_active
                if account["running"] and not account.get("_slot_acquired")
            ),
            key=lambda account: account.get("_queue_order", 0),
        )
        running_count = sum(
            1 for account in owner_active
            if account["running"] and account.get("_slot_acquired")
        )
        waiting_index = next(
            (
                idx for idx, account in enumerate(waiting_accounts, start=1)
                if account.get("_client_id") == client_id
            ),
            1,
        )
        queue_ahead = running_count + waiting_index - 1
        queue_position = queue_ahead + 1
        queue_state = "waiting"
    elif any(account["finished"] for account in client_accounts):
        queue_state = "finished"
        queue_ahead = None
        queue_position = None
    else:
        queue_state = "none"
        queue_ahead = None
        queue_position = None
    return {
        "running_count": len(client_active),
        "queue_total": len(owner_active) if owner_key else len(active),
        "queue_ahead": queue_ahead,
        "queue_position": queue_position,
        "queue_state": queue_state,
    }


def _admin_queue_payload():
    if _queue_store:
        return _queue_store.admin_queue_payload()

    _reconcile_confirmed_local_successes()
    with _lock:
        current_time = time.time()
        # إبقاء الحساب نشطًا حتى ينهي المحرك عمله ويؤكد نتيجته النهائية.
        running_accounts = sorted(
            [
                a for a in _accounts
                if a.get("running")
                and a.get("_slot_acquired")
                and not a.get("finished")
            ],
            key=lambda a: (a.get("_started_at") or 0, a.get("_queue_order", 0))
        )
        waiting_accounts = sorted(
            [
                a for a in _accounts
                if a.get("running")
                and not a.get("_slot_acquired")
                and not a.get("finished")
            ],
            key=lambda a: a.get("_queue_order", 0)
        )
        active = running_accounts + waiting_accounts

    with _solved_count_lock:
        solved_count = _local_solved_count
        solved_events = [dict(event) for event in _local_solved_events]

    current_time = time.time()
    active_codes = set()
    running_codes = set()
    jobs = []

    running_count = len(running_accounts)
    auth_users = _load_auth_users()

    def _owner_info(acc):
        phone = str(acc.get("_owner_phone") or "").strip()
        name = str(acc.get("_owner_name") or "").strip()
        if not name and phone:
            digits = re.sub(r"\D", "", phone)
            if digits.startswith("20") and len(digits) == 12:
                digits = digits[2:]
            u = auth_users.get(digits) or auth_users.get(phone)
            if isinstance(u, dict):
                name = str(u.get("name") or "").strip()
        return name, phone

    # 1. الحسابات قيد الحل الفعلي الآن — لكل حساب رقم دور مستمر
    for idx, account in enumerate(running_accounts, start=1):
        active_codes.add(account["code"])
        running_codes.add(account["code"])
        owner_name, owner_phone = _owner_info(account)
        jobs.append({
            "id": account["id"],
            "code": account["code"],
            "owner_name": owner_name,
            "owner_phone": owner_phone,
            "mode": account["mode"],
            "detail": account["detail"],
            "phase": account["phase"],
            "running": True,
            "position": idx,
            "queue_rank": idx,
            "progress": dict(account["progress"]),
            "lines": list(account.get("lines") or []),
            "elapsed_seconds": (
                max(0, int(current_time - account["_started_at"]))
                if account.get("_started_at") is not None
                else None
            ),
            "queued_seconds": max(
                0, int(current_time - account.get("_created_at", current_time))
            ),
        })

    # 2. المنتظرون يأخذون الأرقام بعد آخر حساب شغال مباشرة.
    for idx, account in enumerate(waiting_accounts, start=1):
        active_codes.add(account["code"])
        owner_name, owner_phone = _owner_info(account)
        jobs.append({
            "id": account["id"],
            "code": account["code"],
            "owner_name": owner_name,
            "owner_phone": owner_phone,
            "mode": account["mode"],
            "detail": account["detail"],
            "phase": account["phase"],
            "running": False,
            "position": idx,
            "queue_rank": running_count + idx,
            "progress": dict(account["progress"]),
            "lines": list(account.get("lines") or []),
            "elapsed_seconds": None,
            "queued_seconds": max(
                0, int(current_time - account.get("_created_at", current_time))
            ),
        })

    return {
        "ok": True,
        "queue_count": len(waiting_accounts),
        "running_count": len(running_accounts),
        "active_job_count": len(active),
        "solved_count": solved_count,
        "solved_events": solved_events,
        "jobs": jobs,
    }


def _admin_start_now(job_id):
    if _queue_store:
        job = _queue_store.claim_job_for_admin(job_id)
        if job is None:
            return False, "المهمة لم تعد في الانتظار؛ حدّث القائمة."
        worker = threading.Thread(
            target=_run_persisted_job,
            args=(job, None),
            name="quizora-admin-" + job["id"],
            daemon=True,
        )
        try:
            worker.start()
        except Exception as error:
            _queue_store.finish_job(
                job["id"], False, False,
                "تعذّر إنشاء عامل البدء الفوري: " + str(error)[:200],
                "فشل",
            )
            raise
        return True, "تم نقل المهمة للبداية المباشرة؛ بدأ الحل الآن."

    with _concurrency_lock:
        with _lock:
            account = next(
                (
                    item for item in _accounts
                    if item["id"] == job_id and item["running"]
                ),
                None,
            )
            if account is None:
                return False, "المهمة لم تعد في الانتظار؛ حدّث القائمة."
            if account.get("_slot_acquired"):
                return False, "بدأ الحل بالفعل."
            account["_force_start"] = True
        _concurrency_lock.notify_all()
    return True, "بدأ الحل فورًا؛ العمليات الحالية مستمرة."


def _detail_for(job):
    if job["mode"] == "spx":
        return "الثقافة المالية (عربي)" if str(job.get("subject")) == "7" else "Financial Literacy (لغات)"
    if job["mode"] == "game":
        return "لعبة الأسهم (Global Finance Quest)"
    if job["mode"] == "qureo2":
        lang = str(job.get("lang") or "ar").lower()
        return "Qureo JavaScript (عربي) — الخيار الثاني" if lang == "ar" else "Qureo JavaScript (لغات) — الخيار الثاني"
    return " + ".join(job.get("courses") or [])


def _start(
    plan,
    accounts,
    client_id=None,
    owner_key=None,
    owner_name=None,
    owner_email=None,
    owner_user_id=None,
    owner_phone=None,
    force_instant=False,
):
    global _accounts, _local_queue_sequence
    client_id = _normalize_client_id(client_id) or str(uuid.uuid4())
    if _queue_store:
        if owner_user_id:
            try:
                status = _queue_store.subscription_status(owner_user_id, owner_key)
                active = status.get("subscription") or {}
                active_plan = str(active.get("plan_key") or "")
                if active_plan.startswith("vip_") or active.get("vip") is True:
                    force_instant = True
            except (SubscriptionError, QueueStoreError):
                pass
        added, _, operation_id = _queue_store.enqueue(
            plan,
            accounts,
            MAX_ACCOUNTS,
            client_id,
            owner_key,
            owner_name,
            owner_email,
            owner_user_id=owner_user_id,
        )
        if added == 0:
            return False, "هذه العمليات موجودة بالفعل في طابور الانتظار أو قيد التشغيل."
        if (force_instant or _get_instant_mode()) and operation_id:
            claim_jobs = getattr(_queue_store, "claim_jobs_for_operation", None)
            jobs = claim_jobs(operation_id) if claim_jobs else []
            for job in jobs:
                worker = threading.Thread(
                    target=_run_persisted_job,
                    args=(job, None),
                    name="quizora-instant-" + job["id"],
                    daemon=True,
                )
                worker.start()
            if jobs:
                return True, "تم بدء %d عملية فورًا بدون انتظار الدور." % len(jobs)
        return True, "تم تسجيل %d عملية في طابور الانتظار؛ التنفيذ متسلسل." % added

    pruned = _prune_dead_accounts()

    with _lock:
        _accounts[:] = [
            a for a in _accounts
            if (
                a.get("_owner_key") != owner_key
                or a.get("_client_id") != client_id
                or a["running"]
            )
        ]

    total_new = len(accounts) * len(plan)
    running = _running_count()
    if running + total_new > MAX_ACCOUNTS:
        return False, "الحد الأقصى للعمليات في الانتظار والتشغيل هو %d (شغال حالياً: %d)." % (MAX_ACCOUNTS, running)

    _stop.clear()
    added = 0
    reconnected = 0
    for code, password in accounts:
        for job in plan:
            # التحقق إن كان نفس الكود لنفس المسار شغال بالفعل حالياً
            with _lock:
                existing_acct = next(
                    (
                        a for a in _accounts
                        if a["code"] == code and a["mode"] == job["mode"] and a["running"]
                    ),
                    None
                )
            if existing_acct:
                with _lock:
                    existing_acct["_client_id"] = client_id
                    if owner_key:
                        existing_acct["_owner_key"] = owner_key
                    if owner_phone:
                        existing_acct["_owner_phone"] = owner_phone
                    if owner_name:
                        existing_acct["_owner_name"] = owner_name
                reconnected += 1
                continue

            acct = _new_acct(code, job["mode"], _detail_for(job))
            with _lock:
                _local_queue_sequence += 1
                acct["_client_id"] = client_id
                acct["_owner_key"] = owner_key
                acct["_owner_phone"] = owner_phone or owner_key
                acct["_owner_name"] = owner_name or ""
                acct["_queue_order"] = _local_queue_sequence
                if force_instant or _get_instant_mode():
                    acct["_force_start"] = True
                _accounts.append(acct)
            opts = {
                "subject": job.get("subject"),
                "courses": job.get("courses"),
                "start_new": job.get("start_new", True),
                "lang": job.get("lang"),
                "turbo": bool(job.get("turbo", False)),
                "max_chapters": job.get("max_chapters"),
            }
            th = threading.Thread(
                target=_worker, args=(acct, code, password, job["mode"], opts), daemon=True
            )
            acct["_thread"] = th
            th.start()
            added += 1

    if added == 0 and reconnected > 0:
        return True, "تم العثور على حسابك في الدور بنجاح! جاري فتح شاشة المتابعة المباشرة..."

    if added == 0:
        return False, "هذا الحساب قيد التشغيل بالفعل حالياً في العمليات الجارية!"

    if running > 0:
        return True, "تمت إضافة %d عملية إلى طابور الانتظار؛ التنفيذ متسلسل." % added
    return True, "بدأت العملية على %d كود (%d عملية)." % (len(accounts), added)


def _run_persisted_job(job, worker_connection):
    acct = _new_acct(job["code"], job["mode"], job["detail"])
    acct["id"] = job["id"]
    acct["phase"] = "جاري التشغيل..."
    acct["_queue_job_id"] = job["id"]
    acct["_stop_event"] = threading.Event()
    options = job.get("options") or {}
    watch_stop = threading.Event()

    def monitor_cancellation():
        failures = 0
        while not watch_stop.wait(1):
            try:
                if (
                    worker_connection is not None
                    and not _queue_store.worker_lock_is_held(worker_connection)
                ):
                    acct["_stop_event"].set()
                    _ORIG_STDOUT.write("[queue] فُقد قفل العامل؛ أُرسل طلب إيقاف للمهمة.\n")
                    return
                if _queue_store.is_cancel_requested(job["id"]):
                    acct["_stop_event"].set()
                    return
                failures = 0
            except QueueStoreError as error:
                failures += 1
                if failures == 1:
                    _ORIG_STDOUT.write(
                        "[queue] تعذّر التحقق من طلب الإيقاف: %s\n" % error
                    )
                acct["_stop_event"].set()
                return

    _stop.clear()
    monitor = threading.Thread(target=monitor_cancellation, daemon=True)
    monitor.start()
    try:
        _worker(
            acct,
            job["code"],
            job["password"],
            job["mode"],
            options,
        )
    except BaseException as error:
        message = str(error) or type(error).__name__
        _ORIG_STDOUT.write("[queue] تعذّرت العملية %s: %s\n" % (job["id"], message))
        if acct["running"]:
            _finalize(acct, False, "خطأ غير متوقع: " + message[:150], "فشل")
    finally:
        watch_stop.set()
        monitor.join(timeout=2)


def _database_worker_loop():
    worker_id = uuid.uuid4().hex
    while not _worker_shutdown.is_set():
        connection = None
        try:
            connection = _queue_store.try_acquire_worker_lock()
            if connection is None:
                _worker_shutdown.wait(2)
                continue
            _queue_store.recover_interrupted_jobs()
            while not _worker_shutdown.is_set():
                if not _queue_store.worker_lock_is_held(connection):
                    break
                job = _queue_store.claim_next(worker_id)
                if job is None:
                    _worker_shutdown.wait(1)
                    continue
                _run_persisted_job(job, connection)
        except QueueStoreError as error:
            _ORIG_STDOUT.write("[queue] خطأ في عامل PostgreSQL: %s\n" % error)
            _worker_shutdown.wait(3)
        except Exception as error:
            _ORIG_STDOUT.write("[queue] خطأ غير متوقع في العامل: %s\n" % error)
            _worker_shutdown.wait(3)
        finally:
            if connection is not None:
                try:
                    _queue_store.release_worker_lock(connection)
                except Exception as error:
                    _ORIG_STDOUT.write("[queue] تعذّر تحرير قفل العامل: %s\n" % error)


# ------------------------------------------------------------------- الخادم
def make_handler():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _json(self, code, obj):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            try:
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self._cors_headers()
                cookie = getattr(self, "_pending_cookie", None)
                if cookie:
                    self.send_header("Set-Cookie", cookie)
                self.end_headers()
                self.wfile.write(body)
            except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, OSError):
                pass

        def _cors_headers(self):
            origin = (self.headers.get("Origin") or "").rstrip("/")
            if origin in CORS_ALLOWED_ORIGINS or origin.endswith(".trycloudflare.com") or origin.endswith(".workers.dev"):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                # تنبيه هام للمطور القادم (Developer Warning - CORS Headers):
                # واجهة index.html (في apiFetch) ترسل هيدر X-User-Phone و Authorization مع كل طلب عند تسجيل الدخول.
                # عدم وجود X-User-Phone هنا كان يسبب فشل CORS Preflight (OPTIONS) للمستخدمين المسجلين على workers.dev
                # وبالتالي فشل /api/health وظهور شاشة "الرابط اتغير يا نجم" رغم أن الموقع مفتوح!
                # لا تحذف أي هيدر مخصص ترسله الواجهة الأمامية من هذه القائمة.
                self.send_header(
                    "Access-Control-Allow-Headers",
                    "Content-Type, ngrok-skip-browser-warning, Authorization, X-User-Phone, x-requested-with",
                )
                self.send_header("Access-Control-Allow-Credentials", "true")
                self.send_header("Access-Control-Allow-Private-Network", "true")
                self.send_header("Access-Control-Max-Age", "600")

        def _cookie(self, name):
            try:
                cookies = SimpleCookie(self.headers.get("Cookie", ""))
                morsel = cookies.get(name)
                return morsel.value if morsel else None
            except Exception:
                return None

        def _set_cookie(self, name, value, max_age):
            secure = COOKIE_SECURE or (
                (self.headers.get("Origin") or "").lower().startswith("https://")
            )
            same_site = "None" if secure else "Lax"
            cookie = (
                "%s=%s; Path=/; Max-Age=%d; HttpOnly; SameSite=%s"
                % (name, value, max_age, same_site)
            )
            if secure:
                cookie += "; Secure"
            self._pending_cookie = cookie

        def _owner_key(self, user=None):
            if self._auth_enabled():
                if user is None:
                    return None
                return hashlib.sha256(
                    ("account:" + str(user["id"])).encode("utf-8")
                ).hexdigest()
            # الوضع المحلي ليس مدعومًا بمصادقة حساب؛ client_id هو الهوية الموثوقة.
            # عدم إنشاء كوكي مالك هنا يمنع اختفاء حالة الخادم عند اختفاء الكوكي عبر ngrok.
            return None
            token = self._cookie("quizora_owner")
            if not token or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
                token = secrets.token_urlsafe(32)
                self._set_cookie("quizora_owner", token, 60 * 60 * 24 * 180)
            return hashlib.sha256(
                ("anonymous:" + token).encode("ascii")
            ).hexdigest()

        def _auth_mutation_allowed(self):
            if not _auth_store or not AUTH_REQUIRED:
                return True
            if self._local_request_allowed():
                return True
            origin = self.headers.get("Origin")
            if origin:
                return origin.rstrip("/") in CORS_ALLOWED_ORIGINS
            return self.headers.get("Sec-Fetch-Site", "").lower() != "cross-site"

        @staticmethod
        def _public_user(user):
            return {
                "id": str(user["id"]),
                "full_name": user["full_name"],
                "email": user["email"],
                "role": user["role"],
            }

        @staticmethod
        def _auth_enabled():
            return bool(
                FIREBASE_PROJECT_ID
                and _auth_store
                and _queue_store
            )

        def _auth_session(self):
            authorization = (self.headers.get("Authorization") or "").strip()
            if authorization.lower().startswith("bearer "):
                session = authorization[7:].strip()
            else:
                session = self._cookie("quizora_session")
            if not _auth_store or not session:
                return None
            user = _auth_store.get_session_user(session)
            if user:
                self._set_cookie("quizora_session", session, SESSION_TTL_SECONDS)
            return user

        def _require_api_user(self):
            if not AUTH_REQUIRED:
                return True, None
            if not self._auth_enabled():
                self._json(503, {
                    "ok": False,
                    "message": AUTH_DISABLED_MESSAGE,
                })
                return False, None
            try:
                user = self._auth_session()
            except AuthStoreError:
                self._json(503, {
                    "ok": False,
                    "message": "تعذّر التحقق من جلسة المستخدم.",
                })
                return False, None
            if not user:
                self._json(401, {
                    "ok": False,
                    "message": "سجّل الدخول بحساب Google للمتابعة.",
                })
                return False, None
            return True, user

        def _require_subscription_user(self):
            # 1. محاولة الجلسة عبر Supabase إن وُجدت
            if self._auth_enabled():
                try:
                    user = self._auth_session()
                    if user:
                        return True, user
                except Exception:
                    pass

            # 2. محاولة التعرف على مستخدم الهاتف من الكوكيز أو الترويسات
            phone_user = None
            u_phone = ""
            raw_cookie = self._cookie("quizora_user_backup")
            if raw_cookie:
                try:
                    u_b = json.loads(unquote(raw_cookie))
                    if isinstance(u_b, dict):
                        u_phone = str(u_b.get("phone") or u_b.get("id") or "").strip()
                except Exception:
                    pass

            if not u_phone:
                sess_tok = self._cookie("quizora_session")
                if sess_tok:
                    for u_entry in _load_auth_users().values():
                        if u_entry.get("token") == sess_tok:
                            u_phone = u_entry.get("phone") or ""
                            break

            if not u_phone:
                auth_hdr = (self.headers.get("Authorization") or "").strip()
                if auth_hdr.lower().startswith("bearer "):
                    tok = auth_hdr[7:].strip()
                    for u_entry in _load_auth_users().values():
                        if u_entry.get("token") == tok:
                            u_phone = u_entry.get("phone") or ""
                            break

            if not u_phone:
                u_phone = (self.headers.get("X-User-Phone") or "").strip()

            if u_phone:
                clean_p = re.sub(r"[^\d+]", "", u_phone)
                digits = re.sub(r"\D", "", clean_p)
                if digits.startswith("20") and len(digits) == 12:
                    digits = digits[2:]
                elif not digits.startswith("0") and len(digits) == 10 and digits[0] == "1":
                    digits = "0" + digits
                users = _load_auth_users()
                target_user = users.get(digits) or users.get(u_phone)
                if target_user:
                    return True, {
                        "id": target_user.get("id") or digits,
                        "phone": target_user.get("phone") or digits,
                        "name": target_user.get("name") or "مستخدم",
                        "unlimited_quota": _has_user_unlimited_gift(target_user),
                    }
                else:
                    return True, {
                        "id": digits or u_phone,
                        "phone": digits or u_phone,
                        "name": "مستخدم",
                        "unlimited_quota": False,
                    }

            self._json(401, {
                "ok": False,
                "message": "سجّل الدخول أولًا لإدارة اشتراكك.",
            })
            return False, None

        def _redirect_to_account(self, return_to):
            location = "/login.html"
            self.send_response(302)
            self.send_header("Location", location)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _require_page_user(self, return_to):
            if not self._auth_enabled():
                self._redirect_to_account(return_to)
                return False
            try:
                user = self._auth_session()
            except AuthStoreError:
                self._json(503, {"ok": False, "message": "تعذّر التحقق من جلسة المستخدم."})
                return False
            if not user:
                self._redirect_to_account(return_to)
                return False
            return True

        def _firebase_login(self):
            if not self._auth_mutation_allowed():
                self._json(403, {"ok": False, "message": "مصدر الطلب غير مسموح."})
                return
            if not self._auth_enabled():
                self._json(503, {"ok": False, "message": AUTH_DISABLED_MESSAGE})
                return
            try:
                data = self._read_json()
                if not isinstance(data, dict):
                    raise ValueError("invalid body")
                credential = data.get("id_token")
                if (
                    not isinstance(credential, str)
                    or not 100 <= len(credential) <= 16384
                ):
                    raise ValueError("تعذّر قراءة استجابة Google؛ حاول مجددًا.")
                identity = verify_firebase_credential(
                    credential, FIREBASE_PROJECT_ID
                )
            except (ValueError, TypeError, json.JSONDecodeError) as error:
                self._json(400, {
                    "ok": False,
                    "message": str(error) or "تعذّر التحقق من حساب Google.",
                })
                return
            try:
                if not _auth_store.allow_login(
                    identity["firebase_uid"], self._client_ip()
                ):
                    self._json(429, {
                        "ok": False,
                        "message": "محاولات تسجيل الدخول كثيرة؛ حاول لاحقًا.",
                    })
                    return
                user = _auth_store.find_firebase_user(identity)
                if not user:
                    self._json(404, {
                        "ok": False,
                        "message": "لا يوجد حساب لهذا البريد. أنشئ حسابًا أولًا.",
                    })
                    return
                token = _auth_store.create_session(user["id"])
            except AccountBlockedError as error:
                self._json(403, {"ok": False, "message": str(error)})
                return
            except AuthStoreError as error:
                self._json(503, {
                    "ok": False,
                    "message": str(error) or "تعذّر تسجيل الدخول بحساب Google.",
                })
                return
            self._set_cookie("quizora_session", token, SESSION_TTL_SECONDS)
            self._json(200, {
                "ok": True,
                "user": self._public_user(user),
                "session_token": token,
            })

        def _firebase_register(self):
            if not self._auth_mutation_allowed():
                self._json(403, {"ok": False, "message": "مصدر الطلب غير مسموح."})
                return
            if not self._auth_enabled():
                self._json(503, {"ok": False, "message": AUTH_DISABLED_MESSAGE})
                return
            try:
                data = self._read_json()
                if not isinstance(data, dict):
                    raise ValueError("invalid body")
                credential = data.get("id_token")
                full_name = data.get("full_name")
                password = data.get("password")
                confirmation = data.get("password_confirmation")
                if (
                    not isinstance(credential, str)
                    or not 100 <= len(credential) <= 16384
                    or not isinstance(full_name, str)
                    or not full_name.strip()
                    or len(full_name.strip()) > 120
                    or not isinstance(password, str)
                    or password != confirmation
                ):
                    raise ValueError("بيانات إنشاء الحساب غير مكتملة أو غير متطابقة.")
                identity = verify_firebase_credential(
                    credential, FIREBASE_PROJECT_ID
                )
            except (ValueError, TypeError, json.JSONDecodeError) as error:
                self._json(400, {
                    "ok": False,
                    "message": str(error) or "تعذّر إنشاء الحساب.",
                })
                return
            try:
                if not _auth_store.allow_login(
                    identity["firebase_uid"], self._client_ip()
                ):
                    self._json(429, {
                        "ok": False,
                        "message": "محاولات إنشاء الحساب كثيرة؛ حاول لاحقًا.",
                    })
                    return
                password_hash = hash_password(password)
                user = _auth_store.create_firebase_user(
                    identity,
                    full_name.strip(),
                    password_hash,
                )
                token = _auth_store.create_session(user["id"])
            except ValueError as error:
                self._json(400, {"ok": False, "message": str(error)})
                return
            except AccountExistsError as error:
                self._json(409, {"ok": False, "message": str(error)})
                return
            except AuthStoreError as error:
                self._json(503, {
                    "ok": False,
                    "message": str(error) or "تعذّر إنشاء الحساب.",
                })
                return
            self._set_cookie("quizora_session", token, SESSION_TTL_SECONDS)
            self._json(201, {
                "ok": True,
                "user": self._public_user(user),
                "session_token": token,
            })

        def _password_login(self):
            if not self._auth_mutation_allowed():
                self._json(403, {"ok": False, "message": "مصدر الطلب غير مسموح."})
                return
            if not self._auth_enabled():
                self._json(503, {"ok": False, "message": AUTH_DISABLED_MESSAGE})
                return
            try:
                data = self._read_json()
                if not isinstance(data, dict):
                    raise ValueError("invalid body")
                email = data.get("email")
                password = data.get("password")
                if (
                    not isinstance(email, str)
                    or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email)
                    or len(email) > 254
                    or not isinstance(password, str)
                    or len(password) > 128
                ):
                    raise ValueError("أدخل بريدًا إلكترونيًا وكلمة مرور صالحين.")
                email = email.strip().lower()
            except (ValueError, TypeError, json.JSONDecodeError) as error:
                self._json(400, {
                    "ok": False,
                    "message": str(error) or "بيانات الدخول غير صالحة.",
                })
                return
            try:
                if not _auth_store.allow_password_login(email, self._client_ip()):
                    self._json(429, {
                        "ok": False,
                        "message": "محاولات تسجيل الدخول كثيرة؛ حاول لاحقًا.",
                    })
                    return
                user = _auth_store.authenticate_password(email, password)
                if not user:
                    self._json(401, {
                        "ok": False,
                        "message": (
                            "بيانات الدخول غير صحيحة. إذا أنشأت حسابك باستخدام "
                            "Google، سجّل الدخول بزر Google."
                        ),
                    })
                    return
                token = _auth_store.create_session(user["id"])
            except AccountBlockedError as error:
                self._json(403, {"ok": False, "message": str(error)})
                return
            except AuthStoreError as error:
                self._json(503, {
                    "ok": False,
                    "message": str(error) or "تعذّر تسجيل الدخول.",
                })
                return
            self._set_cookie("quizora_session", token, SESSION_TTL_SECONDS)
            self._json(200, {
                "ok": True,
                "user": self._public_user(user),
                "session_token": token,
            })

        def _client_register(self):
            try:
                data = self._read_json()
                if not isinstance(data, dict):
                    raise ValueError("بيانات غير صالحة.")
                name = str(data.get("name") or "").strip()
                phone = str(data.get("phone") or "").strip()
                password = str(data.get("password") or "")

                if not name or len(name) < 2:
                    self._json(400, {"ok": False, "message": "يرجى كتابة الاسم بشكل صحيح (حرفين على الأقل)."})
                    return
                clean_phone = re.sub(r"[^\d+]", "", phone)
                digits = re.sub(r"\D", "", clean_phone)
                if digits.startswith("20") and len(digits) == 12:
                    digits = digits[2:]
                elif not digits.startswith("0") and len(digits) == 10 and digits[0] == "1":
                    digits = "0" + digits

                if not re.fullmatch(r"^01[0125]\d{8}$", digits):
                    self._json(400, {
                        "ok": False,
                        "message": "يجب إدخال رقم هاتف مصري صحيح يبدأ بـ 01 (مثل: 010 أو 011 أو 012 أو 015 ومكون من 11 رقماً)."
                    })
                    return
                if len(password) < 4:
                    self._json(400, {"ok": False, "message": "كلمة السر يجب أن تكون 4 أحرف أو أرقام على الأقل."})
                    return

                users = _load_auth_users()
                if digits in users:
                    self._json(409, {"ok": False, "message": "رقم الهاتف هذا مسجل بالفعل! سجل الدخول مباشرة."})
                    return

                user_id = "usr_" + secrets.token_hex(6)
                token = "tok_" + secrets.token_hex(16)
                user_record = {
                    "id": user_id,
                    "name": name,
                    "phone": digits,
                    "password_hash": _hash_user_pw(password),
                    "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "token": token
                }
                users[digits] = user_record
                _save_auth_users(users)
                _save_network_ip_session(self._client_ip(), digits)

                self._set_cookie("quizora_session", token, 365 * 86400 * 10)
                self._json(200, {
                    "ok": True,
                    "message": f"تم إنشاء الحساب بنجاح! مرحباً بك يا {name}.",
                    "user": {
                        "id": user_id,
                        "name": name,
                        "phone": digits,
                    },
                    "token": token
                })
            except Exception as e:
                self._json(500, {"ok": False, "message": "تعذّر إنشاء الحساب: " + str(e)})

        def _client_login(self):
            try:
                data = self._read_json()
                if not isinstance(data, dict):
                    raise ValueError("بيانات غير صالحة.")
                raw_phone = str(data.get("phone") or data.get("identifier") or "").strip()
                password = str(data.get("password") or "")

                clean_phone = re.sub(r"[^\d+]", "", raw_phone)
                digits = re.sub(r"\D", "", clean_phone)
                if digits.startswith("20") and len(digits) == 12:
                    digits = digits[2:]
                elif not digits.startswith("0") and len(digits) == 10 and digits.startswith("1"):
                    digits = "0" + digits

                if not re.fullmatch(r"^01[0125]\d{8}$", digits):
                    self._json(400, {
                        "ok": False,
                        "message": "يجب إدخال رقم هاتف مصري صحيح يبدأ بـ 01 (مثل: 010 أو 011 أو 012 أو 015 ومكون من 11 رقماً)."
                    })
                    return

                if not password:
                    self._json(400, {"ok": False, "message": "يرجى كتابة كلمة السر."})
                    return

                # Rate Limiting: Max 5 failed attempts -> 15 min lockout
                now = time.time()
                with _login_failed_lock:
                    attempt_info = _login_failed_attempts.get(digits)
                    if attempt_info:
                        locked_until = attempt_info.get("locked_until", 0)
                        if locked_until > now:
                            remaining_minutes = max(1, int((locked_until - now + 59) // 60))
                            self._json(429, {
                                "ok": False,
                                "locked": True,
                                "message": f"تم تجاوز الحد الأقصى للمحاولات الفاشلة (5 محاولات). تم إيقاف تسجيل الدخول مؤقتاً لمدة 15 دقيقة. متبقي {remaining_minutes} دقيقة."
                            })
                            return
                        elif locked_until > 0 and locked_until <= now:
                            # Lock expired -> reset count
                            _login_failed_attempts[digits] = {"count": 0, "locked_until": 0}

                users = _load_auth_users()
                user_record = users.get(digits)

                # Check if account is banned
                if user_record and user_record.get("banned"):
                    self._json(403, {
                        "ok": False,
                        "banned": True,
                        "message": "تم حظر هذا الحساب من قبل إدارة المنصة. يرجى التواصل مع الدعم الفني."
                    })
                    return

                # If user doesn't exist OR password doesn't match: register failure & generic error
                login_failed = False
                if not user_record:
                    login_failed = True
                elif not _verify_user_pw(password, user_record.get("password_hash", "")):
                    login_failed = True

                if login_failed:
                    with _login_failed_lock:
                        curr = _login_failed_attempts.get(digits, {"count": 0, "locked_until": 0})
                        curr["count"] = curr.get("count", 0) + 1
                        if curr["count"] >= 5:
                            curr["locked_until"] = now + 15 * 60
                            _login_failed_attempts[digits] = curr
                            self._json(429, {
                                "ok": False,
                                "locked": True,
                                "message": "تم تجاوز الحد الأقصى للمحاولات الفاشلة (5 محاولات). تم إيقاف تسجيل الدخول مؤقتاً لمدة 15 دقيقة لأسباب أمنية."
                            })
                            return
                        else:
                            _login_failed_attempts[digits] = curr
                            remaining_tries = 5 - curr["count"]
                            self._json(401, {
                                "ok": False,
                                "message": f"رقم الهاتف أو كلمة السر غير صحيحة. (متبقي {remaining_tries} محاولات)"
                            })
                            return

                # Login Success -> reset rate limit counter
                with _login_failed_lock:
                    if digits in _login_failed_attempts:
                        del _login_failed_attempts[digits]

                token = user_record.get("token") or ("tok_" + secrets.token_hex(16))
                user_record["token"] = token
                user_record["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                users[digits] = user_record
                _save_auth_users(users)
                _save_network_ip_session(self._client_ip(), digits)

                self._set_cookie("quizora_session", token, 365 * 86400 * 10)
                self._json(200, {
                    "ok": True,
                    "message": f"تم تسجيل الدخول بنجاح! أهلاً بك يا {user_record['name']}.",
                    "user": {
                        "id": user_record["id"],
                        "name": user_record["name"],
                        "phone": digits,
                    },
                    "token": token
                })
            except Exception as e:
                self._json(500, {"ok": False, "message": "تعذّر تسجيل الدخول: " + str(e)})

        def _client_update_profile(self):
            try:
                data = self._read_json()
                if not isinstance(data, dict):
                    raise ValueError("بيانات غير صالحة.")
                phone = str(data.get("phone") or "").strip()
                new_name = str(data.get("name") or "").strip()

                digits = re.sub(r"\D", "", phone)
                if not digits or not new_name or len(new_name) < 2:
                    self._json(400, {"ok": False, "message": "الاسم الجديد غير صالح (يجب أن يكون حرفين على الأقل)."})
                    return

                users = _load_auth_users()
                user_record = users.get(digits)
                if not user_record:
                    user_record = {
                        "id": "usr_" + secrets.token_hex(6),
                        "name": new_name,
                        "phone": digits,
                        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                    }
                else:
                    user_record["name"] = new_name
                    user_record["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

                users[digits] = user_record
                _save_auth_users(users)

                self._json(200, {
                    "ok": True,
                    "message": "تم تحديث الاسم بنجاح.",
                    "user": {
                        "id": user_record["id"],
                        "name": new_name,
                        "phone": digits,
                    }
                })
            except Exception as e:
                self._json(500, {"ok": False, "message": "تعذّر تحديث الملف الشخصي: " + str(e)})


        def _file(self, name, ctype, status=200):
            try:
                with open(os.path.join(APP_DIR, name), "rb") as f:
                    data = f.read()
            except Exception:
                return False
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            basename = os.path.basename(name)
            if status != 200:
                self.send_header("Cache-Control", "no-store")
                self.send_header("Retry-After", "300")
            elif basename == "sw.js":
                self.send_header("Cache-Control", "no-store")
                self.send_header("Service-Worker-Allowed", "/")
            elif basename == "progress.html":
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Content-Type-Options", "nosniff")
            elif basename in (
                "index.html",
                "admin.html",
                "manifest.json",
                "config.js",
            ):
                self.send_header("Cache-Control", "no-cache")
            cookie = getattr(self, "_pending_cookie", None)
            if cookie:
                self.send_header("Set-Cookie", cookie)
            self.end_headers()
            self.wfile.write(data)
            return True

        def _client_ip(self):
            remote_ip = self.client_address[0]
            forwarded = (
                self.headers.get("CF-Connecting-IP")
                or self.headers.get("X-Real-IP")
                or self.headers.get("X-Forwarded-For")
                or ""
            ).strip()
            if forwarded:
                first_ip = forwarded.split(",")[0].strip()
                try:
                    return str(ipaddress.ip_address(first_ip))
                except ValueError:
                    pass
            return remote_ip

        def _local_request_allowed(self):
            try:
                client_ip = self.client_address[0]
                if client_ip in ("127.0.0.1", "::1", "localhost"):
                    forwarded_ip = (
                        self.headers.get("CF-Connecting-IP")
                        or self.headers.get("X-Forwarded-For")
                        or ""
                    ).strip()
                    if forwarded_ip:
                        first_ip = forwarded_ip.split(",")[0].strip()
                        if first_ip in ("127.0.0.1", "::1", "localhost") or first_ip.startswith("127."):
                            return True
                        try:
                            ip_obj = ipaddress.ip_address(first_ip)
                            if ip_obj.is_loopback or ip_obj.is_private:
                                return True
                        except Exception:
                            pass
                        origin = (self.headers.get("Origin") or "").lower()
                        if "127.0.0.1" in origin or "localhost" in origin:
                            return True
                        referer = (self.headers.get("Referer") or "").lower()
                        if "127.0.0.1" in referer or "localhost" in referer:
                            return True
                        return False
                    return True
                if ipaddress.ip_address(client_ip).is_loopback:
                    return True
                origin = (self.headers.get("Origin") or "").lower()
                if "127.0.0.1" in origin or "localhost" in origin:
                    return True
                referer = (self.headers.get("Referer") or "").lower()
                if "127.0.0.1" in referer or "localhost" in referer:
                    return True
                return False
            except Exception:
                return True

        def _admin_request_allowed(self):
            if not _auth_store or not AUTH_REQUIRED:
                return self._local_request_allowed()
            if self._local_request_allowed():
                return True
            try:
                user = self._auth_session()
            except AuthStoreError:
                return False
            return bool(user and user.get("role") == "admin")

        def _maintenance_gate(self):
            # على الخادم المحلي أو إذا كان الطلب محليًا، لا يتم قفل الموقع أبدًا أمام الأدمن
            if self._local_request_allowed():
                return False

            try:
                enabled = _get_site_enabled_cached()
                if enabled:
                    return False
            except Exception:
                return False
            path = urlsplit(self.path).path
            if path in (
                "/api/health",
                "/api/admin/site-status",
                "/api/admin/start-web",
                "/api/auth/me",
                "/api/auth/register",
                "/api/auth/login",
                "/api/auth/update-profile",
                "/api/auth/status",
                "/api/auth/password/login",
                "/api/auth/firebase/login",
                "/account",
                "/account.html",
                "/admin",
                "/admin.html",
                "/maintenance.html",
                "/config.js",
                "/manifest.json",
                "/sw.js",
            ):
                return False
            if path.startswith("/assets/"):
                return False
            if path.startswith("/api/admin/") and self._admin_request_allowed():
                return False
            if path.startswith("/api/"):
                self._json(503, {
                    "ok": False,
                    "maintenance": True,
                    "message": "الموقع متوقف مؤقتًا للصيانة. حاول مرة أخرى لاحقًا.",
                })
            elif not self._file(
                "public/maintenance.html",
                "text/html; charset=utf-8",
                status=503,
            ):
                self._json(503, {
                    "ok": False,
                    "maintenance": True,
                    "message": "الموقع متوقف مؤقتًا للصيانة. حاول مرة أخرى لاحقًا.",
                })
            return True

        def _admin_users_payload(self, query_string):
            query = parse_qs(query_string, keep_blank_values=True)
            search = query.get("q", [""])[0].strip().lower()
            status = query.get("status", ["all"])[0]
            try:
                limit = int(query.get("limit", ["50"])[0])
                offset = int(query.get("offset", ["0"])[0])
            except ValueError:
                self._json(400, {"ok": False, "error": "خيارات عرض المستخدمين غير صالحة."})
                return
            if status not in ("all", "active", "blocked") or not 1 <= limit <= 100 or offset < 0:
                self._json(400, {"ok": False, "error": "خيارات البحث أو التصفية غير صالحة."})
                return

            all_users = _load_auth_users()
            all_codes = _load_subscription_codes()
            codes_by_phone = {}
            for c_item in all_codes:
                if c_item.get("status") == "redeemed":
                    r_by = _normalize_quota_phone(c_item.get("redeemed_by") or "")
                    if r_by:
                        codes_by_phone.setdefault(r_by, []).append({
                            "code": str(c_item.get("code") or ""),
                            "plan_key": str(c_item.get("plan_key") or ""),
                            "plan_name": str(c_item.get("plan_name") or c_item.get("plan_key") or "باقة"),
                            "solves": int(c_item.get("solves") or c_item.get("solves_allowed") or LOCAL_SUBSCRIPTION_PLANS.get(str(c_item.get("plan_key") or ""), {}).get("solves", 1)),
                            "redeemed_at": str(c_item.get("redeemed_at") or ""),
                        })
            for ph_k in codes_by_phone:
                codes_by_phone[ph_k].sort(key=lambda x: x.get("redeemed_at", ""), reverse=True)

            user_list = []
            total_active = 0
            total_blocked = 0

            for phone, u in all_users.items():
                is_banned = bool(u.get("banned", False))
                if is_banned:
                    total_blocked += 1
                else:
                    total_active += 1

                is_unlim = _get_unlimited_mode() or _has_user_unlimited_gift(u)
                has_sub = False
                if u.get("subscription_active") and u.get("subscription_status") != "cancelled":
                    if int(u.get("subscription_remaining", 0)) > 0:
                        has_sub = True

                success_quota = _get_success_solve(phone, u)
                last_solve = success_quota["last_successful_solve_at"] if success_quota else None
                can_solve = True
                rem_sec = 0
                free_trial_used = False
                free_trial_rem_sec = 0
                if last_solve and isinstance(last_solve, (int, float)):
                    elapsed = time.time() - last_solve
                    if elapsed < 86400:
                        free_trial_used = True
                        free_trial_rem_sec = int(86400 - elapsed)
                        if not is_unlim and not has_sub:
                            can_solve = False
                            rem_sec = free_trial_rem_sec

                norm_phone = _normalize_quota_phone(phone)
                active_sub_info = None
                if has_sub:
                    active_sub_info = {
                        "plan_key": str(u.get("subscription_plan") or ""),
                        "plan_name": str(u.get("subscription_plan_name") or u.get("subscription_plan") or "باقة سارية"),
                        "solves_allowed": int(u.get("subscription_solves", 0)),
                        "solves_remaining": int(u.get("subscription_remaining", 0)),
                        "solves_used": int(u.get("subscription_used", 0)),
                        "status": str(u.get("subscription_status") or "active"),
                    }

                item = {
                    "id": u.get("id") or ("usr_" + phone),
                    "phone": phone,
                    "full_name": u.get("name") or "مستخدم",
                    "email": phone,  # display phone in standard table
                    "role": u.get("role") or "user",
                    "is_blocked": is_banned,
                    "created_at": u.get("created_at") or "",
                    "updated_at": u.get("updated_at") or "",
                    "last_successful_solve_at": last_solve,
                    "last_successful_solve_iso": success_quota["last_successful_solve_iso"] if success_quota else "",
                    "last_successful_solve_mode": success_quota["last_successful_solve_mode"] if success_quota else "",
                    "last_successful_solve_detail": success_quota["last_successful_solve_detail"] if success_quota else "",
                    "solves_count": int(u.get("solves_count", 0)),
                    "free_trial_used": free_trial_used,
                    "free_trial_remaining_seconds": free_trial_rem_sec,
                    "has_active_subscription": has_sub,
                    "active_subscription": active_sub_info,
                    "subscription_history": codes_by_phone.get(norm_phone, []),
                    "unlimited_quota": _has_user_unlimited_gift(u),
                    "is_unlimited": is_unlim,
                    "can_solve": can_solve,
                    "remaining_seconds": rem_sec,
                }
                user_list.append(item)

            # Sort by created_at desc
            user_list.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)

            # Apply filters
            filtered = []
            for u in user_list:
                if status == "active" and u["is_blocked"]:
                    continue
                if status == "blocked" and not u["is_blocked"]:
                    continue
                if search:
                    s_phone = u["phone"].lower()
                    s_name = u["full_name"].lower()
                    if search not in s_phone and search not in s_name:
                        continue
                filtered.append(u)

            total_filtered = len(filtered)
            paginated = filtered[offset:offset + limit]

            self._json(200, {
                "ok": True,
                "total_users": len(user_list),
                "active_users": total_active,
                "blocked_users": total_blocked,
                "total": total_filtered,
                "offset": offset,
                "limit": limit,
                "users": paginated,
            })

        def _admin_user_action(self):
            if not self._admin_request_allowed():
                self._json(403, {
                    "ok": False,
                    "message": "تتطلب إدارة المستخدمين صلاحية مدير.",
                })
                return
            try:
                data = self._read_json()
                if not isinstance(data, dict):
                    raise ValueError
                target_id = str(data.get("id") or "").strip()
                action = str(data.get("action") or "").strip()
                if action not in ("block", "unblock", "delete", "reset_quota", "toggle_unlimited"):
                    raise ValueError
                if not target_id:
                    raise ValueError
            except (ValueError, TypeError, json.JSONDecodeError):
                self._json(400, {"ok": False, "message": "بيانات إجراء المستخدم غير صالحة."})
                return

            users = _load_auth_users()
            found_key = None
            for phone, u in users.items():
                if u.get("id") == target_id or phone == target_id:
                    found_key = phone
                    break

            if not found_key:
                self._json(404, {"ok": False, "message": "لم يتم العثور على حساب هذا المستخدم."})
                return

            user_record = users[found_key]
            user_phone = found_key
            user_name = user_record.get("name") or user_phone

            if action == "reset_quota":
                _clear_success_quota(user_phone)
                user_record["last_successful_solve_at"] = None
                user_record["last_successful_solve_iso"] = None
                user_record["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                users[found_key] = user_record
                _save_auth_users(users)
                self._json(200, {
                    "ok": True,
                    "message": f"تمت إعادة تعيين محاولة الحل للمستخدم ({user_name} - {user_phone}) بنجاح. يمكنه الحل الآن فوراً."
                })
                return

            elif action == "toggle_unlimited":
                cur_val = _has_user_unlimited_gift(user_record)
                new_val = not cur_val
                if new_val:
                    valid, message = _check_unlimited_confirmation(
                        data.get("confirmation_password")
                    )
                    if not valid:
                        status = 503 if not os.environ.get("QUIZORA_UNLIMITED_CONFIRM_PASSWORD") else 403
                        self._json(status, {"ok": False, "message": message})
                        return
                user_record["unlimited_gift"] = new_val
                user_record["unlimited_quota"] = new_val
                user_record["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                users[found_key] = user_record
                _save_auth_users(users)
                msg_txt = "تم تفعيل ميزة الحل بلا حدود لهذا المستخدم (هدية خاصة) 🎁" if new_val else "تم إلغاء ميزة الحل بلا حدود المخصصة لهذا المستخدم وتطبيق قيد الـ 24 ساعة."
                self._json(200, {
                    "ok": True,
                    "unlimited_quota": new_val,
                    "message": f"{msg_txt} ({user_name} - {user_phone})"
                })
                return

            elif action == "delete":
                del users[found_key]
                _save_auth_users(users)
                # clear rate limiting if any
                with _login_failed_lock:
                    if found_key in _login_failed_attempts:
                        del _login_failed_attempts[found_key]
                self._json(200, {
                    "ok": True,
                    "message": f"تم حذف حساب المستخدم ({user_name} - {user_phone}) نهائياً بنجاح."
                })
                return

            elif action == "block":
                user_record["banned"] = True
                user_record["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                users[found_key] = user_record
                _save_auth_users(users)
                self._json(200, {
                    "ok": True,
                    "message": f"تم حظر حساب المستخدم ({user_name} - {user_phone}) بنجاح. لن يتمكن من استخدام الموقع."
                })
                return

            elif action == "unblock":
                user_record["banned"] = False
                user_record["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                users[found_key] = user_record
                _save_auth_users(users)
                # clear rate limiting on unblock
                with _login_failed_lock:
                    if found_key in _login_failed_attempts:
                        del _login_failed_attempts[found_key]
                self._json(200, {
                    "ok": True,
                    "message": f"تم فك حظر حساب المستخدم ({user_name} - {user_phone}) بنجاح."
                })
                return

        def _admin_subscription_codes(self, query_string):
            if not self._admin_request_allowed():
                self._json(403, {
                    "ok": False,
                    "error": "تتطلب إدارة الأكواد صلاحية مدير.",
                })
                return
            query = parse_qs(query_string, keep_blank_values=True)
            try:
                limit = int(query.get("limit", ["100"])[0])
            except ValueError:
                limit = 100
            limit = max(1, min(limit, 200))

            codes = []
            if _queue_store:
                try:
                    codes = _queue_store.list_subscription_codes(limit)
                except Exception:
                    codes = []
            if not codes:
                codes = _load_subscription_codes()
            codes = codes[:limit]
            self._json(200, {"ok": True, "codes": codes})

        def _admin_create_subscription_code(self):
            if not self._admin_request_allowed():
                self._json(403, {
                    "ok": False,
                    "message": "تتطلب إدارة الأكواد صلاحية مدير.",
                })
                return
            try:
                data = self._read_json()
                if not isinstance(data, dict):
                    raise ValueError
                plan_key = str(data.get("plan_key") or "").strip()
                if not plan_key:
                    raise ValueError
            except (ValueError, TypeError, json.JSONDecodeError):
                self._json(400, {"ok": False, "message": "بيانات إنشاء الكود غير صالحة."})
                return

            plan = LOCAL_SUBSCRIPTION_PLANS.get(plan_key, {
                "key": plan_key,
                "name": plan_key,
                "price_egp": 0,
                "solves": 1,
                "vip": "vip" in plan_key.lower()
            })

            # توليد كود اشتراك مميز ومقروء
            import secrets
            rand_part = secrets.token_hex(4).upper()
            code = f"QZ-{rand_part[:4]}-{rand_part[4:]}"
            now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

            created = {
                "id": "sub_" + secrets.token_hex(6),
                "code": code,
                "plan_key": plan_key,
                "plan_name": plan.get("name", plan_key),
                "price_egp": plan.get("price_egp", 0),
                "solves": plan.get("solves", 1),
                "solves_allowed": plan.get("solves", 1),
                "vip": plan.get("vip", False),
                "status": "active",
                "created_at": now_iso,
                "redeemed_at": None,
                "redeemed_by": None,
            }

            local_codes = _load_subscription_codes()
            local_codes.insert(0, created)
            _save_subscription_codes(local_codes)

            if _queue_store:
                try:
                    admin_id = None
                    admin = self._auth_session()
                    if admin:
                        admin_id = admin.get("id")
                    db_created = _queue_store.create_subscription_code(plan_key, admin_id)
                    if isinstance(db_created, dict) and db_created.get("code"):
                        created["code"] = db_created["code"]
                except Exception:
                    pass

            self._json(201, {"ok": True, **created})

        def _admin_delete_subscription_code(self):
            if not self._admin_request_allowed():
                self._json(403, {"ok": False, "message": "تتطلب إدارة الأكواد صلاحية مدير."})
                return
            try:
                data = self._read_json()
                code_to_del = str(data.get("code") or "").strip().upper()
                if not code_to_del:
                    raise ValueError
            except Exception:
                self._json(400, {"ok": False, "message": "كود غير صالح."})
                return

            local_codes = _load_subscription_codes()
            filtered = [c for c in local_codes if str(c.get("code", "")).strip().upper() != code_to_del]
            _save_subscription_codes(filtered)
            self._json(200, {"ok": True, "message": "تم حذف كود الاشتراك بنجاح."})

        def _status_payload(self, client_id=None, owner_key=None):
            if _queue_store:
                return _queue_store.status_payload(
                    STATUS_LOG_LINES, client_id, owner_key
                )
            _reconcile_confirmed_local_successes()
            with _lock:
                all_accounts = list(_accounts)
                accs_for_client = [
                    a for a in all_accounts
                    if (
                        a.get("_owner_key") == owner_key
                        if owner_key
                        else client_id is None or a.get("_client_id") == client_id
                    )
                ]
                accs = []
                for a in accs_for_client:
                    accs.append({
                        "id": a.get("id") or a["code"],
                        "code": a["code"],
                        "mode": a["mode"],
                        "detail": a["detail"],
                        "running": a["running"],
                        "finished": a["finished"],
                        "success": a["success"],
                        "message": a["message"],
                        "phase": a["phase"],
                        "progress": dict(a["progress"]),
                        "lines": list(a["lines"]),
                    })
                queue_metrics = _local_queue_metrics(
                    all_accounts, client_id, owner_key
                )
            return {
                "accounts": accs,
                "running_count": queue_metrics["running_count"],
                "total_count": len(accs),
                "concurrency": _current_concurrency,
                "active_workers": _active_workers,
                "queue_total": queue_metrics["queue_total"],
                "queue_ahead": queue_metrics["queue_ahead"],
                "queue_position": queue_metrics["queue_position"],
                "queue_state": queue_metrics["queue_state"],
                "version": VERSION,
            }

        def do_GET(self):
            parsed_path = urlsplit(self.path)
            if parsed_path.path == "/api/subscription":
                authenticated, user = self._require_subscription_user()
                if not authenticated:
                    return

                # فحص الأكواد المحلية للشحن المسجلة للمستخدم أولاً
                user_ph = user.get("phone") or user.get("id") or ""
                clean_u = re.sub(r"\D", "", user_ph)
                if clean_u.startswith("20") and len(clean_u) == 12:
                    clean_u = clean_u[2:]
                elif not clean_u.startswith("0") and len(clean_u) == 10 and clean_u[0] == "1":
                    clean_u = "0" + clean_u
                u_entry = _load_auth_users().get(clean_u)
                if not u_entry:
                    for val in _load_auth_users().values():
                        if val.get("id") == user_ph or val.get("phone") == clean_u:
                            u_entry = val
                            break
                if u_entry and u_entry.get("subscription_active") and int(u_entry.get("subscription_remaining", 0)) > 0:
                    plan_k = str(u_entry.get("subscription_plan") or "custom")
                    plan_meta = LOCAL_SUBSCRIPTION_PLANS.get(plan_k, {})
                    plan_name = u_entry.get("subscription_plan_name") or plan_meta.get("name", "باقة حلول")
                    rem = int(u_entry.get("subscription_remaining", 1))
                    self._json(200, {
                        "ok": True,
                        "unlimited": _has_user_unlimited_gift(u_entry) or _get_unlimited_mode(),
                        "can_solve": True,
                        "subscription": {
                            "plan_key": plan_k,
                            "plan_name": plan_name,
                            "remaining": rem,
                            "used": int(u_entry.get("subscription_used", 0)),
                            "solves": int(u_entry.get("subscription_solves", rem)),
                            "is_vip": plan_k.startswith("vip_") or bool(plan_meta.get("vip")),
                            "status": "active"
                        }
                    })
                    return
                elif u_entry and u_entry.get("subscription_active") and int(u_entry.get("subscription_remaining", 0)) <= 0:
                    u_entry["subscription_active"] = False
                    u_entry["subscription_status"] = "expired"
                    all_u = _load_auth_users()
                    if clean_u in all_u:
                        all_u[clean_u]["subscription_active"] = False
                        all_u[clean_u]["subscription_status"] = "expired"
                        _save_auth_users(all_u)

                # محاولة الحصول على الاشتراك من Supabase لو مفعل
                if _queue_store:
                    try:
                        owner_k = self._owner_key(user) if hasattr(self, "_owner_key") else user["id"]
                        status = _queue_store.subscription_status(user["id"], owner_k)
                        if status and status.get("subscription"):
                            self._json(200, {"ok": True, **status})
                            return
                    except Exception:
                        pass

                # التحقق إن كان هناك كود مسترد سابقاً في subscription_codes.json
                redeemed_plan = None
                for c in _load_subscription_codes():
                    if c.get("status") == "redeemed" and str(c.get("redeemed_by") or "") in (user_ph, clean_u):
                        redeemed_plan = c
                        break

                # إذا لم يكن مشتركاً في أي باقة وكان وضع المحاولات غير المحدودة (هدية الإدارة) مفعلاً
                is_unlimited = _get_unlimited_mode() or _has_user_unlimited_gift(user)

                success_quota = _get_success_solve(user_ph, user)
                last_s = success_quota["last_successful_solve_at"] if success_quota else None
                can_s = True
                rem_s = 0
                if not is_unlimited and last_s and isinstance(last_s, (int, float)):
                    elap = time.time() - last_s
                    if elap < 86400:
                        can_s = False
                        rem_s = int(86400 - elap)

                if redeemed_plan and u_entry and u_entry.get("subscription_active"):
                    self._json(200, {
                        "ok": True,
                        "unlimited": is_unlimited,
                        "can_solve": True,
                        "subscription": {
                            "plan_key": redeemed_plan.get("plan_key"),
                            "plan_name": redeemed_plan.get("plan_name", "باقة شحن"),
                            "remaining": int(redeemed_plan.get("solves") or redeemed_plan.get("solves_allowed", 1)),
                            "used": 0,
                            "solves": int(redeemed_plan.get("solves") or redeemed_plan.get("solves_allowed", 1)),
                            "status": "active"
                        }
                    })
                    return

                self._json(200, {
                    "ok": True,
                    "unlimited": is_unlimited,
                    "can_solve": can_s if not is_unlimited else True,
                    "remaining_seconds": rem_s if not is_unlimited else 0,
                    "subscription": None,
                    "trial": {"status": "available" if (can_s or is_unlimited) else "exhausted"}
                })
                return
            if (
                parsed_path.path == "/api/admin"
                or parsed_path.path.startswith("/api/admin/")
            ):
                if parsed_path.path in ("/api/admin/site-status", "/api/admin/start-web"):
                    if not self._local_request_allowed() and not self._admin_request_allowed():
                        self._json(403, {
                            "ok": False,
                            "error": "تتطلب الإدارة صلاحية المدير.",
                        })
                        return
                elif not self._admin_request_allowed():
                    self._json(403, {
                        "ok": False,
                        "error": "تتطلب الإدارة صلاحية المدير.",
                    })
                    return
            if parsed_path.path in ("/account", "/account.html"):
                self.send_response(302)
                self.send_header("Location", "/")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if self._maintenance_gate():
                return
            protected_page = {
                "/": "public/index.html",
                "/index.html": "public/index.html",
                "/progress": "public/progress.html",
            }.get(parsed_path.path)
            if AUTH_REQUIRED and protected_page:
                if not os.path.isfile(os.path.join(APP_DIR, protected_page)):
                    self._json(404, {"error": "frontend is hosted separately"})
                    return
                return_to = parsed_path.path
                if parsed_path.query:
                    return_to += "?" + parsed_path.query
                if not self._require_page_user(return_to):
                    return
            if parsed_path.path == "/progress":
                if not self._local_request_allowed():
                    self._json(403, {"ok": False, "error": "صفحة المتابعة متاحة من الجهاز المحلي فقط."})
                    return
                query = parse_qs(parsed_path.query)
                if not _normalize_client_id(query.get("client_id", [None])[0]):
                    self._json(400, {"ok": False, "error": "معرّف جلسة المتابعة غير صالح."})
                    return
                if not self._file("public/progress.html", "text/html; charset=utf-8"):
                    self._json(404, {"error": "resource not found"})
                return
            if parsed_path.path == "/api/admin/queue":
                try:
                    self._json(200, _admin_queue_payload())
                except QueueStoreError:
                    self._json(503, {"ok": False, "error": "تعذّر قراءة طابور الانتظار."})
                return
            if parsed_path.path == "/api/admin/debug-accounts":
                with _lock:
                    data = []
                    for a in _accounts:
                        th = a.get("_thread")
                        data.append({
                            "code": a["code"],
                            "running": a["running"],
                            "finished": a.get("finished"),
                            "success": a.get("success"),
                            "thread_alive": th.is_alive() if th else None,
                            "progress": a.get("progress"),
                            "phase": a.get("phase"),
                        })
                self._json(200, {"ok": True, "accounts": data})
                return
            if parsed_path.path == "/api/admin/users":
                self._admin_users_payload(parsed_path.query)
                return
            if parsed_path.path == "/api/admin/subscription-codes":
                self._admin_subscription_codes(parsed_path.query)
                return
            if parsed_path.path == "/api/admin/runtime-status":
                self._json(200, {
                    "ok": True,
                    "web_running": _web_port_running(),
                    "web_url": "http://127.0.0.1:%d" % WEB_PORT,
                    "backend_running": True,
                })
                return
            if parsed_path.path == "/api/admin/settings":
                self._json(200, {
                    "ok": True,
                    "browser_visible": _get_browser_visible(),
                })
                return
            if parsed_path.path == "/api/admin/instant-mode":
                try:
                    self._json(200, {
                        "ok": True,
                        "enabled": _get_instant_mode(),
                    })
                except QueueStoreError:
                    self._json(503, {
                        "ok": False,
                        "message": "تعذّر قراءة وضع البدء بدون دور.",
                    })
                return
            if parsed_path.path == "/api/admin/concurrency":
                self._json(200, {
                    "ok": True,
                    "concurrency": _current_concurrency,
                    "active_workers": _active_workers,
                    "max_accounts": MAX_ACCOUNTS,
                })
                return
            if parsed_path.path == "/api/admin/unlimited-mode":
                try:
                    enabled = _get_unlimited_mode()
                    self._json(200, {
                        "ok": True,
                        "enabled": enabled,
                        "message": "وضع الحل بلا حدود (هدية الإدارة) " + ("مفعل" if enabled else "معطل"),
                    })
                except Exception:
                    self._json(503, {
                        "ok": False,
                        "message": "تعذّر قراءة إعداد الحل بلا حدود.",
                    })
                return
            if parsed_path.path == "/api/admin/site-status":
                try:
                    self._json(200, {
                        "ok": True,
                        "enabled": _get_site_enabled_cached(),
                    })
                except (QueueStoreError, RuntimeError):
                    self._json(503, {
                        "ok": False,
                        "message": "تعذّر قراءة حالة إتاحة الموقع.",
                    })
                return
            if parsed_path.path in STATIC_ROUTES:
                name, ctype = STATIC_ROUTES[parsed_path.path]
                if not self._file(name, ctype):
                    self._json(404, {"error": "resource not found"})
                return
            if parsed_path.path == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
                return
            if parsed_path.path == "/api/health":
                try:
                    if _queue_store:
                        _queue_store.health()
                    is_local = self._local_request_allowed()
                    site_enabled = True
                    try:
                        site_enabled = _get_site_enabled_cached()
                    except Exception:
                        pass
                    self._json(200, {
                        "ok": True,
                        "version": VERSION,
                        "database": "postgresql" if _queue_store else "local",
                        "maintenance": not site_enabled,
                    })
                except (QueueStoreError, RuntimeError) as error:
                    _ORIG_STDOUT.write("[health] تعذّر التحقق من جاهزية الموقع: %s\n" % error)
                    self._json(503, {"ok": False, "error": str(error)})
                return
            if parsed_path.path == "/api/status":
                authenticated, user = self._require_api_user()
                if not authenticated:
                    return
                query = parse_qs(parsed_path.query)
                raw_client_id = query.get("client_id", [None])[0]
                client_id = _normalize_client_id(raw_client_id)
                if not client_id:
                    self._json(400, {"ok": False, "error": "معرّف الجلسة مطلوب أو غير صالح."})
                    return
                try:
                    self._json(
                        200,
                        self._status_payload(client_id, self._owner_key(user)),
                    )
                except QueueStoreError:
                    self._json(503, {"ok": False, "error": "تعذّر قراءة طابور الانتظار."})
                return
            if parsed_path.path == "/api/auth/status":
                enabled = self._auth_enabled()
                self._json(200, {
                    "ok": True,
                    "enabled": enabled,
                    "required": AUTH_REQUIRED,
                    "message": (
                        "" if enabled
                        else AUTH_DISABLED_MESSAGE if AUTH_REQUIRED
                        else "تسجيل الدخول غير مستخدم في وضع التشغيل المحلي."
                    ),
                })
                return
            if parsed_path.path == "/api/auth/me":
                def _fmt_me_user(u_obj):
                    is_unlim = _get_unlimited_mode() or _has_user_unlimited_gift(u_obj)
                    # التحقق من وجود اشتراك نشط للمستخدم
                    has_sub = False
                    sub_rem = 0
                    if u_obj.get("subscription_active") and u_obj.get("subscription_status") != "cancelled":
                        sub_rem = int(u_obj.get("subscription_remaining", 0))
                        if sub_rem > 0:
                            has_sub = True

                    can_s = True
                    rem_s = 0
                    success_quota = _get_success_solve(u_obj.get("phone"), u_obj)
                    last_s = success_quota["last_successful_solve_at"] if success_quota else None
                    if not is_unlim and not has_sub and last_s and isinstance(last_s, (int, float)):
                        elap = time.time() - last_s
                        if elap < 86400:
                            can_s = False
                            rem_s = int(86400 - elap)
                    return {
                        "id": u_obj["id"],
                        "name": u_obj["name"],
                        "phone": u_obj["phone"],
                        "token": u_obj.get("token") or u_obj.get("id"),
                        "unlimited": is_unlim,
                        "unlimited_quota": _has_user_unlimited_gift(u_obj),
                        "global_unlimited": _get_unlimited_mode(),
                        "has_subscription": has_sub,
                        "subscription_remaining": sub_rem,
                        "can_solve": can_s,
                        "remaining_seconds": rem_s,
                        "last_successful_solve_at": last_s,
                        "last_successful_solve_iso": success_quota["last_successful_solve_iso"] if success_quota else "",
                        "last_successful_solve_mode": success_quota["last_successful_solve_mode"] if success_quota else "",
                        "last_successful_solve_detail": success_quota["last_successful_solve_detail"] if success_quota else "",
                        "solves_count": u_obj.get("solves_count", 0),
                    }

                query = parse_qs(parsed_path.query)
                phone_param = query.get("phone", [None])[0]
                if phone_param:
                    clean_p = re.sub(r"[^\d+]", "", phone_param)
                    digits = re.sub(r"\D", "", clean_p)
                    if digits.startswith("20") and len(digits) == 12:
                        digits = digits[2:]
                    elif not digits.startswith("0") and len(digits) == 10 and digits[0] == "1":
                        digits = "0" + digits
                    users = _load_auth_users()
                    u = users.get(digits)
                    if u:
                        if u.get("banned"):
                            self._json(403, {"ok": False, "banned": True, "message": "تم حظر هذا الحساب من قبل إدارة المنصة."})
                            return
                        _save_network_ip_session(self._client_ip(), u.get("phone"))
                        self._json(200, {"ok": True, "user": _fmt_me_user(u)})
                        return
                auth_header = (self.headers.get("Authorization") or "").strip()
                token = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else self._cookie("quizora_session")
                if token:
                    users = _load_auth_users()
                    for u in users.values():
                        if u.get("token") == token:
                            if u.get("banned"):
                                self._json(403, {"ok": False, "banned": True, "message": "تم حظر هذا الحساب من قبل إدارة المنصة."})
                                return
                            _save_network_ip_session(self._client_ip(), u.get("phone"))
                            self._json(200, {"ok": True, "user": _fmt_me_user(u)})
                            return

                # فحص تسجيل الدخول التلقائي لعنوان الشبكة (Network IP)
                # إذا فتح المستخدم أو أي شخص الموقع من جهاز آخر على نفس شبكة الواي فاي/الراوتر، يتم الدخول لحسابه تلقائياً
                client_ip = self._client_ip()
                net_user = _get_network_ip_user(client_ip)
                if net_user:
                    if net_user.get("banned"):
                        self._json(403, {"ok": False, "banned": True, "message": "تم حظر هذا الحساب من قبل إدارة المنصة."})
                        return
                    net_token = net_user.get("token") or net_user.get("id")
                    if net_token:
                        self._set_cookie("quizora_session", net_token, 365 * 86400 * 10)
                    self._json(200, {
                        "ok": True,
                        "user": _fmt_me_user(net_user),
                        "auto_logged_in_by_network": True,
                        "token": net_token
                    })
                    return
                if not self._auth_enabled():
                    self._json(200, {
                        "ok": False,
                        "user": None,
                        "message": "لا توجد جلسة نشطة."
                    })
                    return
                try:
                    user = self._auth_session()
                except AuthStoreError:
                    self._json(503, {"ok": False, "message": "تعذّر قراءة الجلسة."})
                    return
                self._json(
                    200,
                    {"ok": True, "user": self._public_user(user) if user else None},
                )
                return
            if self.path == "/api/game_results":
                self._json(403, {"ok": False, "error": "هذه البيانات غير متاحة عبر الخدمة العامة."})
                return
            self._json(404, {"error": "not found"})

        def do_OPTIONS(self):
            self.send_response(204)
            self._cors_headers()
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _read_json(self):
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length < 0 or length > MAX_JSON_BODY_BYTES:
                self.close_connection = True
                raise ValueError("حجم الطلب أكبر من الحد المسموح.")
            return json.loads(self.rfile.read(length).decode("utf-8") or "{}")

        def do_POST(self):
            global _local_solved_events, _local_solved_count
            route = urlsplit(self.path).path
            if route == "/api/subscription/verify":
                try:
                    data = self._read_json()
                    code = str(data.get("code") or "").strip()
                    if not code:
                        self._json(400, {"ok": False, "message": "أدخل كود الاشتراك."})
                        return
                    if _queue_store:
                        try:
                            verified = _queue_store.verify_subscription_code(code)
                            self._json(200, verified)
                            return
                        except Exception:
                            pass
                    # التحقق المحلي من الأكواد
                    clean_c = code.upper().strip()
                    for item in _load_subscription_codes():
                        if str(item.get("code", "")).upper().strip() == clean_c:
                            if item.get("status") == "redeemed":
                                self._json(400, {"ok": False, "message": "كود الاشتراك هذا مستخدم بالفعل."})
                                return
                            self._json(200, {
                                "ok": True,
                                "code": item["code"],
                                "plan_key": item["plan_key"],
                                "plan_name": item.get("plan_name", ""),
                                "status": "active",
                            })
                            return
                    self._json(404, {"ok": False, "message": "كود الاشتراك غير صالح أو غير موجود."})
                except Exception as error:
                    self._json(500, {"ok": False, "message": f"تعذر التحقق من كود الاشتراك: {error}"})
                return
            if route == "/api/subscription/redeem":
                try:
                    data = self._read_json()
                    plan_key = str(data.get("plan_key") or "").strip()
                    code = str(data.get("code") or "").strip()
                    if not plan_key or not code:
                        self._json(400, {"ok": False, "message": "اختر الباقة وأدخل الكود."})
                        return

                    # استخراج مستخدم الجلسة من الهيدرز أو الكوكيز أو الطلب (متوافق مع workers.dev و localhost)
                    u_phone = str(data.get("user_phone") or "").strip()
                    if not u_phone:
                        u_phone = str(self.headers.get("X-User-Phone") or "").strip()
                    if not u_phone and self._cookie("quizora_user_backup"):
                        try:
                            u_b = json.loads(unquote(self._cookie("quizora_user_backup")))
                            if isinstance(u_b, dict):
                                u_phone = str(u_b.get("phone") or "").strip()
                        except Exception:
                            pass
                    if not u_phone and self._cookie("quizora_session"):
                        sess_tok = self._cookie("quizora_session")
                        for u_entry in _load_auth_users().values():
                            if u_entry.get("token") == sess_tok:
                                u_phone = str(u_entry.get("phone") or "").strip()
                                break
                    if not u_phone and self.headers.get("Authorization"):
                        auth_h = self.headers.get("Authorization", "").strip()
                        token = auth_h[7:].strip() if auth_h.lower().startswith("bearer ") else ""
                        if token:
                            for u_entry in _load_auth_users().values():
                                if u_entry.get("token") == token:
                                    u_phone = str(u_entry.get("phone") or "").strip()
                                    break
                    if not u_phone:
                        self._json(401, {"ok": False, "message": "يجب تسجيل الدخول بحسابك أولاً لتفعيل كود الاشتراك."})
                        return

                    # محاولة استرداد في Supabase لو متوفر
                    if _queue_store:
                        try:
                            user = self._auth_session()
                            if user:
                                status = _queue_store.redeem_subscription_code(
                                    user["id"], self._owner_key(user), plan_key, code
                                )
                                self._json(200, {"ok": True, **status})
                                return
                        except Exception:
                            pass

                    # الاسترداد المحلي
                    clean_c = code.upper().strip()
                    codes = _load_subscription_codes()
                    found_item = None
                    for item in codes:
                        if str(item.get("code", "")).upper().strip() == clean_c:
                            found_item = item
                            break
                    if not found_item:
                        self._json(404, {"ok": False, "message": "كود الاشتراك غير صالح أو غير موجود."})
                        return
                    if found_item.get("status") == "redeemed":
                        self._json(400, {"ok": False, "message": "هذا الكود تم استخدامه من قبل."})
                        return

                    # فحص مطابقة الباقة: الكود لا يعمل إلا على الباقة التي أُنشئ لها
                    code_plan = str(found_item.get("plan_key", "")).strip().lower()
                    req_plan = plan_key.strip().lower()
                    if code_plan and code_plan != req_plan:
                        actual_plan_name = found_item.get("plan_name") or found_item.get("plan_key") or "أخرى"
                        self._json(400, {
                            "ok": False,
                            "message": f"هذا الكود مخصص لباقة ({actual_plan_name}) فقط، ولا يمكن استخدامه مع باقة أخرى."
                        })
                        return

                    # استخراج رقم الهاتف والمستخدم وفحص إذا كان مشتركاً بالفعل
                    clean_digits = ""
                    if u_phone:
                        clean_digits = re.sub(r"\D", "", u_phone)
                        if clean_digits.startswith("20") and len(clean_digits) == 12:
                            clean_digits = clean_digits[2:]
                        elif not clean_digits.startswith("0") and len(clean_digits) == 10 and clean_digits[0] == "1":
                            clean_digits = "0" + clean_digits

                    all_users = _load_auth_users()
                    u_rec = all_users.get(clean_digits) if clean_digits else None

                    # فحص الاشتراك النشط في سجل المستخدم (فقط إذا كان لا يزال لديه رصيد متبقٍ)
                    if u_rec and u_rec.get("subscription_active") and u_rec.get("subscription_plan"):
                        rem_val = int(u_rec.get("subscription_remaining", 0))
                        if rem_val > 0:
                            curr_plan_name = u_rec.get("subscription_plan_name") or u_rec.get("subscription_plan")
                            self._json(400, {
                                "ok": False,
                                "message": f"أنت مشترك بالفعل في ({curr_plan_name}). لا يمكنك الاشتراك في باقة أخرى حتى انتهاء رصيد باقتك الحالية."
                            })
                            return
                        else:
                            # إذا نفد الرصيد، يُنهى الاشتراك القديم تلقائياً للسماح بالاشتراك الجديد
                            u_rec["subscription_active"] = False
                            u_rec["subscription_status"] = "expired"
                            u_rec["subscription_remaining"] = 0
                            u_rec["subscription_plan"] = ""
                            u_rec["subscription_plan_name"] = ""

                    found_item["status"] = "redeemed"
                    found_item["redeemed_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                    found_item["redeemed_by"] = u_phone or (u_rec.get("phone") if u_rec else "مستخدم")
                    _save_subscription_codes(codes)

                    # تفعيل ميزات الخطة لحساب المستخدم محلياً فوراً
                    solves_count = int(found_item.get("solves") or found_item.get("solves_allowed") or LOCAL_SUBSCRIPTION_PLANS.get(plan_key, {}).get("solves", 1))
                    if clean_digits:
                        if not u_rec:
                            u_rec = {
                                "id": "u_" + clean_digits,
                                "phone": clean_digits,
                                "name": "مستخدم " + clean_digits[-4:],
                                "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                "status": "active",
                            }
                        u_rec["subscription_plan"] = found_item.get("plan_key", plan_key)
                        u_rec["subscription_plan_name"] = found_item.get("plan_name", plan_key)
                        u_rec["subscription_active"] = True
                        u_rec["subscription_status"] = "active"
                        u_rec["subscription_solves"] = solves_count
                        u_rec["subscription_remaining"] = solves_count
                        u_rec["subscription_used"] = 0
                        u_rec["subscription_started_at"] = time.time()
                        u_rec.pop("subscription_canceled_at", None)
                        all_users[clean_digits] = u_rec
                        _save_auth_users(all_users)

                    active_plan_key = found_item.get("plan_key", plan_key)
                    active_plan_name = found_item.get("plan_name", active_plan_key)
                    is_vip_sub = bool(LOCAL_SUBSCRIPTION_PLANS.get(active_plan_key, {}).get("vip")) or str(active_plan_key).lower().startswith("vip_")
                    self._json(200, {
                        "ok": True,
                        "can_solve": True,
                        "plan_key": active_plan_key,
                        "plan_name": active_plan_name,
                        "solves_allowed": solves_count,
                        "solves_remaining": solves_count,
                        "status": "redeemed",
                        "subscription": {
                            "status": "active",
                            "plan_key": active_plan_key,
                            "plan_name": active_plan_name,
                            "solves_allowed": solves_count,
                            "solves_remaining": solves_count,
                            "solves_used": 0,
                            "is_vip": is_vip_sub,
                        },
                        "message": f"تم تفعيل كود الاشتراك بنجاح! أنت الآن مشترك في ({active_plan_name})."
                    })
                except Exception as error:
                    self._json(500, {"ok": False, "message": f"تعذر تفعيل الاشتراك: {error}"})
                return
            if route == "/api/subscription/cancel":
                try:
                    authenticated, user = self._require_subscription_user()
                    if not authenticated:
                        return
                    user_ph = user.get("phone") or user.get("id") or ""
                    clean_u = re.sub(r"\D", "", user_ph)
                    if clean_u.startswith("20") and len(clean_u) == 12:
                        clean_u = clean_u[2:]
                    elif not clean_u.startswith("0") and len(clean_u) == 10 and clean_u[0] == "1":
                        clean_u = "0" + clean_u
                    all_u = _load_auth_users()
                    u_rec = all_u.get(clean_u)
                    if u_rec:
                        u_rec["subscription_active"] = False
                        u_rec["subscription_status"] = "cancelled"
                        u_rec["subscription_remaining"] = 0
                        u_rec["subscription_plan"] = ""
                        u_rec["subscription_plan_name"] = ""
                        u_rec["subscription_canceled_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                        _save_auth_users(all_u)
                    self._json(200, {
                        "ok": True,
                        "message": "تم إلغاء الاشتراك بنجاح."
                    })
                except Exception as error:
                    self._json(500, {"ok": False, "message": f"تعذر إلغاء الاشتراك: {error}"})
                return
            if (
                route == "/api/admin"
                or route.startswith("/api/admin/")
            ):
                if not self._auth_mutation_allowed():
                    self._json(403, {
                        "ok": False,
                        "message": "مصدر الطلب غير مسموح.",
                    })
                    return
                if route in ("/api/admin/site-status", "/api/admin/start-web"):
                    if not self._local_request_allowed() and not self._admin_request_allowed():
                        self._json(403, {
                            "ok": False,
                            "message": "تتطلب الإدارة صلاحية مدير.",
                        })
                        return
                elif not self._admin_request_allowed():
                    self._json(403, {
                        "ok": False,
                        "message": "تتطلب الإدارة صلاحية مدير.",
                    })
                    return
            if self._maintenance_gate():
                return
            if route == "/api/auth/register":
                self._client_register()
                return
            if route == "/api/auth/login":
                self._client_login()
                return
            if route == "/api/auth/update-profile":
                self._client_update_profile()
                return
            if route == "/api/auth/firebase/register":
                self._firebase_register()
                return
            if route == "/api/auth/firebase/login":
                self._firebase_login()
                return
            if route == "/api/auth/password/login":
                self._password_login()
                return
            if route == "/api/admin/users":
                self._admin_user_action()
                return
            if route == "/api/admin/subscription-codes":
                self._admin_create_subscription_code()
                return
            if route == "/api/admin/subscription-codes/delete":
                self._admin_delete_subscription_code()
                return
            if route == "/api/admin/stop-job":
                try:
                    data = self._read_json()
                    if not isinstance(data, dict):
                        raise ValueError("Invalid request body.")
                    job_id = str(uuid.UUID(str(data.get("id") or "")))
                except (ValueError, TypeError, json.JSONDecodeError):
                    self._json(400, {"ok": False, "message": "معرّف العملية غير صالح."})
                    return

                try:
                    if _queue_store:
                        result = _queue_store.request_stop_job(job_id)
                        stopped = result["cancelled"] or result["stopping"]
                    else:
                        with _lock:
                            account = next(
                                (
                                    item for item in _accounts
                                    if item.get("id") == job_id
                                    and item.get("running")
                                    and not item.get("finished")
                                ),
                                None,
                            )
                            stop_event = account.get("_stop_event") if account else None
                            if stop_event:
                                stop_event.set()
                                account["phase"] = "جاري الإيقاف..."
                        stopped = bool(stop_event)
                        if stopped:
                            with _concurrency_lock:
                                _concurrency_lock.notify_all()
                        result = {"cancelled": False, "stopping": stopped}
                except QueueStoreError:
                    self._json(503, {"ok": False, "message": "تعذّر إيقاف العملية المحددة."})
                    return

                if not stopped:
                    self._json(409, {
                        "ok": False,
                        "message": "العملية غير نشطة أو انتهت بالفعل.",
                    })
                    return
                message = (
                    "تم إلغاء العملية قبل بدء التنفيذ."
                    if result["cancelled"]
                    else "تم إرسال طلب إيقاف العملية."
                )
                self._json(200, {"ok": True, "message": message})
                return
            if route == "/api/auth/logout":
                if not self._auth_mutation_allowed():
                    self._json(403, {"ok": False, "message": "مصدر الطلب غير مسموح."})
                    return
                authorization = (self.headers.get("Authorization") or "").strip()
                token = (
                    authorization[7:].strip()
                    if authorization.lower().startswith("bearer ")
                    else self._cookie("quizora_session")
                )
                if token and _auth_store:
                    try:
                        _auth_store.revoke_session(token)
                    except AuthStoreError:
                        self._json(503, {"ok": False, "message": "تعذّر إنهاء الجلسة."})
                        return
                self._set_cookie("quizora_session", "", 0)
                self._json(200, {"ok": True, "message": "تم تسجيل الخروج."})
                return
            if urlsplit(self.path).path == "/api/admin/settings":
                try:
                    data = self._read_json()
                except (ValueError, json.JSONDecodeError):
                    self._json(400, {"ok": False, "message": "إعدادات غير صالحة."})
                    return
                if (
                    not isinstance(data, dict)
                    or type(data.get("browser_visible")) is not bool
                ):
                    self._json(400, {"ok": False, "message": "اختر حالة ظهور متصفح صحيحة."})
                    return
                try:
                    _set_browser_visible(data["browser_visible"])
                    self._json(200, {
                        "ok": True,
                        "browser_visible": _get_browser_visible(),
                        "message": (
                            "سيظهر المتصفح مع العمليات الجديدة."
                            if data["browser_visible"]
                            else "سيعمل المتصفح في الخلفية مع العمليات الجديدة."
                        ),
                    })
                except OSError:
                    self._json(500, {"ok": False, "message": "تعذّر حفظ إعداد المتصفح محليًا."})
                return
            if route == "/api/admin/start-web":
                started = _ensure_web_server()
                self._json(200 if started else 503, {
                    "ok": started,
                    "web_running": _web_port_running(),
                    "web_url": "http://127.0.0.1:%d" % WEB_PORT,
                    "message": "واجهة الموقع تعمل على المنفذ 8080." if started else "تعذّر تشغيل واجهة الموقع على المنفذ 8080.",
                })
                return
            if route == "/api/admin/instant-mode":
                try:
                    data = self._read_json()
                except (ValueError, json.JSONDecodeError):
                    self._json(400, {"ok": False, "message": "حالة الوضع غير صالحة."})
                    return
                if not isinstance(data, dict) or type(data.get("enabled")) is not bool:
                    self._json(400, {"ok": False, "message": "اختر حالة البدء الفوري صحيحة."})
                    return
                try:
                    enabled = data["enabled"]
                    _set_instant_mode(enabled)
                    if enabled:
                        queued = [
                            job for job in _admin_queue_payload().get("jobs", [])
                            if not job.get("running")
                        ]
                        for job in queued:
                            _admin_start_now(job["id"])
                    self._json(200, {
                        "ok": True,
                        "enabled": enabled,
                        "message": (
                            "تم تفعيل الحل بدون انتظار الدور."
                            if enabled
                            else "تم إيقاف الحل بدون دور؛ ستعمل الطلبات الجديدة حسب ترتيب الطابور."
                        ),
                    })
                except (QueueStoreError, OSError, ValueError, RuntimeError):
                    self._json(503, {
                        "ok": False,
                        "message": "تعذّر حفظ وضع البدء بدون دور.",
                    })
                return
            if route == "/api/admin/concurrency":
                try:
                    data = self._read_json()
                except (ValueError, json.JSONDecodeError):
                    self._json(400, {"ok": False, "message": "إعداد غير صالح."})
                    return
                if not isinstance(data, dict):
                    self._json(400, {"ok": False, "message": "بيانات غير صالحة."})
                    return
                val = data.get("concurrency")
                if val is None or not isinstance(val, (int, float)):
                    self._json(400, {"ok": False, "message": "أدخل عدد صحيح للتزامن."})
                    return
                new_val = _set_concurrency(int(val))
                self._json(200, {
                    "ok": True,
                    "concurrency": new_val,
                    "message": "تم تعيين التزامن إلى %d عملية متوازية." % new_val,
                })
                return
            if route == "/api/admin/unlimited-mode":
                try:
                    data = self._read_json()
                except (ValueError, json.JSONDecodeError):
                    self._json(400, {"ok": False, "message": "إعداد غير صالح."})
                    return
                if not isinstance(data, dict) or type(data.get("enabled")) is not bool:
                    self._json(400, {"ok": False, "message": "اختر حالة الحل بلا حدود صحيحة."})
                    return
                if data["enabled"]:
                    valid, message = _check_unlimited_confirmation(
                        data.get("confirmation_password")
                    )
                    if not valid:
                        status = 503 if not os.environ.get("QUIZORA_UNLIMITED_CONFIRM_PASSWORD") else 403
                        self._json(status, {"ok": False, "message": message})
                        return
                try:
                    _set_unlimited_mode(data["enabled"])
                    self._json(200, {
                        "ok": True,
                        "enabled": data["enabled"],
                        "message": (
                            "تم تفعيل الحل بلا حدود للجميع (هدية من الإدارة) 🎁"
                            if data["enabled"]
                            else "تم إرجاع قيد محاولة واحدة كل 24 ساعة."
                        ),
                    })
                except Exception as e:
                    self._json(503, {
                        "ok": False,
                        "message": f"تعذّر حفظ إعداد الحل بلا حدود: {e}",
                    })
                return
            if route == "/api/admin/site-status":
                try:
                    data = self._read_json()
                except (ValueError, json.JSONDecodeError):
                    self._json(400, {"ok": False, "message": "حالة الموقع غير صالحة."})
                    return
                if not isinstance(data, dict) or type(data.get("enabled")) is not bool:
                    self._json(400, {"ok": False, "message": "اختر حالة تشغيل صحيحة للموقع."})
                    return
                try:
                    _set_site_enabled_cached(data["enabled"])
                    verified = _get_site_enabled_cached()
                    if verified is not data["enabled"]:
                        raise RuntimeError("تعذّرت مزامنة حالة إتاحة الموقع.")
                    self._json(200, {
                        "ok": True,
                        "enabled": data["enabled"],
                        "message": (
                            "تم تشغيل الموقع للزوار."
                            if data["enabled"]
                            else "تم إيقاف الموقع؛ ستظهر صفحة الصيانة للزوار."
                        ),
                    })
                except (QueueStoreError, OSError, RuntimeError):
                    self._json(503, {
                        "ok": False,
                        "message": "تعذّر حفظ حالة إتاحة الموقع.",
                    })
                return
            if route == "/api/admin/clear-solved":
                try:
                    if _queue_store:
                        deleted = _queue_store.clear_solved_history()
                        message = "تم حذف سجل العمليات المكتملة."
                    else:
                        with _solved_count_lock:
                            deleted = len(_local_solved_events)
                            _local_solved_events = []
                            _local_solved_count = 0
                            _save_local_solved_history([])
                        message = "تم حذف سجل العمليات المكتملة."
                    self._json(200, {
                        "ok": True,
                        "deleted": deleted,
                        "message": message,
                    })
                except (QueueStoreError, OSError, ValueError, RuntimeError) as error:
                    self._json(503, {
                        "ok": False,
                        "message": "تعذّر حذف سجل العمليات المكتملة.",
                    })
                return
            if urlsplit(self.path).path == "/api/admin/bulk-start":
                try:
                    data = self._read_json()
                except (ValueError, json.JSONDecodeError):
                    self._json(400, {"ok": False, "message": "بيانات غير صالحة."})
                    return
                if not isinstance(data, dict):
                    self._json(400, {"ok": False, "message": "بيانات غير صالحة."})
                    return
                raw_accounts = data.get("accounts")
                if not isinstance(raw_accounts, list) or len(raw_accounts) == 0:
                    self._json(400, {"ok": False, "message": "أرسل قائمة حسابات على الأقل."})
                    return
                mode = str(data.get("mode") or "qureo")
                accounts, account_errors = _validate_bulk_accounts(
                    raw_accounts,
                    mode in ("qureo", "qureo2", "both", "game"),
                )
                if not accounts:
                    self._json(400, {
                        "ok": False,
                        "message": "لم يتم قبول أي كود؛ صحح الصفوف المحددة بالأحمر ثم أعد المحاولة.",
                        "account_errors": account_errors,
                    })
                    return
                scope = str(data.get("scope") or "")
                max_chapters = data.get("max_chapters")
                if scope == "20" or scope == "1-20":
                    max_chapters = 20
                elif scope == "42" or scope == "1-42":
                    max_chapters = 42
                plan = []
                if mode in ("spx", "both"):
                    plan.append({"mode": "spx", "subject": str(data.get("subject") or "7"), "turbo": True})
                if mode in ("qureo", "both"):
                    courses = data.get("courses") or ["JavaScript"]
                    lang = str(data.get("lang") or "ar").lower()
                    item = {"mode": "qureo", "courses": courses, "lang": lang, "turbo": True}
                    if max_chapters:
                        item["max_chapters"] = int(max_chapters)
                    plan.append(item)
                if mode == "qureo2":
                    lang = str(data.get("lang") or "ar").lower()
                    item = {"mode": "qureo2", "courses": ["JavaScript"], "lang": lang, "turbo": True}
                    if max_chapters:
                        item["max_chapters"] = int(max_chapters)
                    plan.append(item)
                if not plan:
                    plan.append({"mode": "qureo", "courses": ["JavaScript"], "lang": "ar", "turbo": True})
                for item in plan:
                    if "detail" not in item:
                        item["detail"] = _detail_for(item)
                # لا نعدل سعة السيرفر العامة حتى لا تخرج الحسابات الأخرى من الطابور.
                try:
                    ok, msg = _start(plan, accounts, str(uuid.uuid4()), force_instant=True)
                    self._json(200 if ok else 409, {
                        "ok": ok,
                        "message": msg,
                        "added": len(accounts),
                        "account_errors": account_errors,
                    })
                except (SubscriptionError, QueueCapacityError, QueueStoreError) as e:
                    self._json(503, {"ok": False, "message": str(e)})
                return
            if urlsplit(self.path).path == "/api/admin/stop-all":
                _stop.set()
                with _lock:
                    stopped = 0
                    for a in _accounts:
                        if a["running"]:
                            se = a.get("_stop_event")
                            if se:
                                se.set()
                            stopped += 1
                with _concurrency_lock:
                    _concurrency_lock.notify_all()
                self._json(200, {
                    "ok": True,
                    "stopped": stopped,
                    "message": "تم إرسال أمر الإيقاف لـ %d عملية." % stopped,
                })
                return
            if urlsplit(self.path).path == "/api/admin/start-now":
                try:
                    data = self._read_json()
                    job_id = str(uuid.UUID(str(data.get("id") or "")))
                except (ValueError, TypeError, json.JSONDecodeError):
                    self._json(400, {"ok": False, "message": "معرّف العملية غير صالح."})
                    return
                try:
                    ok, message = _admin_start_now(job_id)
                    self._json(200 if ok else 409, {"ok": ok, "message": message})
                except QueueStoreError:
                    self._json(503, {"ok": False, "message": "تعذّر بدء العملية من الطابور."})
                except Exception:
                    self._json(500, {"ok": False, "message": "تعذّر إنشاء عملية الحل."})
                return
            if route == "/api/start":
                try:
                    data = self._read_json()
                except Exception:
                    self._json(400, {"ok": False, "message": "بيانات غير صحيحة — حدّث الصفحة (F5)."})
                    return

                # استخراج والتحقق من حساب المستخدم المسجل برقم الهاتف
                raw_user_phone = str(data.get("user_phone") or "").strip()
                if not raw_user_phone:
                    raw_user_phone = str(self.headers.get("X-User-Phone") or "").strip()
                if not raw_user_phone and self._cookie("quizora_user_backup"):
                    try:
                        u_cookie = json.loads(unquote(self._cookie("quizora_user_backup")))
                        if isinstance(u_cookie, dict):
                            raw_user_phone = str(u_cookie.get("phone") or u_cookie.get("id") or "").strip()
                    except Exception:
                        pass
                if not raw_user_phone and self._cookie("quizora_session"):
                    sess_tok = self._cookie("quizora_session")
                    for u_entry in _load_auth_users().values():
                        if u_entry.get("token") == sess_tok:
                            raw_user_phone = u_entry.get("phone") or ""
                            break
                if not raw_user_phone and self.headers.get("Authorization"):
                    auth_h = self.headers.get("Authorization", "").strip()
                    token = auth_h[7:].strip() if auth_h.lower().startswith("bearer ") else ""
                    if token:
                        all_u = _load_auth_users()
                        for u_entry in all_u.values():
                            if u_entry.get("token") == token:
                                raw_user_phone = u_entry.get("phone") or ""
                                break

                clean_phone = re.sub(r"[^\d+]", "", raw_user_phone)
                user_digits = re.sub(r"\D", "", clean_phone)
                if user_digits.startswith("20") and len(user_digits) == 12:
                    user_digits = user_digits[2:]
                elif not user_digits.startswith("0") and len(user_digits) == 10 and user_digits[0] == "1":
                    user_digits = "0" + user_digits

                users = _load_auth_users()
                user_record = users.get(user_digits) if user_digits else None
                if not user_record and raw_user_phone:
                    for u_cand in users.values():
                        if u_cand.get("id") == raw_user_phone or u_cand.get("phone") == raw_user_phone:
                            user_record = u_cand
                            user_digits = u_cand.get("phone")
                            break
                if not user_record:
                    self._json(401, {
                        "ok": False,
                        "message": "يجب تسجيل الدخول برقم هاتفك أولاً للتمكن من بدء عملية الحل.",
                    })
                    return

                user = {
                    "id": user_record.get("id") or user_digits,
                    "phone": user_digits,
                    "name": user_record.get("name", "مستخدم"),
                    "full_name": user_record.get("name", "مستخدم"),
                    "email": user_record.get("email", ""),
                    "unlimited_quota": _has_user_unlimited_gift(user_record),
                }

                if user_record.get("banned"):
                    self._json(403, {
                        "ok": False,
                        "banned": True,
                        "message": "تم حظر هذا الحساب من قِبل إدارة المنصة.",
                    })
                    return

                # تنظيف حتمي قبل فحص أي عملية سابقة: نجاح مؤكد لا يُترك كعملية شغالة.
                _reconcile_confirmed_local_successes()
                _prune_dead_accounts()
                _reconcile_confirmed_local_successes()

                # شرط: محاولة حل واحدة ناجحة فقط كل 24 ساعة لكل حساب (إلا إذا تم تفعيل وضع بلا حدود عام أو للمستخدم)
                is_unlimited = _get_unlimited_mode() or _has_user_unlimited_gift(user_record)
                has_paid_subscription = False
                # التحقق إن كان لدى المستخدم باقة نشطة وبها رصيد حلول متبقي
                sub_status = user_record.get("subscription_status")
                sub_active = bool(user_record.get("subscription_active")) and (sub_status != "cancelled") and (sub_status != "expired")
                user_rem_solves = int(user_record.get("subscription_remaining", 0)) if sub_active else 0
                if sub_active and user_rem_solves > 0:
                    has_paid_subscription = True

                if _queue_store and not has_paid_subscription:
                    try:
                        subscription_status = _queue_store.subscription_status(
                            user_record.get("id"), self._owner_key(user)
                        )
                        has_paid_subscription = bool(
                            subscription_status.get("can_solve")
                            and subscription_status.get("subscription")
                            and not subscription_status.get("trial", {}).get("available")
                        )
                    except (SubscriptionError, QueueStoreError):
                        has_paid_subscription = False
                if not is_unlimited and not has_paid_subscription:
                    success_quota = _get_success_solve(user_digits, user_record)
                    last_solve = success_quota["last_successful_solve_at"] if success_quota else None
                    if last_solve and isinstance(last_solve, (int, float)):
                        elapsed = time.time() - last_solve
                        if elapsed < 86400:
                            remaining = 86400 - elapsed
                            hours = int(remaining // 3600)
                            minutes = int((remaining % 3600) // 60)
                            wait_str = f"{hours} ساعة و {minutes} دقيقة" if hours > 0 else f"{max(1, minutes)} دقيقة"
                            self._json(429, {
                                "ok": False,
                                "quota_exceeded": True,
                                "remaining_seconds": int(remaining),
                                "message": f"عذراً! لقد استنفدت محاولتك اليومية (مسموح بحل مرة واحدة ناجحة كل 24 ساعة). يمكنك الحل مرة أخرى بعد {wait_str}.",
                            })
                            return

                with _lock:
                    user_already_running = any(
                        a.get("_owner_phone") == user_digits and a.get("running")
                        for a in _accounts
                    )
                if user_already_running:
                    self._json(409, {
                        "ok": False,
                        "message": "لديك عملية حل قيد التشغيل بالفعل! يرجى انتظار انتهائها أولاً.",
                    })
                    return

                mode = str(data.get("mode") or "")
                raw_client_id = data.get("client_id")
                client_id = _normalize_client_id(raw_client_id)
                if not client_id:
                    self._json(400, {"ok": False, "message": "معرّف الجلسة مطلوب أو غير صالح."})
                    return
                allowed, retry_after = _allow_public_start(self._client_ip())
                if not allowed:
                    self._json(429, {
                        "ok": False,
                        "message": "تم تجاوز عدد مرات البدء المسموح؛ حاول بعد %d ثانية." % retry_after,
                    })
                    return
                accounts = _normalize_accounts(data.get("accounts"))
                if not accounts:
                    self._json(400, {"ok": False, "message": "اكتب كود وكلمة مرور لحساب واحد على الأقل."})
                    return
                if len(accounts) > 1:
                    self._json(400, {
                        "ok": False,
                        "message": "مسموح بحل حساب طالب واحد فقط في المرة الواحدة كل 24 ساعة.",
                    })
                    return
                browser_visible = _get_browser_visible()
                turbo = not browser_visible if data.get("turbo") is None else bool(data.get("turbo"))
                start_new = bool(data.get("start_new", True))
                plan = []
                if mode in ("spx", "both"):
                    plan.append({"mode": "spx", "subject": str(data.get("subject") or "7"), "turbo": turbo})
                if mode in ("qureo", "both"):
                    courses = [c for c in (data.get("courses") or []) if c in ("Python", "JavaScript")]
                    if not courses:
                        self._json(400, {"ok": False, "message": "اختر مسارًا واحدًا على الأقل (Python / JavaScript)."})
                        return
                    lang = str(data.get("lang") or "ar").lower()
                    if lang not in ("ar", "en"):
                        self._json(400, {"ok": False, "message": "اختر اللغة أولًا (عام / لغات)."})
                        return
                    plan.append({
                        "mode": "qureo",
                        "courses": courses,
                        "lang": lang,
                        "turbo": turbo,
                    })
                max_chapters = data.get("max_chapters")
                scope = str(data.get("scope") or "")
                if scope == "20" or scope == "1-20":
                    max_chapters = 20
                elif scope == "42" or scope == "1-42":
                    max_chapters = 42

                if mode == "game":
                    plan.append({"mode": "game", "start_new": start_new, "turbo": turbo})
                if mode == "qureo2":
                    lang = str(data.get("lang") or "ar").lower()
                    if lang not in ("ar", "en"):
                        self._json(400, {"ok": False, "message": "اختر اللغة أولًا (عربي / لغات) للخيار الثاني."})
                        return
                    plan_item = {"mode": "qureo2", "courses": ["JavaScript"], "lang": lang, "turbo": turbo}
                    if max_chapters:
                        plan_item["max_chapters"] = int(max_chapters)
                    plan.append(plan_item)
                if not plan:
                    self._json(400, {"ok": False, "message": "اختر نوع الحل أولًا (ثقافة / كيريو / الاتنين معًا / اللعبة / الخيار الثاني)."})
                    return
                for item in plan:
                    if max_chapters and "max_chapters" not in item:
                        item["max_chapters"] = int(max_chapters)
                    if "detail" not in item:
                        item["detail"] = _detail_for(item)
                if "concurrency" in data:
                    _set_concurrency(data["concurrency"])

                # باقات VIP تتخطى الدور فوراً بدون انتظار
                is_vip_plan = False
                if user_record:
                    plan_k = str(user_record.get("subscription_plan") or "").lower()
                    if plan_k.startswith("vip_") or user_record.get("is_vip") is True:
                        is_vip_plan = True

                # التحقق المسبق في الخلفية من صحة كود الطالب وكلمة المرور على منصة Qureo قبل وضعه في الدور
                if mode in ("qureo", "qureo2", "both", "game"):
                    for acc_code, acc_pwd in accounts:
                        creds_ok, creds_msg = _verify_qureo_credentials(acc_code, acc_pwd)
                        if not creds_ok:
                            self._json(400, {
                                "ok": False,
                                "invalid_credentials": True,
                                "account_code": acc_code,
                                "message": creds_msg,
                            })
                            return

                try:
                    ok, msg = _start(
                        plan,
                        accounts,
                        client_id,
                        self._owner_key(user),
                        user.get("full_name") if user else None,
                        user.get("email") if user else None,
                        user.get("id") if user else None,
                        owner_phone=user_digits,
                        force_instant=is_vip_plan,
                    )
                    self._json(200 if ok else 409, {
                        "ok": ok,
                        "message": msg,
                        "client_id": client_id,
                    })
                except SubscriptionError as error:
                    self._json(error.status_code, {
                        "ok": False,
                        "message": str(error),
                        "client_id": client_id,
                    })
                except QueueCapacityError as e:
                    self._json(429, {"ok": False, "message": str(e)})
                except QueueStoreError:
                    self._json(503, {
                        "ok": False,
                        "message": "تعذّر تسجيل العملية في قاعدة البيانات.",
                    })
                return
            if route == "/api/concurrency":
                self._json(403, {
                    "ok": False,
                    "error": "إعداد التزامن غير متاح عبر الواجهة العامة.",
                })
                return
            if route == "/api/stop":
                authenticated, user = self._require_api_user()
                if not authenticated:
                    return
                try:
                    data = self._read_json()
                except Exception:
                    data = {}
                code_to_stop = data.get("code")
                raw_client_id = data.get("client_id")
                client_id = _normalize_client_id(raw_client_id)
                if not client_id:
                    self._json(400, {"ok": False, "message": "معرّف الجلسة مطلوب أو غير صالح."})
                    return
                owner_key = self._owner_key(user)
                if _queue_store:
                    try:
                        queued, running = _queue_store.request_stop(
                            str(code_to_stop).strip() if code_to_stop else None,
                            client_id,
                            owner_key,
                        )
                    except QueueStoreError:
                        self._json(503, {
                            "ok": False,
                            "message": "تعذّر تحديث حالة طابور الانتظار.",
                        })
                        return
                    if not queued and not running:
                        message = "لا توجد عملية مطابقة قيد الانتظار أو التشغيل."
                    elif code_to_stop:
                        message = "تم طلب إيقاف الحساب: %s" % code_to_stop
                    else:
                        message = "تم طلب إيقاف العمليات وإلغاء ما لم يبدأ منها."
                    self._json(200, {
                        "ok": True,
                        "message": message,
                        "cancelled_queued": queued,
                        "stopping_running": running,
                    })
                    return
                if code_to_stop:
                    with _lock:
                        found = False
                        for a in _accounts:
                            if (
                                a["code"] == str(code_to_stop)
                                and a["running"]
                                and a.get("_client_id") == client_id
                                and a.get("_owner_key") == owner_key
                            ):
                                if "_stop_event" in a:
                                    a["_stop_event"].set()
                                a["phase"] = "جاري الإيقاف..."
                                found = True
                    msg = "تم طلب إيقاف الحساب: %s" % code_to_stop if found else "الحساب غير قيد التشغيل."
                    self._json(200, {"ok": True, "message": msg})
                    return

                with _lock:
                    for a in _accounts:
                        if (
                            a["running"]
                            and a.get("_client_id") == client_id
                            and a.get("_owner_key") == owner_key
                            and "_stop_event" in a
                        ):
                            a["_stop_event"].set()
                self._json(200, {"ok": True, "message": "جارٍ إيقاف جميع العمليات..."})
                return

            if route == "/api/clear_finished":
                authenticated, user = self._require_api_user()
                if not authenticated:
                    return
                try:
                    data = self._read_json()
                except Exception:
                    data = {}
                raw_client_id = data.get("client_id")
                client_id = _normalize_client_id(raw_client_id)
                if not client_id:
                    self._json(400, {"ok": False, "message": "معرّف الجلسة مطلوب أو غير صالح."})
                    return
                owner_key = self._owner_key(user)
                if _queue_store:
                    try:
                        deleted = _queue_store.clear_finished(client_id, owner_key)
                        self._json(200, {
                            "ok": True,
                            "message": "تمت أرشفة %d عملية مكتملة." % deleted,
                        })
                    except QueueStoreError:
                        self._json(503, {
                            "ok": False,
                            "message": "تعذّر مسح العمليات المكتملة من قاعدة البيانات.",
                        })
                    return
                with _lock:
                    _accounts[:] = [
                        a for a in _accounts
                        if a["running"] or (
                            a.get("_client_id") != client_id
                            or a.get("_owner_key") != owner_key
                        )
                    ]
                self._json(200, {"ok": True, "message": "تم مسح العمليات المكتملة."})
                return
            self._json(404, {"error": "not found"})

    return Handler


def _server_bind_host():
    configured_host = os.environ.get("QUIZORA_BIND_HOST", "").strip()
    if configured_host:
        return configured_host
    return "0.0.0.0" if os.environ.get("RAILWAY_ENVIRONMENT") else "127.0.0.1"


def main():
    global _server_port
    sys.stdout = _StdoutSink()
    if _queue_store:
        try:
            _auth_store.initialize()
            _queue_store.initialize()
            _auth_store.cleanup_expired()
            _get_site_enabled_cached()
        except QueueStoreError as error:
            _ORIG_STDOUT.write("[app] تعذّر تجهيز قاعدة البيانات: %s\n" % error)
            raise
        except AuthStoreError as error:
            _ORIG_STDOUT.write("[app] تعذّر تجهيز حسابات المستخدمين: %s\n" % error)
            raise
        threading.Thread(
            target=_database_worker_loop,
            name="quizora-postgres-worker",
            daemon=True,
        ).start()

    port = PORT_BASE
    server = None
    explicit_port = bool(os.environ.get("PORT"))
    attempts = 5 if explicit_port else 6
    bind_host = _server_bind_host()
    for attempt in range(attempts):
        try:
            server = ThreadingHTTPServer(
                (bind_host, port if explicit_port else port + attempt),
                make_handler(),
            )
            if not explicit_port:
                port += attempt
            break
        except OSError:
            if explicit_port and attempt + 1 < attempts:
                time.sleep(1)
            continue
    if server is None:
        _ORIG_STDOUT.write("[app] لا منفذ حر متاح — أغلق النوافذ القديمة ثم أعد المحاولة.\n")
        return
    _server_port = int(server.server_address[1])
    _ORIG_STDOUT.write("[app] الخادم يعمل الآن بنجاح!\n")
    _ORIG_STDOUT.write("[app] الرابط المحلي: http://localhost:%d\n" % port)
    _ORIG_STDOUT.write("[app] أو: http://127.0.0.1:%d\n" % port)
    if (
        not os.environ.get("TOOL_NO_BROWSER")
        and not os.environ.get("RAILWAY_ENVIRONMENT")
        and not explicit_port
    ):
        try:
            threading.Timer(1.2, lambda: webbrowser.open("http://127.0.0.1:%d/" % port)).start()
        except Exception:
            pass
    try:
        while not _worker_shutdown.is_set():
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                break
            except Exception as server_err:
                _ORIG_STDOUT.write(f"[app] تنبيه السيرفر: {server_err}\n")
                time.sleep(0.5)
    finally:
        _worker_shutdown.set()
        if _queue_store:
            _stop.set()
        server.server_close()


if __name__ == "__main__":
    main()
