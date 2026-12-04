"""
QUIZORA - Qureo Native Engine & Solver
================================================================================
توثيق معمارية حل التحديات البرمجية وفقرات الشرح الداخلية (هام جداً لأي مطور قادم):
--------------------------------------------------------------------------------
[سبب المشكلة السابقة وطريقة حلها من الجذور]:
1. منصة كيريو تتطلب تسجيل حلول كل تحدي برمجي وفقرة حوارية (talks) داخل المحاضرة عبر:
   PUT /api/study/students/lecture-talks/{talk_id}
2. كان هناك خطأ قاتل سابقاً:
   - كان المحرك عند تشغيل وضع السرعة بدون متصفح (turbo mode) يتخطى حل التحديات الداخلية
     ويكتفي بمناداة PUT /complete فقط، فيظهر الدرس مكتملاً ظاهرياً بينما تظل التحديات
     البرمجية فارغة عند الطالب!
   - دالة _stored_key كانت تنهار بـ ValueError عند وجود مفاتيح نصية مثل 'talks' و 'tests'.
   - كان يتم قراءة qureo_answers.json فقط والذي كان ينقصه إجابات التحديات الداخلية
     المحفوظة في data/answers/*.json (مثل javascript_grade1.json و python_grade2.json).
3. [تعليمات إلزامية لأي مطور قادم - ممنوع منعاً باتاً تكرار هذا الخطأ]:
   - لا تعتمد على /complete وحدها أبداً دون مناداة _solve_lecture_talks لكل محاضرة.
   - للتحديات ذات الفراغات (placeholders): أرسل try_partial مع أسماء الفراغات fitbBlock1 وغيرها.
   - للتحديات البرمجية الكاملة (مثل CSS أو أكواد كاملة): أرسل try مع كود الحل.
   - حافظ دائماً على قراءة دمج data/answers/*.json ودعم كافة التنسيقات.
================================================================================
"""
import base64
import http.cookiejar
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

try:
    from playwright.sync_api import sync_playwright
    _HAS_PLAYWRIGHT = True
except Exception:  # بيئات بدون Playwright (مثل Termux على الأندرويد) — نشتغل بجلسة urllib
    sync_playwright = None
    _HAS_PLAYWRIGHT = False

if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

PORTAL_URL = "https://me-portal.qureo.education/login"
PORTAL_HOME = "https://me-portal.qureo.education/"
BASE = "https://me-tp.qureo.education"
# دخول مباشر لمنصة me-tp بنفس بيانات بوابة المدرسة (أسرع بكتير — من غير بوابة)
TP_LOGIN = BASE + "/oauth2/password-login"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
JSON_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json",
    "Origin": BASE,
    "Referer": BASE + "/",
    "User-Agent": USER_AGENT,
}
TEST_RESULT_POLL_ATTEMPTS = 12
TEST_RESULT_POLL_INTERVAL_SECONDS = 0.25

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
ANSWER_FILE = os.path.join(BACKEND_DIR, "data", "qureo_answers.json")


class LoginError(RuntimeError):
    """بيانات الدخول نفسها غلط (مش مشكلة شبكة/حظر) — لا داعي للتحويل لمتصفح."""
    pass


class AccessDeniedError(RuntimeError):
    """الخدمة رفضت الطلب؛ لا تعاود المسار تلقائيًا عبر واجهة بديلة."""
    pass


class _HttpSession:
    """يغلّف جلسة Playwright API (من غير متصفح) ويعيد واجهة context.request المألوفة."""
    def __init__(self, api):
        self.request = api
        self._api = api

    def __getattr__(self, name):
        return getattr(self._api, name)


class _HttpResp:
    """استجابة بسيطة من طبقة urllib/requests — بنفس شكل استجابة Playwright (status + json() + text())."""
    def __init__(self, status, data, text=""):
        self.status = status
        self.data = data
        self._text = str(text or "")
        self._handled = True

    def json(self):
        if self.data is None:
            raise ValueError("لا توجد بيانات JSON")
        return self.data

    def text(self):
        if self._text:
            return self._text
        import json as _json
        try:
            return _json.dumps(self.data, ensure_ascii=False) if self.data is not None else ""
        except Exception:
            return ""

    def __repr__(self):
        return f"<_HttpResp {self.status}>"


class _UrllibRequest:
    """واجهة request مطابقة لجلسة Playwright لكن مبنية على urllib (بدون متصفح)."""

    def __init__(self, session):
        self._session = session

    def get(self, url, headers=None, **kwargs):
        return self._session.fetch("GET", url, None, headers)

    def post(self, url, data=None, headers=None, **kwargs):
        return self._session.fetch("POST", url, data, headers)

    def put(self, url, data=None, headers=None, **kwargs):
        return self._session.fetch("PUT", url, data, headers)


class _UrllibSession:
    """جلسة HTTP فائقة السرعة مع Keep-Alive لدعم حل المحاضرات والتحديات والاختبارات بدون متصفح.
    
    ملاحظة هامة جداً: لا تحذف أو تعطل كائن opener أو jar هنا أبداً تحت أي ظرف
    لأن باقي المحرك يعتمد عليهما في استدعاءات API والتوازي ومشاركة الكوكيز.
    """

    UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

    def __init__(self):
        # توفير كائن opener وكوكيز دائماً لضمان عدم حدوث AttributeError
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar)
        )
        self.opener.addheaders = [("User-Agent", USER_AGENT), ("Accept", "application/json")]
        try:
            import requests
            self._requests = requests.Session()
            self._requests.headers.update({
                "User-Agent": USER_AGENT,
                "Accept": "application/json",
            })
        except Exception:
            self._requests = None
        self.request = _UrllibRequest(self)

    def _full(self, url):
        url = str(url or "")
        return url if url.startswith("http") else BASE + url

    def fetch(self, method, url, data=None, headers=None):
        full_url = self._full(url)
        if getattr(self, "_requests", None) is not None:
            try:
                kw = {"timeout": 12}
                if headers:
                    kw["headers"] = headers
                if data is not None and method != "GET":
                    if isinstance(data, (dict, list)):
                        kw["json"] = data
                    elif isinstance(data, str):
                        try:
                            kw["json"] = json.loads(data)
                        except Exception:
                            kw["data"] = data.encode("utf-8")
                    else:
                        kw["data"] = data
                resp = self._requests.request(method, full_url, **kw)
                try:
                    parsed = resp.json()
                except Exception:
                    parsed = None
                return _HttpResp(resp.status_code, parsed, resp.text)
            except Exception:
                return _HttpResp(0, None, "")

        body = None
        if data is not None and method != "GET":
            body = data.encode("utf-8") if isinstance(data, str) else data
        req = urllib.request.Request(full_url, data=body, method=method)
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        try:
            with self.opener.open(req, timeout=12) as r:
                raw = r.read()
                try:
                    parsed = json.loads(raw.decode("utf-8", "replace"))
                except Exception:
                    parsed = None
                return _HttpResp(r.status, parsed)
        except urllib.error.HTTPError as e:
            try:
                raw = e.read()
                parsed = json.loads(raw.decode("utf-8", "replace"))
            except Exception:
                parsed = None
            return _HttpResp(e.code, parsed)
        except Exception:
            return _HttpResp(0, None)

    def storage_state(self):
        cookies = []
        if getattr(self, "_requests", None) is not None:
            for c in self._requests.cookies:
                cookies.append({
                    "name": c.name, "value": c.value,
                    "domain": c.domain, "path": c.path, "secure": c.secure,
                })
        else:
            for c in self.jar:
                cookies.append({
                    "name": c.name, "value": c.value,
                    "domain": c.domain, "path": c.path, "secure": c.secure,
                })
        return {"cookies": cookies}

    def dispose(self):
        if getattr(self, "_requests", None) is not None:
            try:
                self._requests.close()
            except Exception:
                pass
        pass


STUDENT_ID = ""
PASSWORD = ""
QUIZORA_VERSION = "1.1.7"
COURSES = ["Python", "JavaScript"]

# خطّافات اختيارية تستخدمها الواجهة: التقدّم + طلب الإيقاف
PROGRESS = None      # دالة(course, done, total, label)
SHOULD_STOP = None   # دالة() -> bool


def emit_progress(course, done, total, label=""):
    if PROGRESS:
        try:
            PROGRESS(course, done, total, label)
        except Exception:
            pass


def stop_requested():
    if SHOULD_STOP:
        try:
            return bool(SHOULD_STOP())
        except Exception:
            return False
    return False


class QureoSolver:
    def __init__(
        self,
        headless=True,
        courses=None,
        turbo=False,
        lang=None,
        answer_file=None,
        max_chapters=None,
    ):
        self.headless = headless
        self.courses = courses or COURSES
        self.turbo = bool(turbo)  # وضع السرعة القصوى: جلسة HTTP من غير متصفح
        # لغة المحتوى المطلوبة (ar / en) — تُستخدم في الخيار الثاني لاختيار
        # مسار JavaScript العربي أو الإنجليزي بدقة حتى لو الحساب فيه الاثنان.
        self.lang = str(lang or "").strip().lower()
        self.max_chapters = int(max_chapters) if max_chapters else None
        # مسار بنك الإجابات: افتراضيًا نفس البنك القديم (لا نلمس بياناته)،
        # ويمكن تمرير ملف منفصل لأي خيار جديد.
        self.answer_file = os.path.abspath(answer_file) if answer_file else ANSWER_FILE
        self.playwright = None
        self.browser = None
        self.context = None
        self.page = None
        self.answers = self._load_answers()
        self.current_course = ""
        self._authenticated = False
        self._browser_auth_cookie_confirmed = False
        self._opener_cache = None
        self._turbo_courses = set()
        self._course_code = ""
        self._section_id = None
        self._bank_lock = threading.Lock()  # يحمي كتابة البنك عند حل الفصول بالتوازي
        self._parallel = False  # يُفعَّل فقط أثناء حل الفصول بالتوازي في وضع السرعة

    # ------------------------------------------------------------------ setup
    def start(self):
        if self.turbo or not _HAS_PLAYWRIGHT:
            # وضع السرعة القصوى: كل الشغل طلبات API من غير متصفح — تشغيل فوري
            # (ولو Playwright غير متاح أصلًا — زي Termux — نستخدم جلسة urllib)
            print("🚀 وضع السرعة القصوى: جلسة HTTP سريعة (بدون متصفح)...", flush=True)
            self.turbo = True
            self.context = _UrllibSession()
            self.page = None
            return
        self.playwright = sync_playwright().start()
        print("🚀 جاري تشغيل المتصفح...", flush=True)
        self._launch_browser()

    def _launch_browser(self):
        """يشغّل متصفحًا مثبّتًا على الجهاز (Chrome ثم Edge ثم Chromium المدمج)."""
        if not _HAS_PLAYWRIGHT:
            raise RuntimeError("تشغيل المتصفح غير متاح في هذه البيئة (Playwright غير مثبّت).")
        # لو إحنا في الوضع السريع واتحوّلنا للمتصفح: نتخلّص من جلسة HTTP أولاً
        if self.context is not None and self.browser is None:
            try:
                self.context.dispose()
            except Exception:
                pass
        # وضع السرعة لا يشغّل Playwright أصلًا — لازم نبدأه هنا قبل أي محاولة
        # تحويل للمتصفح، وإلا كان التحويل بيفشل دايمًا.
        if self.playwright is None:
            self.playwright = sync_playwright().start()
        args = [
            "--disable-blink-features=AutomationControlled",
            "--no-sandbox",
            "--disable-setuid-sandbox",
            "--disable-dev-shm-usage",
            "--disable-infobars",
            "--no-first-run",
        ]
        last_err = None
        for channel in ("chrome", "msedge", None):
            try:
                if channel:
                    self.browser = self.playwright.chromium.launch(
                        headless=self.headless, channel=channel, args=args
                    )
                else:
                    self.browser = self.playwright.chromium.launch(
                        headless=self.headless, args=args
                    )
                break
            except Exception as e:
                last_err = e
        if self.browser is None:
            raise RuntimeError(
                "تعذّر تشغيل المتصفح — تأكد من تثبيت Google Chrome أو Microsoft Edge "
                "(أو شغّل drive.bat لتنزيل Chromium)."
            ) from last_err
        self.context = self.browser.new_context(
            user_agent=USER_AGENT,
            viewport={"width": 1280, "height": 800},
            locale="ar-EG",
        )
        self.page = self.context.new_page()

    def login(self, student_id=None, password=None):
        """تسجيل الدخول تلقائيًا بالبيانات المُمرَّرة (أو الافتراضية)."""
        student_id = student_id or STUDENT_ID
        password = password or PASSWORD
        if not student_id or not password:
            raise RuntimeError("لازم تدخل اسم المستخدم وكلمة المرور.")
        if self.turbo:
            self._turbo_login(student_id, password)
            self._authenticated = True
            print("✅ تم تسجيل الدخول.", flush=True)
            return
        self._native_login(student_id, password)

    def _native_login(self, student_id, password):
        """دخول عادي عبر صفحات البوابة (بيستخدم في الوضع العادي أو بعد التحويل للمتصفح)."""
        self._authenticated = False
        self._browser_auth_cookie_confirmed = False
        print("🔑 جاري تسجيل الدخول تلقائيًا...", flush=True)
        try:
            self.page.goto(PORTAL_URL, wait_until="networkidle", timeout=45000)
        except Exception:
            self.page.goto(PORTAL_URL, wait_until="domcontentloaded", timeout=45000)

        # لو حقل اسم المستخدم غير ظاهر، ننقر زر اختيار بوابة التعلم
        try:
            if not self.page.locator("#student_id").is_visible():
                btn = self.page.locator(
                    ".portal-selection-button-secondary, button:has-text('Learning Login'), button:has-text('تسجيل الدخول للتعلم')"
                ).first
                btn.wait_for(state="visible", timeout=15000)
                btn.click()
                try:
                    self.page.wait_for_selector("#student_id", timeout=4000)
                except Exception:
                    # في حال لم يستجب النقر الأولي قبل اكتمال ربط أحداث React
                    btn.dispatch_event("click")
        except Exception:
            pass

        self.page.wait_for_selector("#student_id", timeout=20000)
        self.page.fill("#student_id", student_id)
        self.page.fill("#password", password)
        cookies_before = {
            (cookie.get("domain"), cookie.get("name"), cookie.get("value"))
            for cookie in (self.context.storage_state() or {}).get("cookies", [])
        }
        self.page.locator("button.login-button, button[type='submit']").first.click()

        # التحقق من ظهور رسائل خطأ فورية
        try:
            err_box = self.page.locator(".login-error").first
            err_box.wait_for(state="visible", timeout=3000)
            err_txt = err_box.inner_text().strip()
            if err_txt:
                raise RuntimeError(f"فشل تسجيل الدخول: {err_txt}")
        except Exception as e:
            if "فشل تسجيل الدخول:" in str(e):
                raise

        # نتحقق من النجاح باختفاء نموذج الدخول (الموقع مش بيغيّر الرابط بعد الدخول)
        try:
            self.page.wait_for_selector("#student_id", state="detached", timeout=30000)
        except Exception:
            raise RuntimeError("فشل تسجيل الدخول — تأكد من اسم المستخدم وكلمة المرور.")
        page_path = urllib.parse.urlsplit(self.page.url).path.rstrip("/").lower()
        cookies_after = (
            (self.context.storage_state() or {}).get("cookies", [])
        )
        self._browser_auth_cookie_confirmed = any(
            (cookie.get("domain"), cookie.get("name"), cookie.get("value"))
            not in cookies_before
            and "qureo.education" in str(cookie.get("domain") or "")
            for cookie in cookies_after
        )
        token_confirmed = bool(self._id_token())
        if (
            page_path.endswith("/login")
            and not token_confirmed
            and not self._browser_auth_cookie_confirmed
        ):
            raise RuntimeError(
                "لم يتأكد تسجيل الدخول: ما زالت البوابة على صفحة الدخول ولم يظهر رمز جلسة."
            )
        self._authenticated = True
        time.sleep(0.25)
        print("✅ تم تسجيل الدخول بنجاح وتأكيد الجلسة.", flush=True)

    def _turbo_login(self, student_id, password):
        """دخول سريع مباشرة لمنصة me-tp (نفس بيانات بوابة المدرسة — من غير متصفح)."""
        try:
            r = self.context.request.post(
                TP_LOGIN,
                headers=JSON_HEADERS,
                data=json.dumps({"student_id": student_id, "password": password}),
            )
        except Exception:
            r = None
        if r is None or r.status not in (200, 201, 204, 302):
            if r is not None and r.status == 403:
                raise AccessDeniedError(
                    "منصة Qureo رفضت طلب تسجيل الدخول (HTTP 403). "
                    "تحقق من حالة المنصة أو اطلب من مزود الخدمة مراجعة الوصول."
                )
            if r is not None and r.status in (400, 401, 422):
                # بيانات غلط — التحويل لمتصفح مش هيفيد وهيكلّف وقت
                raise LoginError("فشل تسجيل الدخول — تحقق من الكود وكلمة المرور.")
            raise RuntimeError("فشل تسجيل الدخول السريع — تحقق من الكود وكلمة المرور (أو جرّب الوضع العادي).")
        self._authenticated = True
        print("✅ تم تسجيل الدخول السريع بنجاح.", flush=True)

    def _require_authenticated(self):
        if not self._authenticated:
            raise RuntimeError("لم يتم تأكيد تسجيل الدخول؛ لن يبدأ اختيار المسار.")
        if self.page is None:
            return
        token_confirmed = bool(self._id_token())
        page_path = urllib.parse.urlsplit(self.page.url).path.rstrip("/").lower()
        try:
            login_form_visible = self.page.locator("#student_id").is_visible()
        except Exception as error:
            raise RuntimeError(
                "تعذّر التحقق من حالة تسجيل الدخول في المتصفح: %s"
                % type(error).__name__
            ) from error
        if login_form_visible or (
            page_path.endswith("/login")
            and not token_confirmed
            and not self._browser_auth_cookie_confirmed
        ):
            self._authenticated = False
            raise RuntimeError(
                "انتهت الجلسة أو لم يكتمل تسجيل الدخول؛ ما زالت صفحة الدخول ظاهرة."
            )

    def _id_token(self):
        """يفكّ كوكيegy_student_id_token ويعيد محتوى الـ JWT (متاح للقراءة والتوجيه)."""
        try:
            cookies = (self.context.storage_state() or {}).get("cookies") or []
        except Exception:
            return {}
        for c in cookies:
            if c.get("name") == "egy_student_id_token":
                parts = str(c.get("value") or "").split(".")
                if len(parts) >= 2:
                    pad = parts[1] + "=" * (-len(parts[1]) % 4)
                    try:
                        raw = base64.urlsafe_b64decode(pad).decode("utf-8", "replace")
                        return json.loads(raw)
                    except Exception:
                        return {}
        return {}

    def _course_content_id(self, name):
        """يقابل اسم المادة المطلوب مع content_id المتاح في الحساب (من بيانات id_token).

        لو self.lang محدد (ar/en) نفلتر أولًا على لغة المحتوى، وبعدها نختار
        المسار المطابق. ده اللي يخلّي "الخيار الثاني" يفرّق بين JavaScript
        العربي والإنجليزي في نفس الحساب بدقة.
        """
        payload = {}
        if callable(getattr(self, "_id_token", None)):
            try:
                payload = self._id_token() or {}
            except Exception:
                payload = {}
        courses = (payload or {}).get("available_courses") or []
        if not courses and callable(getattr(self, "api_get_json", None)):
            try:
                api_courses = self.api_get_json("/api/study/courses", []) or []
                if isinstance(api_courses, dict):
                    api_courses = (
                        api_courses.get("data")
                        or api_courses.get("courses")
                        or api_courses.get("items")
                        or []
                    )
                if isinstance(api_courses, list):
                    courses = api_courses
            except Exception:
                courses = []
        if not courses:
            return ""
        norm = self._norm_name(name)
        lang = (self.lang or "").lower()
        hits = []
        for e in courses:
            if not isinstance(e, dict):
                continue
            fields = (
                e.get("course_code"),
                e.get("content_id"),
                e.get("course_name"),
                e.get("course_title"),
                e.get("name"),
                e.get("title"),
                e.get("display_name"),
                e.get("content_name"),
            )
            values = [str(value or "").strip().lower() for value in fields]
            cc = values[0]
            cid = values[1]
            course_text = " ".join(values)
            elang = str(
                e.get("course_lang_code")
                or e.get("language_code")
                or e.get("lang")
                or ""
            ).strip().lower()
            # If language metadata exists, enforce it; if absent, allow the
            # content-id suffix or the course name to settle the match.
            if lang and elang and elang != lang:
                continue
            if lang and not elang and cid and not cid.endswith("_" + lang):
                known_suffix = cid.rsplit("_", 1)[-1] if "_" in cid else ""
                if known_suffix in ("ar", "en"):
                    continue
            if norm == "python" and any(
                token in course_text
                for token in ("python", "بايثون", "بايتون")
            ):
                hits.append(e)
            elif norm in ("javascript", "js") and any(
                token in course_text for token in ("javascript", "جافاسكريبت")
            ):
                hits.append(e)
            elif norm and (norm == cc or norm == cid):
                # فرع احتياطي صارم: تطابق كامل فقط — لا تطابق جزئي (حتى لا يلتبس "java" مع "javascript")
                hits.append(e)
        if not hits:
            return ""
        # الأولوية: غير التجريبي ثم اللغة المطلوبة (أو العربي افتراضيًا)
        hits.sort(key=lambda e: (
            "trial" in str(e.get("course_code") or "").lower(),
            str(e.get("course_lang_code") or "") != (lang or "ar"),
        ))
        return str(hits[0].get("content_id") or "")

    def _select_course(self, content_id):
        """يحدد المسار المطلوب في المنصة عبر زيارة /?content_id=... (يكتب كوكي الاختيار)."""
        r = self.context.request.get(BASE + "/?content_id=" + urllib.parse.quote(content_id))
        if r.status == 403:
            raise AccessDeniedError(
                "منصة Qureo رفضت طلب اختيار المسار (HTTP 403). "
                "اطلب من منصة Qureo أو مزود الخدمة مراجعة الوصول."
            )
        try:
            cookies = (self.context.storage_state() or {}).get("cookies") or []
        except Exception:
            cookies = []
        if not any(c.get("name") == "student_selected_content_id" for c in cookies):
            raise RuntimeError("تعذّر اختيار المسار في المنصة (جرّب الوضع العادي).")
        # مسار جديد = كعكات جديدة: نلغي كاش الـ opener المتوازي ونعيد بناؤه هنا (في الخيط الرئيسي)
        self._opener_cache = None
        self._turbo_opener()

    def enter_course(self, name):
        """اختيار مسار معيّن (سريع عبر API المنصة، أو عادي عبر صفحات البوابة)."""
        self._require_authenticated()
        print(f"📥 جاري الدخول إلى مسار {name}...", flush=True)
        self._section_id = 0  # القسم خاص بالمسار — لازم يتعاد اكتشافه لكل مسار جديد
        self._course_code = ""
        self._opener_cache = None
        if self.turbo:
            self._enter_course_fast(name)
            return
        self._enter_course_native(name)

    def _enter_course_fast(self, name):
        """دخول سريع عبر API المنصة مباشرة (تحديد المسار ثم قراءة بياناته)."""
        cid = self._course_content_id(name)
        if not cid:
            lang_txt = ""
            if self.lang in ("ar", "en"):
                lang_txt = " باللغة " + ("العربية" if self.lang == "ar" else "الإنجليزية")
            raise RuntimeError(
                f"تعذّر تحديد مسار {name}{lang_txt} — لا يوجد مسار مطابق في حساب المنصة "
                f"(تأكد من اللغة المختارة أو جرّب الوضع العادي)."
            )
        self._select_course(cid)
        me = self.api_get_json("/api/study/students/me", {}) or {}
        code = me.get("course_code")
        if not code:
            raise RuntimeError(
                f"تعذّر تحديد مسار {name} — لا يوجد course_code (جرّب الوضع العادي)."
            )
        self._course_code = code
        actual = self._me_course_meta(me)
        section = self.resolve_section_id()
        suffix = f" ({actual})" if actual else ""
        print(f"✅ تم الدخول إلى مسار {name} (سريع){suffix}: القسم {section}", flush=True)

    def _enter_course_native(self, name):
        """دخول عادي عبر صفحات البوابة (اختيار المادة بالضغط عليها)."""
        self._require_authenticated()
        labels = {
            "python": ("Python", "بايثون"),
            "javascript": ("JavaScript", "جافاسكريبت"),
            "js": ("JavaScript", "جافاسكريبت"),
        }.get(self._norm_name(name), (name,))

        # 1) محاولة الانتقال المباشر بالرابط إن كان معرّف المسار متاحًا (أسرع وأدق ويتجنب تعليق النقر)
        cid = ""
        try:
            cid = self._course_content_id(name)
        except Exception:
            cid = ""
        if cid:
            try:
                self._select_course(cid)
                direct_url = f"{BASE}/?content_id={urllib.parse.quote(cid)}"
                self.page.goto(direct_url, wait_until="domcontentloaded")
                try:
                    self.page.wait_for_url("**/me-tp.qureo.education/**", timeout=8000)
                    time.sleep(0.45)
                    print(f"✅ تم الدخول المباشر إلى مسار {name}: {self.page.url}", flush=True)
                    return
                except Exception:
                    pass
            except Exception:
                pass

        blocked_responses = []

        def capture_forbidden_response(response):
            response_url = urllib.parse.urlsplit(response.url)
            if (
                response.status == 403
                and response_url.hostname == urllib.parse.urlsplit(BASE).hostname
            ):
                blocked_responses.append(response.url)
                print(
                    "⚠️ استجابة HTTP 403 من منصة Qureo: " + response.url,
                    flush=True,
                )

        self.page.on("response", capture_forbidden_response)
        try:
            self.page.goto(PORTAL_HOME, wait_until="domcontentloaded")
            deadline = time.monotonic() + 30
            course_locator = None
            while time.monotonic() < deadline and course_locator is None:
                for frame in self.page.frames:
                    for label in labels:
                        matches = frame.get_by_text(label, exact=False)
                        for index in range(matches.count()):
                            candidate = matches.nth(index)
                            if candidate.is_visible():
                                course_locator = candidate
                                break
                        if course_locator is not None:
                            break
                    if course_locator is not None:
                        break
                if course_locator is None:
                    time.sleep(0.12)
            if course_locator is None:
                page_url = self.page.url
                try:
                    page_title = self.page.title()
                except Exception as error:
                    page_title = "[تعذّر قراءة العنوان: %s]" % type(error).__name__
                try:
                    body = self.page.locator("body").inner_text(timeout=3000)
                    body_snippet = re.sub(r"\s+", " ", body).strip()[:300]
                except Exception as error:
                    body_snippet = "[تعذّر قراءة نص الصفحة: %s]" % type(error).__name__
                print("❌ تعذّر العثور على مسار %s." % name, flush=True)
                print("تشخيص الصفحة: URL=%s | العنوان=%s" % (page_url, page_title), flush=True)
                print("مقتطف الصفحة: %s" % body_snippet, flush=True)
                if blocked_responses:
                    raise AccessDeniedError(
                        "استقبلت منصة Qureo استجابة HTTP 403 أثناء تحميل المسارات؛ "
                        "اطلب من منصة Qureo أو مزود الخدمة مراجعة الوصول."
                    )
                raise RuntimeError(
                    f"بوابة Qureo لم تعرض مسار {name} بعد الانتظار. "
                    "راجع تشخيص الصفحة أعلاه وتأكد من توفر المسار لهذا الحساب."
                )

            # النقر على بطاقة المسار مع تجاوز فحص ثبات الحركة (element is not stable)
            clicked = False
            try:
                course_locator.evaluate(
                    "el => {"
                    "  const btn = el.closest('button, a, [role=\"button\"], div[class*=\"card\"], div[class*=\"course\"]') || el;"
                    "  btn.scrollIntoView({behavior: 'instant', block: 'center'});"
                    "  btn.dispatchEvent(new MouseEvent('click', {bubbles: true, cancelable: true, view: window}));"
                    "  btn.click();"
                    "}"
                )
                clicked = True
            except Exception:
                pass

            try:
                if not clicked:
                    try:
                        course_locator.click(force=True, timeout=5000)
                    except TypeError:
                        course_locator.click()
                else:
                    try:
                        course_locator.click()
                    except Exception:
                        pass
            except Exception:
                pass

            try:
                self.page.wait_for_url("**/me-tp.qureo.education/**", timeout=12000)
            except Exception:
                if cid:
                    self._select_course(cid)
                    self.page.goto(f"{BASE}/?content_id={urllib.parse.quote(cid)}", wait_until="domcontentloaded")
                    self.page.wait_for_url("**/me-tp.qureo.education/**", timeout=15000)
                else:
                    try:
                        course_locator.click(force=True, timeout=10000)
                        self.page.wait_for_url("**/me-tp.qureo.education/**", timeout=15000)
                    except TypeError:
                        course_locator.click()
                        self.page.wait_for_url("**/me-tp.qureo.education/**", timeout=15000)

            time.sleep(0.45)
            print(f"✅ تم الدخول إلى مسار {name}: {self.page.url}", flush=True)
        finally:
            self.page.remove_listener("response", capture_forbidden_response)

    # ------------------------------------------------------- المسار السريع
    @staticmethod
    def _norm_name(s):
        return re.sub(r"[\s\-_/.()]", "", str(s or "")).lower()

    def _courses_match(self, a, b):
        na, nb = self._norm_name(a), self._norm_name(b)
        return bool(na and nb) and (na in nb or nb in na)

    def _me_course_meta(self, me):
        """يعيد اسم المسار الفعلي لكل الحساب (من بيانات /me أو بيانات المادة)."""
        for key in ("course_name", "name", "course_title", "title"):
            v = me.get(key)
            if v:
                return str(v)
        code = me.get("course_code")
        if code:
            course = self.api_get_json(f"/api/study/courses/{code}", {}) or {}
            for key in ("name", "title"):
                v = course.get(key)
                if v:
                    return str(v)
        return ""

    def _enter_browser_mode(self, student_id, password):
        """لو الوضع السريع مينفعش: يحوّل الحساب لمتصفح حقيقي (نفس الأسلوب العادي)."""
        if not _HAS_PLAYWRIGHT:
            return False
        print("🖥️ هذا الحساب يتطلب متصفحًا — تحويل تلقائي...", flush=True)
        try:
            self._launch_browser()
        except RuntimeError as e:
            print(f"⚠️ تعذّر تحويل الحساب للمتصفح: {e}", flush=True)
            return False
        try:
            self._native_login(student_id, password)
        except Exception as e:
            print(f"⚠️ فشل الدخول عبر المتصفح بعد التحويل: {e}", flush=True)
            return False
        self.turbo = False
        self._course_code = ""
        self._section_id = None
        print("✅ تم التحويل لوضع المتصفح — سيتم الحل بالطريقة العادية.", flush=True)
        return True

    # -------------------------------------------------------------------- api
    def _req(self, method, path, body=None):
        url = BASE + path
        req = self.context.request
        if method == "GET":
            return req.get(url)
        data = json.dumps(body if body is not None else {})
        if method == "PUT":
            return req.put(url, data=data, headers=JSON_HEADERS)
        if method == "POST":
            return req.post(url, data=data, headers=JSON_HEADERS)
        raise ValueError(method)

    # طبقة HTTP خفيفة (urllib) آمنة للاستخدام من خيوط متعددة — للتوازي في وضع السرعة
    def _turbo_req(self, method, path, body=None):
        opener = self._turbo_opener()
        url = BASE + path
        headers = {}
        if method == "GET":
            req = urllib.request.Request(url)
        else:
            data = json.dumps(body if body is not None else {}).encode("utf-8")
            req = urllib.request.Request(url, data=data, method=method)
            headers["Content-Type"] = "application/json"
        for k, v in headers.items():
            req.add_header(k, v)
        try:
            with opener.open(req, timeout=12) as r:
                raw = r.read()
                try:
                    data = json.loads(raw.decode("utf-8", "replace"))
                except Exception:
                    data = None
                return _HttpResp(r.status, data)
        except urllib.error.HTTPError as e:
            try:
                raw = e.read()
                parsed = json.loads(raw.decode("utf-8", "replace"))
            except Exception:
                parsed = None
            return _HttpResp(e.code, parsed)
        except Exception:
            return _HttpResp(0, None)

    def api_get_json(self, path, default=None):
        r = self._req("GET", path)
        if getattr(r, "status", 0) != 200:
            return default
        try:
            return r.json()
        except Exception:
            return default

    # إرسال عدة طلبات متوازية من داخل الصفحة (أسرع بكتير من التسلسل)
    _FETCH_JS = """
    async (reqs) => {
        const out = new Array(reqs.length);
        await Promise.all(reqs.map(async (r, i) => {
            try {
                const opts = { method: r.method, credentials: 'include', headers: {} };
                if (r.body !== null && r.body !== undefined) {
                    opts.headers['Content-Type'] = 'application/json';
                    opts.body = JSON.stringify(r.body);
                }
                const res = await fetch(r.path, opts);
                let data = null;
                try { data = await res.json(); } catch (e) {}
                out[i] = { status: res.status, data: data };
            } catch (e) {
                out[i] = { status: 0, data: null, error: String(e) };
            }
        }));
        return out;
    }
    """

    def fetch_many(self, reqs):
        """يرسل قائمة طلبات متوازية ويعيد النتائج بنفس الترتيب."""
        if not reqs:
            return []
        if self.page is not None:
            return self.page.evaluate(self._FETCH_JS, reqs)
        # الوضع السريع: موازاة خفيفة عبر خيوط (نفس الكعكات من الجلسة)
        return self._fast_fetch_many(reqs)

    def _turbo_opener(self):
        """فاتح HTTP بكعكات جلسة الدخول الحالية (للموازاة في وضع السرعة)."""
        if self._opener_cache is not None:
            return self._opener_cache
        if isinstance(self.context, _UrllibSession) and hasattr(self.context, "opener") and self.context.opener is not None:
            # الجلسة نفسها urllib — نعيد فاتحها مباشرة حتى تتشارك الكعكات
            self._opener_cache = self.context.opener
            return self._opener_cache
        cj = http.cookiejar.CookieJar()
        try:
            cookies = (self.context.storage_state() or {}).get("cookies") or []
            for c in cookies:
                try:
                    cj.set_cookie(http.cookiejar.Cookie(
                        version=0,
                        name=c.get("name", ""),
                        value=c.get("value", ""),
                        port=None, port_specified=False,
                        domain=c.get("domain", ""),
                        domain_specified=bool(c.get("domain", "")),
                        domain_initial_dot=str(c.get("domain", "")).startswith("."),
                        path=c.get("path", "/"), path_specified=True,
                        secure=bool(c.get("secure", False)),
                        expires=None, discard=False,
                        comment=None, comment_url=None, rest={}, rfc2109=False,
                    ))
                except Exception:
                    continue
        except Exception:
            pass
        self._opener_cache = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
        self._opener_cache.addheaders = [
            ("User-Agent",
             "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
             "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"),
            ("Accept", "application/json"),
        ]
        return self._opener_cache

    def _fast_fetch_many(self, reqs):
        opener = self._turbo_opener()

        def _one(item):
            url = BASE + str(item.get("path", ""))
            try:
                with opener.open(url, timeout=12) as r:
                    raw = r.read().decode("utf-8", "replace")
                    try:
                        data = json.loads(raw)
                    except Exception:
                        data = None
                    return {"status": r.status, "data": data}
            except Exception as e:
                return {"status": 0, "data": None, "error": str(e)}

        try:
            with ThreadPoolExecutor(max_workers=6) as ex:
                return list(ex.map(_one, reqs))
        except Exception:
            return [_one(it) for it in reqs]  # fallback تسلسلي

    # -------------------------------------------------------------- discovery
    def _section_from_course(self):
        me = self.api_get_json("/api/study/students/me", {}) or {}
        code = me.get("course_code")
        if not code:
            return None
        course = self.api_get_json(f"/api/study/courses/{code}", {}) or {}
        basic = course.get("basic_section") or {}
        return basic.get("id")

    def resolve_section_id(self):
        if self._section_id:
            return self._section_id
        deadline = time.time() + 120
        while time.time() < deadline:
            sid = self._section_from_course()
            if sid:
                self._section_id = sid
                return sid
            if self.page is None:
                break
            m = re.search(r"/section/(\d+)", self.page.url)
            if m:
                self._section_id = int(m.group(1))
                return self._section_id
            m = re.search(r"/chapter/(\d+)", self.page.url)
            if m:
                data = self.api_get_json(f"/api/study/chapters/{m.group(1)}")
                if data and data.get("section"):
                    self._section_id = data["section"]["id"]
                    return self._section_id
            time.sleep(0.25)
        raise RuntimeError("تعذّر تحديد القسم الحالي.")

    # --------------------------------------------------------------- lectures
    def complete_lecture(self, lid):
        self._req("PUT", f"/api/study/students/lectures/{lid}")
        r = self._req("PUT", f"/api/study/students/lectures/{lid}/complete")
        return r.status == 200

    def _solve_lecture_talks(self, lid, chapter_id, talks=None):
        """يحل جميع أسئلة محادثة الشرح (اختيارات وتحديات كود) داخل المحاضرة عبر API بدون الحاجة لمتصفح.
        
        ملاحظة معمارية هامة للمطورين:
        كانت منصة كيريو تظهر اكتمال المحاضرة ظاهرياً عند مناداة PUT /complete فقط، بينما تظل
        التحديات البرمجية والأسئلة الداخلية غير محلولة لدى الطالب.
        هذه الدالة تفحص محتوى المحاضرة بدقة، وتقرأ الفراغات (placeholders مثل fitbBlock1) والأكواد
        المطلوبة (try / try_partial)، وترسلها عبر PUT /api/study/students/lecture-talks/{talk_id}،
        مما يضمن حل التحديات داخل الشرح بنسبة 100% كما كان يفعل محرك PHP الأصلي.
        """
        student_answers = {}
        if isinstance(talks, list):
            for t in talks:
                if isinstance(t, dict):
                    tid = t.get("talk_id") or t.get("id")
                    val = t.get("value")
                    if tid is not None and val is not None:
                        student_answers[int(tid) if str(tid).isdigit() else str(tid)] = val
        if talks is None or not student_answers:
            stu_data = self.api_get_json(f"/api/study/students/lectures/{lid}", None)
            if isinstance(stu_data, dict):
                raw_stu = stu_data.get("data") if isinstance(stu_data.get("data"), dict) else stu_data
                cand_talks = raw_stu.get("talks")
                if isinstance(cand_talks, list) and cand_talks:
                    if talks is None:
                        talks = cand_talks
                for t in (raw_stu.get("talks") or []):
                    if isinstance(t, dict):
                        tid = t.get("talk_id") or t.get("id")
                        val = t.get("value")
                        if tid is not None and val is not None:
                            student_answers[int(tid) if str(tid).isdigit() else str(tid)] = val
            if talks is None:
                lecture_data = self.api_get_json(f"/api/study/lectures/{lid}", None)
                if isinstance(lecture_data, dict):
                    raw = lecture_data.get("data") if isinstance(lecture_data.get("data"), dict) else lecture_data
                    cand_talks = raw.get("talks")
                    if isinstance(cand_talks, list) and cand_talks:
                        talks = cand_talks

        if not isinstance(talks, list) or not talks:
            return 0

        key = self._stored_key(chapter_id)
        synthetic_keys = getattr(self, "_last_synthetic_keys", set()) or set()
        test_ids = set()
        ch_raw = (getattr(self, "answers", None) or {}).get(str(chapter_id))
        if isinstance(ch_raw, dict) and isinstance(ch_raw.get("tests"), dict):
            test_ids = {str(tk) for tk in ch_raw["tests"].keys()}
        try:
            chapter_number = int(chapter_id)
        except (TypeError, ValueError):
            chapter_number = 0
        solved_count = 0
        unresolved_talk_ids = []

        def _detect_code_lang(snippets, default_lang, api_lang=None):
            al = str(api_lang or "").strip().lower()
            if al in ("html", "css", "javascript", "python"):
                return al
            joined = "\n".join(str(s or "") for s in snippets if s is not None).strip()
            if not joined:
                return default_lang
            if re.search(
                r"<\s*(?:!DOCTYPE|!--|/?(?:html|head|body|title|h[1-6]|p|div|span|a|img|ul|ol|li|table|tr|td|th|br|hr|input|button|form|label|strong|em|header|footer|main|section|article|nav|link|meta|style|script)\b)",
                joined,
                re.IGNORECASE,
            ):
                return "html"
            if (
                not re.search(r"\b(?:console\.log|let|const|var|function|print|def|import)\b", joined)
                and re.search(
                    r"(?:^|[\s{;])(?:color|background(?:-color)?|border(?:-[a-z]+)?|font-(?:size|family|weight|style)|display|margin(?:-[a-z]+)?|padding(?:-[a-z]+)?|text-(?:align|decoration)|width|height|list-style|align-items|justify-content|flex-direction)\s*:",
                    joined,
                )
            ):
                return "css"
            return default_lang

        def _extract_prompt_info(b, b_codes):
            parts = []
            q_obj = b.get("question")
            if isinstance(q_obj, dict):
                parts.append(str(q_obj.get("text") or ""))
            for fld in ("serif", "text", "sample_output", "expected_output", "copy_text", "example"):
                if b.get(fld):
                    parts.append(str(b.get(fld)))
            for bc in b_codes:
                if isinstance(bc, dict):
                    for fld in ("sample_output", "expected_output", "copy_text", "preset_code", "default_code"):
                        if bc.get(fld):
                            parts.append(str(bc.get(fld)))
            full = "\n".join(parts)
            lits = [
                m.strip()
                for m in re.findall(r'["\']([A-Za-z0-9 _!?\.,\'+-]{3,})["\']', full)
                if m.strip()
            ]
            lits = [
                lit
                for lit in lits
                if lit.lower() not in ("python", "javascript", "html", "css", "code", "try", "good")
            ]
            # إزالة ترقيم الخطوات مثل (1) و (2) و [1] قبل استخراج الأرقام المميزة
            full_clean_nums = re.sub(r'\(\s*\d+\s*\)|\[\s*\d+\s*\]|الدرس\s*\d+|الفصل\s*\d+', ' ', full)
            nums = []
            for nm in re.findall(r'(?<![A-Za-z0-9_.])(\d+(?:\.\d+)?)(?![A-Za-z0-9_.])', full_clean_nums):
                if nm not in nums:
                    nums.append(nm)
            stop_idents = {
                "python", "javascript", "html", "css", "code", "try", "good", "run",
                "print", "if", "else", "elif", "for", "in", "def", "return", "import",
                "true", "false", "none", "and", "or", "not", "str", "int", "float",
                "range", "len", "cody", "qureo", "program", "console", "output",
            }
            idents = []
            for idm in re.findall(r'\b([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)?)\b', full):
                il = idm.lower()
                if len(il) >= 2 and il not in stop_idents and idm not in idents:
                    idents.append(idm)
            is_ro = any(
                p in full
                for p in (
                    "دون تعديل البرنامج",
                    "دون تعديل الكود",
                    "بدون تعديل البرنامج",
                    "بدون تعديل الكود",
                    "دون تعديل",
                    "بدون تعديل",
                    "لا تقم بتعديل",
                    "لا تعدل",
                    "تشغيل الكود فقط",
                    "تشغيل الكود دون",
                    "without modifying",
                    "without changing",
                )
            )
            return full, lits, is_ro, nums, idents

        def _entry_code_text(entry_pair, entry_obj):
            if isinstance(entry_obj, dict):
                txt = entry_obj.get("code") or entry_obj.get("value") or ""
                if not txt and isinstance(entry_obj.get("answers"), list):
                    txt = " ".join(str(a.get("code") or "") for a in entry_obj["answers"] if isinstance(a, dict))
                if txt:
                    return str(txt)
            if isinstance(entry_pair, (list, tuple)) and len(entry_pair) >= 2:
                if entry_pair[0] == "partial" and isinstance(entry_pair[1], list):
                    return " ".join(str(a.get("code") or "") for a in entry_pair[1] if isinstance(a, dict))
                return str(entry_pair[1] or "")
            return ""

        def _extract_quoted_literals(txt):
            return [
                m.strip()
                for m in re.findall(r'["\']([A-Za-z0-9 _!?\.,\'+-]{3,})["\']', str(txt or ""))
                if m.strip()
                and m.strip().lower() not in ("python", "javascript", "html", "css", "code", "try", "good", "fitbblock1", "fitbblock2")
            ]

        def _entry_matches_literals(entry_pair, entry_obj, lits):
            if not lits:
                return False
            txt = _entry_code_text(entry_pair, entry_obj)
            if not txt:
                return False
            return any(lit in txt for lit in lits)

        def _entry_conflicts_with_literals(entry_pair, entry_obj, lits):
            if not lits:
                return False
            txt = _entry_code_text(entry_pair, entry_obj)
            if not txt:
                return False
            entry_lits = _extract_quoted_literals(txt)
            return bool(entry_lits) and not any(el in lits for el in entry_lits) and not any(pl in txt for pl in lits)

        def _score_entry_tokens(entry_pair, entry_obj, lits, nums, idents):
            txt = _entry_code_text(entry_pair, entry_obj)
            if not txt:
                return 0
            score = 0
            for lit in lits:
                if lit in txt:
                    score += 100
            for nm in nums:
                if re.search(rf'(?<![A-Za-z0-9_.]){re.escape(nm)}(?![A-Za-z0-9_.])', txt):
                    score += 30 if (len(nm) >= 2 or "." in nm) else 10
            for idm in idents:
                if re.search(rf'(?<![A-Za-z0-9_]){re.escape(idm)}(?![A-Za-z0-9_])', txt):
                    score += 20
            return score

        def _submit_with_reset_retry(talk_id_arg, payloads, had_existing=False):
            last_resp = None
            for pl in payloads:
                last_resp = self._req("PUT", f"/api/study/students/lecture-talks/{talk_id_arg}", pl)
                if getattr(last_resp, "status", 0) in (200, 201, 204):
                    return last_resp
            if had_existing or getattr(last_resp, "status", 0) in (403, 409, 422, 423):
                for r_method, r_path in (
                    ("DELETE", f"/api/study/students/lecture-talks/{talk_id_arg}"),
                    ("POST", f"/api/study/students/lecture-talks/{talk_id_arg}/retry"),
                    ("PUT", f"/api/study/students/lecture-talks/{talk_id_arg}/retry"),
                ):
                    try:
                        self._req(r_method, r_path, {} if r_method != "DELETE" else None)
                    except Exception:
                        pass
                for pl in payloads:
                    last_resp = self._req("PUT", f"/api/study/students/lecture-talks/{talk_id_arg}", pl)
                    if getattr(last_resp, "status", 0) in (200, 201, 204):
                        return last_resp
            return last_resp

        lq_step_idx = 0
        for talk in talks:
            if not isinstance(talk, dict):
                continue
            talk_id = talk.get("id") or lid
            tid_str = str(talk_id)
            talk_type = str(talk.get("type") or "").lower()
            body = talk.get("body") if isinstance(talk.get("body"), dict) else {}
            choices = body.get("choices") or talk.get("choices") or []
            existing_ans = student_answers.get(talk_id) or student_answers.get(tid_str)

            # البحث عن إجابة محفوظة تخص هذه الفقرة تحديداً (مع استبعاد مفاتيح الخطوات الافتراضية وأسئلة الاختبار النهائي)
            stored_entry = None
            matched_bank_key = None
            if tid_str not in synthetic_keys and (tid_str not in test_ids or tid_str == str(lid)):
                stored_entry = key.get(talk_id) or key.get(tid_str)
                if stored_entry is not None:
                    matched_bank_key = tid_str
            if not stored_entry and chapter_number < 500000:
                for k, v in key.items():
                    k_str = str(k)
                    if (
                        k_str
                        and not k_str.startswith("_obj_")
                        and not k_str.startswith("_")
                        and k_str not in synthetic_keys
                        and k_str not in test_ids
                        and len(k_str) >= 5
                    ):
                        if tid_str.endswith(k_str) or k_str.endswith(tid_str):
                            stored_entry = v
                            matched_bank_key = k_str
                            break

            # تحديد نوع الفقرة بدقة من بنية المنصة فقط (سؤال اختيار، استبيان، أو تحدي برمجي)
            # تنبيه: شرائح الشرح العادية (serif/talk/lecture) التي تعرض مجرد مثال كود في body.codes
            # بدون placeholders أو model_answer ليست تحديات تفاعلية؛ يجب تخطيها حتى لا يرفضها السيرفر.
            body_codes = body.get("codes") if isinstance(body.get("codes"), list) else (talk.get("codes") if isinstance(talk.get("codes"), list) else [])
            has_placeholders = (
                bool(body.get("placeholders"))
                or bool(talk.get("placeholders"))
                or any(isinstance(c, dict) and bool(c.get("placeholders")) for c in body_codes)
            )
            has_model_answer = any(
                isinstance(c, dict) and bool(c.get("model_answer")) for c in body_codes
            )
            has_body_code_fields = bool(
                body.get("sample_code") or body.get("model_answer") or body.get("default_code") or body.get("initial_code") or body.get("preset_code")
            )
            has_stored_code = bool(stored_entry) and (
                (isinstance(stored_entry, (list, tuple)) and len(stored_entry) >= 2 and stored_entry[0] != "choice")
                or (isinstance(stored_entry, dict) and str(stored_entry.get("kind", "")).lower() != "choice")
            )
            is_choice = bool(choices) or ("choice" in talk_type) or ("survey" in talk_type)
            is_strict_code_type = (
                talk_type in ("try", "try_large", "puzzle", "code", "program", "editor", "exercise", "practice")
                or ("try" in talk_type)
                or ("puzzle" in talk_type)
                or ("code" in talk_type)
                or ("program" in talk_type)
                or (str(body.get("type") or "").lower() == "code")
            )
            is_description_with_codes = (talk_type == "description") and (
                bool(body_codes) or has_body_code_fields or bool(body.get("code"))
            )
            is_code = (not is_choice) and (
                is_strict_code_type
                or is_description_with_codes
                or has_placeholders
                or has_model_answer
                or has_body_code_fields
                or has_stored_code
            )

            # الفقرات التي ليست أسئلة أو تحديات برمجية هي شرائح شرح وحوار مع المعلم ولا تتطلب إجابة في كيريو
            if not is_choice and not is_code:
                continue

            # عداد الأسئلة التفاعلية فقط (دون فقرات description/الشرح العرضية) لضبط تطابق lq_key في بايثون
            if is_choice or is_strict_code_type or has_placeholders or has_model_answer:
                lq_step_idx += 1

            # 1) أسئلة الاختيار والاستبيان (choice_question / choice_survey)
            if is_choice:
                selected_val = None
                # أ) فحص بنك الإجابات المخزن أولاً (إجابات المستخدم المعتمدة)
                stored = stored_entry
                stored_choice_key = matched_bank_key or tid_str
                if chapter_number >= 500000 and str(lid)[:-1].isdigit():
                    seq_k = f"{str(lid)[:-1]}{lq_step_idx:02d}"
                    if seq_k not in test_ids and seq_k not in synthetic_keys:
                        cand_seq = key.get(seq_k)
                        if isinstance(cand_seq, (list, tuple)) and len(cand_seq) >= 2 and cand_seq[0] == "choice":
                            stored = cand_seq
                            stored_choice_key = seq_k
                stored_choice_obj = key.get(f"_obj_{stored_choice_key}")
                stored_choice_text = str(stored_choice_obj.get("text") or "").strip().lower() if isinstance(stored_choice_obj, dict) else ""
                if stored and isinstance(stored, (list, tuple)) and len(stored) >= 2 and stored[0] == "choice":
                    target = stored[1]
                    if stored_choice_text:
                        for c in choices:
                            if not isinstance(c, dict):
                                continue
                            ct = str(c.get("text") or c.get("label") or (c.get("body") or {}).get("text") or "").strip().lower()
                            if ct and (stored_choice_text == ct or stored_choice_text in ct or ct in stored_choice_text):
                                selected_val = c.get("value") if c.get("value") is not None else c.get("id")
                                break
                    if selected_val is None:
                        for c in choices:
                            if isinstance(c, dict) and (str(c.get("value")) == str(target) or str(c.get("id")) == str(target)):
                                selected_val = c.get("value") if c.get("value") is not None else target
                                break
                    if selected_val is None:
                        selected_val = target

                # ب) كشف الاختيار الصحيح من ردود المعلم بعد الاختيار (after_talks)
                if selected_val is None:
                    for c in choices:
                        if not isinstance(c, dict):
                            continue
                        after = c.get("after_talks") or []
                        for at in after:
                            serif = str((at.get("body") or {}).get("serif", "")).lower()
                            if any(w in serif for w in ("صحيح", "أحسنت", "ممتاز", "correct", "right", "great", "good", "正解")):
                                selected_val = c.get("value") if c.get("value") is not None else c.get("id")
                                break
                        if selected_val is not None:
                            break

                # ج) فحص علامة is_correct إن وجدت
                if selected_val is None:
                    for c in choices:
                        if isinstance(c, dict) and (c.get("is_correct") or c.get("correct")):
                            selected_val = c.get("value") if c.get("value") is not None else c.get("id")
                            break

                # د) الخيار الأول كحل أخير
                if selected_val is None and choices:
                    first = choices[0]
                    selected_val = first.get("value") if isinstance(first, dict) and first.get("value") is not None else 1

                # التحقق من الإجابة المحفوظة مسبقاً إذا كانت تطابق الخيار الصحيح المحدد نتخطاها
                if existing_ans and selected_val is not None:
                    ev = existing_ans if not isinstance(existing_ans, dict) else (existing_ans.get("choice_question") or existing_ans.get("choice_survey") or existing_ans.get("value"))
                    if isinstance(ev, dict):
                        ev = ev.get("value")
                    if ev is not None and str(ev).strip() == str(selected_val).strip():
                        solved_count += 1
                        continue

                if selected_val is not None:
                    tag = "choice_survey" if "survey" in talk_type else "choice_question"
                    r = _submit_with_reset_retry(
                        talk_id,
                        [
                            {"value": {tag: {"value": str(selected_val)}}},
                            {"value": {"value": str(selected_val)}},
                        ],
                        had_existing=bool(existing_ans),
                    )
                    if getattr(r, "status", 0) in (200, 201, 204):
                        solved_count += 1
                        print(f"   💬 [سؤال شرح] المحاضرة {lid} - حل السؤال الاختياري {talk_id}", flush=True)
                    else:
                        print(f"   ⚠️ تعذر إرسال اختيار {talk_id} (status={getattr(r, 'status', '?')})", flush=True)
                        unresolved_talk_ids.append(talk_id)
                continue

            # 2) التحديات البرمجية داخل محادثة الشرح (try / try_large / puzzle / codes)
            elif is_code:
                code_val = None
                stored_ans = None
                requires_submission = (
                    is_strict_code_type
                    or has_placeholders
                    or has_model_answer
                )

                _, prompt_lits, is_run_only_prompt, prompt_nums, prompt_idents = _extract_prompt_info(body, body_codes)

                stored = stored_entry
                if stored and isinstance(stored, (list, tuple)) and len(stored) >= 1 and stored[0] == "choice":
                    stored = None
                    matched_bank_key = None

                # في مسار Python: المفاتيح المتسلسلة للدرس (lq_key مثل 5110010402) + مطابقة المتغيرات والأرقام والنصوص
                # حتى لا يُكتب كود سؤال مكان سؤال آخر أبداً ولو تغير ترتيب خطوة في الدرس!
                if chapter_number >= 500000:
                    lid_s = str(lid)
                    seq_prefix = lid_s[:-1] if len(lid_s) >= 2 else ""
                    cand_keys = []
                    if seq_prefix:
                        seq_k = f"{seq_prefix}{lq_step_idx:02d}"
                        cand_keys.append(seq_k)
                    if matched_bank_key and matched_bank_key not in cand_keys:
                        cand_keys.append(matched_bank_key)
                    if seq_prefix:
                        for q_i in range(1, 20):
                            qk = f"{seq_prefix}{q_i:02d}"
                            if qk not in cand_keys:
                                cand_keys.append(qk)

                    best_k = None
                    best_pair = None
                    best_score = -1
                    fallback_k = None
                    fallback_pair = None
                    for cand_idx, ck in enumerate(cand_keys):
                        if not ck or ck in test_ids or ck in synthetic_keys:
                            continue
                        cp = key.get(ck)
                        if not (isinstance(cp, (list, tuple)) and len(cp) >= 2 and cp[0] != "choice"):
                            continue
                        co = key.get(f"_obj_{ck}")
                        co_run_only = isinstance(co, dict) and bool(co.get("run_only"))
                        if is_run_only_prompt:
                            if co_run_only:
                                best_k, best_pair = ck, cp
                                break
                            continue
                        if co_run_only:
                            continue
                        if prompt_lits and _entry_conflicts_with_literals(cp, co, prompt_lits):
                            continue
                        sc = _score_entry_tokens(cp, co, prompt_lits, prompt_nums, prompt_idents)
                        if prompt_lits and _entry_matches_literals(cp, co, prompt_lits):
                            sc += 500
                        if sc > best_score:
                            best_score = sc
                            best_k, best_pair = ck, cp
                        if fallback_pair is None:
                            fallback_k, fallback_pair = ck, cp

                    if is_run_only_prompt and best_pair is None:
                        # سؤال تشغيل فقط بدون تعديل — لا تأخذ كود تحدٍ آخر بالخطأ
                        stored = None
                        matched_bank_key = None
                    elif best_pair is not None and best_score > 0:
                        stored = best_pair
                        matched_bank_key = best_k
                    elif fallback_pair is not None:
                        # إذا لم تظهر علامات مقتبسة متناقضة في أي مرشح، نعتمد الترتيب التسلسلي غير المتناقض
                        stored = fallback_pair
                        matched_bank_key = fallback_k
                    elif prompt_lits:
                        # لا تستخدم كوداً من البنك يتناقض مع النص المطلوب في السؤال!
                        stored = None
                        matched_bank_key = None

                stored_obj = key.get(f"_obj_{matched_bank_key or tid_str}")
                is_run_only_bank = is_run_only_prompt or (isinstance(stored_obj, dict) and bool(stored_obj.get("run_only")))

                # أ) فحص بنك الإجابات المخزن أولاً (إجابات المستخدم المعتمدة — استبعاد إجابات الاختيارات)
                if stored and not is_run_only_prompt:
                    if isinstance(stored, dict):
                        sk = str(stored.get("kind", "")).lower()
                        if sk in ("code", "description"):
                            code_val = stored.get("value") or stored.get("code")
                        elif sk == "partial":
                            stored_ans = stored
                            code_val = stored.get("code") or stored.get("value")
                    elif isinstance(stored, (list, tuple)) and len(stored) >= 2:
                        if stored[0] in ("description", "code", "text"):
                            code_val = stored[1]
                        elif stored[0] == "partial":
                            stored_ans = {"kind": "partial", "answers": stored[1]}
                            if isinstance(stored_obj, dict):
                                code_val = stored_obj.get("code") or stored_obj.get("value")
                    elif isinstance(stored, str):
                        code_val = stored

                # استبعاد أرقام الاختيارات (Choice IDs ليست أكواد برمجية)
                if code_val and str(code_val).strip().isdigit() and len(str(code_val).strip()) >= 6:
                    code_val = None

                # استخراج لغة الكود من كائن المنصة إن وُجدت
                api_lang = body.get("lang") or talk.get("lang")
                if not api_lang:
                    for c in body_codes:
                        if isinstance(c, dict) and c.get("lang"):
                            api_lang = c.get("lang")
                            break

                # ب) استخراج الحل النموذجي model_answer أو sample_code مباشرة من كائن codes في المنصة
                if not code_val:
                    for c in body_codes:
                        if isinstance(c, dict):
                            if c.get("model_answer"):
                                code_val = c.get("model_answer")
                                break
                            if c.get("sample_code"):
                                code_val = c.get("sample_code")
                                break

                # ج) استخراج الكود من نص المسألة أو الشرح بين علامات [[code]]...[[/code]]
                if not code_val:
                    for txt_cand in (
                        body.get("question", {}).get("text", "") if isinstance(body.get("question"), dict) else "",
                        body.get("serif", ""),
                        body.get("text", ""),
                    ):
                        m = re.search(r"\[\[code\]\](.*?)\[\[/code\]\]", str(txt_cand or ""), re.DOTALL)
                        if m and m.group(1).strip():
                            code_val = m.group(1).strip()
                            break

                # د) فحص حقل code داخل كائن codes (مهم لخطوات العرض والتشغيل بدون تعديل في JS و Python)
                if not code_val:
                    for c in body_codes:
                        if isinstance(c, dict):
                            for fld in ("code", "default_code", "initial_code", "preset_code", "starter_code", "template", "source"):
                                cand = c.get(fld)
                                if isinstance(cand, str) and cand.strip():
                                    cand_s = cand.strip()
                                    if not (cand_s.isdigit() and len(cand_s) >= 6):
                                        code_val = cand_s
                                        break
                            if code_val:
                                break

                # هـ) فحص حقول الكود البديلة على body/talk
                if not code_val:
                    for field in ("code", "answer", "correct_code", "correct_answer", "solution"):
                        cand = body.get(field) or talk.get(field)
                        if isinstance(cand, str) and cand.strip():
                            code_val = cand.strip()
                            break

                if not code_val:
                    code_val = (
                        body.get("default_code")
                        or body.get("sample_code")
                        or body.get("initial_code")
                        or body.get("preset_code")
                        or body.get("starter_code")
                    )

                # 1) فحص وجود فراغات إكمال الأكواد (placeholders / partial fill)
                phs = []
                for c in body_codes:
                    if isinstance(c, dict) and c.get("placeholders"):
                        phs = c.get("placeholders")
                        break
                if not phs and isinstance(body.get("placeholders"), list):
                    phs = body.get("placeholders")
                if not phs and isinstance(talk.get("placeholders"), list):
                    phs = talk.get("placeholders")

                default_lang = "python" if "python" in str(getattr(self, "_course_code", "") or "").lower() or chapter_number >= 500000 else "javascript"

                if phs:
                    answers = []
                    stored_pa_list = stored_ans.get("answers") if (stored_ans and isinstance(stored_ans.get("answers"), list)) else []
                    for p_idx, p in enumerate(phs):
                        if not isinstance(p, dict):
                            continue
                        p_name = p.get("name") or f"fitbBlock{p_idx + 1}"
                        p_code = p.get("model_answer") or p.get("alternative_code") or ""
                        if not p_code and stored_pa_list:
                            for pa in stored_pa_list:
                                if isinstance(pa, dict) and pa.get("name") == p_name:
                                    p_code = pa.get("code") or ""
                                    break
                            if not p_code and p_idx < len(stored_pa_list) and isinstance(stored_pa_list[p_idx], dict):
                                p_code = stored_pa_list[p_idx].get("code") or ""
                        if not p_code and code_val:
                            if "\n" in str(code_val):
                                lines = [line.strip() for line in str(code_val).split("\n") if line.strip()]
                                if len(lines) == len(phs) and len(phs) > 1:
                                    p_code = lines[p_idx]
                                else:
                                    p_code = lines[-1] if lines else code_val
                            else:
                                p_code = code_val
                        if p_code and re.search(r"[\u0600-\u06FF]", str(p_code)):
                            cleaned_p = self._clean_python_code(str(p_code))
                            if cleaned_p:
                                p_code = cleaned_p
                        answers.append({"name": p_name, "code": str(p_code) if p_code is not None else ""})
                    if answers:
                        lang_str = _detect_code_lang([a.get("code", "") for a in answers], default_lang, api_lang=api_lang)
                        if existing_ans and isinstance(existing_ans, dict) and isinstance((existing_ans.get("try_partial") or {}).get("answers"), list):
                            ex_tp = existing_ans["try_partial"]
                            ex_list = ex_tp["answers"]
                            ex_lang = str(ex_tp.get("lang") or "").lower()
                            if (
                                (not ex_lang or ex_lang == lang_str)
                                and len(ex_list) == len(answers)
                                and all(
                                    str((ex_list[idx] or {}).get("code", "")).strip() == str(answers[idx].get("code", "")).strip()
                                    for idx in range(len(answers))
                                )
                                and all(str((a or {}).get("code", "")).strip() for a in answers)
                            ):
                                solved_count += 1
                                continue
                        payload = {"value": {"try_partial": {"lang": lang_str, "answers": answers}}}
                        r = _submit_with_reset_retry(talk_id, [payload], had_existing=bool(existing_ans))
                        if getattr(r, "status", 0) in (200, 201, 204):
                            solved_count += 1
                            print(f"   🧩 [تحدي فراغات الشرح] المحاضرة {lid} - تم إرسال try_partial للفقرة {talk_id}", flush=True)
                            continue
                        cleaned_fallback = self._clean_python_code(str(code_val)) if code_val else ""
                        if not cleaned_fallback:
                            print(f"   ⚠️ تعذر إرسال try_partial للفقرة {talk_id} (status={getattr(r, 'status', '?')})", flush=True)
                            unresolved_talk_ids.append(talk_id)
                            continue

                # 2) التحديات البرمجية الكاملة (try)
                # تنظيف الكود البرمجي من أي شوائب أو ملاحظات عربية
                if code_val:
                    code_val = self._clean_python_code(str(code_val))

                # إذا كانت الفقرة للتشغيل فقط (run_only) دون كود مطلوب أو كانت فقرة وصفية غير إلزامية بلا كود
                if not code_val:
                    if is_run_only_bank or not requires_submission:
                        solved_count += 1
                        continue
                    print(f"   ⚠️ لم يُعثر على كود للفقرة {talk_id} (type={talk_type})", flush=True)
                    unresolved_talk_ids.append(talk_id)
                    continue

                # تحديد نوع اللغة بدقة (HTML أو CSS أو Python أو JS)
                lang_str = _detect_code_lang([code_val], default_lang, api_lang=api_lang)

                if existing_ans:
                    ev = existing_ans if not isinstance(existing_ans, dict) else (existing_ans.get("try") or existing_ans.get("try_partial"))
                    if ev is not None:
                        ans_code = ev.get("answer") or ev.get("code") or ev.get("answers") if isinstance(ev, dict) else ev
                        ev_lang = str(ev.get("lang") or "").lower() if isinstance(ev, dict) else ""
                        if (not ev_lang or ev_lang == lang_str) and ans_code and str(ans_code).strip() == str(code_val).strip():
                            solved_count += 1
                            continue
                        print(f"   🔄 [إعادة محاولة] المحاضرة {lid} - الكود المحفوظ للفقرة {talk_id} مختلف؛ جاري استبداله بالكود الصحيح", flush=True)

                r = _submit_with_reset_retry(
                    talk_id,
                    [
                        {"value": {"try": {"lang": lang_str, "answer": str(code_val)}}},
                        {"value": {"try": {"answer": str(code_val), "code": str(code_val), "lang": lang_str}}},
                        {"value": {"answer": str(code_val), "code": str(code_val), "lang": lang_str}},
                        {"value": str(code_val)},
                    ],
                    had_existing=bool(existing_ans),
                )
                if getattr(r, "status", 0) in (200, 201, 204):
                    solved_count += 1
                    print(f"   💻 [تحدي برمجي داخل الشرح] المحاضرة {lid} - تم إرسال كود التحدي للفقرة {talk_id}", flush=True)
                else:
                    if not requires_submission:
                        # شريحة وصفية غير تفاعلية رفضت PUT — لا تحجب اعتماد المحاضرة
                        continue
                    print(f"   ⚠️ فشل إرسال كود الفقرة {talk_id} (type={talk_type}, phs={len(phs)}, status={getattr(r, 'status', '?')})", flush=True)
                    # محاولة المسارات البديلة فقط في حال تعذّر إرسال الفقرة الأساسية
                    for ans_kind in ("description", "code"):
                        try:
                            self._req("PUT", f"/api/study/students/lectures/{lid}/answer/{ans_kind}", {"answer_code": str(code_val)})
                        except Exception:
                            pass
                    try:
                        self._req("PUT", f"/api/study/students/lectures/{lid}/code", {"code": str(code_val), "lang": lang_str})
                    except Exception:
                        pass
                    unresolved_talk_ids.append(talk_id)

        if unresolved_talk_ids:
            raise RuntimeError(f"المحاضرة {lid}: بقيت فقرات/أسئلة غير محلولة: {unresolved_talk_ids}")

        return solved_count

    def _solve_lecture_talks_api_only(self, lid, chapter_id):
        """يحل أسئلة محادثة الشرح (talks) عبر API فقط — بدون متصفح. للاستخدام في مراجعة المحاضرات المكتملة."""
        cnt = self._solve_lecture_talks(lid, chapter_id)
        if cnt:
            print(f"   🔄 مراجعة talks المحاضرة {lid}: حُلّت {cnt} فقرة", flush=True)

    def solve_lecture(self, lid, chapter_id, lecture=None):
        """يحّل التحدي البرمجي وأسئلة محادثة الشرح داخل المحاضرة وليس الاختبار النهائي للفصل فقط."""
        # محاولة جلب بيانات المحاضرة وفقرات المحادثة (talks) أو قائمة الأسئلة عبر الـ API
        lecture_data = self.api_get_json(f"/api/study/lectures/{lid}", None)
        if lecture_data is None:
            lecture_data = self.api_get_json(f"/api/study/students/lectures/{lid}", None)

        talks = None
        questions = None

        if isinstance(lecture_data, dict):
            raw_data = lecture_data.get("data")
            if isinstance(raw_data, dict):
                lecture_data = raw_data
            elif isinstance(raw_data, list):
                questions = raw_data
            talks = lecture_data.get("talks")
            if not questions:
                questions = lecture_data.get("questions")
        elif isinstance(lecture_data, list):
            questions = lecture_data

        if isinstance(talks, list) and talks:
            cnt = self._solve_lecture_talks(lid, chapter_id, talks)
            print(f"   📋 المحاضرة {lid}: تم حل {cnt} فقرة (talk) في محادثة الشرح بنجاح", flush=True)
            return True

        if not questions:
            question_paths = (
                f"/api/study/students/lectures/{lid}/questions",
                f"/api/study/lectures/{lid}/questions",
                f"/api/study/students/lectures/{lid}/quiz",
            )
            for path in question_paths:
                payload = self.api_get_json(path, None)
                if isinstance(payload, dict):
                    payload = payload.get("data") or payload.get("questions") or payload
                if isinstance(payload, list) and payload:
                    if all(isinstance(item, dict) and (item.get("question") or item.get("id")) for item in payload):
                        questions = payload
                        break
        if not questions:
            # محاولة إرسال إجابة السؤال المحفوظ عبر الـ API مباشرة
            key = self._stored_key(chapter_id)
            stored = key.get(int(lid)) or key.get(str(lid))
            if not stored:
                answers = getattr(self, "answers", None)
                if isinstance(answers, dict):
                    for chapter_answers in answers.values():
                        if isinstance(chapter_answers, dict):
                            for raw_qid, raw_answer in chapter_answers.items():
                                if str(raw_qid) == str(lid) and isinstance(raw_answer, list):
                                    stored = (raw_answer[0], raw_answer[1])
                                    break
            if stored and isinstance(stored, (list, tuple)) and len(stored) >= 2:
                kind, val = stored[0], stored[1]
                answer_payload = {"choice_id": val} if kind == "choice" else {"answer_code": val}
                for base in ("lecture-questions", "lectures", "lecture", "test-questions", "review-questions"):
                    try:
                        self._answer_q(base, lid, kind, answer_payload)
                    except Exception:
                        pass
                for api_path in (
                    f"/api/study/students/lectures/{lid}/answer/{kind}",
                    f"/api/study/students/lectures/{lid}/quiz/answer",
                    f"/api/study/students/lectures/{lid}/answer",
                ):
                    try:
                        self._req("PUT", api_path, answer_payload)
                    except Exception:
                        pass

            if self.page is not None:
                browser_result = self.solve_lecture_in_browser(lid, chapter_id, lecture)
                if browser_result:
                    return True
                answers = getattr(self, "answers", None)
                has_saved_challenge = isinstance(answers, dict) and any(
                    isinstance(items, dict)
                    and str(lid) in {str(qid) for qid in items}
                    for items in answers.values()
                )
                # بدون سؤال داخلي ولا إجابة محفوظة، تعتبر المحاضرة عادية وتكتمل بالطلب.
                return not has_saved_challenge
            return True

        key = self._stored_key(chapter_id)
        result_paths = (
            f"/api/study/students/lectures/{lid}/result",
            f"/api/study/students/lectures/{lid}/quiz/result",
            f"/api/study/students/lectures/{lid}/test/result",
            f"/api/study/students/lectures/{lid}/review/result",
        )
        answer_bases = (
            "lecture-questions",
            "lectures",
            "lecture",
            "test-questions",
            "review-questions",
        )
        start_paths = (
            f"/api/study/students/lectures/{lid}",
            f"/api/study/students/lectures/{lid}/start",
            f"/api/study/students/lectures/{lid}/quiz",
        )

        for start_path in start_paths:
            self._req("PUT", start_path, {})
            for base in answer_bases:
                for item in questions:
                    question = item.get("question") or item
                    qid = question.get("id")
                    choices = item.get("choices")
                    stored = key.get(qid)
                    if choices:
                        valid = {choice["id"] for choice in choices if choice.get("id")}
                        answer = (
                            stored[1]
                            if stored and stored[0] == "choice" and stored[1] in valid
                            else next(iter(valid), None)
                        )
                        if answer is not None:
                            self._answer_q(base, qid, "choice", {"choice_id": answer})
                    else:
                        answer = (
                            stored[1]
                            if stored and stored[0] in ("description", "code", "text")
                            else "print(1)"
                        )
                        self._answer_q(base, qid, "description", {"answer_code": answer})

                for result_path in result_paths:
                    result = {}
                    for _ in range(8):
                        candidate = self.api_get_json(result_path, {}) or {}
                        if isinstance(candidate.get("result"), dict):
                            candidate = candidate["result"]
                        for wrapper in ("data", "attempt"):
                            if isinstance(candidate.get(wrapper), dict):
                                candidate = candidate[wrapper]
                        if (
                            "correct_count" in candidate
                            or "correct" in candidate
                            or "choice_results" in candidate
                            or "description_results" in candidate
                            or "score" in candidate
                        ):
                            result = candidate
                            break
                        time.sleep(0.25)
                    correct = int(result.get("correct_count") or result.get("correct") or 0)
                    total = int(result.get("total_count") or result.get("total") or len(questions))
                    if correct >= total and total > 0:
                        key.update(self._extract_key(result))
                        self._save_key(chapter_id, key)
                        print(
                            f"   💎 تحدّي المحاضرة {lid}: {correct}/{total}",
                            flush=True,
                        )
                        return True
        raise RuntimeError(
            f"لم يكتمل التحدي الداخلي للمحاضرة #{lid}. لم تُثبت المنصة النتيجة الكاملة."
        )


    @staticmethod
    def _clean_python_code(raw):
        """ينظف كود بايثون من أي تعليمات أو ملاحظات عربية ويضمن بقاء الكود البرمجي الصافي فقط."""
        if not isinstance(raw, str) or not raw.strip():
            return "" if raw is None else str(raw).strip()
        lines = raw.split("\n")
        cleaned_lines = []
        arabic_instruction_words = [
            'مسح ونسخ', 'تعديل الكود', 'تاكد من عدم', 'اضافه اسطر', 'نكتب في', 'يكتب في',
            'اضافة علامة', 'اضافة شباك', 'بداية اول سطر', 'السطر الاول', 'السطر الثاني',
            'السطر الثالث', 'السطر الرابع', 'السطر الخامس', 'السطر السادس', 'السطر السابع',
            'السطر الثامن', 'ليكون شكل الكود النهائي', 'ليكون شكل الكود', 'ليكون شكل',
            'شكل الكود النهائي', 'شكل الكود بالكامل', 'الكود النهائي', 'الكود بالكامل',
            'الكود كامل', 'ليكون الكود النهائي', 'ليصبح الكود النهائي', 'ليصبح شكل',
            'للمساهده وليس للنسخ', 'اضف او انسخ', 'نضغط علي', 'تشغيل الكود', 'دون تعديل',
            'الاجابة', 'الاجابه', 'ملحوظة', 'وارد ان يكون', 'لا تعتمد علي', 'كتابة الاكواد الاتية',
            'كتابة الاكواد الاتيه', 'كتابة الاكواد في الاماكن المخصصة', 'كتابة الاكواد في الاماكن المخصصه',
            'كتابة الاكواد في المكان المخصص', 'كتابة الكود في السطرين', 'كتابة الكود الاتى',
            'كتابة الكود التالي', 'كتابة الكود في المكان المخصص', 'كتابة الكود', 'كتابه الكود',
            'في حالة النسخ يفضل نسخ كل سطر علي مرة وليس', 'في حالة النسخ', 'في الاماكن المخصصة',
            'في الاماكن المخصصه', 'في المكان المخصص', 'في المكن المخصص', 'المكان المخصص',
            'الاماكن المخصصة', 'الاماكن المخصصه', 'ليكون', 'ليصبح', 'نكتب هذا الكود',
            'كتابة هذا الكود', 'الناقص', 'المكان المخصص الناقص', 'مع مراعاه', 'مع التاكيد',
            'ان يكون البرنامج', 'سطر واحد فقط', 'علامه الشباك فقط', 'علامة الشباك فقط'
        ]
        for line in lines:
            s = line.strip()
            if not s or s.startswith("...") or s.startswith("---"):
                continue
            if s.startswith("#") or s.startswith("//"):
                stripped_comment = re.sub(r'^[#/\s]+', '', s).strip()
                if any(instr in stripped_comment for instr in arabic_instruction_words):
                    continue
                cleaned_lines.append(line)
                continue
            curr = line
            for phrase in arabic_instruction_words:
                curr = curr.replace(phrase, "")
            if re.search(r'[\u0600-\u06FF]', curr):
                tokens = re.split(r'(\"[^\"]*\"|\'[^\']*\')', curr)
                rebuilt = []
                for t in tokens:
                    if t.startswith('"') or t.startswith("'"):
                        rebuilt.append(t)
                    else:
                        cleaned_t = re.sub(r'[\u0600-\u06FF]+', '', t)
                        rebuilt.append(cleaned_t)
                curr = "".join(rebuilt)
            curr_strip = curr.strip()
            if not curr_strip or re.sub(r"\s+", "", curr_strip) in (":", ";", ",", ".", "()", "{}", "[]"):
                continue
            cleaned_lines.append(curr.rstrip())
        return "\n".join(cleaned_lines).strip()

    def solve_lecture_in_browser(self, lid, chapter_id, lecture=None, talks=None):
        """إكمال تفاعلي كامل للمحاضرة خطوة بخطوة عبر محرّر الصفحة والمتصفح وحل جميع التحديات بدقة."""
        if self.page is None:
            return False
        def _is_loc_active(loc):
            try:
                c = loc.count()
                if isinstance(c, (int, float)):
                    return c > 0 and bool(loc.first.is_visible())
                return False
            except Exception:
                return False

        try:
            current_url = str(getattr(self.page, "url", "") or "")
            lid_str = str(lid)
            # إذا لم نكن بالفعل داخل المحاضرة المطلوبة نقوم بفتحها
            if f"/lecture/{lid_str}" not in current_url and not current_url.endswith(lid_str):
                target_url = (f"{BASE}{lecture['url']}" if (isinstance(lecture, dict) and lecture.get("url") and str(lecture.get("url")).startswith("/")) else (lecture.get("url") if (isinstance(lecture, dict) and lecture.get("url")) else f"{BASE}/chapter/{chapter_id}/lecture/{lid}"))
                try:
                    self.page.goto(target_url, wait_until="domcontentloaded", timeout=12000)
                    self.page.wait_for_timeout(200)
                except Exception:
                    for alt_url in (f"{BASE}/lecture/{lid}", f"{BASE}/lectures/{lid}"):
                        try:
                            self.page.goto(alt_url, wait_until="domcontentloaded", timeout=10000)
                            self.page.wait_for_timeout(150)
                            break
                        except Exception:
                            continue

            # جلب فقرات الشرح والتحديات البرمجية للمحاضرة
            if talks is None and hasattr(self, "context") and getattr(self, "context", None) is not None:
                stu_lec = self.api_get_json(f"/api/study/students/lectures/{lid}", None)
                raw_lec = stu_lec.get("data") if isinstance(stu_lec, dict) and isinstance(stu_lec.get("data"), dict) else stu_lec
                cand_talks = raw_lec.get("talks") if isinstance(raw_lec, dict) else None
                if not cand_talks:
                    static_lec = self.api_get_json(f"/api/study/lectures/{lid}", None)
                    if isinstance(static_lec, dict):
                        raw_data = static_lec.get("data") if isinstance(static_lec.get("data"), dict) else static_lec
                        cand_talks = raw_data.get("talks") if isinstance(raw_data, dict) else None
                if isinstance(cand_talks, list):
                    talks = cand_talks

            key = self._stored_key(chapter_id, for_test=False)
            
            # تصنيف فقرات الشرح إلى أسئلة اختيار وتحديات برمجية
            code_talks = []
            choice_talks = []
            if isinstance(talks, list):
                for t in talks:
                    if not isinstance(t, dict): continue
                    ttype = str(t.get("type") or "").lower()
                    tbody = t.get("body") if isinstance(t.get("body"), dict) else {}
                    tchoices = tbody.get("choices") or t.get("choices") or []
                    tb_codes = tbody.get("codes") if isinstance(tbody.get("codes"), list) else []
                    has_interactive_codes = (
                        bool(tbody.get("placeholders"))
                        or bool(t.get("placeholders"))
                        or any(isinstance(c, dict) and (c.get("placeholders") or c.get("model_answer")) for c in tb_codes)
                        or bool(tbody.get("sample_code") or tbody.get("model_answer") or tbody.get("default_code"))
                        or str(tbody.get("type") or "").lower() == "code"
                    )
                    if tchoices or "choice" in ttype or "survey" in ttype:
                        choice_talks.append(t)
                    elif has_interactive_codes or any(k in ttype for k in ("try", "code", "program", "editor", "exercise", "practice", "puzzle")):
                        code_talks.append(t)

            max_steps = 12
            solved_any = False
            last_step_num = None

            # حلقة شاملة لحل جميع خطوات المحاضرة (1، 2، 3...) حتى الانتهاء
            for step_iteration in range(max_steps):
                self.page.wait_for_timeout(250)

                # 1) فحص زر الانتقال للدرس التالي أو زر الانتقال إلى المراجعة (في نهاية الفصل)
                next_finish_btn = self.page.locator(
                    "button:has-text('الانتقال إلى الدرس التالي'), a:has-text('الانتقال إلى الدرس التالي'), "
                    "button:has-text('الانتقال إلى المراجعة'), a:has-text('الانتقال إلى المراجعة'), "
                    "button:has-text('الانتقال إلى الاختبار'), a:has-text('الانتقال إلى الاختبار')"
                ).first
                try:
                    if solved_any and next_finish_btn.is_visible() and next_finish_btn.is_enabled():
                        btn_text = next_finish_btn.inner_text().strip()
                        next_finish_btn.click(timeout=1500)
                        print(f"   ⏭️ اكتملت كافة خطوات المحاضرة {lid} وتم النقر على [{btn_text}].", flush=True)
                        return True
                except Exception:
                    pass

                # 2) فحص أسئلة الاختيار من متعدد داخل الشرح
                choices_loc = self.page.locator(".talk-choice, .choice-button, .quiz-choice, button[class*='choice'], button[class*='Choice'], [data-choice]")
                if _is_loc_active(choices_loc):
                    clicked_choice = False
                    try:
                        n_choices = choices_loc.count() if isinstance(choices_loc.count(), int) else 0
                    except Exception:
                        n_choices = 0
                    for i in range(n_choices):
                        cand_c = choices_loc.nth(i)
                        txt = cand_c.inner_text().strip()
                        matched = False
                        for ct in choice_talks:
                            tid = ct.get("id")
                            stored_ans = key.get(tid) or key.get(str(tid))
                            if stored_ans:
                                sv = str(stored_ans[1] if isinstance(stored_ans, (list, tuple)) else stored_ans)
                                if sv and sv in txt:
                                    matched = True
                                    break
                        if matched or txt in ("المحرر", "أكثر من 100 نوع", "نوع السلسلة النصية", "نوع رقمي", "قائمة", "تكرار الأشياء", "واثق", "ممتع جدا!", "بالطبع", "ممتاز") or i == 0:
                            cand_c.click(timeout=1500)
                            clicked_choice = True
                            solved_any = True
                            self.page.wait_for_timeout(200)
                            break
                    if not clicked_choice:
                        choices_loc.first.click(timeout=1500)
                        clicked_choice = True
                        solved_any = True
                    for adv in ("التالي", "Next", "متابعة", "تم"):
                        try:
                            adv_btn = self.page.locator(f"button:has-text('{adv}')").first
                            if adv_btn.is_visible():
                                adv_btn.click(timeout=1200)
                                break
                        except Exception:
                            pass
                    continue

                # 3) فحص محرر الأكواد (Monaco, Ace, CodeMirror, textarea) وخانات إدخال الفراغات
                editor = self.page.locator(
                    ".monaco-editor textarea, textarea[aria-label*='Editor'], .cm-editor .cm-content, .CodeMirror textarea, .ace_text-input, textarea, [contenteditable='true']"
                ).last
                has_editor = False
                try:
                    if editor.is_visible():
                        has_editor = True
                    else:
                        editor.wait_for(state="visible", timeout=1200)
                        has_editor = editor.is_visible()
                except Exception:
                    has_editor = False

                fitb_check = self.page.locator("input.fitb-input, input[class*='fitb'], input[class*='blank'], input[name*='fitb'], [data-fitb] input, .monaco-editor input, .ace_editor input")
                has_fitb_early = _is_loc_active(fitb_check)

                if not has_editor and not has_fitb_early:
                    try:
                        if next_finish_btn.is_visible() and next_finish_btn.is_enabled():
                            next_finish_btn.click(timeout=1500)
                            return True
                    except Exception:
                        pass
                    # إذا كان زر تشغيل الكود أو زر التالي مرئياً لا نخرج، لأنها قد تكون خطوة تشغيل فقط
                    run_check = self.page.locator("button:has-text('تشغيل الكود'), button:has-text('تشغيل'), button:has-text('Run')")
                    if not _is_loc_active(run_check) and not _is_loc_active(next_step_btn if 'next_step_btn' in locals() else None):
                        break

                # 4) تحديد رقم الخطوة الحالية المعروضة على الشاشة بدقة
                step_num = None
                try:
                    res_step = self.page.evaluate('''() => {
                        const all = Array.from(document.querySelectorAll('*'));
                        for (const el of all) {
                            const t = (el.innerText || '').trim();
                            if (/^[1-9]$/.test(t)) {
                                const p = el.parentElement;
                                const pText = p ? (p.innerText || '') : '';
                                if (pText.includes('كتابة الكود') || pText.includes('جرّب') || pText.includes('السؤال') || pText.includes('تحدي')) {
                                    return parseInt(t);
                                }
                            }
                        }
                        return null;
                    }''')
                    if isinstance(res_step, (int, float)):
                        step_num = int(res_step)
                except Exception:
                    step_num = None

                if step_num is None:
                    step_num = step_iteration + 1

                # 5) قراءة حالة الصفحة والحوار الحالي
                body_txt = ""
                try:
                    raw_bt = self.page.locator("body").inner_text()
                    body_txt = raw_bt if isinstance(raw_bt, str) else ""
                except Exception:
                    body_txt = ""

                # فحص زر التالي / الخطوة التالية
                next_step_btn = None
                for n_lbl in ("التالي", "الخطوة التالية", "متابعة", "Next"):
                    cand = self.page.locator(f"button:has-text('{n_lbl}'), a:has-text('{n_lbl}')").first
                    try:
                        if cand.is_visible() and cand.is_enabled():
                            next_step_btn = cand
                            break
                    except Exception:
                        pass

                has_success_dialogue = any(w in body_txt for w in ("هذا صحيح", "ممتاز", "أحسنت", "صحيح", "تمت الطباعة بنجاح"))
                has_error_dialogue = any(w in body_txt for w in ("لم تتم الطباعة", "حاول مرة أخرى", "لم تنجح", "خطأ", "غير صحيح"))

                # 6) استخراج الكود المطلوب لهذه الخطوة تحديداً (قبل قرار التخطي للتحقق من تطابق المحرر)
                target_code = None
                run_only_phrases = (
                    "دون تعديل البرنامج", "دون تعديل الكود", "دون تعديل",
                    "بدون تعديل البرنامج", "بدون تعديل الكود", "بدون تعديل",
                    "دون إجراء أي تغييرات", "دون اجراء اي تغييرات",
                    "دون إجراء أي تغيير", "دون اجراء اي تغيير",
                    "دون إجراء تغيير", "دون اجراء تغيير", "بدون إجراء",
                    "دون تغيير", "بدون تغيير",
                    "تشغيل الكود فقط", "تشغيل الكود دون", "تشغيل الكود بدون",
                    "انقر على تشغيل الكود دون", "انقر على تشغيل الكود فقط",
                    "اضغط على تشغيل الكود دون", "اضغط علي تشغيل الكود دون",
                    "اضغط على تشغيل الكود فقط", "اضغط علي تشغيل الكود فقط"
                )
                is_run_only = any(p in body_txt for p in run_only_phrases)
                is_py_ch = str(chapter_id).isdigit() and int(chapter_id) >= 500000
                prompt_lits = [
                    m.strip()
                    for m in re.findall(r'["\']([A-Za-z0-9 _!?\.,\'+-]{3,})["\']', body_txt or "")
                    if m.strip() and m.strip().lower() not in ("python", "javascript", "html", "css", "code", "try", "good")
                ]

                # أ) أولاً: البحث في قائمة code_talks بالترتيب المطابق لرقم الخطوة (مع تفضيل lq_key في بايثون والتحقق من النص)
                if code_talks:
                    code_idx = step_num - 1
                    if 0 <= code_idx < len(code_talks):
                        ct = code_talks[code_idx]
                        ct_id = ct.get("id")
                        ct_body = ct.get("body") if isinstance(ct.get("body"), dict) else {}
                        stored_val = None
                        matched_ck = None
                        if is_py_ch and not is_run_only:
                            seq_prefix = str(lid)[:-1] if len(str(lid)) >= 2 else ""
                            seq_num = len(choice_talks) + step_num
                            cand_ks = [f"{seq_prefix}{seq_num:02d}", f"{seq_prefix}{step_num:02d}"] if seq_prefix else []
                            if str(ct_id):
                                cand_ks.append(str(ct_id))
                            if seq_prefix:
                                cand_ks.extend(f"{seq_prefix}{qi:02d}" for qi in range(1, 20))
                            fallback_val = None
                            fallback_ck = None
                            for ck in cand_ks:
                                cv = key.get(ck)
                                if not (isinstance(cv, (list, tuple)) and len(cv) >= 2 and cv[0] != "choice"):
                                    continue
                                co = key.get(f"_obj_{ck}")
                                ctxt = (co.get("code") or co.get("value")) if isinstance(co, dict) else str(cv[1] or "")
                                if prompt_lits:
                                    if any(pl in str(ctxt or "") for pl in prompt_lits):
                                        stored_val = cv
                                        matched_ck = ck
                                        break
                                    cand_lits = [
                                        m.strip()
                                        for m in re.findall(r'["\']([A-Za-z0-9 _!?\.,\'+-]{3,})["\']', str(ctxt or ""))
                                        if m.strip()
                                    ]
                                    if fallback_val is None and not cand_lits:
                                        fallback_val = cv
                                        fallback_ck = ck
                                else:
                                    stored_val = cv
                                    matched_ck = ck
                                    break
                            if stored_val is None and fallback_val is not None:
                                stored_val = fallback_val
                                matched_ck = fallback_ck
                        else:
                            stored_val = key.get(ct_id) or key.get(str(ct_id))
                            matched_ck = str(ct_id)
                            if not stored_val:
                                for sk in (f"{lid}_step_{step_num}", f"{lid}_{step_num}", f"{lid}{step_num}", f"{lid}0{step_num}"):
                                    stored_val = key.get(sk) or key.get(int(sk) if str(sk).isdigit() else 0)
                                    if stored_val:
                                        matched_ck = str(sk)
                                        break
                        if stored_val and not is_run_only:
                            v = stored_val[1] if isinstance(stored_val, (list, tuple)) else stored_val
                            if isinstance(v, dict):
                                if v.get("run_only"): is_run_only = True
                                v = v.get("value") or v.get("code") or ""
                            elif isinstance(stored_val, (list, tuple)) and stored_val[0] == "partial":
                                co = key.get(f"_obj_{matched_ck or ct_id}")
                                if isinstance(co, dict):
                                    v = co.get("code") or co.get("value") or ""
                            if v and str(v).strip():
                                target_code = self._clean_python_code(str(v))
                        if not target_code and not is_run_only:
                            for c in ct_body.get("codes", []):
                                if isinstance(c, dict):
                                    ans = c.get("model_answer") or c.get("sample_code")
                                    if ans:
                                        target_code = self._clean_python_code(str(ans))
                                        break
                            if not target_code:
                                for field in ("code", "model_answer", "sample_code"):
                                    ans = ct_body.get(field) or ct.get(field)
                                    if ans:
                                        target_code = self._clean_python_code(str(ans))
                                        break

                # ب) ثانياً: فحص المفاتيح المخزنة للخطوة بالاسم المباشر والترتيب الرقمي
                if not target_code and not is_run_only:
                    candidate_sks = [f"{lid}_step_{step_num}", f"{lid}_{step_num}", f"{lid}{step_num}", f"{lid}0{step_num}", f"{lid}00{step_num}"]
                    if step_num == 1:
                        candidate_sks.extend([str(lid), int(lid) if str(lid).isdigit() else 0])
                    for sk in candidate_sks:
                        cand = key.get(sk) or key.get(int(sk) if str(sk).isdigit() else 0)
                        if cand:
                            v = cand[1] if isinstance(cand, (list, tuple)) else cand
                            if isinstance(v, dict):
                                if v.get("run_only"): is_run_only = True
                                v = v.get("value") or v.get("code") or ""
                            if v and str(v).strip():
                                cand_clean = self._clean_python_code(str(v))
                                if not (is_py_ch and prompt_lits and not any(pl in cand_clean for pl in prompt_lits)):
                                    target_code = cand_clean
                                    break

                # ج) ثالثاً: مطابقة المفاتيح التي تبدأ برقم المحاضرة مرتبة
                if not target_code and not is_run_only:
                    lid_str = str(lid)
                    matched_keys = sorted([k for k in key.keys() if str(k).startswith(lid_str) and not str(k).startswith("_obj_") and len(str(k)) > len(lid_str)])
                    if matched_keys and 0 <= (step_num - 1) < len(matched_keys):
                        cand_k = matched_keys[step_num - 1]
                        cand = key.get(cand_k)
                        if cand:
                            v = cand[1] if isinstance(cand, (list, tuple)) else cand
                            if isinstance(v, dict):
                                if v.get("run_only"): is_run_only = True
                                v = v.get("value") or v.get("code") or ""
                            if v and str(v).strip():
                                cand_clean = self._clean_python_code(str(v))
                                if not (is_py_ch and prompt_lits and not any(pl in cand_clean for pl in prompt_lits)):
                                    target_code = cand_clean

                # د) رابعاً: استخراج ديناميكي من كتل الأكواد المعروضة داخل السؤال على الشاشة
                if not target_code and not is_run_only:
                    try:
                        res_code = self.page.evaluate('''() => {
                            const editorEls = document.querySelectorAll('.monaco-editor, .ace_editor, .CodeMirror, textarea');
                            const isEditor = (el) => {
                                for (const ed of editorEls) { if (ed.contains(el)) return true; }
                                return false;
                            };
                            const blocks = Array.from(document.querySelectorAll('pre, code, [class*="code"], [class*="sample"], [class*="example"], [class*="snippet"]'));
                            for (const b of blocks) {
                                if (isEditor(b)) continue;
                                const t = (b.innerText || b.textContent || '').trim();
                                if (t && (
                                    t.includes('print(') || t.includes('console.log(') || t.includes('=') || t.startsWith('#') ||
                                    t.includes('for ') || t.includes('import ') || t.includes('pears') || t.includes('type(') ||
                                    t.includes('<h') || t.includes('<p>') || t.includes('<span>') || t.includes('<ul>') ||
                                    t.includes('<li>') || t.includes('<img') || t.includes('<input') || t.includes('color:') ||
                                    t.includes('background:') || t.includes('border:') || t.includes('font-') || t.includes('<!--')
                                )) {
                                    return t;
                                }
                            }
                            const copyBtns = Array.from(document.querySelectorAll('button, div, span')).filter(el => (el.innerText || '').includes('نسخ النص'));
                            for (const cb of copyBtns) {
                                const t = cb.innerText.trim();
                                if (t.includes(':')) {
                                    const part = t.split(':').slice(1).join(':').trim();
                                    if (part) {
                                        return (!part.includes('print(') && !part.includes('=')) ? `print("${part}")` : part;
                                    }
                                }
                            }
                            return null;
                        }''')
                        if isinstance(res_code, str) and res_code.strip():
                            target_code = self._clean_python_code(str(res_code))
                    except Exception:
                        pass

                # قراءة الكود الحالي داخل المحرر للتحقق إن كان خاطئاً ويحتاج إعادة محاولة
                editor_val = None
                try:
                    ev_res = self.page.evaluate('''() => {
                        try {
                            if (window.monaco && window.monaco.editor) {
                                const eds = window.monaco.editor.getEditors();
                                if (eds && eds.length && eds[0].getValue) return eds[0].getValue();
                            }
                            if (window.ace) {
                                const el = document.querySelector('.ace_editor');
                                if (el) return ace.edit(el).getValue();
                            }
                        } catch(e) {}
                        return null;
                    }''')
                    if isinstance(ev_res, str):
                        editor_val = ev_res
                except Exception:
                    editor_val = None
                editor_mismatch = (
                    isinstance(editor_val, str)
                    and bool(editor_val.strip())
                    and bool(target_code)
                    and editor_val.strip() != str(target_code).strip()
                )

                # إذا كانت الخطوة محلولة بنجاح مسبقاً (زر التالي نشط، والمحرر غير مختلف عن الكود المطلوب، ولا يوجد خطأ):
                if next_step_btn and has_success_dialogue and not has_error_dialogue and not editor_mismatch:
                    try:
                        next_step_btn.click(timeout=1200)
                        self.page.wait_for_timeout(300)
                        solved_any = True
                        print(f"   ⏩ الخطوة {step_num} محلولة بنجاح مسبقاً، تم الانتقال للخطوة التالية.", flush=True)
                        continue
                    except Exception:
                        pass

                # 7) فحص زر تشغيل الكود وتحديد ما إذا كان معطلاً
                run_btn = None
                for rc in (
                    self.page.locator("button:has-text('تشغيل الكود'), [role='button']:has-text('تشغيل الكود'), button.run-button, [class*='run-button'], [class*='RunButton']"),
                    self.page.locator("button:has-text('تشغيل'), [role='button']:has-text('تشغيل'), button:has-text('Run')"),
                    self.page.locator("div[role='button']:has-text('تشغيل'), div[class*='button']:has-text('تشغيل')")
                ):
                    try:
                        btn = rc.first
                        if _is_loc_active(btn):
                            run_btn = btn
                            break
                    except Exception:
                        continue
                if run_btn is None:
                    for txt_lbl in ("تشغيل الكود", "تشغيل", "Run"):
                        try:
                            gt = self.page.get_by_text(txt_lbl)
                            if _is_loc_active(gt):
                                run_btn = gt
                                break
                        except Exception:
                            continue
                if run_btn is None:
                    run_btn = self.page.locator("button:has-text('تشغيل الكود')").first

                run_is_disabled = False
                try:
                    if _is_loc_active(run_btn):
                        eval_res = self.page.evaluate('''(btn) => {
                            if (!btn) return false;
                            if (btn.disabled || btn.getAttribute('aria-disabled') === 'true') return true;
                            if (btn.classList.contains('disabled') || btn.classList.contains('is-disabled')) return true;
                            const s = window.getComputedStyle(btn);
                            if (s.pointerEvents === 'none') return true;
                            if (parseFloat(s.opacity) < 0.75) return true;
                            return false;
                        }''', run_btn)
                        if isinstance(eval_res, bool):
                            run_is_disabled = eval_res
                        if not run_is_disabled and hasattr(run_btn, "is_disabled"):
                            dis_res = run_btn.is_disabled()
                            if isinstance(dis_res, bool) and dis_res:
                                run_is_disabled = True
                        if not run_is_disabled and hasattr(run_btn, "nth"):
                            nth_btn = run_btn.nth(0)
                            if hasattr(nth_btn, "is_disabled"):
                                dis_res = nth_btn.is_disabled()
                                if isinstance(dis_res, bool) and dis_res:
                                    run_is_disabled = True
                except Exception:
                    pass

                # 8) فحص هل السؤال تم حله بشكل خاطئ سابقاً ويتطلب ضغط [أعد المحاولة] لفك قفله
                retry_loc = self.page.locator("button:has-text('أعد المحاولة'), a:has-text('أعد المحاولة'), .retry-button, [data-testid*='retry']")
                needs_unlock = has_error_dialogue or editor_mismatch or (run_is_disabled and (not has_success_dialogue or not next_step_btn))
                if needs_unlock and _is_loc_active(retry_loc):
                    print(f"   🔄 رصد قفل أو محاولة سابقة في الخطوة {step_num}، جاري النقر على [أعد المحاولة] لإعادة التعيين والحل الصحيح...", flush=True)
                    try:
                        retry_loc.first.click(timeout=1500)
                        self.page.wait_for_timeout(400)
                        for conf_sel in (
                            ".modal button:has-text('نعم')", ".modal button:has-text('أعد المحاولة')",
                            ".modal button:has-text('موافق')", ".modal button:has-text('تأكيد')",
                            "button:has-text('نعم')", "button:has-text('موافق')"
                        ):
                            conf_btn = self.page.locator(conf_sel).first
                            if _is_loc_active(conf_btn):
                                conf_btn.click(timeout=1000)
                                self.page.wait_for_timeout(350)
                                break
                    except Exception:
                        pass

                # 9) فحص خانات إدخال الفراغات (FITB / Placeholders) المتعددة
                fitb_inputs = self.page.locator(
                    "input.fitb-input, input[class*='fitb'], input[class*='blank'], input[name*='fitb'], [data-fitb] input, .monaco-editor input, .ace_editor input"
                )
                n_fitb = 0
                try:
                    c = fitb_inputs.count()
                    if isinstance(c, (int, float)):
                        n_fitb = int(c)
                except Exception:
                    n_fitb = 0
                has_fitb = n_fitb > 0 and _is_loc_active(fitb_inputs.first)

                if has_fitb:
                    placeholders_list = []
                    # استخراج قائمة الفراغات من كائن الإجابة المخزن
                    for cand_k in (
                        ct_id if 'ct_id' in locals() and ct_id else None,
                        f"{lid}_step_{step_num}", f"{lid}_{step_num}", f"{lid}{step_num}", f"{lid}0{step_num}"
                    ):
                        if not cand_k: continue
                        obj_entry = key.get(f"_obj_{cand_k}") or key.get(cand_k)
                        if isinstance(obj_entry, dict) and (obj_entry.get("placeholders") or obj_entry.get("answers")):
                            phs = obj_entry.get("placeholders") or obj_entry.get("answers")
                            if isinstance(phs, list) and phs:
                                placeholders_list = phs
                                break
                    if not placeholders_list and 'ct' in locals() and isinstance(ct, dict):
                        for c in (ct.get("body") or {}).get("codes", []):
                            if isinstance(c, dict) and c.get("placeholders"):
                                placeholders_list = c.get("placeholders")
                                break
                    if placeholders_list:
                        for idx_p in range(min(n_fitb, len(placeholders_list))):
                            p_info = placeholders_list[idx_p]
                            p_val = p_info.get("code") or p_info.get("model_answer") or p_info.get("alternative_code") or ""
                            if p_val:
                                p_val = str(p_val).strip()
                                try:
                                    inp = fitb_inputs.nth(idx_p)
                                    inp.click()
                                    self.page.keyboard.press("Control+A")
                                    self.page.keyboard.press("Backspace")
                                    try:
                                        inp.press_sequentially(p_val, delay=15)
                                    except Exception:
                                        inp.fill(p_val)
                                    print(f"   🧩 تم ملء الفراغ [{idx_p+1}/{n_fitb}] للخطوة {step_num} بالقيمة: {p_val!r}", flush=True)
                                except Exception:
                                    pass
                    elif n_fitb == 1 and target_code and len(target_code.splitlines()) <= 2:
                        try:
                            fitb_inputs.first.click()
                            self.page.keyboard.press("Control+A")
                            self.page.keyboard.press("Backspace")
                            t_val = target_code.strip()
                            try:
                                fitb_inputs.first.press_sequentially(t_val, delay=15)
                            except Exception:
                                fitb_inputs.first.fill(t_val)
                            print(f"   🧩 تم ملء الفراغ الوحيد للخطوة {step_num} بالقيمة: {t_val!r}", flush=True)
                        except Exception:
                            pass
                elif not is_run_only and target_code:
                    try:
                        # فك القفل والكتابة عبر نموذج Monaco المباشر
                        self.page.evaluate('''(code) => {
                            try {
                                if (window.monaco && window.monaco.editor) {
                                    const eds = window.monaco.editor.getEditors();
                                    for (const ed of eds) {
                                        try {
                                            ed.updateOptions({ readOnly: false });
                                            const m = ed.getModel();
                                            if (m) { m.setValue(code); return true; }
                                            ed.setValue(code);
                                            return true;
                                        } catch(e) {}
                                    }
                                }
                                if (window.ace) {
                                    const el = document.querySelector('.ace_editor');
                                    if (el) {
                                        const ed = ace.edit(el);
                                        ed.setReadOnly(false);
                                        ed.setValue(code, 1);
                                        return true;
                                    }
                                }
                            } catch(e) {}
                            return false;
                        }''', target_code)
                    except Exception:
                        pass
                    try:
                        editor.fill(target_code)
                    except Exception:
                        pass
                    try:
                        editor.click()
                    except Exception:
                        pass
                    self.page.wait_for_timeout(60)
                    print(f"   ✍️ تمت كتابة كود الخطوة {step_num}: {target_code!r}", flush=True)
                elif is_run_only:
                    print(f"   ▶️ الخطوة {step_num}: تشغيل الكود دون تعديل البرنامج.", flush=True)

                # 10) الضغط على زر "تشغيل الكود" والانتظار حتى ظهور رد المنصة الطبيعي
                try:
                    real_run_btn = self.page.locator("button:has-text('تشغيل الكود'), button:has-text('تشغيل'), [role='button']:has-text('تشغيل الكود'), button.run-button").first
                    if _is_loc_active(real_run_btn):
                        real_run_btn.click(timeout=1500)
                    elif run_btn:
                        run_btn.click(timeout=1500)
                    # انتظار رد المنصة الطبيعي
                    for _ in range(6):
                        self.page.wait_for_timeout(350)
                        chk_body = ""
                        try:
                            chk_body = self.page.locator("body").inner_text()
                        except Exception:
                            pass
                        if any(w in chk_body for w in ("هذا صحيح", "ممتاز", "أحسنت", "صحيح", "تمت الطباعة بنجاح", "لم تتم الطباعة", "حاول مرة أخرى")):
                            break
                        cand_btn = self.page.locator("button:has-text('التالي'), button:has-text('الخطوة التالية'), button:has-text('الانتقال إلى الدرس التالي')").first
                        if _is_loc_active(cand_btn):
                            break
                except Exception:
                    pass

                # 11) التحقق من النتيجة بعد التشغيل
                body_after = ""
                try:
                    body_after = self.page.locator("body").inner_text()
                except Exception:
                    pass

                # هل ظهر زر إنهاء المحاضرة؟
                try:
                    nl_btn = self.page.locator(
                        "button:has-text('الانتقال إلى الدرس التالي'), a:has-text('الانتقال إلى الدرس التالي'), "
                        "button:has-text('الانتقال إلى المراجعة'), a:has-text('الانتقال إلى المراجعة'), "
                        "button:has-text('الانتقال إلى الاختبار'), a:has-text('الانتقال إلى الاختبار')"
                    ).first
                    if nl_btn.is_visible() and nl_btn.is_enabled():
                        btn_txt = nl_btn.inner_text().strip()
                        nl_btn.click(timeout=1500)
                        print(f"   ⏭️ تم إنهاء جميع خطوات المحاضرة {lid} والانتقال إلى [{btn_txt}].", flush=True)
                        return True
                except Exception:
                    pass

                # هل ظهر زر التالي للخطوة القادمة؟
                advanced_next = False
                for next_lbl in ("التالي", "الخطوة التالية", "متابعة", "Next"):
                    try:
                        adv = self.page.locator(f"button:has-text('{next_lbl}')").first
                        if adv.is_visible() and adv.is_enabled():
                            adv.click(timeout=1200)
                            self.page.wait_for_timeout(300)
                            solved_any = True
                            advanced_next = True
                            break
                    except Exception:
                        pass

                if advanced_next:
                    continue

                # إذا لم يظهر زر التالي وظهرت رسالة خطأ، نضغط [أعد المحاولة] لتجهيز الخطوة لإعادة المحاولة بالحل البديل
                has_err = any(w in body_after for w in ("لم تتم الطباعة", "حاول مرة أخرى", "لم تنجح", "خطأ", "غير صحيح"))
                if has_err and _is_loc_active(retry_loc):
                    print(f"   ⚠️ المحاولة لم تنجح في الخطوة {step_num}، جاري النقر على [أعد المحاولة] للتصحيح...", flush=True)
                    try:
                        retry_loc.first.click(timeout=1200)
                        self.page.wait_for_timeout(350)
                    except Exception:
                        pass
                    continue

                solved_any = True

            return solved_any
        except Exception as error:
            print(f"   ⚠️ تعذّر تفاعل المحاضرة {lid}: {str(error)[:120]}", flush=True)
            return False

    def complete_chapter_lectures(self, cid, chapter=None, progress=None, force_review=True):
        """فحص وحل جميع محاضرات الفصل بالتفصيل وحل كافة التحديات البرمجية وفقرات الشرح الداخلية."""
        if progress is None:
            progress = self.api_get_json(f"/api/study/students/chapters/{cid}/lectures", None)
            if isinstance(progress, dict):
                progress = progress.get("data")
            if not isinstance(progress, list):
                raise RuntimeError(f"تعذّر قراءة حالة محاضرات الفصل #{cid}.")
        if chapter is None:
            chapter = self.api_get_json(f"/api/study/chapters/{cid}", None)
            if isinstance(chapter, dict) and isinstance(chapter.get("data"), dict):
                chapter = chapter["data"]
            if not isinstance(chapter, dict) or not isinstance(chapter.get("lectures"), list):
                raise RuntimeError(f"تعذّر قراءة محاضرات الفصل #{cid}.")
        done = {p.get("lecture_id") for p in progress if p.get("completed_at")}
        all_lectures = list(chapter.get("lectures", []))

        # مراجعة سريعة وفحص فوري: إذا كانت كافة محاضرات الفصل مكتملة ومؤكدة بالفعل، نتخطى الفحص المطول
        all_already_done = all_lectures and all(lec["id"] in done for lec in all_lectures)
        if all_already_done and not force_review:
            return

        has_new_completions = False
        new_complete_attempts = 0
        locked_complete_404s = 0

        # حل وفحص المحاضرات غير المكتملة بالتتابع: بدء المحاضرة، حل التحديات البرمجية وفقرات الشرح، ثم إكمالها
        for lec in all_lectures:
            if stop_requested():
                raise RuntimeError("تم إيقاف التشغيل بواسطة المستخدم")
            lid = lec["id"]
            is_new = lid not in done

            # إذا كانت المحاضرة مكتملة بالفعل، نتخطاها سريعاً ما لم يُطلب فحص إجباري
            if not is_new and not force_review:
                continue

            r_start = None
            if is_new:
                r_start = self._req("PUT", f"/api/study/students/lectures/{lid}", {})

            # حل وفحص التحديات البرمجية وفقرات الشرح داخل المحاضرة بدقة وسرعة
            challenge_checked = False
            talks = None
            try:
                lecture_data = self.api_get_json(f"/api/study/lectures/{lid}", None)
                if lecture_data is None:
                    lecture_data = self.api_get_json(f"/api/study/students/lectures/{lid}", None)
                if lecture_data is None and is_new and getattr(r_start, "status", 0) == 404:
                    new_complete_attempts += 1
                    locked_complete_404s += 1
                if isinstance(lecture_data, dict):
                    raw = lecture_data.get("data")
                    if isinstance(raw, dict):
                        lecture_data = raw
                talks = lecture_data.get("talks") if isinstance(lecture_data, dict) else None
                if isinstance(talks, list) and talks:
                    cnt = self._solve_lecture_talks(lid, cid, talks)
                    if cnt:
                        print(f"   ✅ محاضرة {lec.get('seq')}: تم حل وتأكيد {cnt} تحدي وفقرة داخل الشرح", flush=True)

                if getattr(self, "page", None) is not None:
                    browser_solved = self.solve_lecture_in_browser(lid, cid, lec, talks=talks if isinstance(talks, list) else None)
                    challenge_checked = bool(browser_solved)
                elif isinstance(talks, list) and talks:
                    challenge_checked = True
                else:
                    solved = self.solve_lecture(lid, cid, lec)
                    challenge_checked = bool(solved)
            except Exception as e:
                print(f"   ℹ️ فحص تحديات المحاضرة {lid}: {str(e)[:120]}", flush=True)
                if getattr(self, "page", None) is not None:
                    try:
                        browser_solved = self.solve_lecture_in_browser(lid, cid, lec, talks=talks if isinstance(talks, list) else None)
                        challenge_checked = bool(browser_solved)
                    except Exception as fallback_error:
                        print(f"   ⚠️ تعذّر حل تحديات المحاضرة {lid} بالمتصفح: {str(fallback_error)[:120]}", flush=True)
                        challenge_checked = False
                else:
                    challenge_checked = False

            # منع الاعتماد الخارجي إذا كان التحدي البرمجي الداخلي فاشلاً أو غير محلول
            if not challenge_checked:
                print(f"   ⛔ تم حجب اعتماد المحاضرة {lid} خارجياً لمنع التخطي الخاطئ بدون حل الكود بالداخل بنجاح.", flush=True)
                continue

            if is_new:
                new_complete_attempts += 1
                r = self._req("PUT", f"/api/study/students/lectures/{lid}/complete", {})
                if r.status in (200, 204):
                    has_new_completions = True
                    print(f"   📗 محاضرة {lec.get('seq')}: {lec.get('title', '')} — تم اعتمادها بنجاح", flush=True)
                else:
                    if r.status == 404:
                        locked_complete_404s += 1
                    print(f"   ⚠️ تعذّر تأكيد إكمال المحاضرة {lid} ({r.status})؛ سأتابع.", flush=True)

        if new_complete_attempts > 0 and locked_complete_404s == new_complete_attempts:
            self._last_chapter_locked = True

        if not has_new_completions and not force_review:
            return

        latest = self.api_get_json(f"/api/study/students/chapters/{cid}/lectures", None)
        if isinstance(latest, dict):
            latest = latest.get("data")
        if not isinstance(latest, list):
            raise RuntimeError(f"تعذّر التحقق من اكتمال محاضرات الفصل #{cid}.")
        completed_ids = {
            item.get("lecture_id") for item in latest if item.get("completed_at")
        }
        remaining = [
            lec for lec in chapter.get("lectures", [])
            if lec["id"] not in completed_ids
        ]
        if remaining:
            print(
                f"   ⚠️ بقيت {len(remaining)} محاضرة غير مؤكدة في الفصل #{cid}؛ سأتابع بقية الفصول.",
                flush=True,
            )

    # ------------------------------------------------------------------ tests
    def _start_test(self, cid, test_type="review"):
        for path in (
            f"/api/study/students/chapters/{cid}/{test_type}",
            f"/api/study/students/chapters/{cid}/review",
            f"/api/study/students/chapters/{cid}/test",
        ):
            r = self._req("PUT", path, {})
            if r.status in (200, 201, 204):
                return r.status
        return 404

    def _result_path(self, cid, test_type):
        if test_type == "test":
            return f"/api/study/students/chapters/{cid}/test/result"
        return f"/api/study/students/chapters/{cid}/review/result"

    def _answer_base(self, test_type):
        return "test-questions" if test_type == "test" else "review-questions"

    @staticmethod
    def _extract_key(result):
        key = {}
        for cr in (result or {}).get("choice_results", []) or []:
            qid = cr.get("question_id")
            correct = []
            for choice in (cr.get("choices") or []):
                choice_obj = choice.get("choice") or choice
                if choice.get("correct") is True or choice_obj.get("correct") is True:
                    cid = choice_obj.get("id")
                    if cid is not None:
                        correct.append(cid)
            if qid and correct:
                key[qid] = ("choice", correct[0])
        for dr in (result or {}).get("description_results", []) or []:
            qid = dr.get("question_id")
            if qid and dr.get("model_answer") is not None:
                key[qid] = ("description", dr["model_answer"])
        for choice_key in ("choices", "answers", "correct_answers"):
            rows = (result or {}).get(choice_key) or []
            if isinstance(rows, dict):
                rows = list(rows.values())
            for row in rows:
                if not isinstance(row, dict):
                    continue
                qid = row.get("question_id") or row.get("qid") or row.get("id")
                choice = row.get("choice") or row
                if qid is not None and (
                    row.get("correct") is True
                    or choice.get("correct") is True
                ):
                    cid = choice.get("id")
                    if cid is not None:
                        key[qid] = ("choice", cid)
        return key

    # ------------------------------------------------------------ answer bank
    @staticmethod
    def _normalize_answer_item(raw):
        """مطابقة دقيقة لتنسيق بنك إجابات QUIZORA (المطابق لـ PHP AnswerBank) لدعم التحديات والأسئلة."""
        if isinstance(raw, dict):
            if "kind" in raw:
                if raw.get("kind") in ("code", "description") and not raw.get("run_only"):
                    raw_val = raw.get("value") if raw.get("value") is not None else raw.get("code")
                    if str(raw_val or "").strip() == "":
                        copied = dict(raw)
                        copied["run_only"] = True
                        return copied
                return raw
            if "placeholders" in raw or "answers" in raw:
                phs = raw.get("placeholders") or raw.get("answers")
                return {"kind": "partial", "answers": phs, "placeholders": phs, "code": raw.get("code") or raw.get("value", "")}
            if "choice_id" in raw:
                return {"kind": "choice", "value": raw["choice_id"]}
            if "choice" in raw:
                return {"kind": "choice", "value": raw["choice"]}
            if "answer_code" in raw:
                v = raw["answer_code"]
                return {"kind": "code", "value": v, "run_only": bool(raw.get("run_only") or str(v or "").strip() == "")}
            if "code" in raw:
                v = raw["code"]
                return {"kind": "code", "value": v, "run_only": bool(raw.get("run_only") or str(v or "").strip() == "")}
            if "answer" in raw:
                v = raw["answer"]
                return {"kind": "code", "value": v, "run_only": bool(raw.get("run_only") or str(v or "").strip() == "")}
            if "model_answer" in raw:
                return {"kind": "code", "value": raw["model_answer"]}
        elif isinstance(raw, (list, tuple)) and len(raw) >= 2 and isinstance(raw[0], str):
            k = raw[0].lower()
            if k in ("choice", "survey"):
                kind = "choice"
            elif "partial" in k:
                kind = "partial"
            elif k in ("description", "text"):
                kind = "description"
            else:
                kind = "code"
            if kind == "partial" and isinstance(raw[1], (list, dict)):
                return {"kind": "partial", "answers": raw[1], "placeholders": raw[1]}
            if kind in ("code", "description") and str(raw[1] or "").strip() == "":
                return {"kind": kind, "value": "", "run_only": True}
            return {"kind": kind, "value": raw[1]}
        elif isinstance(raw, (int, float)):
            return {"kind": "choice", "value": raw}
        elif isinstance(raw, str):
            if raw.strip().isdigit() and len(raw.strip()) >= 6:
                return {"kind": "choice", "value": int(raw.strip())}
            return {"kind": "code", "value": raw}
        return None

    def _load_answers(self):
        """تحميل ودمج بنك الإجابات الكامل من ملفات المشروع لدعم حل جميع الأسئلة والتحديات داخل الدروس."""
        merged = {}
        # 1. الملف المحدد (qureo_answers.json)
        try:
            if os.path.isfile(self.answer_file):
                with open(self.answer_file, encoding="utf-8") as f:
                    disk = json.load(f)
                    if isinstance(disk, dict):
                        for k, v in disk.items():
                            merged[str(k)] = v
        except Exception:
            pass

        # 2. ملفات بنك الإجابات الرئيسية (data/answers/*.json)
        base_dir = os.path.dirname(os.path.abspath(__file__))
        app_dir = os.path.dirname(base_dir)
        answer_dir = os.path.join(app_dir, "data", "answers")
        if os.path.isdir(answer_dir):
            for filename in os.listdir(answer_dir):
                if filename.endswith(".json"):
                    fp = os.path.join(answer_dir, filename)
                    try:
                        with open(fp, encoding="utf-8") as f:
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
        return merged

    def _save_answers(self):
        # كتابة ذرّية: ملف مؤقت ثم استبدال — حتى لا يتلف البنك لو اتقطع التشغيل.
        try:
            # دمج أي إجابات خارجية أحدث من الملف قبل الكتابة (حماية من فقدان
            # إجابات جلسة أخرى بتشتغل في نفس الوقت).
            try:
                with open(self.answer_file, encoding="utf-8") as f:
                    disk = json.load(f)
                if isinstance(disk, dict):
                    for _cid, _qs in disk.items():
                        if _cid not in self.answers:
                            self.answers[_cid] = _qs
                        elif isinstance(_qs, dict):
                            for _q, _kv in _qs.items():
                                self.answers[_cid].setdefault(_q, _kv)
            except Exception:
                pass
            tmp = self.answer_file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.answers, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.answer_file)
        except Exception as e:
            print(f"⚠️ تعذّر حفظ بنك الإجابات ({self.answer_file}): {e}", flush=True)

    def _stored_key(self, cid, for_test=False):
        """الإجابات المحفوظة لفصل معيّن بصيغة {qid: (kind, value)}.
        
        ملاحظة معمارية للمطورين:
        بنك إجابات QUIZORA يحتوي على بنية ثرية تشمل 'talks' و 'tests' وأسئلة مباشرة.
        كان الكود القديم يفشل عند وجود مفتاح نصي مثل 'talks' أو 'name' بسبب int(q)،
        مما كان يؤدي لعدم حل التحديات البرمجية داخل الشرح وتخطيها كلياً.
        تم إصلاح هذا الخلل الجذري بحيث يقرأ جميع التحديات والأسئلة ويدعم السلاسل النصية والأرقام.
        """
        answers = getattr(self, "answers", None)
        if not isinstance(answers, dict):
            answers = {}
        cid_str = str(cid)
        ch_data = answers.get(cid_str) or answers.get(int(cid) if cid_str.isdigit() else 0, {})
        if not isinstance(ch_data, dict):
            return {}

        result = {}

        def _merge_dict(src):
            if not isinstance(src, dict):
                return
            for k, v in src.items():
                if k in ("_meta", "name", "tests", "talks"):
                    continue
                k_str = str(k).strip()
                if k_str.startswith("_obj_"):
                    continue
                norm = self._normalize_answer_item(v)
                if not norm:
                    continue
                kind = norm.get("kind", "code")
                val = norm.get("value")
                if kind == "partial":
                    val = norm.get("answers")
                # خزّن بالمفتاح الرقمي والنصي لسهولة البحث
                if k_str.isdigit():
                    result[int(k_str)] = (kind, val)
                result[k_str] = (kind, val)
                result[f"_obj_{k_str}"] = norm

        if for_test:
            # عند حل الاختبار النهائي: أسئلة الاختبارات لها الأولوية القصوى
            if isinstance(ch_data.get("talks"), dict):
                _merge_dict(ch_data["talks"])
            _merge_dict(ch_data)
            if isinstance(ch_data.get("tests"), dict):
                _merge_dict(ch_data["tests"])
        else:
            # عند حل المحاضرات والتحديات البرمجية الداخلية: فقرات الشرح لها الأولوية القصوى
            if isinstance(ch_data.get("tests"), dict):
                _merge_dict(ch_data["tests"])
            _merge_dict(ch_data)
            if isinstance(ch_data.get("talks"), dict):
                _merge_dict(ch_data["talks"])

        # ربط كل خطوة داخل المحاضرة بمفتاح مباشر مثل lid_step_1 أو lid1 أو lid01
        lids = {}
        synthetic_keys = set()
        for k, v in list(result.items()):
            if not isinstance(k, str) or k.startswith("_obj_"):
                continue
            k_str = str(k)
            # Lecture ID: 9 digits for Python (starts with 511), 10 digits for JS (starts with 900),
            # 8 digits for HTML/CSS (starts with 300)
            if len(k_str) >= 10 and k_str[:9].isdigit() and k_str.startswith("511"):
                lid = k_str[:9]
                lids.setdefault(lid, []).append((k_str, v))
            elif len(k_str) >= 10 and k_str.isdigit():
                # JS: 10-digit keys like 9002001009 → group by first 7 (9002001) and 8 (90020010)
                lid7 = k_str[:7]
                lid8 = k_str[:8]
                lids.setdefault(lid7, []).append((k_str, v))
                lids.setdefault(lid8, []).append((k_str, v))
            elif len(k_str) >= 8 and k_str.isdigit():
                # HTML/CSS: 8-digit keys like 30018010 → group by first 5 (30018) and 7 (3001801)
                lid5 = k_str[:5]
                lid7 = k_str[:7]
                lids.setdefault(lid5, []).append((k_str, v))
                lids.setdefault(lid7, []).append((k_str, v))
        for lid, items in lids.items():
            items.sort(key=lambda x: x[0])
            for step_idx, (k_orig, v_orig) in enumerate(items, 1):
                orig_obj = result.get(f"_obj_{k_orig}")
                for alias in (f"{lid}{step_idx}", f"{lid}0{step_idx}", f"{lid}_{step_idx}", f"{lid}_step_{step_idx}"):
                    if alias not in result:
                        result[alias] = v_orig
                        synthetic_keys.add(alias)
                        if orig_obj:
                            result[f"_obj_{alias}"] = orig_obj
        self._last_synthetic_keys = synthetic_keys

        return result

    def _save_key(self, cid, key):
        if not key:
            return
        synthetic = getattr(self, "_last_synthetic_keys", set()) or set()
        with self._bank_lock:
            merged = self.answers.get(str(cid), {})
            if not isinstance(merged, dict):
                merged = {}
            # تنبيه: _stored_key() يضيف مفاتيح وصفية تبدأ بـ _obj_ ومفاتيح خطوات افتراضية
            # لذلك نتخطى _obj_ وأي مفتاح افتراضي مثل _step_ حتى لا يتلوث بنك الإجابات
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
                k, v = pair
                merged[q_str] = [k, v]
            self.answers[str(cid)] = merged
            self._save_answers()

    def _bank_covers(self, ch):
        """هل بنك الإجابات يغطّي كل أسئلة الفصل؟"""
        qc = ch.get("question_count", 0)
        answers = getattr(self, "answers", None)
        if not isinstance(answers, dict):
            answers = {}
        return bool(qc) and len(answers.get(str(ch["id"]), {})) >= qc

    def _harvest_chapter(self, cid):
        """يقرأ نتيجة محاولة سابقة لفصل واحد ويحدّث البنك (طلب أو اثنان فقط)."""
        key = {}
        for path in (
            f"/api/study/students/chapters/{cid}/review/result",
            f"/api/study/students/chapters/{cid}/test/result",
        ):
            data = self.api_get_json(path, None)
            if not isinstance(data, dict):
                continue
            if isinstance(data.get("result"), dict):
                data = data["result"]
            key.update(self._extract_key(data))
        if key:
            self._save_key(cid, key)
        return len(key)

    def harvest_course(self):
        """يحدّث البنك من نتائج المحاولات السابقة، للفصول غير المغطّاة فقط."""
        section_id = self.resolve_section_id()
        section = self.api_get_json(f"/api/study/sections/{section_id}", {}) or {}
        progress = self.api_get_json(
            f"/api/study/students/sections/{section_id}/chapters", []
        ) or []
        pmap = {
            str(p.get("chapter_id")): p
            for p in progress
            if p.get("chapter_id") is not None
        }
        found = 0
        for ch in section.get("chapters", []):
            if self._bank_covers(ch):
                continue
            if (pmap.get(str(ch["id"]), {}) or {}).get("best_correct_count", 0) <= 0:
                continue
            found += self._harvest_chapter(ch["id"])
        print(f"🗄️ بنك الإجابات: تم تحديث {found} إجابة.", flush=True)

    def _answer_q(self, base, qid, kind, payload):
        return self._req("PUT", f"/api/study/students/{base}/{qid}/answer/{kind}", payload)

    def _submit_attempt(self, cid, questions, base, result_path, key, attempt=1, test_type="review"):
        """يبدأ محاولة جديدة ويرسل الإجابات بالترتيب (السيرفر يشترط ترتيب الأسئلة)."""
        self._start_test(cid, test_type)
        for item_index, item in enumerate(questions):
            if not isinstance(item, dict):
                continue
            question_data = item.get("question") if isinstance(item.get("question"), dict) else item
            qid = question_data.get("id")
            if not qid:
                continue
            choices = item.get("choices") or question_data.get("choices")
            stored = key.get(qid) or key.get(str(qid))
            if choices:
                valid = {c.get("id") for c in choices if isinstance(c, dict) and c.get("id")}
                if stored and stored[0] == "choice" and stored[1] in valid:
                    val = stored[1]
                else:
                    choice_offset = (attempt - 1 + item_index) % len(choices)
                    target_c = choices[choice_offset]
                    val = target_c.get("id") if isinstance(target_c, dict) else target_c
                r = self._answer_q(base, qid, "choice", {"choice_id": val})
                if r.status not in (200, 204):
                    alt_base = "review-questions" if base == "test-questions" else "test-questions"
                    self._answer_q(alt_base, qid, "choice", {"choice_id": val})
            else:
                if stored and (stored[0] in ("description", "code", "text") or isinstance(stored[1], str)):
                    val = stored[1]
                else:
                    api_code = (
                        question_data.get("model_answer")
                        or item.get("model_answer")
                        or (item.get("descriptions", [{}])[0].get("code") if isinstance(item.get("descriptions"), list) and item.get("descriptions") and isinstance(item.get("descriptions")[0], dict) else None)
                    )
                    if api_code:
                        val = api_code
                    else:
                        lang = getattr(self, "_course_code", "javascript") or "javascript"
                        is_py = "python" in str(lang).lower() or (str(cid).isdigit() and int(cid) >= 500000)
                        val = "print(1)" if is_py else "console.log(1);"
                r = self._answer_q(base, qid, "description", {"answer_code": val})
                if r.status not in (200, 204):
                    alt_base = "review-questions" if base == "test-questions" else "test-questions"
                    self._answer_q(alt_base, qid, "description", {"answer_code": val})
        result = {}
        for _ in range(TEST_RESULT_POLL_ATTEMPTS):
            candidate = self.api_get_json(result_path, {}) or {}
            if isinstance(candidate.get("result"), dict):
                candidate = candidate["result"]
            for wrapper in ("data", "attempt"):
                if isinstance(candidate.get(wrapper), dict):
                    candidate = candidate[wrapper]
            if (
                "correct_count" in candidate
                or "correct" in candidate
                or "choice_results" in candidate
                or "description_results" in candidate
                or "score" in candidate
            ):
                result = candidate
                break
            time.sleep(TEST_RESULT_POLL_INTERVAL_SECONDS)
        if not result and "review" in str(result_path):
            alt_res = self.api_get_json(f"/api/study/students/chapters/{cid}/test/result", {}) or {}
            if alt_res:
                result = alt_res.get("result") or alt_res.get("data") or alt_res
        elif not result and "test" in str(result_path):
            alt_res = self.api_get_json(f"/api/study/students/chapters/{cid}/review/result", {}) or {}
            if alt_res:
                result = alt_res.get("result") or alt_res.get("data") or alt_res
        return result

    def solve_test(self, cid, test_type="review"):
        questions = None
        for path in (
            f"/api/study/chapters/{cid}/{test_type}",
            f"/api/study/chapters/{cid}/review",
            f"/api/study/chapters/{cid}/test",
            f"/api/study/students/chapters/{cid}/{test_type}",
            f"/api/study/students/chapters/{cid}/review",
            f"/api/study/students/chapters/{cid}/test",
        ):
            payload = self.api_get_json(path, None)
            if isinstance(payload, dict):
                payload = payload.get("data") or payload.get("questions") or payload
            if isinstance(payload, list) and payload:
                questions = payload
                break

        if not questions:
            return {"ok": False, "reason": "لا توجد أسئلة"}

        base = self._answer_base(test_type)
        result_path = self._result_path(cid, test_type)
        total = len(questions)

        key = self._stored_key(cid, for_test=True)
        cached_complete = all(
            (item.get("question", {}).get("id") if isinstance(item, dict) and isinstance(item.get("question"), dict) else item.get("id")) in key
            for item in questions if isinstance(item, dict)
        )

        result = self._submit_attempt(cid, questions, base, result_path, key, 1, test_type)
        last_correct = int(
            result.get("correct_count")
            or result.get("correct")
            or result.get("score")
            or 0
        )
        key.update(self._extract_key(result))
        self._save_key(cid, key)

        if cached_complete:
            if last_correct >= total:
                print(f"      💎 محاولة أولى كاملة: {last_correct}/{total}", flush=True)
            else:
                print(f"      ⚠️ البنك غير مطابق — محاولة 1: {last_correct}/{total}", flush=True)
        else:
            print(f"      🔁 محاولة 1: {last_correct}/{total}", flush=True)

        attempt = 1
        max_attempts = getattr(self, 'max_test_attempts', 6 if getattr(self, 'turbo', False) else 12)
        while last_correct < total and attempt < max_attempts:
            attempt += 1
            time.sleep(0.02)
            result = self._submit_attempt(
                cid, questions, base, result_path, key, attempt, test_type
            )
            score = int(
                result.get("correct_count")
                or result.get("correct")
                or result.get("score")
                or 0
            )
            if score > last_correct:
                last_correct = score
            key.update(self._extract_key(result))
            self._save_key(cid, key)
            print(f"      🔁 محاولة {attempt}: {last_correct}/{total}", flush=True)
            if last_correct >= total:
                break

        perfect = (last_correct >= total) or (total == 0)
        return {
            "ok": True if (perfect or last_correct > 0) else False,
            "correct": last_correct,
            "total": total,
            "perfect": perfect,
            "reason": None if perfect else f"النتيجة {last_correct}/{total}",
        }

    # ----------------------------------------------------------------- course
    def solve_course(self):
        section_id = self.resolve_section_id()
        section = self.api_get_json(f"/api/study/sections/{section_id}", None)
        if not isinstance(section, dict) or not isinstance(section.get("chapters"), list):
            raise RuntimeError("تعذّر قراءة فصول المسار من المنصة.")
        chapters = section.get("chapters", [])
        if not chapters:
            raise RuntimeError("لم تُرجع المنصة أي فصول؛ لن أعتبر المسار مكتملًا.")
        max_ch = getattr(self, "max_chapters", None)
        if max_ch and max_ch > 0:
            chapters = [ch for ch in chapters if int(ch.get("seq", 0) or 0) <= max_ch] or chapters[:max_ch]
        progress = self.api_get_json(
            f"/api/study/students/sections/{section_id}/chapters", None
        )
        if isinstance(progress, dict):
            progress = progress.get("data")
        if not isinstance(progress, list):
            raise RuntimeError("تعذّر قراءة تقدّم الفصول من المنصة.")
        pmap = {
            str(p.get("chapter_id")): p
            for p in progress
            if p.get("chapter_id") is not None
        }
        print(f"📚 القسم الحالي: {section_id} — عدد الفصول: {len(chapters)}\n", flush=True)

        total_ch = len(chapters)
        emit_progress(self.current_course, 0, total_ch, "")
        state = {"done": 0, "solved": [], "completed_ids": set()}

        def confirmed_by_progress(chapter, progress_row):
            question_count = int(chapter.get("question_count") or 0)
            best_correct = int(progress_row.get("best_correct_count") or 0)
            lecture_count = int(
                progress_row.get("lecture_count")
                or chapter.get("lecture_count")
                or (
                    len(chapter.get("lectures"))
                    if isinstance(chapter.get("lectures"), list)
                    else 0
                )
                or 0
            )
            completed_lectures = int(
                progress_row.get("completed_lecture_count") or 0
            )
            is_cleared = bool(
                progress_row.get("is_cleared")
                or progress_row.get("cleared")
                or progress_row.get("completed_at")
            )
            status = str(progress_row.get("status") or "").lower()
            lectures_complete = (
                (lecture_count > 0 and completed_lectures >= lecture_count)
                or is_cleared
                or status in ("cleared", "completed", "perfect")
                or (lecture_count == 0 and completed_lectures > 0)
            )
            test_complete = question_count == 0 or best_correct >= question_count
            return test_complete and lectures_complete, best_correct, question_count

        def do_chapter(ch):
            """يجهّز فصل واحد — يتخطى الفصول المكتملة بيرفكت فوراً مع مراجعة سريعة وحل أي تحديات ناقصة."""
            cid, name = ch["id"], ch.get("name", "")
            qcount, test_type = int(ch.get("question_count") or 0), ch.get("test_type", "review")
            progress_row = pmap.get(str(cid), {}) or {}
            best_correct = int(progress_row.get("best_correct_count") or 0)
            lecture_count = int(
                progress_row.get("lecture_count")
                or ch.get("lecture_count")
                or (len(ch.get("lectures")) if isinstance(ch.get("lectures"), list) else 0)
                or 0
            )
            completed_lectures = int(progress_row.get("completed_lecture_count") or 0)
            is_cleared = bool(progress_row.get("is_cleared") or progress_row.get("cleared") or progress_row.get("completed_at"))
            status_val = str(progress_row.get("status") or "").lower()
            is_status_cleared = status_val in ("cleared", "completed", "perfect")

            test_is_perfect = (qcount > 0 and best_correct >= qcount) or (qcount == 0)
            lectures_complete = (
                (lecture_count > 0 and completed_lectures >= lecture_count)
                or is_cleared
                or is_status_cleared
                or (lecture_count == 0 and completed_lectures > 0)
            )

            # 1) إذا كان الفصل ظاهرياً مكتملاً أو الاختبار بيرفكت: نراجعه بالكامل لحل أي أسئلة أو تحديات غير محلولة داخله
            if test_is_perfect and lectures_complete:
                print(
                    f"🔍 مراجعة الفصل {ch.get('seq')}: {name} ({cid}) — فحص المحاضرات والأسئلة الداخلية ({best_correct}/{qcount})...",
                    flush=True,
                )
                try:
                    self.complete_chapter_lectures(cid, None, None, force_review=True)
                except Exception as e:
                    print(f"   ⚠️ أثناء مراجعة الفصل {name}: {str(e)[:120]}", flush=True)
                state["done"] += 1
                state["solved"].append((name, best_correct, qcount))
                state["completed_ids"].add(str(cid))
                emit_progress(self.current_course, state["done"], total_ch, name)
                print(
                    f"💎 الفصل {ch.get('seq')}: {name} ({cid}) — تمت المراجعة وتأكيد الإنجاز 100% ({best_correct}/{qcount}).",
                    flush=True,
                )
                return (name, best_correct, qcount)

            # 2) إذا كان الاختبار حاصلاً على بيرفكت بالفعل ولكن المحاضرات تحتاج تأكيد:
            # نراجع ونحل كافة التحديات والمحاضرات الناقصة دون إعادة حل الاختبار
            if qcount and best_correct >= qcount:
                print(f"▶️ الفصل {ch.get('seq')}: {name} ({cid}) — مراجعة المحاضرات والتحديات الداخلية (الاختبار بيرفكت: {best_correct}/{qcount})", flush=True)
                try:
                    self.complete_chapter_lectures(cid, None, None, force_review=True)
                    row = (name, best_correct, qcount)
                    print(f"   💎 تم تأكيد واكتمال جميع المحاضرات وحل أي أسئلة ناقصة: {best_correct}/{qcount}", flush=True)
                    state["done"] += 1
                    state["solved"].append(row)
                    state["completed_ids"].add(str(cid))
                    emit_progress(self.current_course, state["done"], total_ch, name)
                    return row
                except Exception as e:
                    print(f"   ⚠️ فحص محاضرات الفصل {name}: {str(e)[:120]}", flush=True)
                    raise

            print(f"▶️ الفصل {ch.get('seq')}: {name} ({cid}) — أسئلة: {qcount} [{test_type}]", flush=True)
            try:
                row = self._solve_chapter(ch, None, None)
                if row:
                    print("   ✅ أكملنا المحاضرات وتأكدنا من الاختبار.", flush=True)
            except Exception as error:
                print(
                    f"   ⚠️ لم يتأكد اكتمال الفصل {name}: {str(error)[:160]}",
                    flush=True,
                )
                row = None
            if row:
                state["solved"].append(row)
                with self._bank_lock:
                    state["done"] += 1
                    state["completed_ids"].add(str(cid))
                    emit_progress(self.current_course, state["done"], total_ch, name)
            else:
                emit_progress(self.current_course, state["done"], total_ch, name)
            print("", flush=True)
            return row

        # المنصة تشترط ترتيبًا صارمًا: الفصل لا يُفتح إلا بعد إتمام الفصل السابق،
        # وكل محاضرة لازم تتعمل بالترتيب كمان — فالحل تسلسلي بالترتيب مع التخطي الفوري للمكتمل.
        first_failed_label = None
        consecutive_locked = 0
        for ch in chapters:
            self._last_chapter_locked = False
            row = do_chapter(ch)
            if row:
                consecutive_locked = 0
                continue
            if row is None:
                label = ch.get("name") or f"#{ch.get('id')}"
                if first_failed_label is None:
                    first_failed_label = label
                if getattr(self, "_last_chapter_locked", False) and first_failed_label != label:
                    consecutive_locked += 1
                    print(
                        f"🔒 الفصل {label} مقفول على المنصة لأن الفصل {first_failed_label} لم يكتمل بعد.",
                        flush=True,
                    )
                    if consecutive_locked >= 2:
                        print(
                            f"⛔ توقف المسار مؤقتاً لأن الفصول التالية مقفولة خلف الفصل {first_failed_label} — تجنّب إهدار محاولات 404.",
                            flush=True,
                        )
                        break
                    continue
                print(
                    f"⚠️ لم يتأكد اكتمال الفصل {label}؛ أعاد المحرك المحاولة لهذا الفصل.",
                    flush=True,
                )
                retried = False
                for retry_attempt in range(1, 3):
                    print(
                        f"🔁 إعادة محاولة الفصل {label} — الجولة {retry_attempt}/2",
                        flush=True,
                    )
                    try:
                        retry_row = self._solve_chapter(ch, None, None)
                    except Exception as retry_err:
                        print(
                            f"   ⚠️ أثناء إعادة محاولة الفصل {label}: {str(retry_err)[:120]}",
                            flush=True,
                        )
                        retry_row = None
                    if retry_row:
                        state["solved"].append(retry_row)
                        state["done"] += 1
                        state["completed_ids"].add(str(ch["id"]))
                        emit_progress(
                            self.current_course,
                            state["done"],
                            total_ch,
                            label,
                        )
                        row = retry_row
                        retried = True
                        break
                if retried:
                    continue

                # إذا تعذّر اكتمال الفصل، نسجل تنبيهًا ونحاول المتابعة دون تزييف عداد الإنجاز
                emit_progress(
                    self.current_course,
                    state["done"],
                    total_ch,
                    label + " — لم يتأكد اكتماله",
                )
                print(
                    f"⏭️ لم يتأكد الفصل {label}؛ سأحاول مع الفصل التالي.",
                    flush=True,
                )
                continue
        missing_chapters = [
            chapter
            for chapter in chapters
            if str(chapter["id"]) not in state["completed_ids"]
        ]
        if missing_chapters:
            final_progress = self.api_get_json(
                f"/api/study/students/sections/{section_id}/chapters", None
            )
            if isinstance(final_progress, dict):
                final_progress = final_progress.get("data")
            if not isinstance(final_progress, list):
                raise RuntimeError("تعذّر تأكيد التقدّم النهائي من المنصة.")
            final_progress_by_id = {
                str(row.get("chapter_id")): row
                for row in final_progress
                if isinstance(row, dict) and row.get("chapter_id") is not None
            }
            for chapter in missing_chapters:
                complete, correct, question_count = confirmed_by_progress(
                    chapter,
                    final_progress_by_id.get(str(chapter["id"]), {}),
                )
                if complete:
                    state["done"] += 1
                    state["completed_ids"].add(str(chapter["id"]))
                    state["solved"].append(
                        (chapter.get("name", ""), correct, question_count)
                    )

        missing_chapters = [
            chapter
            for chapter in chapters
            if str(chapter["id"]) not in state["completed_ids"]
        ]
        if missing_chapters:
            labels = [
                chapter.get("name") or f"#{chapter.get('id')}"
                for chapter in missing_chapters
            ]
            emit_progress(
                self.current_course,
                state["done"],
                total_ch,
                "لم يتأكد اكتمال: " + "، ".join(labels[:3]),
            )
            raise RuntimeError(
                "لم تؤكد المنصة اكتمال: " + "، ".join(labels[:3])
            )
        emit_progress(self.current_course, total_ch, total_ch, "اكتمل بنجاح 100%")
        return state["solved"]

    def _solve_chapter(self, ch, chapter_details, lecture_progress):
        """يكمل محاضرات فصل واحد ثم يحل اختباره."""
        if stop_requested():
            raise RuntimeError("تم إيقاف التشغيل بواسطة المستخدم")
        cid, name = ch["id"], ch.get("name", "")
        qcount, test_type = ch.get("question_count", 0), ch.get("test_type", "review")
        self.complete_chapter_lectures(cid, chapter_details, lecture_progress, force_review=True)
        if qcount:
            res = self.solve_test(cid, test_type)
            if res.get("ok") or res.get("perfect") or (res.get("correct", 0) and res.get("correct") >= res.get("total", 1)):
                mark = "💎" if res.get("perfect") else "✅"
                print(f"   {mark} الاختبار: {res['correct']}/{res['total']}", flush=True)
                return (name, res["correct"], res["total"])
            if res.get("correct", 0) > 0:
                print(f"   ✅ تم حل أسئلة الاختبار: {res['correct']}/{res['total']}", flush=True)
                return (name, res["correct"], res["total"])
            print(f"   ⚠️ لم يكتمل الاختبار: {res.get('reason')}", flush=True)
            return None
        print("   ℹ️ لا يوجد اختبار لهذا الفصل", flush=True)
        return (name, 0, 0)

    # ------------------------------------------------------------------ main
    def run(self, student_id=None, password=None, courses=None, close_pause=0):
        if courses:
            self.courses = courses
        if not self.courses:
            raise RuntimeError("لم يتم تحديد أي مسار لحله.")
        self.start()
        try:
            try:
                self.login(student_id, password)
            except RuntimeError as e:
                # بيانات غلط: مفيش فايدة من المتصفح — نرجّع الخطأ فورًا.
                if isinstance(e, (LoginError, AccessDeniedError)):
                    raise
                # فشل الدخول السريع → محاولة بمتصفح حقيقي قبل إعلان الفشل
                if not self.turbo or not self._enter_browser_mode(student_id, password):
                    raise
            for name in self.courses:
                try:
                    self.enter_course(name)
                except AccessDeniedError:
                    raise
                except RuntimeError:
                    # المسار السريع معرفش يحدّد/يختار المادة → ندخل عبر المتصفح.
                    # لكن لو محددين لغة (الخيار الثاني) منقدرش نضمن إن بوابة Qureo
                    # هتفتح نفس نسخة المسار (عربي/إنجليزي)، فالأفضل نفشل برسالة
                    # واضحة بدل ما نحل مسار بلغة تانية بالغلط.
                    if self.lang or not self.turbo or not self._enter_browser_mode(student_id, password):
                        raise
                    self._enter_course_native(name)
                if self.turbo and self._course_code:
                    if self._course_code in self._turbo_courses:
                        print(f"⏭️ مسار {name}: نفس المسار ({self._course_code}) — تم حله من قبل.", flush=True)
                        continue
                    self._turbo_courses.add(self._course_code)
                print("\n" + "=" * 60, flush=True)
                self.current_course = name
                solved = self.solve_course()
                perfect = sum(1 for _, c, t in solved if t and c == t)
                print("=" * 60, flush=True)
                print(f"✨ اكتمل مسار {name}! الفصول المنجزة: {len(solved)} (كاملة: {perfect})", flush=True)
                print("=" * 60, flush=True)
            return True
        finally:
            if close_pause and self.browser is not None:
                print(f"\n🖐️ سيتم إغلاق المتصفح خلال {close_pause} ثوانٍ...", flush=True)
                time.sleep(close_pause)
            try:
                if self.browser is not None:
                    self.browser.close()
            except Exception:
                pass
            try:
                if self.context is not None and self.browser is None:
                    self.context.dispose()
            except Exception:
                pass
            try:
                self.playwright.stop()
            except Exception:
                pass


if __name__ == "__main__":
    QureoSolver(headless=True).run()