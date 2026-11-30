import json, re

with open(r"C:\Users\HOSSAM\Desktop\QUIZORA\data\answers\javascript_grade1.json", "r", encoding="utf-8") as f:
    d = json.load(f)

for ch_id in ["90018", "90019", "90020", "90034", "90035", "90036", "90043", "90044"]:
    ch = d.get(ch_id, {})
    talks = ch.get("talks", {})
    print(f"\n================ Chapter {ch_id}: {ch.get('name')} ================")
    for tid, tval in talks.items():
        if isinstance(tval, dict):
            phs = tval.get("placeholders", [])
            code = tval.get("code", "")
            print(f"Talk {tid}: code={repr(code[:40])} placeholders={phs}")
        else:
            print(f"Talk {tid}: {repr(str(tval)[:40])}")
