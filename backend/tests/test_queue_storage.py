import hashlib
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from unittest.mock import MagicMock, call, patch

os.environ["QUIZORA_TEST_MODE"] = "1"

from cryptography.fernet import Fernet

from backend import server
from backend.queue_store import PostgresQueue, SubscriptionError


class _QueueStoreStub:
    def get_site_enabled(self):
        return True

    def get_public_unlimited(self):
        return False


class QueueStorageTests(unittest.TestCase):
    def test_subscription_flags_do_not_grant_legacy_unlimited_gifts(self):
        self.assertFalse(server._has_user_unlimited_gift({
            "unlimited_quota": True,
            "subscription_plan": "standard_1",
            "subscription_started_at": 123,
            "subscription_active": False,
            "subscription_remaining": 0,
        }))
        self.assertTrue(server._has_user_unlimited_gift({
            "unlimited_gift": True,
            "unlimited_quota": True,
            "subscription_plan": "standard_1",
        }))
        self.assertFalse(server._has_user_unlimited_gift({
            "unlimited_gift": False,
            "unlimited_quota": True,
        }))

    def test_unlimited_mode_requires_server_confirmation_password(self):
        with patch.dict(os.environ, {"QUIZORA_UNLIMITED_CONFIRM_PASSWORD": ""}):
            valid, message = server._check_unlimited_confirmation("wrong")
            self.assertFalse(valid)
            self.assertIn("لم يتم إعداد", message)

        with patch.dict(os.environ, {"QUIZORA_UNLIMITED_CONFIRM_PASSWORD": "expected"}):
            self.assertEqual(
                server._check_unlimited_confirmation("expected"),
                (True, ""),
            )
            valid, message = server._check_unlimited_confirmation("wrong")
            self.assertFalse(valid)
            self.assertIn("غير صحيحة", message)

    def test_global_unlimited_enable_requires_correct_password(self):
        with (
            patch.dict(os.environ, {"QUIZORA_UNLIMITED_CONFIRM_PASSWORD": "test-secret"}),
            patch.object(server, "_set_unlimited_mode") as set_unlimited,
            self._running_api() as base,
        ):
            for password in ("wrong", None):
                request = urllib.request.Request(
                    base + "/api/admin/unlimited-mode",
                    data=json.dumps({
                        "enabled": True,
                        "confirmation_password": password,
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as rejected:
                    urllib.request.urlopen(request)
                self.assertEqual(rejected.exception.code, 403)
                rejected.exception.close()

            request = urllib.request.Request(
                base + "/api/admin/unlimited-mode",
                data=json.dumps({
                    "enabled": True,
                    "confirmation_password": "test-secret",
                }).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(request) as response:
                self.assertEqual(response.status, 200)

            request = urllib.request.Request(
                base + "/api/admin/unlimited-mode",
                data=b'{"enabled":false}',
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(request) as response:
                self.assertEqual(response.status, 200)
            self.assertEqual(
                set_unlimited.call_args_list,
                [call(True), call(False)],
            )

    def test_user_unlimited_gift_requires_correct_password(self):
        users = {
            "01000000000": {
                "id": "user-1",
                "name": "Test User",
                "phone": "01000000000",
                "unlimited_quota": False,
            }
        }
        with (
            patch.dict(os.environ, {"QUIZORA_UNLIMITED_CONFIRM_PASSWORD": "test-secret"}),
            patch.object(server, "_load_auth_users", return_value=users),
            patch.object(server, "_save_auth_users") as save_users,
            self._running_api() as base,
        ):
            for password in ("wrong", None):
                request = urllib.request.Request(
                    base + "/api/admin/users",
                    data=json.dumps({
                        "id": "user-1",
                        "action": "toggle_unlimited",
                        "confirmation_password": password,
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as rejected:
                    urllib.request.urlopen(request)
                self.assertEqual(rejected.exception.code, 403)
                rejected.exception.close()
            save_users.assert_not_called()

            request = urllib.request.Request(
                base + "/api/admin/users",
                data=json.dumps({
                    "id": "user-1",
                    "action": "toggle_unlimited",
                    "confirmation_password": "test-secret",
                }).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(request) as response:
                result = json.loads(response.read().decode("utf-8"))
                self.assertTrue(result["unlimited_quota"])
            self.assertTrue(users["01000000000"]["unlimited_gift"])
            save_users.assert_called_once_with(users)

    def test_bulk_account_validation_keeps_valid_codes_after_invalid_ones(self):
        verifier = lambda code, _password: (
            (False, "بيانات دخول خاطئة.") if code == "wrong" else (True, "")
        )

        with patch.object(server, "_verify_qureo_credentials", side_effect=verifier):
            accounts, errors = server._validate_bulk_accounts(
                [
                    {"code": "wrong", "password": "bad-secret"},
                    {"code": "valid-1", "password": "secret-1"},
                    {"code": "valid-2", "password": "secret-2"},
                ],
                verify_qureo=True,
            )

        self.assertEqual(
            accounts,
            [("valid-1", "secret-1"), ("valid-2", "secret-2")],
        )
        self.assertEqual(errors, [{
            "row_index": 0,
            "code": "wrong",
            "message": "بيانات دخول خاطئة.",
        }])
        self.assertNotIn("bad-secret", str(errors))

    def test_bulk_account_validation_marks_missing_and_duplicate_rows(self):
        with patch.object(
            server,
            "_verify_qureo_credentials",
            return_value=(True, ""),
        ) as verifier:
            accounts, errors = server._validate_bulk_accounts(
                [
                    {"code": "student-1", "password": "secret"},
                    {"code": "student-1", "password": "secret"},
                    {"code": "", "password": ""},
                ],
                verify_qureo=True,
            )

        self.assertEqual(accounts, [("student-1", "secret")])
        self.assertEqual([error["row_index"] for error in errors], [1, 2])
        verifier.assert_called_once_with("student-1", "secret")

    def test_bulk_start_starts_valid_codes_and_returns_invalid_row_details(self):
        verifier = lambda code, _password: (
            (False, "بيانات دخول خاطئة.") if code == "wrong" else (True, "")
        )
        with (
            patch.object(server, "_queue_store", None),
            patch.object(server, "_verify_qureo_credentials", side_effect=verifier),
            patch.object(server, "_start", return_value=(True, "تم بدء عملية.")) as start,
            self._running_api() as base,
        ):
            request = urllib.request.Request(
                base + "/api/admin/bulk-start",
                data=json.dumps({
                    "accounts": [
                        {"code": "wrong", "password": "bad-secret"},
                        {"code": "valid", "password": "secret"},
                    ],
                    "mode": "qureo",
                    "courses": ["Python"],
                }).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(request) as response:
                payload = json.loads(response.read().decode("utf-8"))

        self.assertEqual(response.status, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["added"], 1)
        self.assertEqual(payload["account_errors"][0]["row_index"], 0)
        self.assertEqual(start.call_args.args[1], [("valid", "secret")])

    def test_phone_session_is_accepted_as_api_user(self):
        handler_type = server.make_handler()
        handler = object.__new__(handler_type)
        handler.headers = {}
        handler._cookie = lambda name: "tok_phone_existing" if name == "quizora_session" else None

        users = {
            "01000000000": {
                "id": "usr_existing",
                "name": "مستخدم رقم الهاتف",
                "phone": "01000000000",
                "token": "tok_phone_existing",
            }
        }
        with patch.object(server, "_load_auth_users", return_value=users):
            user = handler._phone_session_user()

        self.assertIsNotNone(user)
        self.assertEqual(user["phone"], "01000000000")
        self.assertEqual(user["full_name"], "مستخدم رقم الهاتف")
    def setUp(self):
        history_dir = tempfile.TemporaryDirectory()
        self.addCleanup(history_dir.cleanup)
        patchers = (
            patch.object(server, "_site_enabled_cache", None),
            patch.object(
                server,
                "SOLVED_COUNT_PATH",
                os.path.join(history_dir.name, "solved_count.json"),
            ),
            patch.object(
                server,
                "SITE_STATUS_PATH",
                os.path.join(history_dir.name, "site_status.json"),
            ),
            patch.object(server, "_local_solved_count", 0),
            patch.object(server, "_local_solved_events", []),
            patch.object(server, "AUTH_REQUIRED", False),
        )
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_progress_alone_does_not_consume_a_successful_solve(self):
        account = server._new_acct("123456789", "qureo", "JavaScript")
        account["_owner_phone"] = "01000000000"
        with (
            patch.object(server, "_persist_progress"),
            patch.object(server, "_record_local_solved_event") as record_event,
            patch.object(server, "_record_user_successful_solve") as record_usage,
        ):
            server._set_progress(account, 42, 42, "الفصل الأخير")

        self.assertTrue(account["running"])
        self.assertFalse(account["finished"])
        self.assertFalse(account["success"])
        record_event.assert_not_called()
        record_usage.assert_not_called()

    def test_qureo_progress_retains_completed_chapter_markers(self):
        account = server._new_acct("123456789", "qureo", "Python")
        previous_account = getattr(server._tls, "acct", None)
        server._tls.acct = account
        try:
            with (
                patch.object(server, "_persist_progress"),
                patch.object(server, "_finalize"),
            ):
                server._qureo_progress("Python", 1, 25, "المقدمة")
                server._qureo_progress("Python", 1, 25, "الفصل التالي")
                server._qureo_progress("Python", 2, 25, "الحسابات والنصوص")
                server._set_progress(account, 1, 1, "اكتمل الحل بالكامل 100%")
        finally:
            server._tls.acct = previous_account

        self.assertEqual(
            account["progress"]["chapters"],
            [
                {
                    "course": "Python",
                    "number": 1,
                    "title": "المقدمة",
                    "completed": True,
                },
                {
                    "course": "Python",
                    "number": 2,
                    "title": "الحسابات والنصوص",
                    "completed": True,
                },
            ],
        )

    def test_confirmed_final_progress_finalizes_and_removes_running_state_once(self):
        account = server._new_acct("123456789", "qureo", "JavaScript")
        with (
            patch.object(server, "_persist_progress"),
            patch.object(server, "_queue_store", None),
            patch.object(server, "_record_local_solved_event") as record_event,
            patch.object(server, "_record_user_successful_solve") as record_usage,
        ):
            server._set_progress(account, 1, 1, "اكتمل الحل بالكامل 100%")
            server._set_progress(account, 1, 1, "اكتمل الحل بالكامل 100%")

        self.assertTrue(account["finished"])
        self.assertTrue(account["success"])
        self.assertFalse(account["running"])
        record_event.assert_called_once()
        record_usage.assert_called_once()

    def test_finalize_removes_running_state_before_user_quota_save(self):
        account = server._new_acct("123456789", "qureo", "JavaScript")
        account["_owner_phone"] = "01000000000"
        with patch.object(
            server,
            "_record_user_successful_solve",
            side_effect=lambda *_args: (_ for _ in ()).throw(RuntimeError("quota save blocked")),
        ):
            server._finalize(account, True, "completed", "انتهى")

        self.assertFalse(account["running"])
        self.assertTrue(account["finished"])
        self.assertTrue(account["success"])

    def test_local_queue_reconciles_confirmed_success_that_was_left_running(self):
        account = server._new_acct("123456789", "qureo", "JavaScript")
        account["_slot_acquired"] = True
        account["progress"] = {
            "done": 1,
            "total": 1,
            "pct": 100,
            "title": "اكتمل الحل بالكامل 100%",
        }
        with (
            patch.object(server, "_accounts", [account]),
            patch.object(server, "_queue_store", None),
            patch.object(server, "_persist_progress"),
            patch.object(server, "_record_local_solved_event") as record_event,
            patch.object(server, "_record_user_successful_solve") as record_usage,
        ):
            payload = server._admin_queue_payload()

        self.assertFalse(account["running"])
        self.assertTrue(account["finished"])
        self.assertTrue(account["success"])
        self.assertEqual(payload["running_count"], 0)
        self.assertEqual(payload["active_job_count"], 0)
        record_event.assert_called_once()
        record_usage.assert_called_once()

    def test_prune_does_not_fail_a_confirmed_still_threadless_success(self):
        account = server._new_acct("123456789", "qureo", "JavaScript")
        account["_thread"] = None
        account["progress"] = {
            "done": 1,
            "total": 1,
            "pct": 100,
            "title": "اكتمل الحل بالكامل 100%",
        }
        with patch.object(server, "_accounts", [account]):
            pruned = server._prune_dead_accounts()

        self.assertEqual(pruned, 0)
        self.assertTrue(account["running"])

    def test_finalizing_a_successful_solve_twice_records_usage_once(self):
        account = server._new_acct("123456789", "qureo", "JavaScript")
        with (
            patch.object(server, "_queue_store", None),
            patch.object(server, "_record_local_solved_event") as record_event,
            patch.object(server, "_record_user_successful_solve") as record_usage,
        ):
            server._finalize(account, True, "completed", "اكتمل")
            server._finalize(account, True, "completed", "اكتمل")

        record_event.assert_called_once()
        record_usage.assert_called_once()
        self.assertTrue(account["finished"])
        self.assertTrue(account["success"])

    def test_failed_solve_does_not_start_the_24_hour_quota(self):
        account = server._new_acct("123456789", "qureo", "JavaScript")
        account["_owner_phone"] = "01000000000"
        with (
            patch.object(server, "_queue_store", None),
            patch.object(server, "_record_local_solved_event") as record_event,
            patch.object(server, "_record_user_successful_solve") as record_usage,
        ):
            server._finalize(account, False, "failed", "توقّف/فشل")

        record_event.assert_not_called()
        record_usage.assert_not_called()
        self.assertTrue(account["finished"])
        self.assertFalse(account["success"])

    def test_success_quota_survives_backend_restart_file_reload(self):
        account = server._new_acct("123456789", "qureo", "JavaScript")
        with tempfile.TemporaryDirectory() as temp_dir:
            quota_path = os.path.join(temp_dir, "success_quota.json")
            with patch.object(server, "SUCCESS_QUOTA_PATH", quota_path):
                server._save_success_quota("01000000001", 200000, account)
                restored = server._get_success_solve("01000000001")

        self.assertEqual(restored["last_successful_solve_at"], 200000)

    def test_successful_solve_starts_24_hour_quota_and_records_one_success(self):
        account = server._new_acct("123456789", "qureo", "JavaScript")
        account["_owner_phone"] = "01000000000"
        account["_owner_key"] = "01000000000"
        with tempfile.TemporaryDirectory() as temp_dir:
            users_path = os.path.join(temp_dir, "users.json")
            with open(users_path, "w", encoding="utf-8") as users_file:
                json.dump({
                    "01000000000": {
                        "id": "usr-test",
                        "name": "Test",
                        "phone": "01000000000",
                        "solves_count": 0,
                    }
                }, users_file)
            with (
                patch.object(server, "AUTH_USERS_PATH", users_path),
                patch.object(server.time, "time", return_value=200000),
            ):
                server._record_user_successful_solve(account, 200000)
                users = server._load_auth_users()

        user = users["01000000000"]
        self.assertEqual(user["last_successful_solve_at"], 200000)
        self.assertEqual(user["solves_count"], 1)

    def test_completed_subscription_does_not_leave_unlimited_access(self):
        account = server._new_acct("123456789", "qureo", "JavaScript")
        account["_owner_phone"] = "01000000000"
        account["_owner_key"] = "01000000000"
        with tempfile.TemporaryDirectory() as temp_dir:
            users_path = os.path.join(temp_dir, "users.json")
            with open(users_path, "w", encoding="utf-8") as users_file:
                json.dump({
                    "01000000000": {
                        "id": "usr-test",
                        "name": "Test",
                        "phone": "01000000000",
                        "unlimited_quota": True,
                        "subscription_plan": "standard_1",
                        "subscription_started_at": 100000,
                        "subscription_active": True,
                        "subscription_status": "active",
                        "subscription_solves": 1,
                        "subscription_remaining": 1,
                        "subscription_used": 0,
                    }
                }, users_file)
            with (
                patch.object(server, "AUTH_USERS_PATH", users_path),
                patch.object(server.time, "time", return_value=200000),
            ):
                server._record_user_successful_solve(account, 200000)
                user = server._load_auth_users()["01000000000"]

        self.assertEqual(user["subscription_remaining"], 0)
        self.assertEqual(user["subscription_status"], "expired")
        self.assertFalse(server._has_user_unlimited_gift(user))

    @contextmanager
    def _running_api(self):
        original_queue_store = server._queue_store
        if (
            original_queue_store is not None
            and not callable(getattr(original_queue_store, "get_site_enabled", None))
        ):
            server._queue_store = _QueueStoreStub()
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler())
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            yield "http://127.0.0.1:%d" % httpd.server_address[1]
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)
            server._queue_store = original_queue_store

    def test_worker_preflight_allows_ngrok_browser_bypass_header(self):
        with self._running_api() as base:
            request = urllib.request.Request(
                base + "/api/start",
                method="OPTIONS",
                headers={
                    "Origin": "https://quizora.movb.workers.dev",
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "content-type, ngrok-skip-browser-warning",
                },
            )
            with urllib.request.urlopen(request) as response:
                self.assertEqual(response.status, 204)
                self.assertEqual(
                    response.headers.get("Access-Control-Allow-Origin"),
                    "https://quizora.movb.workers.dev",
                )
                self.assertEqual(
                    response.headers.get("Access-Control-Allow-Credentials"),
                    "true",
                )
                allowed_headers = {
                    value.strip().lower()
                    for value in response.headers["Access-Control-Allow-Headers"].split(",")
                }
                self.assertIn("ngrok-skip-browser-warning", allowed_headers)

    def test_frontend_admin_panel_and_local_queue_summary(self):
        with patch.object(server, "_queue_store", None), self._running_api() as base:
            with urllib.request.urlopen(base + "/admin.html") as response:
                page = response.read().decode("utf-8")
                self.assertEqual(response.status, 200)
                self.assertIn("إدارة الطابور", page)
                self.assertIn('data-view="usersView"', page)
                self.assertIn('id="adminGate"', page)
                self.assertIn('id="siteLoginLink"', page)
                self.assertIn("لوحة الإدارة متاحة من الجهاز الذي يشغّل الخادم المحلي فقط.", page)
                self.assertNotIn('id="adminLoginForm"', page)
                self.assertIn('id="userRows"', page)
                self.assertIn('id="solvedCard"', page)
                self.assertIn('id="solvedEvents"', page)
                self.assertIn('id="siteEnabled"', page)
                self.assertIn('id="publicUnlimited"', page)
                self.assertIn('id="unlimitedPasswordDialog"', page)
                self.assertIn("function confirmUnlimitedActivation", page)
                self.assertIn('id="controlsView"', page)
                self.assertIn('id="openSiteControlButton"', page)
                self.assertIn('id="openQueueControlButton"', page)
                self.assertIn("response.status >= 500 || response.status === 404", page)
                self.assertIn('href="/"', page)
                self.assertIn('id="previewSiteButton"', page)
                self.assertIn("[...filteredEvents].reverse().forEach", page)
                self.assertIn('id="bulkRunMonitor"', page)
                self.assertIn("function showBulkAccountErrors", page)
                self.assertIn("bulk-monitor-chapter", page)
                self.assertIn('"cancel-job"', page)
                self.assertIn("/api/admin/stop-job", page)
                self.assertIn("الخادم الحالي لا يدعم إلغاء عملية منفردة", page)

            with urllib.request.urlopen(base + "/api/admin/queue") as response:
                payload = json.loads(response.read().decode("utf-8"))
                self.assertEqual(response.status, 200)
                self.assertEqual(payload["queue_count"], 0)
                self.assertIn("solved_events", payload)
                self.assertEqual(payload["jobs"], [])

            request = urllib.request.Request(
                base + "/api/admin/stop-job",
                data=json.dumps({"id": str(uuid.uuid4())}).encode("utf-8"),
                headers={
                    "Host": "example.com",
                    "CF-Connecting-IP": "8.8.8.8",
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as denied:
                urllib.request.urlopen(request)
            self.assertEqual(denied.exception.code, 403)
            denied.exception.close()

    def test_admin_stop_job_only_stops_the_selected_local_operation(self):
        selected_id = str(uuid.uuid4())
        other_id = str(uuid.uuid4())
        selected_event = threading.Event()
        other_event = threading.Event()
        accounts = [
            {
                "id": selected_id,
                "running": True,
                "finished": False,
                "phase": "جاري الحل...",
                "_stop_event": selected_event,
            },
            {
                "id": other_id,
                "running": True,
                "finished": False,
                "phase": "جاري الحل...",
                "_stop_event": other_event,
            },
        ]
        with (
            patch.object(server, "_accounts", accounts),
            patch.object(server, "_queue_store", None),
            self._running_api() as base,
        ):
            request = urllib.request.Request(
                base + "/api/admin/stop-job",
                data=json.dumps({"id": selected_id}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(request) as response:
                result = json.loads(response.read().decode("utf-8"))

        self.assertTrue(result["ok"])
        self.assertTrue(selected_event.is_set())
        self.assertFalse(other_event.is_set())
        self.assertEqual(accounts[0]["phase"], "جاري الإيقاف...")
        self.assertEqual(accounts[1]["phase"], "جاري الحل...")

    def test_persisted_queue_stop_cancels_only_the_selected_queued_job(self):
        queue = object.__new__(PostgresQueue)
        queue._psycopg = type("PsycopgStub", (), {"Error": Exception})
        connection = MagicMock()
        cursor = MagicMock()
        connection.__enter__.return_value = connection
        connection.cursor.return_value.__enter__.return_value = cursor
        queue._connect = MagicMock(return_value=connection)
        job_id = uuid.uuid4()
        operation_id = uuid.uuid4()
        cursor.fetchone.return_value = {
            "operation_id": operation_id,
            "code_fingerprint": "selected-fingerprint",
            "owner_user_id": "selected-owner",
        }

        with (
            patch.object(queue, "_settle_subscription_use") as settle_use,
            patch.object(queue, "_refresh_operations") as refresh_operations,
        ):
            result = queue.request_stop_job(job_id)

        self.assertEqual(result, {"cancelled": True, "stopping": False})
        self.assertIn("WHERE job.id = %s AND job.status = 'queued'", cursor.execute.call_args.args[0])
        self.assertEqual(cursor.execute.call_args.args[1], (job_id,))
        settle_use.assert_called_once_with(
            cursor, "selected-owner", operation_id, "selected-fingerprint", False
        )
        refresh_operations.assert_called_once_with(cursor, {operation_id})

    def test_persisted_queue_stop_requests_cancellation_for_running_job(self):
        queue = object.__new__(PostgresQueue)
        queue._psycopg = type("PsycopgStub", (), {"Error": Exception})
        connection = MagicMock()
        cursor = MagicMock()
        connection.__enter__.return_value = connection
        connection.cursor.return_value.__enter__.return_value = cursor
        queue._connect = MagicMock(return_value=connection)
        job_id = uuid.uuid4()
        operation_id = uuid.uuid4()
        cursor.fetchone.side_effect = [None, {"operation_id": operation_id}]

        with patch.object(queue, "_refresh_operations") as refresh_operations:
            result = queue.request_stop_job(job_id)

        self.assertEqual(result, {"cancelled": False, "stopping": True})
        self.assertEqual(cursor.execute.call_count, 2)
        running_query, running_params = cursor.execute.call_args.args
        self.assertIn("SET cancel_requested = TRUE", running_query)
        self.assertIn("WHERE id = %s AND status = 'running'", running_query)
        self.assertEqual(running_params, (job_id,))
        refresh_operations.assert_called_once_with(cursor, {operation_id})

    def test_local_mode_needs_no_auth_or_subscription_api(self):
        with patch.object(server, "_queue_store", None), self._running_api() as base:
            with urllib.request.urlopen(base + "/api/health") as response:
                health = json.loads(response.read().decode("utf-8"))
            self.assertEqual(health["database"], "local")
            self.assertFalse(health["maintenance"])

            with urllib.request.urlopen(base + "/api/auth/status") as response:
                auth_status = json.loads(response.read().decode("utf-8"))
            self.assertFalse(auth_status["enabled"])
            self.assertFalse(auth_status["required"])

            with self.assertRaises(urllib.error.HTTPError) as subscription:
                urllib.request.urlopen(base + "/api/subscription")
            self.assertEqual(subscription.exception.code, 404)
            subscription.exception.close()

    def test_site_maintenance_blocks_remote_visitors_but_allows_local_preview(self):
        class FakeQueue:
            def __init__(self):
                self.enabled = False

            def get_site_enabled(self):
                return self.enabled

            def set_site_enabled(self, enabled):
                self.enabled = enabled

        fake_queue = FakeQueue()
        with patch.object(server, "_queue_store", fake_queue), self._running_api() as base:
            with urllib.request.urlopen(base + "/api/admin/site-status") as response:
                status = json.loads(response.read().decode("utf-8"))
            self.assertFalse(status["enabled"])

            remote_admin_request = urllib.request.Request(
                base + "/api/admin/site-status",
                headers={"CF-Connecting-IP": "203.0.113.7"},
            )
            with self.assertRaises(urllib.error.HTTPError) as remote_admin:
                urllib.request.urlopen(remote_admin_request)
            self.assertEqual(remote_admin.exception.code, 403)
            remote_admin.exception.close()

            request = urllib.request.Request(
                base + "/api/admin/site-status",
                data=b'{"enabled":true}',
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(request) as response:
                updated = json.loads(response.read().decode("utf-8"))
            self.assertTrue(updated["enabled"])

            with urllib.request.urlopen(base + "/") as response:
                self.assertEqual(response.status, 200)
                self.assertIn("QUIZORA", response.read().decode("utf-8"))

            server._set_site_enabled_cached(False)
            remote_request = urllib.request.Request(
                base + "/",
                headers={"CF-Connecting-IP": "203.0.113.7"},
            )
            with self.assertRaises(urllib.error.HTTPError) as unavailable:
                urllib.request.urlopen(remote_request)
            self.assertEqual(unavailable.exception.code, 503)
            self.assertIn(
                "الموقع متوقف مؤقتًا",
                unavailable.exception.read().decode("utf-8"),
            )
            unavailable.exception.close()

            api_request = urllib.request.Request(
                base + "/api/start",
                data=b"{}",
                headers={
                    "Content-Type": "application/json",
                    "CF-Connecting-IP": "203.0.113.7",
                },
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as api_unavailable:
                urllib.request.urlopen(api_request)
            self.assertEqual(api_unavailable.exception.code, 503)
            api_payload = json.loads(api_unavailable.exception.read().decode("utf-8"))
            self.assertTrue(api_payload["maintenance"])
            api_unavailable.exception.close()

    def test_maintenance_control_persists_without_database(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            status_path = os.path.join(temp_dir, "site_status.json")
            with (
                patch.object(server, "_queue_store", None),
                patch.object(server, "SITE_STATUS_PATH", status_path),
                patch.object(server, "_site_enabled_cache", None),
                self._running_api() as base,
            ):
                with urllib.request.urlopen(base + "/api/admin/site-status") as response:
                    self.assertTrue(json.loads(response.read().decode("utf-8"))["enabled"])

                request = urllib.request.Request(
                    base + "/api/admin/site-status",
                    data=b'{"enabled":false}',
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(request) as response:
                    self.assertFalse(json.loads(response.read().decode("utf-8"))["enabled"])

                server._site_enabled_cache = None
                with urllib.request.urlopen(base + "/api/admin/site-status") as response:
                    self.assertFalse(json.loads(response.read().decode("utf-8"))["enabled"])

                request = urllib.request.Request(
                    base + "/api/health",
                    headers={"CF-Connecting-IP": "203.0.113.7"},
                )
                with urllib.request.urlopen(request) as response:
                    self.assertTrue(json.loads(response.read().decode("utf-8"))["maintenance"])

    def test_admin_can_clear_local_solved_history(self):
        event = {
            "code": "123456789",
            "mode": "spx",
            "detail": "الثقافة المالية",
            "duration_seconds": 12,
            "solved_at": "2026-11-21T12:00:00Z",
        }
        with (
            patch.object(server, "_queue_store", None),
            patch.object(server, "_local_solved_count", 1),
            patch.object(server, "_local_solved_events", [event]),
            self._running_api() as base,
        ):
            request = urllib.request.Request(
                base + "/api/admin/clear-solved",
                data=b"{}",
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(request) as response:
                payload = json.loads(response.read().decode("utf-8"))

        self.assertTrue(payload["ok"])
        self.assertEqual(payload["deleted"], 1)
        self.assertEqual(server._local_solved_count, 0)
        self.assertEqual(server._local_solved_events, [])

    def test_admin_browser_setting_is_saved_and_returned(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            settings_path = os.path.join(temp_dir, "admin_settings.json")
            with (
                patch.object(server, "ADMIN_SETTINGS_PATH", settings_path),
                patch.object(server, "_browser_visible", False),
                patch.object(server, "_browser_settings_lock", threading.Lock()),
                self._running_api() as base,
            ):
                with urllib.request.urlopen(base + "/api/admin/settings") as response:
                    self.assertFalse(json.loads(response.read().decode("utf-8"))["browser_visible"])

                request = urllib.request.Request(
                    base + "/api/admin/settings",
                    data=b'{"browser_visible":true}',
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(request) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                self.assertTrue(payload["browser_visible"])
                with open(settings_path, encoding="utf-8") as settings_file:
                    self.assertTrue(json.load(settings_file)["browser_visible"])

                request = urllib.request.Request(
                    base + "/api/admin/settings",
                    data=b'{"browser_visible":"yes"}',
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as invalid:
                    urllib.request.urlopen(request)
                self.assertEqual(invalid.exception.code, 400)
                invalid.exception.close()

    def test_subscription_and_unlimited_endpoints_are_disabled(self):
        with patch.object(server, "_queue_store", None), self._running_api() as base:
            for path in (
                "/api/subscription",
                "/api/admin/subscription-codes",
                "/api/admin/unlimited-mode",
            ):
                with self.subTest(path=path):
                    with self.assertRaises(urllib.error.HTTPError) as unavailable:
                        urllib.request.urlopen(base + path)
                    self.assertEqual(unavailable.exception.code, 404)
                    unavailable.exception.close()

    def test_legacy_solved_history_resets_and_only_successes_store_durations(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            count_path = os.path.join(temp_dir, "solved_count.json")
            with open(count_path, "w", encoding="utf-8") as count_file:
                json.dump({
                    "solved_count": 29,
                    "solved_codes": ["123456789", "fake-code"],
                }, count_file)
            account = {
                "id": "completed-account",
                "code": "123456789",
                "mode": "spx",
                "detail": "الثقافة المالية",
                "_started_at": 100,
                "running": True,
                "finished": False,
                "success": False,
                "password": "must-not-be-saved",
                "lines": [],
            }
            with (
                patch.object(server, "SOLVED_COUNT_PATH", count_path),
                patch.object(server, "_local_solved_count", 0),
                patch.object(server, "_local_solved_events", []),
                patch.object(server, "_accounts", []),
                patch.object(server, "_queue_store", None),
                patch.object(server.time, "time", return_value=200),
            ):
                events, legacy_history = server._load_local_solved_history()
                self.assertEqual(events, [])
                self.assertTrue(legacy_history)
                server._save_local_solved_history([])

                server._finalize(account, True, "completed", "انتهى")
                payload = server._admin_queue_payload()
                self.assertEqual(payload["solved_count"], 1)
                self.assertEqual(len(payload["solved_events"]), 1)
                event = payload["solved_events"][0]
                self.assertEqual(event["code"], "123456789")
                self.assertEqual(event["mode"], "spx")
                self.assertEqual(event["detail"], "الثقافة المالية")
                self.assertEqual(event["duration_seconds"], 100)

                failed_account = dict(account, code="not-a-success")
                server._finalize(failed_account, False, "failed", "فشل")
                self.assertEqual(server._admin_queue_payload()["solved_count"], 1)

                with self._running_api() as base:
                    with urllib.request.urlopen(base + "/api/admin/queue") as response:
                        admin_payload = json.loads(response.read().decode("utf-8"))
                    self.assertEqual(len(admin_payload["solved_events"]), 1)
                    status_url = (
                        base
                        + "/api/status?client_id=123e4567-e89b-12d3-a456-426614174000"
                    )
                    with urllib.request.urlopen(status_url) as response:
                        status_payload = json.loads(response.read().decode("utf-8"))
                self.assertNotIn("solved_events", status_payload)
                with open(count_path, encoding="utf-8") as count_file:
                    saved_history = json.load(count_file)
                self.assertEqual(saved_history["history_version"], 1)
                self.assertEqual(saved_history["solved_count"], 1)
                self.assertEqual(saved_history["solved_events"][0]["duration_seconds"], 100)
                self.assertNotIn("password", saved_history)
                self.assertNotIn("must-not-be-saved", json.dumps(saved_history))

    def test_admin_payload_includes_all_solved_events_without_deduplication(self):
        events = [
            {
                "code": "123456789" if index % 2 == 0 else "987654321",
                "mode": "spx",
                "detail": "الثقافة المالية",
                "duration_seconds": index * 10,
                "solved_at": "2026-11-17T12:00:00Z",
            }
            for index in range(7)
        ]
        with (
            patch.object(server, "_local_solved_events", events),
            patch.object(server, "_local_solved_count", len(events)),
            patch.object(server, "_accounts", []),
            patch.object(server, "_queue_store", None),
        ):
            payload = server._admin_queue_payload()

        self.assertEqual(payload["solved_count"], 7)
        self.assertEqual(len(payload["solved_events"]), 7)
        self.assertEqual(payload["solved_events"][0]["code"], "123456789")
        self.assertEqual(payload["solved_events"][2]["code"], "123456789")


    def test_browser_setting_disables_turbo_to_show_the_solver_browser(self):
        account = {
            "id": "visible-account",
            "running": True,
            "finished": False,
            "lines": [],
            "_client_id": "123e4567-e89b-12d3-a456-426614174000",
            "_stop_event": threading.Event(),
        }
        received = {}

        def fake_solver(_account, _code, _password, _subject, turbo, **kwargs):
            received["turbo"] = turbo
            received["headless"] = kwargs["headless"]
            return True, "completed"

        server._stop.clear()
        with (
            patch.object(server, "_browser_visible", True),
            patch.object(server, "_acquire_worker_slot", return_value=True),
            patch.object(server, "_release_worker_slot"),
            patch.object(server, "_run_spx", side_effect=fake_solver),
            patch.object(server, "_finalize"),
        ):
            server._worker(
                account,
                "student",
                "password",
                "spx",
                {"subject": "7", "turbo": True},
            )

        self.assertFalse(received["turbo"])
        self.assertFalse(received["headless"])

    def test_disabling_browser_keeps_solver_headless(self):
        account = {
            "id": "hidden-account",
            "running": True,
            "finished": False,
            "lines": [],
            "_client_id": "123e4567-e89b-12d3-a456-426614174000",
            "_stop_event": threading.Event(),
        }
        received = {}

        def fake_solver(_account, _code, _password, _subject, turbo, **kwargs):
            received["turbo"] = turbo
            received["headless"] = kwargs["headless"]
            return True, "completed"

        server._stop.clear()
        with (
            patch.object(server, "_browser_visible", False),
            patch.object(server, "_acquire_worker_slot", return_value=True),
            patch.object(server, "_release_worker_slot"),
            patch.object(server, "_run_spx", side_effect=fake_solver),
            patch.object(server, "_finalize"),
        ):
            server._worker(
                account,
                "student",
                "password",
                "spx",
                {"subject": "7", "turbo": False},
            )

        self.assertFalse(received["turbo"])
        self.assertTrue(received["headless"])

    def test_progress_page_is_local_and_requires_a_valid_client_id(self):
        client_id = "123e4567-e89b-12d3-a456-426614174000"
        with self._running_api() as base:
            with self.assertRaises(urllib.error.HTTPError) as invalid:
                urllib.request.urlopen(base + "/progress?client_id=invalid")
            self.assertEqual(invalid.exception.code, 400)
            invalid.exception.close()

            with urllib.request.urlopen(
                base + "/progress?client_id=" + client_id
            ) as response:
                page = response.read().decode("utf-8")
                self.assertEqual(response.status, 200)
                self.assertIn("متابعة الحل", page)
                self.assertIn("/api/status?client_id=", page)
                self.assertEqual(response.headers.get("Cache-Control"), "no-store")
                self.assertEqual(response.headers.get("Referrer-Policy"), "no-referrer")

            with urllib.request.urlopen(
                base + "/api/status?client_id=" + client_id
            ) as response:
                self.assertEqual(response.status, 200)
                payload = json.loads(response.read().decode("utf-8"))
                self.assertEqual(payload["accounts"], [])

            request = urllib.request.Request(
                base + "/progress?client_id=" + client_id,
                headers={"Host": "example.com"},
            )
            with self.assertRaises(urllib.error.HTTPError) as denied:
                urllib.request.urlopen(request)
            self.assertEqual(denied.exception.code, 403)
            denied.exception.close()

    def test_game_mode_does_not_open_a_progress_page(self):
        account = {
            "id": "game-account",
            "running": True,
            "finished": False,
            "lines": [],
            "_client_id": "123e4567-e89b-12d3-a456-426614174000",
            "_stop_event": threading.Event(),
        }
        server._stop.clear()

        with (
            patch.object(server, "_browser_visible", True),
            patch.object(server, "_acquire_worker_slot", return_value=True),
            patch.object(server, "_release_worker_slot"),
            patch.object(server, "_run_gfq", return_value=(True, "completed")),
            patch.object(server, "_finalize"),
            patch.object(server.webbrowser, "open") as open_browser,
        ):
            server._worker(account, "student", "password", "game", {})

        open_browser.assert_not_called()

    def test_admin_skip_runs_queued_account_without_stopping_current_account(self):
        server._set_concurrency(1)
        first_started = threading.Event()
        second_started = threading.Event()
        release_first = threading.Event()
        release_second = threading.Event()
        headless_values = []

        def fake_solver(_acct, code, *_args, **kwargs):
            headless_values.append(kwargs["headless"])
            if code == "student-1":
                first_started.set()
                release_first.wait(timeout=3)
            else:
                second_started.set()
                release_second.wait(timeout=3)
            return True, "completed"

        with server._lock:
            server._accounts = []
        with server._concurrency_lock:
            server._active_workers = 0
        server._stop.clear()

        try:
            with (
                patch.object(server, "_run_spx", side_effect=fake_solver),
                patch.object(server, "_browser_visible", True),
            ):
                ok, _ = server._start(
                    [{"mode": "spx", "subject": "7"}],
                    [("student-1", "password-1"), ("student-2", "password-2")],
                )
                self.assertTrue(ok)
                self.assertTrue(first_started.wait(timeout=2))

                with server._lock:
                    queued = next(
                        account for account in server._accounts
                        if account["code"] == "student-2"
                    )
                with self._running_api() as base:
                    request = urllib.request.Request(
                        base + "/api/admin/start-now",
                        data=json.dumps({"id": queued["id"]}).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(request) as response:
                        result = json.loads(response.read().decode("utf-8"))
                ok, message = result["ok"], result["message"]
                self.assertTrue(ok, message)
                self.assertTrue(second_started.wait(timeout=2))
                self.assertTrue(queued["running"])
                self.assertFalse(release_first.is_set())
                with server._lock:
                    first = next(
                        account for account in server._accounts
                        if account["code"] == "student-1"
                    )
                self.assertTrue(first["running"])
                self.assertEqual(headless_values, [False, False])
                with server._concurrency_lock:
                    self.assertEqual(server._active_workers, 2)

                release_first.set()
                release_second.set()
                deadline = time.time() + 3
                while server._running_count() and time.time() < deadline:
                    time.sleep(0.01)
                self.assertEqual(server._running_count(), 0)
        finally:
            release_first.set()
            release_second.set()
            deadline = time.time() + 3
            while server._running_count() and time.time() < deadline:
                time.sleep(0.01)
            with server._lock:
                server._accounts = []
            with server._concurrency_lock:
                server._active_workers = 0
                server._current_concurrency = 1

    def test_solver_concurrency_is_bounded(self):
        self.assertEqual(server._set_concurrency(12), 6)
        self.assertEqual(server._set_concurrency("invalid"), 3)

    def test_local_jobs_never_run_at_the_same_time(self):
        active = 0
        maximum_active = 0
        active_lock = threading.Lock()

        def fake_solver(*args, **kwargs):
            nonlocal active, maximum_active
            with active_lock:
                active += 1
                maximum_active = max(maximum_active, active)
            time.sleep(0.03)
            with active_lock:
                active -= 1
            return True, "completed"

        with server._lock:
            server._accounts = []
        server._stop.clear()

        try:
            with patch.object(server, "_run_spx", side_effect=fake_solver):
                ok, _ = server._start(
                    [{"mode": "spx", "subject": "7"}],
                    [("student-1", "password-1"), ("student-2", "password-2")],
                )
                self.assertTrue(ok)
                deadline = time.time() + 3
                while server._running_count() and time.time() < deadline:
                    time.sleep(0.01)

            self.assertEqual(server._running_count(), 0)
            self.assertEqual(maximum_active, 1)
        finally:
            with server._lock:
                server._accounts = []

    def test_database_mode_delegates_enqueuing_without_local_workers(self):
        class FakeQueue:
            def enqueue(
                self,
                plan,
                accounts,
                maximum,
                client_id,
                owner_key,
                owner_name,
                owner_email,
                owner_user_id=None,
            ):
                self.request = (
                    plan,
                    accounts,
                    maximum,
                    client_id,
                    owner_key,
                    owner_name,
                    owner_email,
                    owner_user_id,
                )
                return 2, 0, "operation-id"

        fake_queue = FakeQueue()
        with (
            patch.object(server, "_queue_store", fake_queue),
            patch.object(server.threading, "Thread") as thread,
        ):
            ok, message = server._start(
                [{"mode": "spx", "subject": "7", "detail": "SPX"}],
                [("student-1", "password-1")],
                "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
                "hashed-owner",
                "Quizora User",
                "user@example.test",
            )

        self.assertTrue(ok)
        self.assertIn("طابور الانتظار", message)
        self.assertEqual(fake_queue.request[2], server.MAX_ACCOUNTS)
        self.assertEqual(fake_queue.request[3], "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
        self.assertEqual(fake_queue.request[4:], (
            "hashed-owner",
            "Quizora User",
            "user@example.test",
            None,
        ))
        thread.assert_not_called()

    def test_queue_position_and_total_decrease_when_an_earlier_job_finishes(self):
        client_id = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
        accounts = [
            {"running": True, "finished": False, "phase": "في قائمة الانتظار...", "_client_id": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb", "_queue_order": 1},
            {"running": True, "finished": False, "phase": "في قائمة الانتظار...", "_client_id": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb", "_queue_order": 2},
            {"running": True, "finished": False, "phase": "في قائمة الانتظار...", "_client_id": client_id, "_queue_order": 3},
        ]

        before = server._local_queue_metrics(accounts, client_id)
        accounts[0]["running"] = False
        accounts[0]["finished"] = True
        after = server._local_queue_metrics(accounts, client_id)

        self.assertEqual(before["queue_total"], 3)
        self.assertEqual(before["queue_ahead"], 2)
        self.assertEqual(before["queue_position"], 3)
        self.assertEqual(after["queue_total"], 2)
        self.assertEqual(after["queue_ahead"], 1)
        self.assertEqual(after["queue_position"], 2)
        self.assertEqual(after["running_count"], 1)

    def test_start_accepts_phone_header_when_profile_cookie_is_missing(self):
        users = {
            "01000000000": {
                "id": "usr_phone",
                "name": "مستخدم",
                "phone": "01000000000",
            }
        }
        with (
            patch.object(server, "_load_auth_users", return_value=users),
            patch.object(server, "_get_unlimited_mode", return_value=True),
            patch.object(server, "_reconcile_confirmed_local_successes"),
            patch.object(server, "_prune_dead_accounts"),
            patch.object(server, "_accounts", []),
            patch.object(server, "_queue_store", None),
            self._running_api() as base,
        ):
            request = urllib.request.Request(
                base + "/api/start",
                data=b"{}",
                headers={
                    "Content-Type": "application/json",
                    "X-User-Phone": "01000000000",
                },
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as start_error:
                urllib.request.urlopen(request)

            self.assertEqual(start_error.exception.code, 400)
            payload = json.loads(start_error.exception.read().decode("utf-8"))
            self.assertIn("معرّف الجلسة", payload["message"])
            start_error.exception.close()

    def test_public_status_and_stop_require_a_session_id(self):
        server._stop.clear()
        with patch.object(server, "_queue_store", None), self._running_api() as base:
            with self.assertRaises(urllib.error.HTTPError) as status_error:
                urllib.request.urlopen(base + "/api/status")
            self.assertEqual(status_error.exception.code, 400)
            status_error.exception.close()

            request = urllib.request.Request(
                base + "/api/stop",
                data=b"{}",
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as stop_error:
                urllib.request.urlopen(request)
            self.assertEqual(stop_error.exception.code, 400)
            stop_error.exception.close()
            self.assertFalse(server._stop.is_set())

            request = urllib.request.Request(
                base + "/api/clear_finished",
                data=b"{}",
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as clear_error:
                urllib.request.urlopen(request)
            self.assertEqual(clear_error.exception.code, 400)
            clear_error.exception.close()

            request = urllib.request.Request(
                base + "/api/start",
                data=b"{}",
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as start_error:
                urllib.request.urlopen(request)
            self.assertEqual(start_error.exception.code, 400)
            start_error.exception.close()

    def test_new_subscription_plans_have_limits_and_vip_flag(self):
        from backend.queue_store import SUBSCRIPTION_PLANS
        expected = {
            "standard_1": (15, 1, False),
            "standard_3": (25, 3, False),
            "standard_5": (40, 5, False),
            "standard_10": (70, 10, False),
            "vip_1": (25, 1, True),
            "vip_5": (50, 5, True),
            "vip_10": (80, 10, True),
            "vip_35": (250, 35, True),
        }
        for key, values in expected.items():
            plan = SUBSCRIPTION_PLANS[key]
            self.assertEqual(
                (plan["price_egp"], plan["solves"], plan["vip"]),
                values,
            )

    def test_stacked_subscription_marks_active_plan_as_vip(self):
        queue = PostgresQueue(
            database_url="postgresql://test:test@localhost/test",
            encryption_key=Fernet.generate_key().decode("ascii"),
        )
        connection = MagicMock()
        connection.__enter__.return_value = connection
        cursor = MagicMock()
        connection.cursor.return_value.__enter__.return_value = cursor
        cursor.fetchall.return_value = [
            {
                "id": uuid.uuid4(),
                "plan_key": "vip_5",
                "consumed": 0,
                "reserved": 0,
                "created_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
            }
        ]
        active, _latest = queue._subscription_records(
            cursor, uuid.uuid4()
        )

        self.assertIsNotNone(active)
        self.assertTrue(active["vip"])

    def test_verify_subscription_code_is_read_only_and_reports_plan(self):
        queue = PostgresQueue(
            database_url="postgresql://test:test@localhost/test",
            encryption_key=Fernet.generate_key().decode("ascii"),
        )
        connection = MagicMock()
        connection.__enter__.return_value = connection
        cursor = MagicMock()
        connection.cursor.return_value.__enter__.return_value = cursor
        cursor.fetchone.return_value = {
            "plan_key": "vip_5",
            "redeemed_at": None,
        }
        with patch.object(queue, "_connect", return_value=connection):
            result = queue.verify_subscription_code("QZ1234567890ABCDEF12345678")

        self.assertTrue(result["ok"])
        self.assertEqual(result["plan_key"], "vip_5")
        self.assertEqual(result["price_egp"], 50)
        self.assertEqual(result["solves"], 5)

    def test_public_status_only_returns_the_requested_session(self):
        first_id = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
        accounts = []
        with (
            patch.object(server, "_accounts", accounts),
            patch.object(server, "_queue_store", None),
            self._running_api() as base,
        ):
            accounts.append({
                "id": "first",
                "code": "student-first",
                "mode": "spx",
                "detail": "test",
                "running": False,
                "finished": True,
                "success": True,
                "message": "",
                "phase": "done",
                "progress": {},
                "lines": [],
                "_client_id": first_id,
                "_owner_key": None,
            })
            with urllib.request.urlopen(base + "/api/status?client_id=" + first_id) as response:
                payload = json.loads(response.read().decode("utf-8"))

        self.assertEqual([account["code"] for account in payload["accounts"]], ["student-first"])

    def test_public_start_rate_limit_is_per_client_ip(self):
        with (
            patch.object(server, "_start_requests", {}),
            patch.object(server, "_start_rate_lock", threading.Lock()),
        ):
            for _ in range(server.START_RATE_LIMIT):
                allowed, retry_after = server._allow_public_start("192.0.2.4")
                self.assertTrue(allowed)
                self.assertEqual(retry_after, 0)
            allowed, retry_after = server._allow_public_start("192.0.2.4")
            self.assertFalse(allowed)
            self.assertGreater(retry_after, 0)

    def test_public_api_disables_global_controls_and_game_results(self):
        with patch.object(server, "_queue_store", None), self._running_api() as base:
            with self.assertRaises(urllib.error.HTTPError) as results_error:
                urllib.request.urlopen(base + "/api/game_results")
            self.assertEqual(results_error.exception.code, 403)
            results_error.exception.close()

            request = urllib.request.Request(
                base + "/api/concurrency",
                data=b'{"concurrency":20}',
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as concurrency_error:
                urllib.request.urlopen(request)
            self.assertEqual(concurrency_error.exception.code, 403)
            concurrency_error.exception.close()

    def test_fernet_ciphertext_does_not_contain_the_original_secret(self):
        queue = PostgresQueue(
            "postgresql://unused",
            Fernet.generate_key().decode("ascii"),
        )
        secret = "sample-password-123"

        encrypted = queue._encrypt(secret)

        self.assertNotEqual(encrypted, secret)
        self.assertNotIn(secret, encrypted)
        self.assertEqual(queue._decrypt(encrypted), secret)

    def test_unpadded_fernet_key_remains_compatible_with_stored_ciphertext(self):
        padded_key = Fernet.generate_key()
        unpadded_key = padded_key.rstrip(b"=")
        padded_queue = PostgresQueue("postgresql://unused", padded_key.decode("ascii"))
        unpadded_queue = PostgresQueue("postgresql://unused", unpadded_key.decode("ascii"))

        encrypted = padded_queue._encrypt("existing-account-code")

        self.assertEqual(unpadded_queue._decrypt(encrypted), "existing-account-code")
        self.assertEqual(padded_queue._fingerprint_key, unpadded_queue._fingerprint_key)

    def test_subscription_code_generation_persists_only_a_plan_bound_hash(self):
        queue = PostgresQueue(
            "postgresql://unused",
            Fernet.generate_key().decode("ascii"),
        )
        connection = MagicMock()
        connection.__enter__.return_value = connection
        cursor = MagicMock()
        connection.cursor.return_value.__enter__.return_value = cursor
        cursor.fetchone.return_value = {
            "id": uuid.uuid4(),
            "created_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
        }

        with patch.object(queue, "_connect", return_value=connection):
            created = queue.create_subscription_code(
                "premium",
                "123e4567-e89b-12d3-a456-426614174000",
            )

        self.assertRegex(created["code"], r"^QZ-(?:[0-9A-F]{8}-){2}[0-9A-F]{8}$")
        self.assertEqual(created["plan"]["key"], "premium")
        insert = next(
            call for call in cursor.execute.call_args_list
            if "INSERT INTO quizora_subscription_codes" in call.args[0]
        )
        self.assertEqual(insert.args[1][1], queue._subscription_code_hash(created["code"]))
        self.assertNotIn(created["code"], insert.args[1])
        self.assertEqual(
            queue._subscription_code_hash(created["code"].lower()),
            insert.args[1][1],
        )

    def test_subscription_plans_have_requested_limits_and_prices(self):
        from backend.queue_store import SUBSCRIPTION_PLANS

        self.assertEqual(SUBSCRIPTION_PLANS["basic"]["price_egp"], 25)
        self.assertEqual(SUBSCRIPTION_PLANS["basic"]["solves"], 1)
        self.assertEqual(SUBSCRIPTION_PLANS["premium"]["price_egp"], 50)
        self.assertEqual(SUBSCRIPTION_PLANS["premium"]["solves"], 3)
        self.assertEqual(SUBSCRIPTION_PLANS["professional"]["price_egp"], 120)
        self.assertEqual(SUBSCRIPTION_PLANS["professional"]["solves"], 6)

    def test_unlimited_admin_role_bypasses_subscription_credit(self):
        queue = PostgresQueue(
            "postgresql://unused",
            Fernet.generate_key().decode("ascii"),
        )
        cursor = MagicMock()
        with patch.object(queue, "_is_unlimited_user", return_value=True):
            subscription_id, is_trial = queue._authorize_subscription_accounts(
                cursor,
                uuid.uuid4(),
                "owner-key",
                ["account-one", "account-two"],
            )
        self.assertIsNone(subscription_id)
        self.assertFalse(is_trial)

    def test_public_unlimited_flag_is_read_from_database(self):
        queue = PostgresQueue(
            "postgresql://unused",
            Fernet.generate_key().decode("ascii"),
        )
        cursor = MagicMock()
        cursor.fetchone.side_effect = [
            {"role": "user"},
            {"value": 1},
        ]

        self.assertTrue(queue._is_unlimited_user(cursor, uuid.uuid4()))
        self.assertEqual(
            cursor.execute.call_args_list[1].args[1],
            ("public_unlimited",),
        )

    def test_admin_role_is_read_from_database(self):
        queue = PostgresQueue(
            "postgresql://unused",
            Fernet.generate_key().decode("ascii"),
        )
        cursor = MagicMock()
        cursor.fetchone.side_effect = [
            {"role": "admin"},
            {"value": 0},
        ]

        self.assertTrue(queue._is_unlimited_user(cursor, uuid.uuid4()))
        self.assertIn("SELECT role FROM quizora_users", cursor.execute.call_args_list[0].args[0])

    def test_admin_can_create_codes_for_all_new_plan_types(self):
        queue = PostgresQueue(
            "postgresql://unused",
            Fernet.generate_key().decode("ascii"),
        )
        for plan_key in (
            "standard_1", "standard_3", "standard_5", "standard_10",
            "vip_1", "vip_5", "vip_10", "vip_35",
        ):
            connection = MagicMock()
            connection.__enter__.return_value = connection
            cursor = MagicMock()
            connection.cursor.return_value.__enter__.return_value = cursor
            cursor.fetchone.return_value = {
                "id": uuid.uuid4(),
                "created_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
            }
            with patch.object(queue, "_connect", return_value=connection):
                created = queue.create_subscription_code(
                    plan_key,
                    "123e4567-e89b-12d3-a456-426614174000",
                )
            self.assertEqual(created["plan"]["key"], plan_key)
            self.assertRegex(created["code"], r"^QZ-(?:[0-9A-F]{8}-){2}[0-9A-F]{8}$")

    def test_subscription_code_rejects_a_mismatched_plan(self):
        queue = PostgresQueue(
            "postgresql://unused",
            Fernet.generate_key().decode("ascii"),
        )
        connection = MagicMock()
        connection.__enter__.return_value = connection
        cursor = MagicMock()
        connection.cursor.return_value.__enter__.return_value = cursor
        cursor.fetchone.return_value = {
            "id": uuid.uuid4(),
            "plan_key": "premium",
            "redeemed_at": None,
        }

        with (
            patch.object(queue, "_connect", return_value=connection),
            self.assertRaises(SubscriptionError) as raised,
        ):
            queue.redeem_subscription_code(
                "123e4567-e89b-12d3-a456-426614174000",
                "owner-key",
                "basic",
                "QZ-01234567-89ABCDEF-01234567",
            )

        self.assertEqual(raised.exception.status_code, 409)
        self.assertFalse(any(
            "UPDATE quizora_subscription_codes" in call.args[0]
            for call in cursor.execute.call_args_list
        ))

    def test_free_trial_allows_one_request_and_any_accounts(self):
        queue = PostgresQueue(
            "postgresql://unused",
            Fernet.generate_key().decode("ascii"),
        )
        cursor = MagicMock()
        cursor.fetchall.return_value = []
        with (
            patch.object(queue, "_backfill_legacy_subscription_usage"),
            patch.object(queue, "_subscription_records", return_value=(None, None)),
        ):
            cursor.fetchone.return_value = None
            self.assertEqual(
                queue._authorize_subscription_accounts(
                    cursor, uuid.uuid4(), "owner-key", ["fingerprint-1"]
                ),
                (None, True),
            )
            subscription_id, is_trial = queue._authorize_subscription_accounts(
                cursor,
                uuid.uuid4(),
                "owner-key",
                ["fingerprint-1", "fingerprint-2"],
            )

        self.assertIsNone(subscription_id)
        self.assertTrue(is_trial)

    def test_subscription_status_disables_redemption_while_trial_is_reserved(self):
        queue = PostgresQueue(
            "postgresql://unused",
            Fernet.generate_key().decode("ascii"),
        )
        cursor = MagicMock()
        with patch.object(queue, "_subscription_records", return_value=(None, None)):
            cursor.fetchone.return_value = {"status": "reserved"}
            pending = queue._subscription_status_payload(cursor, uuid.uuid4())
            self.assertFalse(pending["can_solve"])
            self.assertFalse(pending["can_subscribe"])
            self.assertEqual(pending["trial"]["status"], "reserved")

            cursor.fetchone.return_value = None
            available = queue._subscription_status_payload(cursor, uuid.uuid4())
            self.assertTrue(available["can_solve"])
            self.assertTrue(available["can_subscribe"])
            self.assertEqual(available["available_solves"], 1)

    def test_admin_subscription_status_is_unlimited_without_subscription_actions(self):
        queue = PostgresQueue(
            "postgresql://unused",
            Fernet.generate_key().decode("ascii"),
        )
        cursor = MagicMock()
        cursor.fetchone.side_effect = [
            None,
            {"role": "admin"},
            None,
        ]
        with patch.object(queue, "_subscription_records", return_value=(None, None)):
            status = queue._subscription_status_payload(cursor, uuid.uuid4())

        self.assertTrue(status["unlimited"])
        self.assertTrue(status["can_solve"])
        self.assertFalse(status["can_subscribe"])

    def test_subscription_plan_rejects_account_count_over_remaining_credit(self):
        queue = PostgresQueue(
            "postgresql://unused",
            Fernet.generate_key().decode("ascii"),
        )
        cursor = MagicMock()
        cursor.fetchall.return_value = []
        active = {
            "id": "subscription-id",
            "remaining": 1,
            "reserved": 0,
        }
        with (
            patch.object(queue, "_backfill_legacy_subscription_usage"),
            patch.object(queue, "_subscription_records", return_value=(active, active)),
        ):
            subscription_id, is_trial = queue._authorize_subscription_accounts(
                cursor,
                uuid.uuid4(),
                "owner-key",
                ["fingerprint-1", "fingerprint-2"],
            )

        self.assertEqual(subscription_id, "subscription-id")
        self.assertFalse(is_trial)

    def test_one_account_reserves_one_unique_slot_regardless_of_course_count(self):
        queue = PostgresQueue(
            "postgresql://unused",
            Fernet.generate_key().decode("ascii"),
        )
        cursor = MagicMock()
        cursor.fetchall.return_value = []
        active = {
            "id": "subscription-id",
            "remaining": 3,
            "reserved": 0,
        }
        with (
            patch.object(queue, "_backfill_legacy_subscription_usage"),
            patch.object(queue, "_subscription_records", return_value=(active, active)),
        ):
            subscription_id, is_trial = queue._authorize_subscription_accounts(
                cursor,
                uuid.uuid4(),
                "owner-key",
                ["one-python-and-javascript-account"],
            )

        self.assertEqual(subscription_id, "subscription-id")
        self.assertFalse(is_trial)

    def test_three_successful_requests_use_three_credits_but_one_request_uses_one(self):
        queue = PostgresQueue(
            "postgresql://unused",
            Fernet.generate_key().decode("ascii"),
        )
        cursor = MagicMock()
        cursor.fetchall.return_value = []
        active = {
            "id": "subscription-id",
            "remaining": 3,
            "reserved": 0,
        }
        with (
            patch.object(queue, "_backfill_legacy_subscription_usage"),
            patch.object(queue, "_subscription_records", return_value=(active, active)),
        ):
            for fingerprints in (
                ["python-account"],
                ["financial-account"],
                ["javascript-account"],
            ):
                subscription_id, is_trial = queue._authorize_subscription_accounts(
                    cursor,
                    uuid.uuid4(),
                    "owner-key",
                    fingerprints,
                )
                self.assertEqual(subscription_id, "subscription-id")
                self.assertFalse(is_trial)

    def test_free_trial_success_consumes_credit_and_failure_releases_reservation(self):
        queue = PostgresQueue(
            "postgresql://unused",
            Fernet.generate_key().decode("ascii"),
        )
        user_id = uuid.uuid4()
        operation_id = uuid.uuid4()
        cursor = MagicMock()
        cursor.fetchone.return_value = {"subscription_id": None}
        cursor.fetchall.return_value = []
        cursor.fetchone.side_effect = [
            {"active_jobs": 0, "failed_jobs": 0, "succeeded_jobs": 1, "total_jobs": 1},
            {"subscription_id": None},
        ]

        queue._settle_subscription_use(
            cursor, user_id, operation_id, "fingerprint-1", True
        )
        self.assertTrue(any(
            "SET status = 'consumed'" in call.args[0]
            and "quizora_subscription_trials" in call.args[0]
            for call in cursor.execute.call_args_list
        ))

        cursor.reset_mock()
        cursor.fetchone.side_effect = [
            {"active_jobs": 0, "failed_jobs": 1, "succeeded_jobs": 0, "total_jobs": 1},
            {"subscription_id": None},
        ]
        queue._settle_subscription_use(
            cursor, user_id, operation_id, "fingerprint-2", False
        )
        self.assertTrue(any(
            "DELETE FROM quizora_subscription_uses" in call.args[0]
            for call in cursor.execute.call_args_list
        ))
        self.assertTrue(any(
            "DELETE FROM quizora_subscription_trials" in call.args[0]
            for call in cursor.execute.call_args_list
        ))

    def test_enqueue_encrypts_owner_details_for_pending_jobs(self):
        queue = PostgresQueue(
            "postgresql://unused",
            Fernet.generate_key().decode("ascii"),
        )
        user_id = "123e4567-e89b-12d3-a456-426614174000"
        connection = MagicMock()
        connection.__enter__.return_value = connection
        cursor = MagicMock()
        cursor.rowcount = 1
        connection.cursor.return_value.__enter__.return_value = cursor
        cursor.fetchone.side_effect = [{"total": 0}, None]

        with (
            patch.object(queue, "_connect", return_value=connection),
            patch.object(
                queue,
                "_authorize_subscription_accounts",
                return_value=("subscription-id", False),
            ),
        ):
            added, skipped, _ = queue.enqueue(
                [{"mode": "spx", "detail": "SPX"}],
                [("student-code", "platform-password")],
                10,
                "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
                "hashed-owner",
                "Quizora User",
                "user@example.test",
                owner_user_id=user_id,
            )

        self.assertEqual((added, skipped), (1, 0))
        operation_insert = next(
            call for call in cursor.execute.call_args_list
            if "INSERT INTO quizora_operations" in call.args[0]
        )
        values = operation_insert.args[1]
        self.assertEqual(values[2], "hashed-owner")
        self.assertEqual(values[3], uuid.UUID(user_id))
        self.assertNotEqual(values[4], "Quizora User")
        self.assertNotEqual(values[5], "user@example.test")
        self.assertEqual(queue._decrypt(values[4]), "Quizora User")
        self.assertEqual(queue._decrypt(values[5]), "user@example.test")

    def test_enqueue_rejects_missing_authenticated_user(self):
        queue = PostgresQueue(
            "postgresql://unused",
            Fernet.generate_key().decode("ascii"),
        )

        with self.assertRaises(SubscriptionError) as raised:
            queue.enqueue(
                [{"mode": "spx", "detail": "SPX"}],
                [("student-code", "platform-password")],
                10,
                owner_key="owner-key",
            )

        self.assertEqual(raised.exception.status_code, 401)

    def test_site_availability_setting_defaults_to_enabled_and_persists(self):
        queue = PostgresQueue(
            "postgresql://unused",
            Fernet.generate_key().decode("ascii"),
        )
        connection = MagicMock()
        connection.__enter__.return_value = connection
        cursor = MagicMock()
        connection.cursor.return_value.__enter__.return_value = cursor
        cursor.fetchone.side_effect = [None, {"value": 0}]

        with patch.object(queue, "_connect", return_value=connection):
            self.assertTrue(queue.get_site_enabled())
            queue.set_site_enabled(False)
            self.assertFalse(queue.get_site_enabled())

        save = next(
            call for call in cursor.execute.call_args_list
            if "INSERT INTO quizora_metadata" in call.args[0]
            and call.args[1][0] == "site_enabled"
        )
        self.assertEqual(save.args[1], ("site_enabled", 0))

    def test_public_unlimited_setting_defaults_to_off_and_persists(self):
        queue = PostgresQueue(
            "postgresql://unused",
            Fernet.generate_key().decode("ascii"),
        )
        connection = MagicMock()
        connection.__enter__.return_value = connection
        cursor = MagicMock()
        connection.cursor.return_value.__enter__.return_value = cursor
        cursor.fetchone.side_effect = [None, {"value": 1}]

        with patch.object(queue, "_connect", return_value=connection):
            self.assertFalse(queue.get_public_unlimited())
            queue.set_public_unlimited(True)
            self.assertTrue(queue.get_public_unlimited())

        save = next(
            call for call in cursor.execute.call_args_list
            if "INSERT INTO quizora_metadata" in call.args[0]
            and call.args[1][0] == "public_unlimited"
        )
        self.assertEqual(save.args[1], ("public_unlimited", 1))

    def test_successful_database_job_persists_encrypted_account_and_owner_details(self):
        queue = PostgresQueue(
            "postgresql://unused",
            Fernet.generate_key().decode("ascii"),
        )
        job_id = "123e4567-e89b-12d3-a456-426614174000"
        encrypted_code = queue._encrypt("solved-code")
        encrypted_name = queue._encrypt("Quizora User")
        encrypted_email = queue._encrypt("user@example.test")
        connection = MagicMock()
        connection.__enter__.return_value = connection
        cursor = MagicMock()
        connection.cursor.return_value.__enter__.return_value = cursor
        cursor.fetchone.side_effect = [
            {
                "operation_id": uuid.UUID("123e4567-e89b-12d3-a456-426614174001"),
                "code_ciphertext": encrypted_code,
            },
            {
                "owner_name_ciphertext": encrypted_name,
                "owner_email_ciphertext": encrypted_email,
            },
        ]

        with patch.object(queue, "_connect", return_value=connection):
            queue.finish_job(
                job_id,
                True,
                False,
                "completed",
                "انتهى",
                duration_seconds=42,
                mode="spx",
                detail="الثقافة المالية",
            )

        inserts = [
            call for call in cursor.execute.call_args_list
            if "INSERT INTO quizora_solved_accounts" in call.args[0]
        ]
        self.assertEqual(len(inserts), 1)
        self.assertEqual(
            inserts[0].args[1],
            (
                uuid.UUID(job_id),
                encrypted_code,
                "spx",
                "الثقافة المالية",
                42,
                encrypted_name,
                encrypted_email,
            ),
        )
        self.assertEqual(queue._decrypt(inserts[0].args[1][5]), "Quizora User")
        self.assertEqual(queue._decrypt(inserts[0].args[1][6]), "user@example.test")
        update = next(
            call for call in cursor.execute.call_args_list
            if "UPDATE quizora_jobs" in call.args[0]
        )
        self.assertIn("password_ciphertext = NULL", update.args[0])

    def test_database_admin_payload_decrypts_solved_owner_details(self):
        queue = PostgresQueue(
            "postgresql://unused",
            Fernet.generate_key().decode("ascii"),
        )
        connection = MagicMock()
        connection.__enter__.return_value = connection
        cursor = MagicMock()
        connection.cursor.return_value.__enter__.return_value = cursor
        cursor.fetchall.side_effect = [
            [],
            [],
            [{
                "job_id": uuid.UUID("123e4567-e89b-12d3-a456-426614174000"),
                "code_ciphertext": queue._encrypt("solved-code"),
                "mode": "spx",
                "detail": "الثقافة المالية",
                "duration_seconds": 42,
                "user_name_ciphertext": queue._encrypt("Quizora User"),
                "user_email_ciphertext": queue._encrypt("user@example.test"),
                "solved_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
            }],
        ]

        with patch.object(queue, "_connect", return_value=connection):
            payload = queue.admin_queue_payload()

        event = payload["solved_events"][0]
        self.assertEqual(event["code"], "solved-code")
        self.assertEqual(event["user_name"], "Quizora User")
        self.assertEqual(event["user_email"], "user@example.test")

    def test_database_solved_history_reset_runs_only_once(self):
        queue = PostgresQueue(
            "postgresql://unused",
            Fernet.generate_key().decode("ascii"),
        )

        def make_connection(history_version):
            connection = MagicMock()
            connection.__enter__.return_value = connection
            cursor = MagicMock()
            connection.cursor.return_value.__enter__.return_value = cursor
            cursor.fetchone.side_effect = [history_version, None]
            return connection, cursor

        first_connection, first_cursor = make_connection(None)
        with patch.object(queue, "_connect", return_value=first_connection):
            queue.initialize()
        first_statements = [call.args[0] for call in first_cursor.execute.call_args_list]
        self.assertIn("DELETE FROM quizora_solved_accounts", first_statements)
        self.assertTrue(any("INSERT INTO quizora_metadata" in sql for sql in first_statements))

        migrated_connection, migrated_cursor = make_connection({"value": 1})
        with patch.object(queue, "_connect", return_value=migrated_connection):
            queue.initialize()
        migrated_statements = [call.args[0] for call in migrated_cursor.execute.call_args_list]
        self.assertNotIn("DELETE FROM quizora_solved_accounts", migrated_statements)


if __name__ == "__main__":
    unittest.main()
