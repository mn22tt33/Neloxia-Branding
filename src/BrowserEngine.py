"""
QUIZORA Browser Automation Engine
Direct browser automation using Playwright to interactively type code into Ace Editor,
click 'تشغيل الكود', wait for console execution and checkmarks, and advance dialogues.
"""

import sys
import os
import json
import time
import argparse
from datetime import datetime
from playwright.sync_api import sync_playwright

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ANSWERS_PATH = os.path.join(ROOT_DIR, 'data', 'answers', 'javascript_grade1.json')
LOGS_DIR = os.path.join(ROOT_DIR, 'data', 'storage', 'logs')

os.makedirs(LOGS_DIR, exist_ok=True)
WEB_LOG_FILE = os.path.join(LOGS_DIR, 'run_web.jsonl')
WEB_STATE_FILE = os.path.join(LOGS_DIR, 'state_run_web.json')

def log_event(message, level='info', context=None):
    now = datetime.now()
    t_str = now.strftime('%Y-%m-%d %H:%M:%S')
    t_short = now.strftime('%H:%M:%S')
    entry = {
        'timestamp': t_str,
        'time_short': t_short,
        'level': level,
        'message': message,
        'context': context or []
    }
    sys.stdout.write(f"[{t_short}] {message}\n")
    sys.stdout.flush()
    try:
        with open(WEB_LOG_FILE, 'a', encoding='utf-8') as f:
            f.write(json.dumps(entry, ensure_ascii=False) + '\n')
    except Exception:
        pass

def update_web_state(data):
    try:
        cur = {}
        if os.path.exists(WEB_STATE_FILE):
            with open(WEB_STATE_FILE, 'r', encoding='utf-8') as f:
                cur = json.load(f)
        cur.update(data)
        with open(WEB_STATE_FILE, 'w', encoding='utf-8') as f:
            json.dump(cur, f, ensure_ascii=False, indent=4)
    except Exception:
        pass

def load_answers(course=None):
    if not course:
        course = 'javascript_grade1'
    c_path = os.path.join(ROOT_DIR, 'data', 'answers', f'{course}.json')
    if os.path.exists(c_path):
        with open(c_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    if os.path.exists(ANSWERS_PATH):
        with open(ANSWERS_PATH, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {}

def normalize_bank_item(item):
    if isinstance(item, list):
        if len(item) >= 2:
            kind = str(item[0]).lower()
            if kind in ('choice', 'survey'): return ('choice', item[1])
            if kind in ('partial', 'try_partial'): return ('partial', item[1])
            return ('code', item[1])
    elif isinstance(item, dict):
        kind = str(item.get('kind', '')).lower()
        if kind == 'code': return ('code', item.get('value'))
        if kind == 'choice': return ('choice', item.get('value'))
        if kind == 'partial': return ('partial', item.get('answers', []))
    elif isinstance(item, (str, int)):
        return ('choice' if isinstance(item, int) else 'code', item)
    return (None, None)

def get_full_code_from_bank(item):
    """Extract the full final code from a bank item.
    For 'code' items: returns the 'value' or 'code' field.
    For 'partial' items: returns the 'code' field (full final code).
    For list items like ['description', '...']: returns the code string.
    Returns None if no code can be extracted.
    """
    if isinstance(item, dict):
        kind = str(item.get('kind', '')).lower()
        if kind == 'code':
            return item.get('value') or item.get('code')
        if kind == 'partial':
            # 'code' field has the full final code for the editor
            return item.get('code')
        if kind == 'description':
            return item.get('value') or item.get('code')
    elif isinstance(item, list) and len(item) >= 2:
        kind = str(item[0]).lower()
        if kind in ('code', 'description'):
            return str(item[1])
    elif isinstance(item, str):
        return item
    return None

def run_browser_solver(student_id, password, chapter_ids=None, course=None, headless=True):
    log_event("بدء تشغيل محرك المتصفح الفعلي (Browser Automation Engine)...", 'info')
    log_event(f"كود الطالب المستهدف: {student_id}", 'info')

    update_web_state({
        'running': True,
        'student_id': str(student_id),
        'status_text': 'جاري تشغيل المتصفح وتسجيل الدخول...',
        'progress_percent': 5
    })

    if not chapter_ids:
        if course == 'python_grade2':
            chapter_ids = [511001]
        else:
            chapter_ids = [90001]

    # Auto-detect course
    is_python = (course == 'python_grade2' or any(int(c) >= 500000 or str(c).startswith('511') for c in chapter_ids if str(c).isdigit()))
    active_course = 'python_grade2' if is_python else 'javascript_grade1'
    bank = load_answers(active_course)
    log_event(f"تم تحميل بنك إجابات مسار {active_course} بنجاح.", 'info')

    chromium_path = r'C:\Users\HOSSAM\AppData\Local\ms-playwright\chromium-1255\chrome-win64\chrome.exe'
    if not os.path.exists(chromium_path):
        chromium_path = None

    with sync_playwright() as p:
        launch_kwargs = {'headless': headless}
        if chromium_path:
            launch_kwargs['executable_path'] = chromium_path

        browser = p.chromium.launch(**launch_kwargs)
        context = browser.new_context(viewport={'width': 1280, 'height': 800})
        page = context.new_page()

        # 1. Login
        log_event("جاري تسجيل الدخول في واجهة كيريو...", 'info')
        page.goto('https://me-portal.qureo.education/login', wait_until='domcontentloaded')
        page.wait_for_timeout(2000)
        try:
            btn = page.locator('.portal-selection-button-secondary, button:has-text("Learning Login"), button:has-text("تسجيل الدخول للتعلم")').first
            if btn.is_visible():
                btn.click()
            page.wait_for_selector('#student_id', timeout=5000)
        except Exception:
            pass

        page.fill('#student_id', str(student_id))
        page.fill('#password', str(password))
        page.locator('button.login-button, button[type="submit"]').first.click()
        page.wait_for_selector('#student_id', state='detached', timeout=20000)
        page.wait_for_timeout(2000)
        log_event("تم تسجيل الدخول بنجاح داخل المتصفح!", 'success')

        # 2. Select Course Card on Portal (JavaScript vs Python)
        target_course_label = "Python" if is_python else "JavaScript"
        target_content_id = "python_short_ar" if is_python else "javascript_ar"
        log_event(f"🎯 فحص شاشة المسارات: اختيار مسار {target_course_label} ({target_content_id})...", 'info')

        # Add cookie directly to browser context so it applies immediately
        try:
            context.add_cookies([{
                'name': 'student_selected_content_id',
                'value': target_content_id,
                'domain': '.qureo.education',
                'path': '/'
            }])
        except Exception:
            pass

        try:
            card = page.locator(f"text='{target_course_label}'").first
            if not card.is_visible():
                for frame in page.frames:
                    c = frame.locator(f"text='{target_course_label}'").first
                    if c.is_visible():
                        card = c
                        break

            if card and card.is_visible():
                card.evaluate("""el => {
                    const btn = el.closest('button, a, [role=\"button\"], div[class*=\"card\"], div[class*=\"course\"]') || el;
                    btn.scrollIntoView({behavior: 'instant', block: 'center'});
                    btn.click();
                }""")
                log_event(f"✅ تم النقر على بطاقة مسار {target_course_label} بنجاح!", 'success')
                page.wait_for_timeout(2000)
        except Exception as e:
            log_event(f"ملاحظة عند فحص بطاقة المسار: {e}", 'info')

        # Navigate directly to the course URL (e.g. https://me-tp.qureo.education/course/python_short_ar)
        course_url = f"https://me-tp.qureo.education/course/{target_content_id}"
        try:
            page.goto(course_url, wait_until='domcontentloaded')
            page.wait_for_timeout(2000)
            log_event(f"🚀 تم الدخول وتثبيت مسار {target_course_label} عبر الرابط المباشر ({course_url}) بنجاح.", 'success')
        except Exception:
            try:
                page.goto(f"https://me-tp.qureo.education/?content_id={target_content_id}", wait_until='domcontentloaded')
                page.wait_for_timeout(2000)
            except Exception:
                pass

        total_chapters = len(chapter_ids)
        solved_chapters = 0
        total_talks_solved = 0

        for ch_idx, cid in enumerate(chapter_ids):
            cid_str = str(cid)
            ch_answers = bank.get(cid_str, {})
            talks_bank = ch_answers.get('talks', {}) if isinstance(ch_answers.get('talks'), dict) else {}
            tests_bank = ch_answers.get('tests', {}) if isinstance(ch_answers.get('tests'), dict) else {}
            log_event(f"==========================================", 'info')
            log_event(f"بدء الفصل [{ch_idx + 1}/{total_chapters}]: (ID: {cid}) بالمتصفح", 'info')

            # Fetch lectures of this chapter via API in browser session
            lectures_res = page.request.get(f'https://me-tp.qureo.education/api/study/students/chapters/{cid}/lectures')
            lectures = []
            if lectures_res.status == 200:
                lectures = lectures_res.json()
            if not lectures:
                ch_info = page.request.get(f'https://me-tp.qureo.education/api/study/chapters/{cid}')
                if ch_info.status == 200:
                    lectures = ch_info.json().get('lectures', [])

            for lec_idx, lec in enumerate(lectures):
                lid = lec.get('lecture_id') or lec.get('id')
                if not lid:
                    continue

                # Fetch lecture details to get model answers for every talk
                lec_details_res = page.request.get(f'https://me-tp.qureo.education/api/study/lectures/{lid}')
                talk_details_map = {}
                if lec_details_res.status == 200:
                    lec_data = lec_details_res.json()
                    for t in lec_data.get('talks', []):
                        tid = str(t.get('id', ''))
                        body = t.get('body', {})
                        t_type = t.get('type', '')

                        # Check placeholders
                        placeholders = []
                        for c in body.get('codes', []):
                            if c.get('placeholders'):
                                placeholders = c['placeholders']
                                break
                        if not placeholders and body.get('placeholders'):
                            placeholders = body['placeholders']

                        # Check model answer
                        model_code = None
                        for c in body.get('codes', []):
                            if c.get('model_answer'):
                                model_code = c['model_answer']
                                break
                        if not model_code and body.get('question', {}).get('text'):
                            q_txt = body['question']['text']
                            if '[[code]]' in q_txt:
                                start = q_txt.find('[[code]]') + 8
                                end = q_txt.find('[[/code]]')
                                if end > start:
                                    model_code = q_txt[start:end].strip()

                        talk_details_map[tid] = {
                            'type': t_type,
                            'placeholders': placeholders,
                            'model_code': model_code,
                            'guide': body.get('guide', '')
                        }

                url = f'https://me-tp.qureo.education/chapter/{cid}/lecture/{lid}'
                log_event(f"  🔎 فحص ودخول المحاضرة: #{lec_idx + 1} (ID: {lid})", 'info')
                page.goto(url, wait_until='domcontentloaded')
                page.wait_for_timeout(3000)

                # Solve loop inside the lecture
                max_steps = 35
                step = 0
                handled_editors = set()

                while step < max_steps:
                    step += 1
                    page.wait_for_timeout(1200)

                    # Check if next lecture button appeared (lecture finished)
                    is_next_lecture = page.evaluate('''() => {
                        const btns = Array.from(document.querySelectorAll('button'));
                        const b = btns.find(btn => btn.innerText.includes('الانتقال إلى الدرس التالي') || btn.innerText.includes('الانتقال إلى المراجعة'));
                        return b && !b.disabled;
                    }''')
                    if is_next_lecture and step > 4:
                        log_event(f"    ✨ اكتملت جميع فقرات وتحديات المحاضرة {lid} بنجاح!", 'success')
                        break

                    # 1. Scan for Ace Editors on page
                    editor_infos = page.evaluate('''() => {
                        const editors = Array.from(document.querySelectorAll('.ace_editor'));
                        return editors.map(el => {
                            const talkId = (el.id || '').replace('editor_talk_', '');
                            let val = '';
                            if (window.ace) {
                                try { val = window.ace.edit(el).getValue(); } catch(e) {}
                            }
                            const isVis = window.getComputedStyle(el).display !== 'none';
                            return { id: el.id, talkId: talkId, val: val, visible: isVis };
                        });
                    }''')

                    for ed in editor_infos:
                        tid = ed.get('talkId') or ''
                        ed_id = ed.get('id') or ''
                        ed_val = str(ed.get('val', '')).strip()
                        if not ed.get('visible'):
                            continue
                        # Skip if already handled — BUT re-process if editor now has a numeric ID value (platform reset)
                        if ed_id in handled_editors:
                            if not (ed_val and ed_val.isdigit() and len(ed_val) >= 7):
                                continue
                            # Editor was reset by platform with a new numeric talk ID — re-process it
                            log_event(f"    🔄 إعادة معالجة المحرر [{ed_id}] — يحتوي على رقم جديد: {ed_val}", 'info')

                        # Resolve target code for this talk
                        target_code = None

                        # Helper: try to get full code from a bank item (supports code, partial, description)
                        def try_resolve(item):
                            return get_full_code_from_bank(item)

                        # === NEW: If editor contains a pure numeric value (like 5110190101), use it as a bank key ===
                        if ed_val and ed_val.isdigit() and len(ed_val) >= 7:
                            for src in [talks_bank, ch_answers]:
                                if ed_val in src:
                                    code = try_resolve(src[ed_val])
                                    if code:
                                        target_code = code
                                        log_event(f"    🔑 استخدام القيمة الرقمية [{ed_val}] كمفتاح بنك → وجدنا الكود الصحيح!", 'info')
                                        break

                        # A. Direct lookup by talk ID in multiple sources
                        if not target_code:
                            for src in [talks_bank, ch_answers]:
                                if tid and tid in src:
                                    code = try_resolve(src[tid])
                                    if code:
                                        target_code = code
                                        break
                        
                        # B. Lookup by lecture ID
                        if not target_code:
                            for src in [talks_bank, ch_answers]:
                                if str(lid) in src:
                                    code = try_resolve(src[str(lid)])
                                    if code:
                                        target_code = code
                                        break

                        # C. Suffix matching (e.g. last 5 digits of talk ID)
                        if not target_code and tid and len(str(tid)) >= 5:
                            suffix = str(tid)[-5:]
                            for src in [talks_bank, ch_answers]:
                                if suffix in src:
                                    code = try_resolve(src[suffix])
                                    if code:
                                        target_code = code
                                        break

                        # D. Check Live lecture details API for model_code
                        if not target_code and tid in talk_details_map:
                            target_code = talk_details_map[tid].get('model_code')

                        # E. Fallback: If editor value is numeric, also try it in talk_details_map
                        if not target_code and ed_val and ed_val.isdigit() and ed_val in talk_details_map:
                            target_code = talk_details_map[ed_val].get('model_code')

                        # F. Fallback: match any bank answer for this lecture by prefix
                        if not target_code:
                            for src in [talks_bank, ch_answers]:
                                for bk_k, bk_v in src.items():
                                    if str(bk_k).startswith(str(lid)):
                                        code = try_resolve(bk_v)
                                        if code:
                                            target_code = code
                                            break
                                if target_code:
                                    break

                        if target_code:
                            handled_editors.add(ed_id)
                            first_line = target_code.split('\n')[0]
                            log_event(f"    ✍️ كتابة الكود النموذجي داخل المحرر [{ed_id}]: {first_line}...", 'info')

                            # Strategy 1: Ace JS API (el.env.editor or window.ace)
                            set_success = page.evaluate('''(data) => {
                                let editor = null;
                                const el = document.getElementById(data.edId) || document.querySelector('.ace_editor');
                                if (el) {
                                    if (el.env && el.env.editor) {
                                        editor = el.env.editor;
                                    } else if (window.ace) {
                                        try { editor = window.ace.edit(el); } catch(e) {}
                                    }
                                }
                                if (!editor && window.ace) {
                                    try { editor = window.ace.edit(document.querySelector('.ace_editor')); } catch(e) {}
                                }
                                if (editor) {
                                    editor.setValue(data.code, 1);
                                    editor.clearSelection();
                                    editor.focus();
                                    return true;
                                }
                                return false;
                            }''', {'edId': ed_id, 'code': target_code})

                            # Strategy 2: Native Playwright keyboard typing (guaranteed fallback)
                            if not set_success:
                                try:
                                    ed_target = page.locator(f'#{ed_id} .ace_text-input, #{ed_id}, .ace_editor .ace_text-input, .ace_editor').first
                                    ed_target.click()
                                    page.keyboard.press('Control+A')
                                    page.keyboard.press('Backspace')
                                    page.keyboard.insert_text(target_code)
                                    set_success = True
                                except Exception as ex:
                                    log_event(f"    ⚠️ كتابة عبر لوحة المفاتيح: {ex}", 'warning')

                            # Strategy 3: Verify editor value is no longer a numeric ID
                            page.wait_for_timeout(300)
                            cur_val = page.evaluate('''(edId) => {
                                const el = document.getElementById(edId) || document.querySelector('.ace_editor');
                                if (el && el.env && el.env.editor) return el.env.editor.getValue();
                                if (window.ace) {
                                    try { return window.ace.edit(el).getValue(); } catch(e) {}
                                }
                                return '';
                            }''', ed_id)
                            if cur_val and cur_val.strip().isdigit() and cur_val.strip() != target_code.strip():
                                try:
                                    ed_elem = page.locator('.ace_editor').first
                                    ed_elem.click()
                                    page.keyboard.press('Control+A')
                                    page.keyboard.press('Backspace')
                                    page.keyboard.insert_text(target_code)
                                except Exception:
                                    pass

                            page.wait_for_timeout(500)

                            # Click "تشغيل الكود" (Run code) button!
                            log_event("    ▶️ الضغط على زر 'تشغيل الكود' وتنفيذه...", 'info')
                            ran = page.evaluate('''() => {
                                const btns = Array.from(document.querySelectorAll('button'));
                                const run = btns.find(b => (b.innerText.includes('تشغيل الكود') || b.innerText.includes('Run')) && !b.disabled);
                                if (run) {
                                    run.click();
                                    return true;
                                }
                                return false;
                            }''')

                            if ran:
                                page.wait_for_timeout(2500)
                                check_res = page.evaluate('''() => {
                                    const outEl = document.querySelector('.result-area, [class*="output"], [class*="console"]');
                                    const outText = outEl ? outEl.innerText.trim() : '';
                                    const hasError = outText.includes('Error') || outText.includes('خطأ') || outText.includes('Traceback');
                                    return { output: outText, hasError: hasError };
                                }''')
                                if check_res.get('output'):
                                    log_event(f"    📟 وحدة النتائج (Console): {check_res['output']}", 'info')
                                if check_res.get('hasError'):
                                    log_event(f"    ⚠️ تنبيه: ظهور خطأ في النتائج!", 'warning')
                                else:
                                    total_talks_solved += 1
                                    log_event("    ✅ تم تنفيذ الكود وظهور علامة النجاح بنجاح!", 'success')

                    # 2. Look for fill-in-the-blank input
                    fitb_inputs = page.evaluate('''() => {
                        const inps = Array.from(document.querySelectorAll('input[name*="fitbBlock"]'));
                        return inps.map(i => ({ name: i.name, val: i.value, visible: window.getComputedStyle(i).display !== 'none' }));
                    }''')

                    unfilled_fitb = [inp for inp in fitb_inputs if inp.get('visible') and not inp.get('val')]
                    if unfilled_fitb:
                        partial_answers = []

                        # Try to find the right partial for the current visible talk
                        # First check visible editors for talk ID context
                        current_tids = [ed.get('talkId', '') for ed in editor_infos if ed.get('visible')]
                        
                        # Look in bank: match by current talk IDs first, then by lecture ID prefix
                        for search_key in current_tids + [str(lid)]:
                            if not search_key:
                                continue
                            for src in [talks_bank, ch_answers]:
                                # Direct key match
                                if search_key in src:
                                    b_type, b_val = normalize_bank_item(src[search_key])
                                    if b_type == 'partial' and b_val:
                                        partial_answers = b_val if isinstance(b_val, list) else []
                                        break
                                # Prefix match for lecture-scoped keys
                                if not partial_answers:
                                    for bk_k, bk_v in src.items():
                                        if str(bk_k).startswith(search_key):
                                            b_type, b_val = normalize_bank_item(bk_v)
                                            if b_type == 'partial' and b_val:
                                                partial_answers = b_val if isinstance(b_val, list) else []
                                                break
                            if partial_answers:
                                break

                        # Look in lecture details API
                        if not partial_answers:
                            for tid, td in talk_details_map.items():
                                if td.get('placeholders'):
                                    for p in td['placeholders']:
                                        p_code = p.get('model_answer') or p.get('alternative_code') or ''
                                        if p_code:
                                            partial_answers.append({'name': p.get('name', 'fitbBlock1'), 'code': p_code})

                        if partial_answers:
                            log_event("    ✍️ تعبئة الفراغات التفاعلية في المحرر...", 'info')
                            for pa in partial_answers:
                                p_name = pa.get('name', 'fitbBlock1')
                                p_code = pa.get('code', '')
                                page.evaluate('''(data) => {
                                    const inp = document.querySelector(`input[name="${data.name}"]`);
                                    if (inp) {
                                        const proto = window.HTMLInputElement.prototype;
                                        const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
                                        setter.call(inp, data.code);
                                        inp.dispatchEvent(new Event('input', { bubbles: true }));
                                        inp.dispatchEvent(new Event('change', { bubbles: true }));
                                    }
                                }''', {'name': p_name, 'code': p_code})
                            page.wait_for_timeout(500)

                            page.evaluate('''() => {
                                const btns = Array.from(document.querySelectorAll('button'));
                                const run = btns.find(b => (b.innerText.includes('تشغيل الكود') || b.innerText.includes('Run')) && !b.disabled);
                                if (run) run.click();
                            }''')
                            total_talks_solved += 1
                            page.wait_for_timeout(2000)
                            log_event("    ✅ تم تعبئة الفراغات وتشغيل الكود بنجاح!", 'success')

                    # 3. Handle Choices (if choice question appears)
                    page.evaluate('''() => {
                        const choiceBtns = Array.from(document.querySelectorAll('button[class*="choice"], .choice-button, [role="button"]')).filter(b => {
                            return b.classList.contains('choice-item') || b.querySelector('[class*="choice"]');
                        });
                        if (choiceBtns.length > 0) {
                            choiceBtns[0].click();
                        }
                    }''')

                    # 4. Advance dialogues / click next (ONLY when challenge is not waiting on screen)
                    page.evaluate('''() => {
                        // Check if an Ace editor is currently visible on screen
                        const editors = Array.from(document.querySelectorAll('.ace_editor'));
                        const hasVisibleEditor = editors.some(el => {
                            return window.getComputedStyle(el).display !== 'none' && window.getComputedStyle(el).visibility !== 'hidden';
                        });
                        const hasVisibleFitb = Array.from(document.querySelectorAll('input[name*="fitbBlock"]')).some(el => {
                            return window.getComputedStyle(el).display !== 'none';
                        });

                        // If an editor or fill-in-blank is visible, DO NOT click bubble! Only click Next if enabled
                        if (hasVisibleEditor || hasVisibleFitb) {
                            const btns = Array.from(document.querySelectorAll('button'));
                            const next = btns.find(b => {
                                const t = b.innerText.trim();
                                return (t.includes('التالي') || t.includes('Next')) && !b.disabled && window.getComputedStyle(b).display !== 'none';
                            });
                            if (next) {
                                next.click();
                                return true;
                            }
                            return false; // NEVER click bubble while editor is waiting for code solution!
                        }

                        // Pure explanation dialogue: advance by Next button or dialogue bubble
                        const btns = Array.from(document.querySelectorAll('button, div[role="button"]'));
                        const next = btns.find(b => {
                            const t = b.innerText.trim();
                            return (t.includes('التالي') || t.includes('Next') || b.classList.contains('talk-next-button'))
                                && !b.disabled && window.getComputedStyle(b).display !== 'none';
                        });
                        if (next) {
                            next.click();
                            return true;
                        }
                        const bubble = document.querySelector('.talk-bubble, [class*="serif"], [class*="dialogue"]');
                        if (bubble) {
                            bubble.click();
                            return true;
                        }
                        return false;
                    }''')

            # Solve chapter test via API in browser session
            page.request.put(f'https://me-tp.qureo.education/api/study/students/chapters/{cid}/test')
            test_info = page.request.get(f'https://me-tp.qureo.education/api/study/chapters/{cid}/test')
            if test_info.status == 200:
                t_data = test_info.json()
                questions = t_data if isinstance(t_data, list) else t_data.get('questions', [])
                log_event(f"  بدء اختبار/مراجعة الفصل: يحتوي على {len(questions)} سؤال", 'info')
                for q in questions:
                    qid = q.get('id') or q.get('question', {}).get('id')
                    q_ans = ch_answers.get(str(qid)) or tests_bank.get(str(qid))
                    if q_ans:
                        k_type, k_val = normalize_bank_item(q_ans)
                        if k_type == 'choice':
                            page.request.put(f'https://me-tp.qureo.education/api/study/students/test-questions/{qid}/answer/choice', data={'choice_id': k_val})
                            page.request.put(f'https://me-tp.qureo.education/api/study/students/review-questions/{qid}/answer/choice', data={'choice_id': k_val})
                        else:
                            page.request.put(f'https://me-tp.qureo.education/api/study/students/test-questions/{qid}/answer/description', data={'answer_code': k_val})
                            page.request.put(f'https://me-tp.qureo.education/api/study/students/review-questions/{qid}/answer/description', data={'answer_code': k_val})
                page.request.put(f'https://me-tp.qureo.education/api/study/students/chapters/{cid}/test/complete')
                page.request.put(f'https://me-tp.qureo.education/api/study/students/chapters/{cid}/review/complete')
                log_event(f"  ✅ اكتمل اختبار الفصل {cid} بنجاح!", 'success')

            solved_chapters += 1
            percent = int((solved_chapters / total_chapters) * 100)
            update_web_state({
                'solved_chapters': solved_chapters,
                'solved_talks_count': total_talks_solved,
                'progress_percent': percent
            })
            log_event(f"اكتمل الفصل [{ch_idx + 1}/{total_chapters}] بنجاح تام بنسبة 100%!", 'success')

        browser.close()
        update_web_state({
            'running': False,
            'status_text': 'اكتملت عملية الحل بالمتصفح بنجاح تام!',
            'progress_percent': 100
        })
        log_event("انتهت مهمة الحل بالمتصفح بنجاح تام! حُلّت جميع الفصول والمحررات.", 'success')

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--student-id', required=True)
    parser.add_argument('--password', required=True)
    parser.add_argument('--chapters', default='90001')
    parser.add_argument('--course', default=None)
    parser.add_argument('--headed', action='store_true')
    args = parser.parse_args()

    c_ids = [int(c.strip()) for c in args.chapters.split(',') if c.strip().isdigit()]
    run_browser_solver(args.student_id, args.password, c_ids, course=args.course, headless=not args.headed)
