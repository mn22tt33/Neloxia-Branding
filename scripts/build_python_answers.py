# -*- coding: utf-8 -*-
"""
Build and enrich data/answers/python_grade2.json from user_python_1_15.txt
"""
import os
import re
import json

ROOT_DIR = r'C:\Users\HOSSAM\Desktop\QUIZORA'
TXT_PATH = os.path.join(ROOT_DIR, 'user_python_1_15.txt')
JSON_PATH = os.path.join(ROOT_DIR, 'data', 'answers', 'python_grade2.json')
JS_PATH = os.path.join(ROOT_DIR, 'data', 'answers', 'javascript_grade1.json')

with open(TXT_PATH, 'r', encoding='utf-8') as f:
    raw_text = f.read()

with open(JSON_PATH, 'r', encoding='utf-8') as f:
    py_bank = json.load(f)

with open(JS_PATH, 'r', encoding='utf-8') as f:
    js_bank = json.load(f)

print(f"Loaded raw text: {len(raw_text)} chars")
print(f"Loaded py_bank with {len(py_bank)} existing chapters")

LEVEL_NAMES = [
    'الاول', 'الثاني', 'الثالث', 'الرابع', 'الخامس',
    'السادس', 'السابع', 'الثامن', 'التاسع', 'العاشر',
    '11', '12', '13', '14', '15'
]

# Map level positions
positions = []
for lnum in range(1, 16):
    aname = LEVEL_NAMES[lnum-1]
    pos = raw_text.find(f'المستوي {aname}')
    if pos == -1:
        pos = raw_text.find(f'المستوي {lnum}')
    if pos != -1:
        positions.append((lnum, aname, pos))

positions.sort(key=lambda x: x[2])

print(f"Found {len(positions)} level headers in user text.")

EXPLANATIONS = [
    'مسح ونسخ', 'تعديل الكود', 'تاكد من عدم', 'اضافه اسطر', 'نكتب في', 'يكتب في',
    'اضافة علامة', 'اضافة شباك', 'بداية اول سطر', 'السطر الاول', 'السطر الثاني',
    'السطر الثالث', 'السطر الرابع', 'السطر الخامس', 'ليكون شكل', 'ليصبح شكل',
    'شكل الكود', 'الكود النهائي', 'الكود بالكامل', 'اضف او انسخ', 'للمساهده وليس للنسخ',
    'نضغط علي', 'تشغيل الكود', 'دون تعديل', 'فقط', 'الاجابة', 'الاجابه', 'ملحوظة',
    'وارد ان يكون', 'لا تعتمد علي', 'السطر السادس', 'السطر السابع', 'السطر الثامن',
    'كتابة الكود الاتى', 'كتابة الكود التالي', 'نكتب هذا الكود', 'اضافة الكود',
    'مع مراعاه', 'مع التاكيد', 'ان يكون البرنامج', 'سطر واحد فقط', 'في المكان المخصص'
]

def clean_code(text):
    if not text:
        return ""
    lines = text.splitlines()
    cleaned = []
    for l in lines:
        s = l.strip()
        if not s or s.startswith('...') or s.startswith('---'):
            continue
        # Skip pure explanation lines if they don't contain python syntax
        has_py = any(kw in s for kw in ['print(', 'def ', 'if ', 'elif ', 'else:', 'for ', 'while ', '=', 'import ', '#', 'return ', '[', ']'])
        if any(exp in s for exp in EXPLANATIONS) and not has_py:
            continue
        cleaned.append(l)
    return '\n'.join(cleaned).strip()

def parse_question_block(block):
    """
    Extracts (code, partial_str, choice_str, is_run_only) from a question block
    """
    is_run_only = 'انقر على "تشغيل الكود"' in block or 'نضغط علي تشغيل الكود' in block
    
    final_code_headers = [
        'شكل الكود النهائي', 'ليصبح الكود النهائي', 'ليكون شكل الكود النهائي',
        'شكل الكود بالكامل', 'الكود بالكامل', 'شكل الكود الكامل', 'ليكون شكل الكود'
    ]
    final_code = None
    for hdr in final_code_headers:
        if hdr in block:
            parts = block.split(hdr, 1)
            f_part = parts[1].strip()
            # Stop if another question or section marker starts
            f_lines = []
            for fl in f_part.splitlines():
                fl_s = fl.strip()
                if fl_s.startswith('...') or fl_s.startswith('---') or 'الدرس' in fl_s or 'السؤال' in fl_s or 'سؤال' in fl_s:
                    break
                f_lines.append(fl)
            if f_lines:
                final_code = clean_code('\n'.join(f_lines))
                break

    # Look for answer part
    ans_content = None
    if 'الاجاب' in block:
        parts = re.split(r'الاجاب[ةه][^\n]*\n', block)
        if len(parts) > 1:
            ans_part = parts[1].strip()
            for hdr in final_code_headers:
                if hdr in ans_part:
                    ans_part = ans_part.split(hdr, 1)[0].strip()
            # clean lines
            a_lines = []
            for al in ans_part.splitlines():
                al_s = al.strip()
                if al_s.startswith('...') or al_s.startswith('---') or 'الدرس' in al_s or 'السؤال' in al_s:
                    break
                a_lines.append(al)
            if a_lines:
                ans_content = '\n'.join(a_lines).strip()
    
    # If final code not found, try to extract code from ans_content
    if not final_code and ans_content:
        cleaned_ans = clean_code(ans_content)
        if cleaned_ans:
            final_code = cleaned_ans

    # Check partial
    partial = None
    if ans_content and final_code and ans_content != final_code:
        # Check if ans_content has a small snippet that was placed into fitbBlock
        cleaned_a = clean_code(ans_content)
        if cleaned_a and len(cleaned_a) < len(final_code):
            partial = cleaned_a

    return final_code, partial, ans_content, is_run_only

results = {}

for i in range(len(positions)):
    lnum, aname, start = positions[i]
    end = positions[i+1][2] if i+1 < len(positions) else len(raw_text)
    chunk = raw_text[start:end].strip()

    cid = f"5110{lnum:02d}"
    js_cid = str(90000 + lnum)
    js_ch = js_bank.get(js_cid, {})
    js_talk_keys = sorted([k for k in js_ch.keys() if len(k) == 10])

    # Find test separator
    test_idx = -1
    for sep in ['حل اختبار', 'اختبار المستوي', 'اختبار الفصل']:
        t_pos = chunk.find(sep)
        if t_pos != -1:
            test_idx = t_pos
            break

    lessons_part = chunk[:test_idx].strip() if test_idx != -1 else chunk
    test_part = chunk[test_idx:].strip() if test_idx != -1 else ""

    lec_matches = list(re.finditer(r'الدرس\s+(?:الاول|الثاني|الثالث|الرابع|الخامس|السادس|السابع|الثامن|التاسع|العاشر|\d+)', lessons_part))

    chapter_talks = []
    for l_idx, lm in enumerate(lec_matches):
        l_num = l_idx + 1
        l_start = lm.start()
        l_end = lec_matches[l_idx+1].start() if l_idx+1 < len(lec_matches) else len(lessons_part)
        l_text = lessons_part[l_start:l_end]

        q_matches = list(re.finditer(r'(?:السؤال\s+[^\n]+|سؤال\s*\n)', l_text))
        for q_idx, qm in enumerate(q_matches):
            q_num = q_idx + 1
            q_start = qm.start()
            q_end = q_matches[q_idx+1].start() if q_idx+1 < len(q_matches) else len(l_text)
            q_block = l_text[q_start:q_end].strip()

            f_code, partial, ans_txt, run_only = parse_question_block(q_block)
            first_line = q_block.splitlines()[0].strip()

            chapter_talks.append({
                'lecture': l_num,
                'question_index': q_num,
                'header': first_line,
                'final_code': f_code,
                'partial': partial,
                'ans_txt': ans_txt,
                'run_only': run_only
            })

    results[cid] = {
        'level': lnum,
        'title': aname,
        'talks': chapter_talks,
        'js_talk_count': len(js_talk_keys),
        'parsed_talk_count': len(chapter_talks)
    }

print("\n--- Parsing Summary ---")
for cid, r in results.items():
    print(f"Chapter {cid} (Lv {r['level']}): parsed {r['parsed_talk_count']} talks | JS had {r['js_talk_count']} talks")
