import os

solver_path = r"C:\Users\HOSSAM\Desktop\QUIZORA\backend\qureo_solver.py"
with open(solver_path, "r", encoding="utf-8") as f:
    text = f.read()

# 1. Update _stored_key to map lecture steps automatically
stored_key_target = """        return result

    def _save_key(self, cid, key):"""

stored_key_replacement = """        # ربط كل خطوة داخل المحاضرة بمفتاح مباشر مثل lid_step_1 أو lid1 أو lid01
        lids = {}
        for k, v in list(result.items()):
            if str(k).startswith("_obj_"):
                continue
            k_str = str(k)
            if len(k_str) >= 9 and k_str[:8].isdigit():
                lid = k_str[:8]
                lids.setdefault(lid, []).append((k_str, v))
        for lid, items in lids.items():
            items.sort(key=lambda x: x[0])
            for step_idx, (k_orig, v_orig) in enumerate(items, 1):
                for alias in (f"{lid}{step_idx}", f"{lid}0{step_idx}", f"{lid}_{step_idx}", f"{lid}_step_{step_idx}"):
                    if alias not in result:
                        result[alias] = v_orig

        return result

    def _save_key(self, cid, key):"""

if stored_key_target in text:
    text = text.replace(stored_key_target, stored_key_replacement, 1)
    print("✓ Updated _stored_key with automatic step mapping")
else:
    print("⚠️ stored_key_target not found")

# 2. Update solve_lecture_in_browser loop
start_marker = "            # حلقة شاملة لحل جميع خطوات المحاضرة (1، 2، 3...) حتى الانتهاء\n            for step_iteration in range(max_steps):"
end_marker = "            return solved_any\n        except Exception as error:"

idx1 = text.find(start_marker)
idx2 = text.find(end_marker)

if idx1 != -1 and idx2 != -1:
    target_block = text[idx1:idx2 + len("            return solved_any")]
    
    new_loop = """            # حلقة شاملة لحل جميع خطوات المحاضرة (1، 2، 3...) حتى الانتهاء
            for step_iteration in range(max_steps):
                self.page.wait_for_timeout(250)

                # 1) فحص زر الانتقال للدرس التالي أو زر الانتقال إلى المراجعة (في نهاية الفصل)
                next_finish_btn = self.page.locator(
                    "button:has-text('الانتقال إلى الدرس التالي'), a:has-text('الانتقال إلى الدرس التالي'), "
                    "button:has-text('الانتقال إلى المراجعة'), a:has-text('الانتقال إلى المراجعة'), "
                    "button:has-text('الانتقال إلى الاختبار'), a:has-text('الانتقال إلى الاختبار')"
                ).first
                try:
                    if next_finish_btn.is_visible() and next_finish_btn.is_enabled():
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

                # 3) فحص محرر الأكواد (Monaco, Ace, CodeMirror, textarea)
                editor = self.page.locator(
                    ".monaco-editor textarea, textarea[aria-label*='Editor'], .cm-editor .cm-content, .CodeMirror textarea, .ace_text-input, textarea, [contenteditable='true']"
                ).last
                try:
                    if not editor.is_visible():
                        editor.wait_for(state="visible", timeout=2000)
                except Exception:
                    pass

                if not editor.is_visible():
                    try:
                        if next_finish_btn.is_visible() and next_finish_btn.is_enabled():
                            next_finish_btn.click(timeout=1500)
                            return True
                    except Exception:
                        pass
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
                    body_txt = self.page.locator("body").inner_text()
                except Exception:
                    pass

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

                # إذا كانت الخطوة محلولة بنجاح مسبقاً (زر التالي نشط ورد المعلم إيجابي ولا يوجد خطأ):
                # نضغط على التالي فوراً دون إعادة كتابة ولا ضغط "أعد المحاولة"
                if next_step_btn and has_success_dialogue and not has_error_dialogue:
                    try:
                        next_step_btn.click(timeout=1200)
                        self.page.wait_for_timeout(300)
                        solved_any = True
                        print(f"   ⏩ الخطوة {step_num} محلولة بنجاح مسبقاً، تم الانتقال للخطوة التالية.", flush=True)
                        continue
                    except Exception:
                        pass

                # 6) استخراج الكود المطلوب لهذه الخطوة تحديداً
                target_code = None
                is_run_only = ("دون تعديل البرنامج" in body_txt or "دون تعديل الكود" in body_txt or "دون تعديل" in body_txt)

                # أ) أولاً: البحث في قائمة code_talks بالترتيب المطابق لرقم الخطوة
                if code_talks:
                    code_idx = step_num - 1
                    if 0 <= code_idx < len(code_talks):
                        ct = code_talks[code_idx]
                        ct_id = ct.get("id")
                        ct_body = ct.get("body") if isinstance(ct.get("body"), dict) else {}
                        stored_val = key.get(ct_id) or key.get(str(ct_id))
                        if not stored_val:
                            for sk in (f"{lid}_step_{step_num}", f"{lid}_{step_num}", f"{lid}{step_num}", f"{lid}0{step_num}"):
                                stored_val = key.get(sk) or key.get(int(sk) if str(sk).isdigit() else 0)
                                if stored_val: break
                        if stored_val:
                            v = stored_val[1] if isinstance(stored_val, (list, tuple)) else stored_val
                            if isinstance(v, dict):
                                if v.get("run_only"): is_run_only = True
                                v = v.get("value") or v.get("code") or ""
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
                    for sk in (
                        f"{lid}_step_{step_num}", f"{lid}_{step_num}", f"{lid}{step_num}", f"{lid}0{step_num}", f"{lid}00{step_num}",
                        str(lid), int(lid) if str(lid).isdigit() else 0
                    ):
                        cand = key.get(sk) or key.get(int(sk) if str(sk).isdigit() else 0)
                        if cand:
                            v = cand[1] if isinstance(cand, (list, tuple)) else cand
                            if isinstance(v, dict):
                                if v.get("run_only"): is_run_only = True
                                v = v.get("value") or v.get("code") or ""
                            if v and str(v).strip():
                                target_code = self._clean_python_code(str(v))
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
                                target_code = self._clean_python_code(str(v))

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
                                if (t && (t.includes('print(') || t.includes('console.log(') || t.includes('=') || t.startsWith('#') || t.includes('for ') || t.includes('import ') || t.includes('pears') || t.includes('type('))) {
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

                # 7) فحص زر تشغيل الكود ومعرفة هل هو معطّل من محاولة سابقة
                run_btn = None
                for rc in (
                    self.page.get_by_text("تشغيل الكود", exact=False),
                    self.page.get_by_text("تشغيل", exact=False),
                    self.page.locator("button:has-text('تشغيل الكود'), button:has-text('تشغيل'), button:has-text('Run'), button.run-button, button[aria-label*='تشغيل']")
                ):
                    try:
                        btn = rc.nth(0) if hasattr(rc, "nth") else (rc.first if hasattr(rc, "first") else rc)
                        if btn.is_visible():
                            run_btn = btn
                            break
                    except Exception:
                        continue
                if run_btn is None:
                    run_btn = self.page.get_by_text("تشغيل الكود", exact=False)

                run_is_disabled = False
                try:
                    run_is_disabled = run_btn.is_disabled() or "disabled" in (run_btn.get_attribute("class") or "").lower()
                except Exception:
                    pass

                # 8) فحص هل السؤال تم حله بشكل خاطئ سابقاً ويتطلب ضغط [أعد المحاولة] لفك قفله
                # زر [أعد المحاولة] موجود دائماً أعلى الشاشة. لا نضغط عليه إلا إذا:
                # أ) ظهر رد يفيد الخطأ مثل "لم تتم الطباعة" أو "حاول مرة أخرى".
                # ب) أو كان زر "تشغيل الكود" معطلاً ومقفولاً من تشغيل سابق خاطئ.
                retry_loc = self.page.locator("button:has-text('أعد المحاولة'), a:has-text('أعد المحاولة'), .retry-button")
                needs_unlock = has_error_dialogue or run_is_disabled
                if needs_unlock and _is_loc_active(retry_loc):
                    print(f"   🔄 رصد قفل/خطأ سابق في الخطوة {step_num}، جاري النقر على [أعد المحاولة] لفك القفل وإدخال الكود الصحيح...", flush=True)
                    try:
                        retry_loc.first.click(timeout=1500)
                        self.page.wait_for_timeout(350)
                    except Exception:
                        pass

                # 9) فحص خانة إدخال فراغات (FITB / Placeholders)
                fitb_input = self.page.locator(
                    "input.fitb-input, input[class*='fitb'], input[class*='blank'], input[name*='fitb'], [data-fitb] input, .monaco-editor input, .ace_editor input"
                ).first
                has_fitb = _is_loc_active(fitb_input)

                if has_fitb:
                    fitb_val = None
                    if code_talks:
                        code_idx = step_num - 1
                        if 0 <= code_idx < len(code_talks):
                            ct = code_talks[code_idx]
                            ct_id = ct.get("id")
                            stored_cand = key.get(ct_id) or key.get(str(ct_id))
                            if stored_cand:
                                sc_val = stored_cand[1] if isinstance(stored_cand, (list, tuple)) else stored_cand
                                if isinstance(sc_val, list) and sc_val and isinstance(sc_val[0], dict):
                                    fitb_val = sc_val[0].get("code")
                                elif isinstance(sc_val, dict) and sc_val.get("answers"):
                                    fitb_val = sc_val["answers"][0].get("code")
                            if not fitb_val:
                                for c in (ct.get("body") or {}).get("codes", []):
                                    if isinstance(c, dict) and c.get("placeholders"):
                                        p0 = c["placeholders"][0]
                                        fitb_val = p0.get("model_answer") or p0.get("alternative_code")
                                        if fitb_val: break
                    if not fitb_val and target_code and len(target_code.splitlines()) <= 2:
                        fitb_val = target_code.strip()
                    if fitb_val:
                        fitb_val = self._clean_python_code(str(fitb_val))
                        try:
                            fitb_input.click()
                            self.page.keyboard.press("Control+A")
                            self.page.keyboard.press("Backspace")
                            fitb_input.fill(fitb_val)
                            print(f"   🧩 تم ملء فراغ الخطوة {step_num} بالقيمة: {fitb_val!r}", flush=True)
                        except Exception:
                            pass
                elif not is_run_only and target_code:
                    try:
                        editor.click()
                        self.page.keyboard.press("Control+A")
                        self.page.keyboard.press("Backspace")
                        self.page.wait_for_timeout(30)
                        self.page.evaluate('''(code) => {
                            try {
                                if (window.monaco && window.monaco.editor) {
                                    const eds = window.monaco.editor.getEditors();
                                    if (eds && eds.length > 0) { eds[0].setValue(code); return true; }
                                }
                                if (window.ace) {
                                    const el = document.querySelector('.ace_editor');
                                    if (el) { ace.edit(el).setValue(code, 1); return true; }
                                }
                            } catch(e) {}
                            return false;
                        }''', target_code)
                        editor.fill(target_code)
                        self.page.wait_for_timeout(60)
                        print(f"   ✍️ تمت كتابة كود الخطوة {step_num}: {target_code!r}", flush=True)
                    except Exception:
                        try:
                            editor.fill(target_code)
                        except Exception:
                            pass
                elif is_run_only:
                    print(f"   ▶️ الخطوة {step_num}: تشغيل الكود دون تعديل البرنامج.", flush=True)

                # 10) الضغط على زر "تشغيل الكود"
                try:
                    run_btn.click(timeout=1500)
                    self.page.wait_for_timeout(600)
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

            return solved_any"""

    text = text[:idx1] + new_loop + text[idx2 + len("            return solved_any"):]
    print("✓ Updated solve_lecture_in_browser loop")
else:
    print("⚠️ solve_lecture_in_browser markers not found")

# 3. Update solve_test max_attempts
st_target = "        attempt = 1\n        max_attempts = 3\n        while last_correct < total and attempt < max_attempts:"
st_repl = "        attempt = 1\n        max_attempts = getattr(self, 'max_test_attempts', 3 if getattr(self, 'turbo', False) else 12)\n        while last_correct < total and attempt < max_attempts:"
if st_target in text:
    text = text.replace(st_target, st_repl, 1)
    print("✓ Updated solve_test max_attempts")
else:
    print("⚠️ solve_test target not found")

# 4. Update do_chapter to propagate RuntimeError when lectures incomplete
dc_target = """                try:
                    self.complete_chapter_lectures(cid, None, None, force_review=True)
                    row = (name, best_correct, qcount)
                    print(f"   💎 تم تأكيد واكتمال جميع المحاضرات وحل أي أسئلة ناقصة: {best_correct}/{qcount}", flush=True)
                    state["done"] += 1
                    state["solved"].append(row)
                    state["completed_ids"].add(str(cid))
                    emit_progress(self.current_course, state["done"], total_ch, name)
                    return row
                except Exception as e:
                    print(f"   ⚠️ فحص محاضرات الفصل {name}: {str(e)[:120]}", flush=True)"""

dc_repl = """                try:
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
                    raise"""

if dc_target in text:
    text = text.replace(dc_target, dc_repl, 1)
    print("✓ Updated do_chapter exception propagation")
else:
    print("⚠️ do_chapter target not found")

with open(solver_path, "w", encoding="utf-8") as f:
    f.write(text)

print("🎉 Finished writing qureo_solver.py successfully!")
