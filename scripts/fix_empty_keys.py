import json
import re

with open(r'C:\Users\HOSSAM\Desktop\QUIZORA\backend\data\qureo_answers.json', 'r', encoding='utf-8') as f:
    d = json.load(f)

with open(r'C:\Users\HOSSAM\Desktop\QUIZORA\data\python_raw_answers.txt', 'r', encoding='utf-8') as f:
    raw_text = f.read()

fixed = 0
for cid_str, cdata in d.items():
    if not isinstance(cdata, dict):
        continue
    for k, v in list(cdata.items()):
        if k in ('_meta', 'name', 'tests', 'talks'):
            continue
        if isinstance(v, dict):
            # If partial has empty fitbBlock code, check if full code exists
            if v.get('kind') == 'partial':
                ans = v.get('answers') or []
                all_empty = True
                for a in ans:
                    if isinstance(a, dict) and a.get('code'):
                        all_empty = False
                if all_empty:
                    # If full code exists, convert to kind: code
                    full_c = v.get('code')
                    if full_c:
                        v['kind'] = 'code'
                        v['value'] = full_c
                        del v['answers']
                        fixed += 1
                        print(f"Fixed partial->code {cid_str}:{k} => {repr(full_c)[:40]}")
            # If kind == 'code' and empty, let's see if run_only or search raw
            elif v.get('kind') == 'code' and not v.get('run_only') and not v.get('value'):
                # Check if it was run_only in raw text
                # We can check if talks or tests had it
                pass

print(f"Converted {fixed} broken partials to clean full code.")
with open(r'C:\Users\HOSSAM\Desktop\QUIZORA\backend\data\qureo_answers.json', 'w', encoding='utf-8') as f:
    json.dump(d, f, ensure_ascii=False, indent=2)
