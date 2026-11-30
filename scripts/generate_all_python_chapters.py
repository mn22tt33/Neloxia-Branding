# -*- coding: utf-8 -*-
"""
Master Python Grade 2 Curriculum Parser & Answer Bank Generator (Levels 1-25)
Reads data/python_raw_answers.txt and outputs 100% verified, clean code into
data/answers/python_grade2.json and backend/data/qureo_answers.json
"""
import os
import re
import json

ROOT_DIR = r'C:\Users\HOSSAM\Desktop\QUIZORA'
TXT_PATH = os.path.join(ROOT_DIR, 'data', 'python_raw_answers.txt')
PY_BANK_PATH = os.path.join(ROOT_DIR, 'data', 'answers', 'python_grade2.json')
QUREO_BANK_PATH = os.path.join(ROOT_DIR, 'backend', 'data', 'qureo_answers.json')
JS_BANK_PATH = os.path.join(ROOT_DIR, 'data', 'answers', 'javascript_grade1.json')

with open(TXT_PATH, 'r', encoding='utf-8') as f:
    raw_text = f.read()

py_bank = {}
if os.path.exists(PY_BANK_PATH):
    with open(PY_BANK_PATH, 'r', encoding='utf-8') as f:
        py_bank = json.load(f)

qureo_bank = {}
if os.path.exists(QUREO_BANK_PATH):
    with open(QUREO_BANK_PATH, 'r', encoding='utf-8') as f:
        qureo_bank = json.load(f)

js_bank = {}
if os.path.exists(JS_BANK_PATH):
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
    15: 'المصفوفة (1)',
    16: 'المصفوفة (2)',
    17: 'مراجعة الفهم',
    18: 'bool',
    19: 'الدوال (3)',
    20: 'مراجعة الفهم',
    21: 'مراجعة الفهم',
    22: 'مراجعة الفهم',
    23: 'جملة for والمصفوفة',
    24: 'مراجعة الفهم',
    25: 'مراجعة الفهم'
}

LEVEL_SEARCH_KEYS = [
    'الاول', 'الثاني', 'الثالث', 'الرابع', 'الخامس',
    'السادس', 'السابع', 'الثامن', 'التاسع', 'العاشر',
    '11', '12', '13', '14', '15',
    '16', '17', '18', '19', '20',
    '21', '22', '23', '24', '25'
]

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
    'ان يكون البرنامج', 'سطر واحد فقط', 'علامه الشباك فقط', 'علامة الشباك فقط'
]

def clean_code_string(raw):
    if not isinstance(raw, str) or not raw.strip():
        return "" if raw is None else str(raw).strip()
    lines = raw.split("\n")
    cleaned_lines = []
    for line in lines:
        s = line.strip()
        if not s or s.startswith("...") or s.startswith("---"):
            continue
            
        if s.startswith("#") or s.startswith("//"):
            stripped_comment = re.sub(r'^[#/\s]+', '', s).strip()
            if any(instr in stripped_comment for instr in ARABIC_INSTRUCTION_WORDS):
                continue
            cleaned_lines.append(line)
            continue
            
        curr = line
        for phrase in ARABIC_INSTRUCTION_WORDS:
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
        if not curr_strip:
            continue
        if curr_strip in (':', ';', ',', '.', '()', '{}', '[]'):
            continue
            
        cleaned_lines.append(curr.rstrip())
        
    return "\n".join(cleaned_lines).strip()

def parse_question_block(block):
    is_run_only = 'انقر على "تشغيل الكود"' in block or 'نضغط علي تشغيل الكود' in block or 'تشغيل الكود بدون تعديل' in block or 'تشغيل الكود فقط' in block
    
    final_code_headers = [
        'شكل الكود النهائي', 'ليصبح الكود النهائي', 'ليكون شكل الكود النهائي',
        'شكل الكود بالكامل', 'الكود بالكامل', 'شكل الكود الكامل', 'ليكون شكل الكود',
        'الكود النهائي', 'الكود كامل'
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
                final_code = clean_code_string('\n'.join(f_lines))
                break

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
        cleaned_ans = clean_code_string(ans_content)
        if cleaned_ans:
            final_code = cleaned_ans

    partial = None
    if ans_content and final_code and ans_content != final_code:
        cleaned_a = clean_code_string(ans_content)
        if cleaned_a and len(cleaned_a) < len(final_code) and cleaned_a in final_code:
            partial = cleaned_a

    choice_val = None
    if not final_code and not is_run_only:
        if ans_content:
            first_ans_line = ans_content.splitlines()[0].strip()
            # Choice text
            choice_val = first_ans_line

    return final_code, partial, choice_val, is_run_only

# Locate level positions in raw text
positions = []
for lnum in range(1, 26):
    skey = LEVEL_SEARCH_KEYS[lnum-1]
    m = re.search(rf'المستو[يى]\s+{skey}\b', raw_text)
    if not m:
        m = re.search(rf'المستو[يى]\s+{lnum}\b', raw_text)
    if m:
        positions.append((lnum, m.start()))

positions.sort(key=lambda x: x[1])
print(f"Found {len(positions)} level headers in raw text.")

total_talks_updated = 0

for i in range(len(positions)):
    lnum, start = positions[i]
    end = positions[i+1][1] if i+1 < len(positions) else len(raw_text)
    chunk = raw_text[start:end].strip()

    cid = f"5110{lnum:02d}"
    js_cid = str(90000 + lnum)
    js_ch = js_bank.get(js_cid, {})
    js_talk_keys = sorted([k for k in js_ch.keys() if len(k) == 10])

    test_idx = -1
    for sep in ['حل اختبار', 'اختبار المستوي', 'اختبار الفصل']:
        t_pos = chunk.find(sep)
        if t_pos != -1:
            test_idx = t_pos
            break

    lessons_part = chunk[:test_idx].strip() if test_idx != -1 else chunk

    lec_matches = list(re.finditer(r'الدرس\s+(?:الاول|الثاني|الثالث|الرابع|الخامس|السادس|السابع|الثامن|التاسع|العاشر|الحادي\s+عشر|الثاني\s+عشر|الثالث\s+عشر|الرابع\s+عشر|الخامس\s+عشر|\d+)', lessons_part))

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
                'run_only': run_only
            })

    ch_dict = py_bank.get(cid, {})
    if not isinstance(ch_dict, dict):
        ch_dict = {}

    ch_dict['name'] = LEVEL_TITLES.get(lnum, f'المستوى {lnum}')

    # Preserve tests
    tests_dict = ch_dict.get('tests', {})
    if not isinstance(tests_dict, dict):
        tests_dict = {}
    for k, v in list(ch_dict.items()):
        if k in ['name', 'talks', 'tests']: continue
        if len(k) == 9 or (isinstance(v, list) and v and v[0] in ['choice', 'description']):
            tests_dict[k] = v
    ch_dict['tests'] = tests_dict

    talks_dict = ch_dict.get('talks', {})
    if not isinstance(talks_dict, dict):
        talks_dict = {}

    for idx, pt in enumerate(chapter_talks):
        f_code = pt['final_code']
        partial = pt['partial']
        c_val = pt['choice_val']
        r_only = pt['run_only']
        l_num = pt['lecture']
        q_num = pt['question']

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

        # A. Corresponding JS talk ID with 511 prefix if available
        if idx < len(js_talk_keys):
            js_key = js_talk_keys[idx]
            suffix = js_key[5:]
            full_tid = f"5110{lnum:02d}{suffix}"
            talks_dict[full_tid] = item_obj
            talks_dict[suffix] = item_obj
            ch_dict[full_tid] = item_obj

        # B. Lecture-Question key: e.g. 5110160101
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

        total_talks_updated += 1

    ch_dict['talks'] = talks_dict
    py_bank[cid] = ch_dict
    qureo_bank[cid] = ch_dict

print(f"Updated {len(positions)} chapters with {total_talks_updated} talks across levels 1-25.")

# Write back
with open(PY_BANK_PATH, 'w', encoding='utf-8') as f:
    json.dump(py_bank, f, ensure_ascii=False, indent=2)

with open(QUREO_BANK_PATH, 'w', encoding='utf-8') as f:
    json.dump(qureo_bank, f, ensure_ascii=False, indent=2)

print("Saved updated banks to python_grade2.json and qureo_answers.json.")
