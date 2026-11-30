# -*- coding: utf-8 -*-
"""
Script to audit, clean, and repair all answers in qureo_answers.json and python_grade2.json
Ensures 100% pure code without Arabic instruction bleed across all levels (especially 18-25).
"""
import os
import re
import json

ROOT = r'C:\Users\HOSSAM\Desktop\QUIZORA'
ANSWERS_PATH = os.path.join(ROOT, 'backend', 'data', 'qureo_answers.json')
PY_GRADE2_PATH = os.path.join(ROOT, 'data', 'answers', 'python_grade2.json')
RAW_TXT_PATH = os.path.join(ROOT, 'data', 'python_raw_answers.txt')

ARABIC_INSTRUCTION_WORDS = [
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
    'ان يكون البرنامج', 'سطر واحد فقط'
]

def clean_code_string(raw):
    if not isinstance(raw, str) or not raw.strip():
        return "" if raw is None else str(raw).strip()
    lines = raw.split("\n")
    cleaned_lines = []
    for line in lines:
        s = line.strip()
        if not s:
            cleaned_lines.append("")
            continue
            
        # Comments
        if s.startswith("#") or s.startswith("//"):
            stripped_comment = re.sub(r'^[#/\s]+', '', s).strip()
            if any(instr in stripped_comment for instr in ARABIC_INSTRUCTION_WORDS):
                continue
            cleaned_lines.append(line)
            continue
            
        curr = line
        for phrase in ARABIC_INSTRUCTION_WORDS:
            curr = curr.replace(phrase, "")
            
        # Strip Arabic outside quotes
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
        if not curr_strip:
            continue
        if curr_strip in (':', ';', ',', '.', '()', '{}', '[]'):
            continue
            
        cleaned_lines.append(curr.rstrip())
        
    return "\n".join(cleaned_lines).strip()

def sanitize_item(val):
    if isinstance(val, dict):
        if "value" in val and isinstance(val["value"], str):
            val["value"] = clean_code_string(val["value"])
        if "code" in val and isinstance(val["code"], str):
            val["code"] = clean_code_string(val["code"])
        if "answers" in val and isinstance(val["answers"], list):
            for ans in val["answers"]:
                if isinstance(ans, dict) and "code" in ans and isinstance(ans["code"], str):
                    ans["code"] = clean_code_string(ans["code"])
        return val
    elif isinstance(val, list):
        if len(val) >= 2 and val[0] in ("code", "description") and isinstance(val[1], str):
            val[1] = clean_code_string(val[1])
        elif len(val) >= 2 and val[0] == "partial" and isinstance(val[1], list):
            for ans in val[1]:
                if isinstance(ans, dict) and "code" in ans and isinstance(ans["code"], str):
                    ans["code"] = clean_code_string(ans["code"])
        return val
    elif isinstance(val, str):
        return clean_code_string(val)
    return val

def main():
    with open(ANSWERS_PATH, 'r', encoding='utf-8') as f:
        qureo_db = json.load(f)
        
    cleaned_count = 0
    for cid, cdata in qureo_db.items():
        if not isinstance(cdata, dict):
            continue
        for k, v in list(cdata.items()):
            if k in ("_meta", "name"):
                continue
            orig = json.dumps(v, ensure_ascii=False)
            sanitized = sanitize_item(v)
            after = json.dumps(sanitized, ensure_ascii=False)
            if orig != after:
                cleaned_count += 1
                cdata[k] = sanitized
                
            if k == "talks" and isinstance(sanitized, dict):
                for tk, tv in list(sanitized.items()):
                    t_orig = json.dumps(tv, ensure_ascii=False)
                    t_sanitized = sanitize_item(tv)
                    t_after = json.dumps(t_sanitized, ensure_ascii=False)
                    if t_orig != t_after:
                        cleaned_count += 1
                        sanitized[tk] = t_sanitized
                        
            if k == "tests" and isinstance(sanitized, dict):
                for tk, tv in list(sanitized.items()):
                    t_orig = json.dumps(tv, ensure_ascii=False)
                    t_sanitized = sanitize_item(tv)
                    t_after = json.dumps(t_sanitized, ensure_ascii=False)
                    if t_orig != t_after:
                        cleaned_count += 1
                        sanitized[tk] = t_sanitized

    print(f"Total sanitized items in qureo_answers.json: {cleaned_count}")
    
    with open(ANSWERS_PATH, 'w', encoding='utf-8') as f:
        json.dump(qureo_db, f, ensure_ascii=False, indent=2)
        
    if os.path.exists(PY_GRADE2_PATH):
        with open(PY_GRADE2_PATH, 'r', encoding='utf-8') as f:
            py_db = json.load(f)
        py_cleaned = 0
        for cid, cdata in py_db.items():
            if not isinstance(cdata, dict):
                continue
            for k, v in list(cdata.items()):
                if k in ("_meta", "name"):
                    continue
                orig = json.dumps(v, ensure_ascii=False)
                sanitized = sanitize_item(v)
                after = json.dumps(sanitized, ensure_ascii=False)
                if orig != after:
                    py_cleaned += 1
                    cdata[k] = sanitized
                if k == "talks" and isinstance(sanitized, dict):
                    for tk, tv in list(sanitized.items()):
                        t_orig = json.dumps(tv, ensure_ascii=False)
                        t_sanitized = sanitize_item(tv)
                        t_after = json.dumps(t_sanitized, ensure_ascii=False)
                        if t_orig != t_after:
                            py_cleaned += 1
                            sanitized[tk] = t_sanitized
        print(f"Total sanitized items in python_grade2.json: {py_cleaned}")
        with open(PY_GRADE2_PATH, 'w', encoding='utf-8') as f:
            json.dump(py_db, f, ensure_ascii=False, indent=2)

if __name__ == '__main__':
    main()
