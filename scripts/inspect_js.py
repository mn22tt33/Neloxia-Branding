import json

with open(r'C:\Users\HOSSAM\Desktop\QUIZORA\backend\data\qureo_answers.json', 'r', encoding='utf-8') as f:
    d = json.load(f)

for ch in range(90020, 90030):
    ch_s = str(ch)
    c = d.get(ch_s, {})
    name = c.get('name', '')
    print(f"=== Chapter {ch_s} ({name}) ===")
    for k, v in list(c.items())[:12]:
        if k in ('talks', 'tests'):
            print(f"   {k}: count={len(v)}")
        else:
            print(f"   {k}: {repr(v)[:75]}")
