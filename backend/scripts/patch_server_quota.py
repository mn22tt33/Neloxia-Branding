path = 'C:/Users/HOSSAM/Desktop/QUIZORA/backend/server.py'
with open(path, 'r', encoding='utf-8') as f:
    text = f.read()

# 1. Patch _record_user_successful_solve
old_record_solve = '''def _record_user_successful_solve(acct, completed_at):
    """تسجيل العملية الناجحة لحساب المستخدم وبدء عداد الـ 24 ساعة"""
    phone = acct.get("_owner_phone") or acct.get("_owner_key")
    if not phone:
        return
    clean_phone = re.sub(r"[^\d+]", "", str(phone))
    digits = re.sub(r"\D", "", clean_phone)
    if digits.startswith("20") and len(digits) == 12:
        digits = digits[2:]
    elif not digits.startswith("0") and len(digits) == 10 and digits[0] == "1":
        digits = "0" + digits
    if not digits:
        return
    _save_success_quota(digits, completed_at, acct)
    with _auth_users_lock:
        try:
            users = _load_auth_users()
            u = users.get(digits)
            if not u:
                for k, val in users.items():
                    if val.get("id") == phone or val.get("token") == phone:
                        digits = k
                        u = val
                        break
            if u:
                u["last_successful_solve_at"] = float(completed_at)
                u["last_successful_solve_iso"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(completed_at))
                u["last_successful_solve_mode"] = str(acct.get("mode") or "")
                u["last_successful_solve_detail"] = str(acct.get("detail") or "")
                u["last_successful_solve_code"] = str(acct.get("code") or "")
                u["solves_count"] = int(u.get("solves_count", 0)) + 1

                # خصم محاولة ناجحة من رصيد الباقة إذا كان المستخدم مشتركاً وكان الحل بعد بدء الاشتراك
                if u.get("subscription_active") and u.get("subscription_plan"):
                    sub_started = float(u.get("subscription_started_at") or 0)
                    if float(completed_at) >= sub_started:
                        plan_k = str(u.get("subscription_plan") or "")
                        plan_meta = LOCAL_SUBSCRIPTION_PLANS.get(plan_k, {})
                        def_solves = int(plan_meta.get("solves", 1))
                        curr_rem = u.get("subscription_remaining")
                        if curr_rem is None:
                            curr_rem = def_solves
                        rem = int(curr_rem) - 1
                        u["subscription_used"] = int(u.get("subscription_used", 0)) + 1
                        if rem > 0:
                            u["subscription_remaining"] = rem
                            _ORIG_STDOUT.write(f"[subscription] تم استهلاك حل ناجح للمستخدم {digits}. المتبقي: {rem} حلول.\\n")
                        else:
                            u["subscription_remaining"] = 0
                            u["subscription_active"] = False
                            u["subscription_status"] = "expired"
                            u["subscription_plan"] = ""
                            u["subscription_plan_name"] = ""
                            u["unlimited_quota"] = False
                            _ORIG_STDOUT.write(f"[subscription] اكتمل استهلاك باقة المستخدم {digits}. تم إنهاء الاشتراك بالكامل.\\n")

                users[digits] = u
                _save_auth_users(users)
                _ORIG_STDOUT.write(f"[solve-quota] تسجيل نجاح حل للمستخدم {digits} ({u.get('name')}). بدء عداد الـ 24 ساعة.\\n")
        except Exception as err:
            _ORIG_STDOUT.write(f"[solve-quota] خطأ أثناء حفظ حل المستخدم: {err}\\n")'''

new_record_solve = '''def _record_user_successful_solve(acct, completed_at):
    """تسجيل العملية الناجحة لحساب المستخدم والخصم من الباقة أو بدء عداد الـ 24 ساعة للمرة المجانية"""
    phone = acct.get("_owner_phone") or acct.get("_owner_key")
    if not phone:
        return
    clean_phone = re.sub(r"[^\d+]", "", str(phone))
    digits = re.sub(r"\D", "", clean_phone)
    if digits.startswith("20") and len(digits) == 12:
        digits = digits[2:]
    elif not digits.startswith("0") and len(digits) == 10 and digits[0] == "1":
        digits = "0" + digits
    if not digits:
        return

    with _auth_users_lock:
        try:
            users = _load_auth_users()
            u = users.get(digits)
            if not u:
                for k, val in users.items():
                    if val.get("id") == phone or val.get("token") == phone or val.get("phone") == digits:
                        digits = k
                        u = val
                        break
            if u:
                u["last_successful_solve_at"] = float(completed_at)
                u["last_successful_solve_iso"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(completed_at))
                u["last_successful_solve_mode"] = str(acct.get("mode") or "")
                u["last_successful_solve_detail"] = str(acct.get("detail") or "")
                u["last_successful_solve_code"] = str(acct.get("code") or "")
                u["solves_count"] = int(u.get("solves_count", 0)) + 1

                # فحص هل المستخدم يستخدم باقة مدفوعة بها رصيد متبقي
                sub_status = str(u.get("subscription_status") or "")
                is_sub_active = bool(u.get("subscription_active")) and (sub_status != "cancelled") and (sub_status != "expired")
                rem_solves = int(u.get("subscription_remaining", 0)) if is_sub_active else 0

                if is_sub_active and rem_solves > 0:
                    # خصم حل واحد من رصيد الباقة
                    new_rem = rem_solves - 1
                    u["subscription_used"] = int(u.get("subscription_used", 0)) + 1
                    u["subscription_remaining"] = new_rem
                    if new_rem > 0:
                        _ORIG_STDOUT.write(f"[subscription] تم استهلاك حل ناجح للمستخدم {digits}. المتبقي: {new_rem} حلول.\\n")
                    else:
                        u["subscription_remaining"] = 0
                        u["subscription_active"] = False
                        u["subscription_status"] = "expired"
                        _ORIG_STDOUT.write(f"[subscription] اكتمل استهلاك باقة المستخدم {digits}. تم إنهاء الباقة.\\n")
                    # ملاحظة هامة: لا نسجل في success_quota لكي تبقى التجربة المجانية محفوظة ولا تُحظر الباقة بعد حل واحد
                else:
                    # المستخدم يستخدم المرة المجانية (التجربة المجانية كل 24 ساعة)
                    _save_success_quota(digits, completed_at, acct)
                    _ORIG_STDOUT.write(f"[solve-quota] تم تسجيل استهلاك المرة المجانية للمستخدم {digits}. بدء عداد الـ 24 ساعة.\\n")

                users[digits] = u
                _save_auth_users(users)
        except Exception as err:
            _ORIG_STDOUT.write(f"[solve-quota] خطأ أثناء حفظ حل المستخدم: {err}\\n")'''

assert old_record_solve in text, "old_record_solve not found!"
text = text.replace(old_record_solve, new_record_solve, 1)

# 2. Patch /api/subscription endpoint to support any active subscription with remaining > 0
old_sub_endpoint = '''                u_entry = _load_auth_users().get(clean_u)
                if u_entry and u_entry.get("subscription_active") and u_entry.get("subscription_plan"):
                    plan_k = str(u_entry.get("subscription_plan") or "")
                    plan_meta = LOCAL_SUBSCRIPTION_PLANS.get(plan_k, {})
                    plan_name = u_entry.get("subscription_plan_name")
                    if not plan_name or plan_name == "باقة شحن":
                        plan_name = plan_meta.get("name", "باقة " + plan_k)
                        u_entry["subscription_plan_name"] = plan_name
                    default_solves = int(plan_meta.get("solves", 1))
                    if u_entry.get("subscription_remaining") is None:
                        u_entry["subscription_remaining"] = default_solves
                        u_entry["subscription_solves"] = default_solves
                        all_u = _load_auth_users()
                        if clean_u in all_u:
                            all_u[clean_u]["subscription_plan_name"] = plan_name
                            all_u[clean_u]["subscription_remaining"] = default_solves
                            all_u[clean_u]["subscription_solves"] = default_solves
                            _save_auth_users(all_u)
                    rem = int(u_entry.get("subscription_remaining", default_solves))
                    if rem > 0:
                        self._json(200, {
                            "ok": True,
                            "unlimited": bool(u_entry.get("unlimited_quota")) or _get_unlimited_mode(),
                            "can_solve": True,
                            "subscription": {
                                "plan_key": plan_k,
                                "plan_name": plan_name,
                                "remaining": rem,
                                "used": int(u_entry.get("subscription_used", 0)),
                                "solves": int(u_entry.get("subscription_solves", default_solves)),
                                "is_vip": plan_k.startswith("vip_") or bool(plan_meta.get("vip")),
                                "status": "active"
                            }
                        })
                        return'''

new_sub_endpoint = '''                u_entry = _load_auth_users().get(clean_u)
                if not u_entry:
                    for val in _load_auth_users().values():
                        if val.get("id") == user_ph or val.get("phone") == clean_u:
                            u_entry = val
                            break
                if u_entry and u_entry.get("subscription_active") and int(u_entry.get("subscription_remaining", 0)) > 0:
                    plan_k = str(u_entry.get("subscription_plan") or "custom")
                    plan_meta = LOCAL_SUBSCRIPTION_PLANS.get(plan_k, {})
                    plan_name = u_entry.get("subscription_plan_name") or plan_meta.get("name", "باقة حلول")
                    rem = int(u_entry.get("subscription_remaining", 1))
                    self._json(200, {
                        "ok": True,
                        "unlimited": bool(u_entry.get("unlimited_quota")) or _get_unlimited_mode(),
                        "can_solve": True,
                        "subscription": {
                            "plan_key": plan_k,
                            "plan_name": plan_name,
                            "remaining": rem,
                            "used": int(u_entry.get("subscription_used", 0)),
                            "solves": int(u_entry.get("subscription_solves", rem)),
                            "is_vip": plan_k.startswith("vip_") or bool(plan_meta.get("vip")),
                            "status": "active"
                        }
                    })
                    return'''

assert old_sub_endpoint in text, "old_sub_endpoint not found!"
text = text.replace(old_sub_endpoint, new_sub_endpoint, 1)

with open(path, 'w', encoding='utf-8') as f:
    f.write(text)

print("server.py patched successfully!")
