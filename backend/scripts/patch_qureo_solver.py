import re

path = 'C:/Users/HOSSAM/Desktop/QUIZORA/backend/qureo_solver.py'
with open(path, 'r', encoding='utf-8') as f:
    text = f.read()

# 1. Update _normalize_answer_item to preserve placeholders
old_norm = '''    @staticmethod
    def _normalize_answer_item(raw):
        """مطابقة دقيقة لتنسيق بنك إجابات QUIZORA (المطابق لـ PHP AnswerBank) لدعم التحديات والأسئلة."""
        if isinstance(raw, dict):
            if "kind" in raw:
                return raw
            if "choice_id" in raw:
                return {"kind": "choice", "value": raw["choice_id"]}
            if "code" in raw:
                return {"kind": "code", "value": raw["code"]}
            if "answer" in raw:
                return {"kind": "code", "value": raw["answer"]}
            if "model_answer" in raw:
                return {"kind": "code", "value": raw["model_answer"]}
            if "answers" in raw:
                return {"kind": "partial", "answers": raw["answers"]}'''

new_norm = '''    @staticmethod
    def _normalize_answer_item(raw):
        """مطابقة دقيقة لتنسيق بنك إجابات QUIZORA (المطابق لـ PHP AnswerBank) لدعم التحديات والأسئلة."""
        if isinstance(raw, dict):
            if "kind" in raw:
                return raw
            if "placeholders" in raw or "answers" in raw:
                phs = raw.get("placeholders") or raw.get("answers")
                return {"kind": "partial", "answers": phs, "placeholders": phs, "code": raw.get("code") or raw.get("value", "")}
            if "choice_id" in raw:
                return {"kind": "choice", "value": raw["choice_id"]}
            if "code" in raw:
                return {"kind": "code", "value": raw["code"], "run_only": bool(raw.get("run_only"))}
            if "answer" in raw:
                return {"kind": "code", "value": raw["answer"], "run_only": bool(raw.get("run_only"))}
            if "model_answer" in raw:
                return {"kind": "code", "value": raw["model_answer"]}'''

assert old_norm in text, "old_norm not found!"
text = text.replace(old_norm, new_norm, 1)

# 2. Update _stored_key grouping for lecture IDs
old_group = '''        # ربط كل خطوة داخل المحاضرة بمفتاح مباشر مثل lid_step_1 أو lid1 أو lid01
        lids = {}
        for k, v in list(result.items()):
            if not isinstance(k, str) or k.startswith("_obj_"):
                continue
            k_str = str(k)
            if len(k_str) >= 9 and k_str[:8].isdigit():
                lid = k_str[:8]
                lids.setdefault(lid, []).append((k_str, v))
        for lid, items in lids.items():
            items.sort(key=lambda x: x[0])
            for step_idx, (k_orig, v_orig) in enumerate(items, 1):
                for alias in (f"{lid}{step_idx}", f"{lid}0{step_idx}", f"{lid}_{step_idx}", f"{lid}_step_{step_idx}"):
                    if alias not in result:
                        result[alias] = v_orig'''

new_group = '''        # ربط كل خطوة داخل المحاضرة بمفتاح مباشر مثل lid_step_1 أو lid1 أو lid01
        lids = {}
        for k, v in list(result.items()):
            if not isinstance(k, str) or k.startswith("_obj_"):
                continue
            k_str = str(k)
            # Lecture ID: 9 digits for Python (starts with 511), 8 digits for JS (starts with 900 or 100)
            if len(k_str) >= 10 and k_str[:9].isdigit() and k_str.startswith("511"):
                lid = k_str[:9]
                lids.setdefault(lid, []).append((k_str, v))
            elif len(k_str) >= 9 and k_str[:8].isdigit():
                lid = k_str[:8]
                lids.setdefault(lid, []).append((k_str, v))
        for lid, items in lids.items():
            items.sort(key=lambda x: x[0])
            for step_idx, (k_orig, v_orig) in enumerate(items, 1):
                orig_obj = result.get(f"_obj_{k_orig}")
                for alias in (f"{lid}{step_idx}", f"{lid}0{step_idx}", f"{lid}_{step_idx}", f"{lid}_step_{step_idx}"):
                    if alias not in result:
                        result[alias] = v_orig
                        if orig_obj:
                            result[f"_obj_{alias}"] = orig_obj'''

assert old_group in text, "old_group not found!"
text = text.replace(old_group, new_group, 1)

with open(path, 'w', encoding='utf-8') as f:
    f.write(text)

print("Patch 1 applied successfully!")
