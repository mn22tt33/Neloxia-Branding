import json
import re

with open(r'C:\Users\HOSSAM\Desktop\QUIZORA\data\answers\javascript_grade1.json', 'r', encoding='utf-8') as f:
    d = json.load(f)

leaks = []
empty_items = []
for cid in range(90020, 90056):
    cid_str = str(cid)
    cdata = d.get(cid_str, {})
    for k, v in cdata.items():
        if k in ('_meta', 'name'):
            continue
        s = json.dumps(v, ensure_ascii=False)
        m = re.findall(r'[\u0600-\u06FF]+', s)
        if m and k not in ('name', 'title'):
            leaks.append((cid_str, k, m[:3]))
        # check empty codes
        if isinstance(v, dict):
            if v.get('kind') == 'code' and not v.get('value') and not v.get('code') and not v.get('run_only'):
                empty_items.append((cid_str, k, v))
        elif isinstance(v, list) and len(v) >= 2 and v[0] in ('code', 'description') and not v[1]:
            empty_items.append((cid_str, k, v))

print(f"JavaScript chapters 90020-90055:")
print(f"  Arabic leaks: {len(leaks)}")
for cid_str, k, m in leaks[:10]:
    print(f"    {cid_str} - {k}: {m}")

print(f"  Empty items: {len(empty_items)}")
for cid_str, k, v in empty_items[:10]:
    print(f"    {cid_str} - {k}: {v}")
