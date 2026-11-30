import json

with open(r'C:\Users\HOSSAM\Desktop\QUIZORA\backend\data\qureo_answers.json', 'r', encoding='utf-8') as f:
    d = json.load(f)

empty_keys = []
for cid in range(511018, 511026):
    cid_str = str(cid)
    cdata = d.get(cid_str, {})
    for k, v in cdata.items():
        if k in ('_meta', 'name', 'tests', 'talks'):
            continue
        if isinstance(v, dict):
            if v.get('kind') == 'code' and not v.get('run_only') and not v.get('value') and not v.get('code'):
                empty_keys.append((cid_str, k, v))
            elif v.get('kind') == 'partial':
                ans = v.get('answers') or []
                for a in ans:
                    if isinstance(a, dict) and not a.get('code'):
                        empty_keys.append((cid_str, k, v))

print(f"Empty code keys in chapters 18-25: {len(empty_keys)}")
for cid_str, k, v in empty_keys[:10]:
    print(f"  {cid_str} - {k}: {v}")
