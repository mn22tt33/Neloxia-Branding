# -*- coding: utf-8 -*-
"""
High-Precision Python Grade 2 Curriculum Parser & Answer Bank Generator
"""
import os
import re
import json

ROOT_DIR = r'C:\Users\HOSSAM\Desktop\QUIZORA'
TXT_PATH = os.path.join(ROOT_DIR, 'user_python_1_15.txt')
PY_BANK_PATH = os.path.join(ROOT_DIR, 'data', 'answers', 'python_grade2.json')
JS_BANK_PATH = os.path.join(ROOT_DIR, 'data', 'answers', 'javascript_grade1.json')

with open(TXT_PATH, 'r', encoding='utf-8') as f:
    raw_text = f.read()

with open(PY_BANK_PATH, 'r', encoding='utf-8') as f:
    py_bank = json.load(f)

with open(JS_BANK_PATH, 'r', encoding='utf-8') as f:
    js_bank = json.load(f)

LEVEL_TITLES = {
    1: 'مقدمة',
    2: 'الحسابات والنصوص',
    3: 'المتغيرات',
    4: 'مراجعة الفهم 1-3',
    5: 'جملة if',
    6: 'جمل if - else',
    7: 'جمل elif',
    8: 'مراجعة الفهم 5-7',
    9: 'العامل المنطقي',
    10: 'العملية التكرارية',
    11: 'مراجعة الفهم 9-10',
    12: 'الدالة (1)',
    13: 'الدالة (2)',
    14: 'مراجعة الفهم 12-13',
    15: 'المصفوفة (1)'
}

LEVEL_SEARCH_KEYS = [
    'الاول', 'الثاني', 'الثالث', 'الرابع', 'الخامس',
    'السادس', 'السابع', 'الثامن', 'التاسع', 'العاشر',
    '11', '12', '13', '14', '15'
]

# Find positions
positions = []
for lnum in range(1, 16):
    skey = LEVEL_SEARCH_KEYS[lnum-1]
    pos = raw_text.find(f'المستوي {skey}')
    if pos == -1:
        pos = raw_text.find(f'المستوي {lnum}')
    if pos != -1:
        positions.append((lnum, pos))

positions.sort(key=lambda x: x[1])

EXPLANATIONS = [
    'مسح ونسخ', 'تعديل الكود', 'تاكد من عدم', 'اضافه اسطر', 'نكتب في', 'يكتب في',
    'اضافة علامة', 'اضافة شباك', 'بداية اول سطر', 'السطر الاول', 'السطر الثاني',
    'السطر الثالث', 'السطر الرابع', 'السطر الخامس', 'ليكون شكل', 'ليصبح شكل',
    'شكل الكود', 'الكود النهائي', 'الكود بالكامل', 'اضف او انسخ', 'للمساهده وليس للنسخ',
    'نضغط علي', 'تشغيل الكود', 'دون تعديل', 'فقط', 'الاجابة', 'الاجابه', 'ملحوظة',
    'وارد ان يكون', 'لا تعتمد علي', 'السطر السادس', 'السطر السابع', 'السطر الثامن',
    'كتابة الكود الاتى', 'كتابة الكود التالي', 'نكتب هذا الكود', 'اضافة الكود',
    'مع مراعاه', 'مع التاكيد', 'ان يكون البرنامج', 'سطر واحد فقط', 'في المكان المخصص',
    'في المكن المخصص', 'المكان المخصص لكتابه', 'المكان المخصص لكتابة', 'نكتب في المكان',
    'اضافة شباك في بداية', 'اضافة علامة شباك', 'نكتب هذا الكود في المكان المخصص الناقص',
    'كتابه هذا الكود في المكان المخصص الناقص'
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
        # Skip pure explanation lines if they don't contain python syntax or comment symbol
        has_py = any(kw in s for kw in ['print(', 'def ', 'if ', 'elif ', 'else:', 'for ', 'while ', '=', 'import ', '#', 'return ', '[', ']', 'range(', 'math.']) or s == '#'
        if any(exp in s for exp in EXPLANATIONS) and not has_py:
            continue
        cleaned.append(l)
    return '\n'.join(cleaned).strip()

def parse_question_block(block):
    """
    Extracts (final_code, partial, choice_val, is_run_only)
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
            a_lines = []
            for al in ans_part.splitlines():
                al_s = al.strip()
                if al_s.startswith('...') or al_s.startswith('---') or 'الدرس' in al_s or 'السؤال' in al_s:
                    break
                a_lines.append(al)
            if a_lines:
                ans_content = '\n'.join(a_lines).strip()
    
    if not final_code and ans_content:
        cleaned_ans = clean_code(ans_content)
        if cleaned_ans:
            final_code = cleaned_ans

    partial = None
    if ans_content and final_code and ans_content != final_code:
        cleaned_a = clean_code(ans_content)
        if cleaned_a and len(cleaned_a) < len(final_code):
            partial = cleaned_a

    # Check choice
    choice_val = None
    if not final_code and not is_run_only:
        # Check text answers
        if ans_content:
            first_ans_line = ans_content.splitlines()[0].strip()
            choice_val = first_ans_line

    return final_code, partial, choice_val, is_run_only

enriched_chapters = 0
total_talks_added = 0

for i in range(len(positions)):
    lnum, start = positions[i]
    end = positions[i+1][1] if i+1 < len(positions) else len(raw_text)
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

            f_code, partial, choice_val, run_only = parse_question_block(q_block)

            chapter_talks.append({
                'lecture': l_num,
                'question': q_num,
                'final_code': f_code,
                'partial': partial,
                'choice_val': choice_val,
                'run_only': run_only,
                'raw': q_block[:100]
            })

    # Prepare existing chapter in py_bank
    ch_dict = py_bank.get(cid, {})
    if not isinstance(ch_dict, dict):
        ch_dict = {}

    ch_dict['name'] = LEVEL_TITLES.get(lnum, f'المستوى {lnum}')

    # Preserve tests
    tests_dict = {}
    for k, v in list(ch_dict.items()):
        if k in ['name', 'talks', 'tests']:
            continue
        # Test keys are 9 digits or have choice/description
        if len(k) == 9 or (isinstance(v, list) and v and v[0] in ['choice', 'description']):
            tests_dict[k] = v

    if 'tests' in ch_dict and isinstance(ch_dict['tests'], dict):
        tests_dict.update(ch_dict['tests'])

    ch_dict['tests'] = tests_dict

    # Build talks dictionary
    talks_dict = ch_dict.get('talks', {})
    if not isinstance(talks_dict, dict):
        talks_dict = {}

    # Map parsed talks to talk IDs
    # 1. By JS talk keys if available
    for idx, pt in enumerate(chapter_talks):
        f_code = pt['final_code']
        partial = pt['partial']
        c_val = pt['choice_val']
        r_only = pt['run_only']
        l_num = pt['lecture']
        q_num = pt['question']

        # Determine value representation
        item_obj = None
        if partial:
            item_obj = {
                'kind': 'partial',
                'answers': [{'name': 'fitbBlock1', 'code': partial}],
                'code': f_code or partial
            }
        elif f_code:
            item_obj = {
                'kind': 'code',
                'value': f_code,
                'code': f_code
            }
        elif c_val:
            item_obj = {
                'kind': 'choice',
                'value': 1,
                'text': c_val
            }
        elif r_only:
            item_obj = {
                'kind': 'code',
                'value': '',
                'run_only': True
            }

        if not item_obj:
            continue

        # Form keys:
        # A. Corresponding JS talk ID with 511 prefix
        if idx < len(js_talk_keys):
            js_key = js_talk_keys[idx]
            suffix = js_key[5:] # e.g. '01005'
            full_tid = f"5110{lnum:02d}{suffix}"
            talks_dict[full_tid] = item_obj
            talks_dict[suffix] = item_obj
            ch_dict[full_tid] = item_obj

        # B. Lecture-Question key: e.g. 5110010301 (Chapter 511001, Lecture 03, Question 01)
        l_str = f"{l_num:02d}"
        q_str = f"{q_num:02d}"
        lq_key = f"{cid}{l_str}{q_str}"
        talks_dict[lq_key] = item_obj
        ch_dict[lq_key] = item_obj

        # C. Lecture ID key (for first code in lecture):
        lec_id = f"{cid}{l_str}"
        if lec_id not in talks_dict and f_code:
            talks_dict[lec_id] = item_obj
            ch_dict[lec_id] = item_obj

        # D. Step index key
        step_key = f"step_{idx}"
        talks_dict[step_key] = item_obj

        total_talks_added += 1

    ch_dict['talks'] = talks_dict
    py_bank[cid] = ch_dict
    enriched_chapters += 1

# Update _meta
py_bank['_meta'] = {
    'course_code': 'python_grade2',
    'course_title': 'Python (ثانية ثانوي / بكالوريا)',
    'version': '4.2.0',
    'description': 'بنك إجابات بايثون المتكامل (الدروس والتحديات والاختبارات) للمستويات من 1 إلى 15'
}

with open(PY_BANK_PATH, 'w', encoding='utf-8') as f:
    json.dump(py_bank, f, ensure_ascii=False, indent=2)

print(f"\nSUCCESS! Enriched {enriched_chapters} chapters with {total_talks_added} talk answer keys.")
print(f"Saved updated AnswerBank to: {PY_BANK_PATH}")
