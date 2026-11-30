import json

with open(r'C:\Users\HOSSAM\Desktop\QUIZORA\backend\data\qureo_answers.json', 'r', encoding='utf-8') as f:
    d = json.load(f)

for cid in range(511018, 511026):
    cid_str = str(cid)
    cdata = d.get(cid_str, {})
    for k, v in cdata.items():
        if k in ('_meta', 'name', 'tests', 'talks'):
            continue
        if isinstance(v, dict) and v.get('kind') == 'code' and not v.get('value') and not v.get('run_only'):
            print(f"{cid_str} - {k}: {v}")
