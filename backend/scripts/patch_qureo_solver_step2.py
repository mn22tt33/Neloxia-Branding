import re

path = 'C:/Users/HOSSAM/Desktop/QUIZORA/backend/qureo_solver.py'
with open(path, 'r', encoding='utf-8') as f:
    text = f.read()

# 1. Update _solve_lecture_talks around code_val and Hello fallback
old_talks_fallback = '''                # إذا لم يُعثر على كود محدد، نعتمد كودًا افتراضيًا سليمًا للمسار
                if not code_val:
                    code_val = 'console.log("Hello");' if "javascript" in lang_str else "print('Hello')"'''

new_talks_fallback = '''                # إذا لم يُعثر على كود محدد، لا نرسل كوداً وهمياً حتى لا نفسد حل الطالب ونترك الحل للمتصفح
                if not code_val:
                    unresolved_talk_ids.append(talk_id)
                    continue

                # تحديد نوع اللغة بدقة (HTML أو CSS أو Python أو JS)
                code_str = str(code_val).strip()
                if "<" in code_str and ">" in code_str:
                    lang_str = "html"
                elif ("{" in code_str and "}" in code_str) or any(p in code_str for p in ("color:", "border:", "background:", "font-", "display:", "margin:", "padding:")):
                    lang_str = "css"'''

assert old_talks_fallback in text, "old_talks_fallback not found!"
text = text.replace(old_talks_fallback, new_talks_fallback, 1)

# Also update try_partial lang detection
old_partial_lang = '''                    if answers:
                        lang = getattr(self, "_course_code", "javascript") or "javascript"
                        lang_str = "python" if "python" in str(lang).lower() else "javascript"'''

new_partial_lang = '''                    if answers:
                        lang = getattr(self, "_course_code", "javascript") or "javascript"
                        lang_str = "python" if "python" in str(lang).lower() or chapter_number >= 500000 else "javascript"
                        if any("<" in str(a.get("code", "")) for a in answers):
                            lang_str = "html"
                        elif any(":" in str(a.get("code", "")) or "{" in str(a.get("code", "")) for a in answers):
                            lang_str = "css"'''

assert old_partial_lang in text, "old_partial_lang not found!"
text = text.replace(old_partial_lang, new_partial_lang, 1)

# 2. Update editor check in solve_lecture_in_browser to not break when fitb is present
old_editor_check = '''                # 3) فحص محرر الأكواد (Monaco, Ace, CodeMirror, textarea)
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
                    break'''

new_editor_check = '''                # 3) فحص محرر الأكواد (Monaco, Ace, CodeMirror, textarea) وخانات إدخال الفراغات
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
                        break'''

assert old_editor_check in text, "old_editor_check not found!"
text = text.replace(old_editor_check, new_editor_check, 1)

# 3. Update is_run_only and step code lookup
old_is_run_only = '''                # 6) استخراج الكود المطلوب لهذه الخطوة تحديداً
                target_code = None
                is_run_only = ("دون تعديل البرنامج" in body_txt or "دون تعديل الكود" in body_txt or "دون تعديل" in body_txt)'''

new_is_run_only = '''                # 6) استخراج الكود المطلوب لهذه الخطوة تحديداً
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
                is_run_only = any(p in body_txt for p in run_only_phrases)'''

assert old_is_run_only in text, "old_is_run_only not found!"
text = text.replace(old_is_run_only, new_is_run_only, 1)

# 4. Remove str(lid) fallback when step_num > 1 to prevent using test code on steps
old_step_fallback = '''                # ب) ثانياً: فحص المفاتيح المخزنة للخطوة بالاسم المباشر والترتيب الرقمي
                if not target_code and not is_run_only:
                    for sk in (
                        f"{lid}_step_{step_num}", f"{lid}_{step_num}", f"{lid}{step_num}", f"{lid}0{step_num}", f"{lid}00{step_num}",
                        str(lid), int(lid) if str(lid).isdigit() else 0
                    ):'''

new_step_fallback = '''                # ب) ثانياً: فحص المفاتيح المخزنة للخطوة بالاسم المباشر والترتيب الرقمي
                if not target_code and not is_run_only:
                    candidate_sks = [f"{lid}_step_{step_num}", f"{lid}_{step_num}", f"{lid}{step_num}", f"{lid}0{step_num}", f"{lid}00{step_num}"]
                    if step_num == 1:
                        candidate_sks.extend([str(lid), int(lid) if str(lid).isdigit() else 0])
                    for sk in candidate_sks:'''

assert old_step_fallback in text, "old_step_fallback not found!"
text = text.replace(old_step_fallback, new_step_fallback, 1)

# 5. Update dynamic HTML/CSS code extraction regex & copy button text
old_dynamic_eval = '''                                const t = (b.innerText || b.textContent || '').trim();
                                if (t && (t.includes('print(') || t.includes('console.log(') || t.includes('=') || t.startsWith('#') || t.includes('for ') || t.includes('import ') || t.includes('pears') || t.includes('type('))) {
                                    return t;
                                }'''

new_dynamic_eval = '''                                const t = (b.innerText || b.textContent || '').trim();
                                if (t && (
                                    t.includes('print(') || t.includes('console.log(') || t.includes('=') || t.startsWith('#') ||
                                    t.includes('for ') || t.includes('import ') || t.includes('pears') || t.includes('type(') ||
                                    t.includes('<h') || t.includes('<p>') || t.includes('<span>') || t.includes('<ul>') ||
                                    t.includes('<li>') || t.includes('<img') || t.includes('<input') || t.includes('color:') ||
                                    t.includes('background:') || t.includes('border:') || t.includes('font-') || t.includes('<!--')
                                )) {
                                    return t;
                                }'''

assert old_dynamic_eval in text, "old_dynamic_eval not found!"
text = text.replace(old_dynamic_eval, new_dynamic_eval, 1)

# 6. Update retry handling to confirm modal dialog
old_retry_handle = '''                needs_unlock = has_error_dialogue or run_is_disabled
                if needs_unlock and _is_loc_active(retry_loc):
                    print(f"   🔄 رصد قفل/خطأ سابق في الخطوة {step_num}، جاري النقر على [أعد المحاولة] لفك القفل وإدخال الكود الصحيح...", flush=True)
                    try:
                        retry_loc.first.click(timeout=1500)
                        self.page.wait_for_timeout(350)
                    except Exception:
                        pass'''

new_retry_handle = '''                needs_unlock = has_error_dialogue or run_is_disabled
                if needs_unlock and _is_loc_active(retry_loc):
                    print(f"   🔄 رصد قفل/خطأ سابق في الخطوة {step_num}، جاري النقر على [أعد المحاولة] لفك القفل وإدخال الكود الصحيح...", flush=True)
                    try:
                        retry_loc.first.click(timeout=1500)
                        self.page.wait_for_timeout(400)
                        # فحص وتأكيد نافذة الحوار المنبثقة إذا ظهرت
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
                        pass'''

assert old_retry_handle in text, "old_retry_handle not found!"
text = text.replace(old_retry_handle, new_retry_handle, 1)

# 7. Update FITB multi-blank handling and Monaco unlock setValue
old_fitb_monaco = '''                # 9) فحص خانة إدخال فراغات (FITB / Placeholders)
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
                        self.page.evaluate(\'\'\'(code) => {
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
                        }\'\'\', target_code)
                        editor.fill(target_code)
                        self.page.wait_for_timeout(60)
                        print(f"   ✍️ تمت كتابة كود الخطوة {step_num}: {target_code!r}", flush=True)
                    except Exception:
                        try:
                            editor.fill(target_code)
                        except Exception:
                            pass'''

new_fitb_monaco = '''                # 9) فحص خانات إدخال الفراغات (FITB / Placeholders) المتعددة
                fitb_inputs = self.page.locator(
                    "input.fitb-input, input[class*='fitb'], input[class*='blank'], input[name*='fitb'], [data-fitb] input, .monaco-editor input, .ace_editor input"
                )
                n_fitb = 0
                try:
                    n_fitb = fitb_inputs.count()
                except Exception:
                    n_fitb = 0
                has_fitb = n_fitb > 0 and fitb_inputs.first.is_visible()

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
                                    inp.fill(p_val)
                                    print(f"   🧩 تم ملء الفراغ [{idx_p+1}/{n_fitb}] للخطوة {step_num} بالقيمة: {p_val!r}", flush=True)
                                except Exception:
                                    pass
                    elif n_fitb == 1 and target_code and len(target_code.splitlines()) <= 2:
                        try:
                            fitb_inputs.first.click()
                            self.page.keyboard.press("Control+A")
                            self.page.keyboard.press("Backspace")
                            fitb_inputs.first.fill(target_code.strip())
                            print(f"   🧩 تم ملء الفراغ الوحيد للخطوة {step_num} بالقيمة: {target_code.strip()!r}", flush=True)
                        except Exception:
                            pass
                elif not is_run_only and target_code:
                    try:
                        # فك القفل والكتابة عبر نموذج Monaco المباشر
                        self.page.evaluate(\'\'\'(code) => {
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
                        }\'\'\', target_code)
                        editor.click()
                        self.page.wait_for_timeout(60)
                        print(f"   ✍️ تمت كتابة كود الخطوة {step_num}: {target_code!r}", flush=True)
                    except Exception:
                        try:
                            editor.fill(target_code)
                        except Exception:
                            pass'''

assert old_fitb_monaco in text, "old_fitb_monaco not found!"
text = text.replace(old_fitb_monaco, new_fitb_monaco, 1)

with open(path, 'w', encoding='utf-8') as f:
    f.write(text)

print("Patch 2 applied successfully!")
