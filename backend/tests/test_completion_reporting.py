import io
import os
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, MagicMock, patch

os.environ["QUIZORA_TEST_MODE"] = "1"

from backend import qureo_solver, server, spx_solver


class CompletionReportingTests(unittest.TestCase):
    def test_qureo_solver_initializes_answer_bank_and_class_methods(self):
        solver = qureo_solver.QureoSolver(turbo=True)

        self.assertIsInstance(solver.answers, dict)
        self.assertTrue(callable(solver.solve_lecture_in_browser))
        self.assertTrue(callable(solver.complete_chapter_lectures))
        self.assertEqual(solver._clean_python_code("print('ready')"), "print('ready')")

    def test_spx_run_does_not_create_a_progress_tab(self):
        captured = {}

        class FakeSolver:
            def __init__(self, **kwargs):
                captured.update(kwargs)

            def run(self, *_args, **_kwargs):
                return True, "completed"

        with (
            patch.object(server, "_load_spx", return_value=SimpleNamespace(Solver=FakeSolver)),
            patch.object(server, "_get_spx_bank", return_value={}),
        ):
            result = server._run_spx(
                {"_stop_event": threading.Event()},
                "student",
                "password",
                "7",
                headless=False,
            )

        self.assertTrue(result[0])
        self.assertNotIn("monitor_url", captured)

    def test_qureo_run_does_not_create_a_progress_tab(self):
        captured = {}

        class FakeSolver:
            def __init__(self, **kwargs):
                captured.update(kwargs)

            def run(self, *_args, **_kwargs):
                return True

        with (
            patch.object(server, "_install_qureo", return_value=SimpleNamespace(QureoSolver=FakeSolver)),
            patch.object(server, "_load_qureo_bank", return_value={}),
            patch.object(server, "_finalize"),
        ):
            result = server._run_qureo(
                {"_stop_event": threading.Event()},
                "student",
                "password",
                ["JavaScript"],
                headless=False,
            )

        self.assertTrue(result[0])
        self.assertNotIn("monitor_url", captured)

    def test_qureo_final_progress_counts_completed_chapters_across_courses(self):
        account = server._new_acct("student", "qureo", "Python + JavaScript")

        class FakeSolver:
            def __init__(self, **_kwargs):
                pass

            def run(self, *_args, **_kwargs):
                for course, count in (("Python", 20), ("JavaScript", 22)):
                    for done in range(1, count + 1):
                        server._qureo_progress(
                            course,
                            done,
                            count,
                            "الفصل %d" % done,
                        )
                return True

        with (
            patch.object(server, "_install_qureo", return_value=SimpleNamespace(QureoSolver=FakeSolver)),
            patch.object(server, "_load_qureo_bank", return_value={}),
            patch.object(server, "_persist_progress"),
            patch.object(server, "_finalize"),
        ):
            result = server._run_qureo(
                account,
                "student",
                "password",
                ["Python", "JavaScript"],
                headless=False,
            )

        self.assertTrue(result[0])
        self.assertEqual(account["progress"]["done"], 42)
        self.assertEqual(account["progress"]["total"], 42)
        self.assertEqual(account["progress"]["pct"], 100)
        self.assertEqual(len(account["progress"]["chapters"]), 42)

    def test_qureo_fast_login_logs_that_authentication_was_confirmed(self):
        response = SimpleNamespace(status=200)
        context = SimpleNamespace(
            request=SimpleNamespace(post=Mock(return_value=response)),
            storage_state=lambda: {
                "cookies": [{"name": "egy_student_id_token", "value": "token"}]
            },
        )
        solver = SimpleNamespace(
            turbo=True,
            context=context,
            _id_token=lambda: {"available_courses": []},
        )
        module = SimpleNamespace(TP_LOGIN="https://example.test/login")
        login = server._make_fast_login(module, Mock())
        output = io.StringIO()

        with patch("sys.stdout", output):
            login(solver, "student", "password")

        self.assertIn("جاري التحقق من تسجيل الدخول", output.getvalue())
        self.assertIn("تم تأكيد تسجيل الدخول", output.getvalue())
        self.assertTrue(solver._authenticated)

    def test_qureo_fast_login_stops_on_forbidden_response(self):
        response = SimpleNamespace(status=403)
        context = SimpleNamespace(
            request=SimpleNamespace(post=Mock(return_value=response)),
            storage_state=lambda: {"cookies": []},
        )
        solver = SimpleNamespace(turbo=True, context=context, _id_token=lambda: {})
        module = SimpleNamespace(
            TP_LOGIN="https://example.test/login",
            AccessDeniedError=qureo_solver.AccessDeniedError,
        )
        login = server._make_fast_login(module, Mock())

        with self.assertRaisesRegex(qureo_solver.AccessDeniedError, "HTTP 403"):
            login(solver, "student", "password")

    def test_qureo_run_does_not_fallback_after_access_denied(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.courses = ["Python"]
        solver.browser = None
        solver.context = None
        solver.start = Mock()
        solver.login = Mock(side_effect=qureo_solver.AccessDeniedError("HTTP 403"))
        solver._enter_browser_mode = Mock(return_value=True)

        with self.assertRaisesRegex(qureo_solver.AccessDeniedError, "HTTP 403"):
            solver.run("student", "password")

        solver._enter_browser_mode.assert_not_called()

    def test_qureo_course_selection_is_blocked_without_confirmed_login(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver._authenticated = False

        with self.assertRaisesRegex(RuntimeError, "لم يتم تأكيد تسجيل الدخول"):
            solver._enter_course_native("Python")

    def test_qureo_course_match_uses_course_name_metadata(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.lang = "ar"
        solver._id_token = lambda: {
            "available_courses": [
                {
                    "content_id": "python_ar",
                    "course_lang_code": "ar",
                    "course_name": "Python",
                }
            ]
        }

        self.assertEqual(solver._course_content_id("Python"), "python_ar")

    def test_qureo_course_match_falls_back_to_courses_api(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.lang = "ar"
        solver._id_token = lambda: {}
        solver.api_get_json = lambda _path, default=None: [
            {
                "content_id": "python_ar",
                "course_lang_code": "ar",
                "course_name": "بايثون",
            }
        ]

        self.assertEqual(solver._course_content_id("Python"), "python_ar")

    def test_qureo_native_course_selection_searches_iframe_and_localized_label(self):
        class Locator:
            def __init__(self):
                self.clicked = False

            def count(self):
                return 1

            def nth(self, _index):
                return self

            def is_visible(self):
                return True

            def click(self):
                self.clicked = True

        class Frame:
            def __init__(self):
                self.locator = Locator()
                self.labels = []

            def get_by_text(self, label, exact=False):
                self.labels.append((label, exact))
                return self.locator if label == "بايثون" else LocatorWithNoMatch()

        class LocatorWithNoMatch:
            def count(self):
                return 0

        class Page:
            def __init__(self):
                self.frames = [Frame()]
                self.url = "https://me-portal.qureo.education/"
                self.response_handler = None

            def goto(self, *_args, **_kwargs):
                pass

            def locator(self, selector):
                if selector == "#student_id":
                    return SimpleNamespace(is_visible=lambda: False)
                return SimpleNamespace(inner_text=lambda **_kwargs: "")

            def on(self, _event, handler):
                self.response_handler = handler

            def remove_listener(self, _event, _handler):
                self.response_handler = None

            def wait_for_url(self, *_args, **_kwargs):
                pass

        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.page = Page()
        solver.api_get_json = Mock(return_value=[
            {"lecture_id": 511001030, "completed_at": "2026-11-21T00:00:00Z"}
        ])()
        solver._authenticated = True
        solver._browser_auth_cookie_confirmed = False
        solver._id_token = lambda: {}

        with patch.object(qureo_solver.time, "sleep"):
            solver._enter_course_native("Python")

        self.assertTrue(solver.page.frames[0].locator.clicked)
        self.assertIn(("بايثون", False), solver.page.frames[0].labels)

    def test_qureo_native_course_selection_uses_direct_url_when_content_id_known(self):
        visited_urls = []
        class Page:
            def __init__(self):
                self.url = ""
                self.frames = []
            def goto(self, url, **_kwargs):
                self.url = url
                visited_urls.append(url)
            def wait_for_url(self, *_args, **_kwargs):
                pass
            def locator(self, *_args, **_kwargs):
                return SimpleNamespace(is_visible=lambda: False)

        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.page = Page()
        solver._authenticated = True
        solver._browser_auth_cookie_confirmed = True
        solver._course_content_id = Mock(return_value="javascript_ar")
        solver._select_course = Mock()

        with patch.object(qureo_solver.time, "sleep"):
            solver._enter_course_native("JavaScript")

        solver._select_course.assert_called_once_with("javascript_ar")
        self.assertTrue(any("content_id=javascript_ar" in u for u in visited_urls))

    def test_qureo_native_course_failure_reports_cloudfront_403_and_page_details(self):
        class NoMatchLocator:
            def count(self):
                return 0

        class Frame:
            def get_by_text(self, _label, exact=False):
                return NoMatchLocator()

        class Page:
            def __init__(self):
                self.frames = [Frame()]
                self.url = "https://me-portal.qureo.education/"
                self.response_handler = None

            def on(self, _event, handler):
                self.response_handler = handler

            def remove_listener(self, _event, _handler):
                self.response_handler = None

            def goto(self, *_args, **_kwargs):
                self.response_handler(SimpleNamespace(
                    status=403,
                    url=qureo_solver.BASE + "/api/study/courses",
                ))

            def locator(self, selector):
                if selector == "#student_id":
                    return SimpleNamespace(is_visible=lambda: False)
                return SimpleNamespace(
                    inner_text=lambda **_kwargs: "Access denied by CloudFront"
                )

            def title(self):
                return "403 ERROR"

        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.page = Page()
        solver._authenticated = True
        solver._browser_auth_cookie_confirmed = False
        solver._id_token = lambda: {}
        output = io.StringIO()

        with (
            patch.object(qureo_solver.time, "monotonic", side_effect=[0, 31]),
            patch.object(qureo_solver.time, "sleep"),
            patch("sys.stdout", output),
        ):
            with self.assertRaisesRegex(
                qureo_solver.AccessDeniedError, "HTTP 403"
            ):
                solver._enter_course_native("Python")

        self.assertIn("URL=https://me-portal.qureo.education/", output.getvalue())
        self.assertIn("العنوان=403 ERROR", output.getvalue())
        self.assertIn("Access denied by CloudFront", output.getvalue())

    def test_qureo_server_rejects_missing_completion_confirmation(self):
        class FakeSolver:
            def __init__(self, **kwargs):
                self.answers = None

            def run(self, *args, **kwargs):
                return None

        fake_module = SimpleNamespace(QureoSolver=FakeSolver)
        with (
            patch.object(server, "_install_qureo", return_value=fake_module),
            patch.object(server, "_load_qureo_bank", return_value={}),
        ):
            result = server._run_qureo(
                {"_stop_event": threading.Event()}, "local", "local", ["Python"]
            )

        self.assertFalse(result[0])

    def test_qureo_course_rejects_empty_curriculum(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.resolve_section_id = Mock(return_value=42)
        solver.api_get_json = Mock(return_value={"chapters": []})

        with self.assertRaisesRegex(RuntimeError, "لن أعتبر المسار مكتملًا"):
            solver.solve_course()

    def test_qureo_course_stops_on_first_incomplete_chapter(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.current_course = "Python"
        solver._bank_lock = threading.Lock()
        solver.resolve_section_id = Mock(return_value=42)
        solver.api_get_json = Mock(side_effect=[
            {
                "chapters": [
                    {"id": 1, "name": "الفصل الأول", "seq": 1, "question_count": 1},
                    {"id": 2, "name": "الفصل الثاني", "seq": 2, "question_count": 1},
                ]
            },
            [],
        ])
        solver._bank_covers = Mock(return_value=True)
        solver._solve_chapter = Mock(side_effect=[
            ("الفصل الأول", 1, 1),
            ("الفصل الثاني", 1, 1),
        ])

        with patch.object(qureo_solver, "emit_progress"):
            solved = solver.solve_course()

        self.assertTrue(any(name == "الفصل الثاني" for name, *_ in solved))
        self.assertGreaterEqual(solver._solve_chapter.call_count, 2)

    def test_qureo_retries_incomplete_chapter_then_continues(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.current_course = "Python"
        solver.max_chapters = None
        solver._bank_lock = threading.Lock()
        solver.resolve_section_id = Mock(return_value=42)
        solver.api_get_json = Mock(side_effect=[
            {
                "chapters": [
                    {"id": 1, "name": "الفصل الأول", "seq": 1, "question_count": 1},
                    {"id": 2, "name": "الفصل الثاني", "seq": 2, "question_count": 1},
                ]
            },
            [],
        ])
        solver._solve_chapter = Mock(side_effect=[
            None,
            ("الفصل الأول", 1, 1),
            ("الفصل الثاني", 1, 1),
        ])

        with patch.object(qureo_solver, "emit_progress"):
            solved = solver.solve_course()

        self.assertEqual(len(solved), 2)

    def test_qureo_confirms_last_chapter_from_refreshed_platform_progress(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.current_course = "JavaScript"
        solver.max_chapters = None
        solver._bank_lock = threading.Lock()
        chapter = {
            "id": 42,
            "name": "الفصل الأخير",
            "seq": 42,
            "question_count": 1,
            "lecture_count": 1,
        }
        solver.resolve_section_id = Mock(return_value=7)
        solver.api_get_json = Mock(side_effect=[
            {"chapters": [chapter]},
            [],
            [{
                "chapter_id": 42,
                "best_correct_count": 1,
                "lecture_count": 1,
                "completed_lecture_count": 1,
            }],
        ])
        solver._solve_chapter = Mock(return_value=None)
        progress = []

        with patch.object(
            qureo_solver,
            "emit_progress",
            side_effect=lambda *args: progress.append(args),
        ):
            solved = solver.solve_course()

        self.assertEqual(solved, [("الفصل الأخير", 1, 1)])
        self.assertIn(("JavaScript", 1, 1, "اكتمل بنجاح 100%"), progress)

    def test_qureo_does_not_report_success_when_final_progress_is_incomplete(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.current_course = "JavaScript"
        solver.max_chapters = None
        solver._bank_lock = threading.Lock()
        chapter = {
            "id": 42,
            "name": "الفصل الأخير",
            "seq": 42,
            "question_count": 1,
            "lecture_count": 1,
        }
        solver.resolve_section_id = Mock(return_value=7)
        solver.api_get_json = Mock(side_effect=[
            {"chapters": [chapter]},
            [],
            [{
                "chapter_id": 42,
                "best_correct_count": 0,
                "lecture_count": 1,
                "completed_lecture_count": 0,
            }],
        ])
        solver._solve_chapter = Mock(return_value=None)
        progress = []

        with patch.object(
            qureo_solver,
            "emit_progress",
            side_effect=lambda *args: progress.append(args),
        ):
            with self.assertRaisesRegex(RuntimeError, "لم تؤكد المنصة اكتمال"):
                solver.solve_course()

        self.assertNotIn(("JavaScript", 1, 1, "اكتمل بنجاح 100%"), progress)

    def test_qureo_does_not_skip_chapter_with_unfinished_lectures(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.current_course = "Python"
        solver.max_chapters = None
        solver._bank_lock = threading.Lock()
        solver.resolve_section_id = Mock(return_value=42)
        solver.api_get_json = Mock(side_effect=[
            {
                "chapters": [
                    {"id": 1, "name": "الفصل الأول", "seq": 1, "question_count": 1}
                ]
            },
            [{
                "chapter_id": 1,
                "best_correct_count": 1,
                "lecture_count": 3,
                "completed_lecture_count": 2,
            }],
        ])
        solver.complete_chapter_lectures = Mock(
            side_effect=RuntimeError("ما زالت هناك محاضرة غير مكتملة")
        )

        with patch.object(qureo_solver, "emit_progress"):
            with self.assertRaisesRegex(RuntimeError, "محاضرة غير مكتملة"):
                solver.solve_course()

    def test_qureo_skips_completed_chapter_without_opening_lectures_or_tests(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.current_course = "JavaScript"
        solver.max_chapters = None
        solver._bank_lock = threading.Lock()
        solver.resolve_section_id = Mock(return_value=42)
        solver.api_get_json = Mock(side_effect=[
            {
                "chapters": [
                    {"id": 1, "name": "الفصل المكتمل", "seq": 1, "question_count": 5}
                ]
            },
            [{
                "chapter_id": 1,
                "best_correct_count": 5,
                "lecture_count": 3,
                "completed_lecture_count": 3,
            }],
        ])
        solver.complete_chapter_lectures = Mock()
        solver._solve_chapter = Mock()

        with patch.object(qureo_solver, "emit_progress"):
            solved = solver.solve_course()

        self.assertEqual(solved, [("الفصل المكتمل", 5, 5)])

    def test_qureo_does_not_skip_when_platform_only_marks_status_completed(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.current_course = "Python"
        solver.max_chapters = None
        solver._bank_lock = threading.Lock()
        solver.resolve_section_id = Mock(return_value=42)
        solver.api_get_json = Mock(side_effect=[
            {
                "chapters": [
                    {"id": 7, "name": "فصل مكتمل بالمنصة", "seq": 7, "question_count": 5}
                ]
            },
            [{"chapter_id": 7, "is_completed": True, "best_correct_count": 0}],
        ])
        solver.complete_chapter_lectures = Mock()
        solver._solve_chapter = Mock(return_value=("فصل مكتمل بالمنصة", 5, 5))

        with patch.object(qureo_solver, "emit_progress"):
            solved = solver.solve_course()

        self.assertEqual(solved, [("فصل مكتمل بالمنصة", 5, 5)])
        solver.complete_chapter_lectures.assert_not_called()
        solver._solve_chapter.assert_called_once_with(
            {"id": 7, "name": "فصل مكتمل بالمنصة", "seq": 7, "question_count": 5},
            None,
            None,
        )

    def test_qureo_solves_description_challenge_inside_lecture(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.answers = {"511001": {"511001030": ["description", 'print("programming")']}}
        solver.answer_file = "unused.json"
        solver._bank_lock = threading.Lock()
        solver.api_get_json = Mock(side_effect=[
            [{"question": {"id": 511001030}}],
            {"correct": 1, "total": 1},
        ])
        solver._req = Mock(return_value=SimpleNamespace(status=200))
        solver._answer_q = Mock()
        solver._save_key = Mock()

        solved = solver.solve_lecture(511001030, "511001")

        self.assertTrue(solved)
        solver._answer_q.assert_called()

    def test_qureo_lecture_browser_fills_saved_code(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.answers = {"511001": {"511001030": ["description", 'print("programming")']}}
        solver.answer_file = "unused.json"
        editor = MagicMock()
        candidate = MagicMock()
        candidate.count.return_value = 1
        candidate.nth.return_value = candidate
        candidate.is_visible.return_value = True
        page = MagicMock()
        page.locator.return_value.last = editor
        page.get_by_text.return_value = candidate
        solver.page = page

        solved = solver.solve_lecture_in_browser(511001030, "511001")

        self.assertTrue(solved)
        editor.fill.assert_called_once_with('print("programming")')
        candidate.click.assert_called()

    def test_qureo_lecture_browser_uses_lecture_metadata_url(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.answers = {"90047": {"90047010": ["description", "const weather = \"sunny\";"]}}
        solver.answer_file = "unused.json"
        editor = MagicMock()
        page = MagicMock()
        page.locator.return_value.last = editor
        button = MagicMock()
        button.is_visible.return_value = True
        page.get_by_text.return_value.count.return_value = 1
        page.get_by_text.return_value.nth.return_value = button
        solver.page = page
        solver.api_get_json = Mock(return_value=[
            {"lecture_id": 90047010, "completed_at": "2026-11-21T00:00:00Z"}
        ])

        solved = solver.solve_lecture_in_browser(
            90047010,
            "90047",
            {"id": 90047010, "url": "/chapter/90047/lecture/90047010"},
        )

        self.assertTrue(solved)
        visited_url = page.goto.call_args_list[0].args[0]
        self.assertIn("/chapter/90047/lecture/90047010", visited_url)

    def test_qureo_lecture_browser_solves_choice_question(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.answers = {"30001": {"30001010": ["choice", 300010101]}}
        solver.answer_file = "unused.json"
        choice_btn = MagicMock()
        choice_btn.count.return_value = 1
        choice_btn.nth.return_value = choice_btn
        choice_btn.is_visible.return_value = True
        page = MagicMock()
        page.locator.return_value = choice_btn
        adv_btn = MagicMock()
        adv_btn.count.return_value = 1
        adv_btn.nth.return_value = adv_btn
        adv_btn.is_visible.return_value = True
        page.get_by_text.return_value = adv_btn
        solver.page = page

        solved = solver.solve_lecture_in_browser(30001010, "30001")

        self.assertTrue(solved)
        choice_btn.click.assert_called()

    def test_qureo_lecture_submits_stored_choice_via_api(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.answers = {"511001": {"511001010": ["choice", 5110010101]}}
        solver.answer_file = "unused.json"
        solver._bank_lock = threading.Lock()
        solver.page = None
        solver.api_get_json = Mock(return_value=None)
        solver._req = Mock(return_value=SimpleNamespace(status=200))
        solver._answer_q = Mock()

        solved = solver.solve_lecture(511001010, "511001")

        self.assertTrue(solved)
        solver._answer_q.assert_called()
        call_args = [c[0] for c in solver._answer_q.call_args_list]
        self.assertTrue(any(arg[1] == 511001010 and arg[2] == "choice" for arg in call_args))

    def test_qureo_lecture_solves_dialogue_talks_via_api(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.answers = {
            "511001": {
                "511001010": ["choice", 5110010101],
                "511001020": ["description", 'print("Hello World")'],
            }
        }
        solver.answer_file = "unused.json"
        solver._bank_lock = threading.Lock()
        solver.page = None
        solver.api_get_json = Mock(return_value={
            "lecture": {"id": 511001010, "title": "مقدمة"},
            "talks": [
                {
                    "id": 9901,
                    "type": "choice_question",
                    "body": {
                        "choices": [
                            {"id": 5110010101, "value": 1, "text": "الخيار الأول"},
                            {"id": 5110010102, "value": 2, "text": "الخيار الثاني"},
                        ]
                    },
                },
                {
                    "id": 9902,
                    "type": "try",
                    "body": {"default_code": "print(0)"},
                },
            ],
        })
        solver._req = Mock(return_value=SimpleNamespace(status=200))

        solved = solver.solve_lecture(511001010, "511001")

        self.assertTrue(solved)
        req_calls = solver._req.call_args_list
        # التحقق من إرسال إجابة لسؤال الاختيار ولتحدي المحادثة
        talk_put_paths = [c.args[1] for c in req_calls if len(c.args) > 1 and "lecture-talks" in str(c.args[1])]
        self.assertIn("/api/study/students/lecture-talks/9901", talk_put_paths)
        self.assertIn("/api/study/students/lecture-talks/9902", talk_put_paths)

    def test_qureo_rejects_unknown_or_failed_lecture_talks(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.answers = {}
        solver.answer_file = "unused.json"
        solver._bank_lock = threading.Lock()
        solver._req = Mock(return_value=SimpleNamespace(status=400))
        solver.api_get_json = Mock(return_value={
            "talks": [
                {"id": 7001, "type": "choice_question", "body": {"choices": [{"id": 1, "value": 1}]}},
                {"id": 7002, "type": "try", "body": {"default_code": "print(1)"}},
                {"id": 7003, "type": "unsupported_future_type", "body": {}},
            ]
        })

        with self.assertRaisesRegex(RuntimeError, "أسئلة غير محلولة"):
            solver._solve_lecture_talks(90001, "511001")

        unresolved_paths = [
            call.args[1]
            for call in solver._req.call_args_list
            if len(call.args) > 1 and "lecture-talks" in str(call.args[1])
        ]
        self.assertGreaterEqual(len(unresolved_paths), 2)

    def test_qureo_reviews_completed_chapter_lectures(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.current_course = "Python"
        solver._bank_lock = threading.Lock()
        solver.resolve_section_id = Mock(return_value=42)
        solver.api_get_json = Mock(side_effect=[
            {
                "chapters": [
                    {"id": 511001, "name": "فصل مكتمل سابقًا", "seq": 1, "question_count": 5}
                ]
            },
            [{
                "chapter_id": 511001,
                "best_correct_count": 5,
                "lecture_count": 3,
                "completed_lecture_count": 3,
            }],
        ])
        solver.complete_chapter_lectures = Mock()
        solver._solve_chapter = Mock()

        with patch.object(qureo_solver, "emit_progress"):
            solved = solver.solve_course()

        self.assertEqual(solved, [("فصل مكتمل سابقًا", 5, 5)])
        # التأكد من استدعاء مراجعة المحاضرات حتى مع اكتمال الفصل سابقاً
        solver.complete_chapter_lectures.assert_called_once_with(511001, None, None, force_review=True)

    def test_qureo_does_not_complete_failed_lecture_challenge(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.api_get_json = Mock(side_effect=[
            [],
            {"lectures": [{"id": 11, "seq": 1, "title": "Programming"}]},
            {"talks": []},
            [],
            [],
        ])
        solver.solve_lecture = Mock(return_value=False)
        solver._req = Mock(return_value=SimpleNamespace(status=204))

        solver.complete_chapter_lectures(42)

        completed_requests = [
            call.args[0]
            for call in solver._req.call_args_list
            if len(call.args) > 0
        ]
        self.assertFalse(any("/complete" in url for url in completed_requests))

    def test_qureo_test_is_not_complete_after_failed_attempts(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.api_get_json = Mock(return_value=[
            {"question": {"id": 101}, "choices": [{"id": 1}]}
        ])
        solver._stored_key = Mock(return_value={})
        solver._submit_attempt = Mock(return_value={"correct_count": 0})
        solver._extract_key = Mock(return_value={})
        solver._save_key = Mock()

        with patch.object(qureo_solver.time, "sleep"):
            result = solver.solve_test(42)

        self.assertFalse(result["ok"])
        self.assertEqual(result["correct"], 0)
        self.assertEqual(solver._submit_attempt.call_count, 12)

    def test_qureo_attempt_waits_for_delayed_platform_result(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver._start_test = Mock()
        solver.api_get_json = Mock(
            side_effect=[{}] * 9 + [{"correct_count": 1, "total_count": 1}]
        )
        sleep = Mock()

        with patch.object(qureo_solver.time, "sleep", sleep):
            result = solver._submit_attempt(
                42, [], "review-questions", "/result", {}
            )

        self.assertEqual(result["correct_count"], 1)
        self.assertEqual(solver.api_get_json.call_count, 10)
        self.assertEqual(
            [call.args[0] for call in sleep.call_args_list],
            [qureo_solver.TEST_RESULT_POLL_INTERVAL_SECONDS] * 9,
        )

    def test_qureo_learns_fifth_of_eight_then_reaches_perfect(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.api_get_json = Mock(side_effect=[
            [
                {"question": {"id": qid}, "choices": [{"id": 1}]}
                for qid in range(101, 109)
            ]
        ])
        solver._stored_key = Mock(return_value={})
        solver._submit_attempt = Mock(side_effect=[
            {"correct_count": 5},
            {"correct_count": 8},
        ])
        solver._extract_key = Mock(return_value={101: ("choice", 1)})
        solver._save_key = Mock()

        with patch.object(qureo_solver.time, "sleep"):
            result = solver.solve_test(42)

        self.assertTrue(result["ok"])
        self.assertEqual(result["correct"], 8)
        self.assertEqual(solver._submit_attempt.call_count, 2)

    def test_qureo_rejects_lectures_missing_from_confirmed_progress(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.api_get_json = Mock(side_effect=[
            [],
            {"lectures": [{"id": 11, "seq": 1, "title": "Lecture"}]},
            [],
            [],
        ])
        solver._req = Mock(return_value=SimpleNamespace(status=200))
        solver.solve_lecture = Mock(return_value=True)

        self.assertIsNone(solver.complete_chapter_lectures(42))

    def test_qureo_accepts_lectures_confirmed_by_platform_progress(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.api_get_json = Mock(side_effect=[
            [],
            {"lectures": [{"id": 11, "seq": 1, "title": "Lecture"}]},
            [{"lecture_id": 11, "completed_at": "2026-01-01"}],
            [{"lecture_id": 11, "completed_at": "2026-01-01"}],
        ])
        solver._req = Mock(return_value=SimpleNamespace(status=200))
        solver.solve_lecture = Mock(return_value=True)

        self.assertIsNone(solver.complete_chapter_lectures(42))

    def _spx_solver(self, item):
        solver = spx_solver.Solver(stop=lambda: False, turbo=True)
        solver._bank_load = lambda: None
        solver._launch = lambda: None
        solver._login_api = lambda *args: ({"success": True}, 200)
        solver._check_subject = lambda: True
        solver._headers = lambda: {}
        solver._bank_save = lambda: None
        solver.cleanup = lambda: None
        solver.context = SimpleNamespace(
            request=SimpleNamespace(get=lambda *args, **kwargs: object())
        )
        solver._ok = lambda response: (
            {"data": {"units": [{"id": 1, "items": [dict(item)]}]}},
            200,
        )
        solver._solve_chapter = Mock(return_value=False)
        return solver

    def test_spx_retries_failed_items_then_reports_incomplete(self):
        solver = self._spx_solver({
            "id": 11,
            "item_type": "chapter",
            "is_unlocked": True,
            "is_completed": False,
        })

        ok, message = solver.run("local", "local")

        self.assertFalse(ok)
        self.assertIn("0/1", message)
        self.assertEqual(solver._solve_chapter.call_count, spx_solver.MAX_ITEM_ATTEMPTS)

    def test_spx_retry_can_recover_and_then_confirm_completion(self):
        incomplete = {"data": {"units": [{"id": 1, "items": [{
            "id": 11,
            "item_type": "chapter",
            "is_unlocked": True,
            "is_completed": False,
        }]}]}}
        complete = {"data": {"units": [{"id": 1, "items": [{
            "id": 11,
            "item_type": "chapter",
            "is_unlocked": False,
            "is_completed": True,
        }]}]}}
        solver = self._spx_solver(incomplete["data"]["units"][0]["items"][0])
        responses = iter([incomplete, incomplete, complete])
        solver._ok = lambda response: (next(responses), 200)
        solver._solve_chapter = Mock(side_effect=[False, True])

        ok, message = solver.run("local", "local")

        self.assertTrue(ok)
        self.assertIn("اكتمل", message)
        self.assertEqual(solver._solve_chapter.call_count, 2)

    def test_spx_confirms_platform_completion_before_success(self):
        solver = self._spx_solver({
            "id": 11,
            "item_type": "chapter",
            "is_unlocked": False,
            "is_completed": True,
        })

        ok, message = solver.run("local", "local")

        self.assertTrue(ok)
        self.assertIn("اكتمل", message)
        solver._solve_chapter.assert_not_called()


    def test_qureo_stored_key_maps_lecture_steps_for_javascript(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.answers = {
            "90021": {
                "9002102010": ["code", "let score = 100;\nif (score >= 80) {\n  console.log(\"Pass\");\n}"],
                "9002102012": ["code", "let score = 30;\nif (score <= 40) {\n  console.log(\"Retest\");\n}"],
                "9002102021": ["code", "let numberOfPeople = 3;\nlet total = 3333;"],
                "9002102024": ["code", "let numberOfPeople = 4;\nlet total = 13500;"]
            }
        }
        solver.answer_file = "unused.json"
        key = solver._stored_key("90021")

        self.assertIn("900210201", key)
        self.assertIn("900210202", key)
        self.assertIn("900210203", key)
        self.assertIn("900210204", key)
        self.assertEqual(key["900210202"][1], "let score = 30;\nif (score <= 40) {\n  console.log(\"Retest\");\n}")

    def test_qureo_lecture_browser_unlocks_with_retry_when_failed_or_locked(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.answers = {"511001": {"511001030": ["description", 'print("Good morning")']}}
        solver.answer_file = "unused.json"
        
        editor = MagicMock()
        page = MagicMock()
        page.locator.return_value.last = editor
        
        retry_button = MagicMock()
        retry_button.count.return_value = 1
        retry_button.is_visible.return_value = True
        
        run_btn = MagicMock()
        run_btn.is_visible.return_value = True
        run_btn.is_disabled.return_value = True  # locked/disabled from previous wrong run!
        
        def mock_locator(selector):
            loc = MagicMock()
            if "أعد المحاولة" in selector:
                loc.count.return_value = 1
                loc.first = retry_button
                return loc
            loc.count.return_value = 0
            loc.last = editor
            loc.first = MagicMock()
            loc.first.is_visible.return_value = False
            return loc

        page.locator = Mock(side_effect=mock_locator)
        page.get_by_text.return_value.count.return_value = 1
        page.get_by_text.return_value.nth.return_value = run_btn
        page.locator.return_value.inner_text.return_value = 'لم تتم الطباعة بشكل صحيح'
        solver.page = page

        solved = solver.solve_lecture_in_browser(511001030, "511001")
        self.assertTrue(solved)
        retry_button.click.assert_called()

    def test_qureo_lecture_browser_advances_without_retry_when_already_correct(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.answers = {"511001": {"511001030": ["description", 'print("Good morning")']}}
        solver.answer_file = "unused.json"
        
        page = MagicMock()
        editor = MagicMock()
        page.locator.return_value.last = editor
        
        retry_button = MagicMock()
        retry_button.count.return_value = 1
        retry_button.is_visible.return_value = True
        
        next_button = MagicMock()
        next_button.is_visible.return_value = True
        next_button.is_enabled.return_value = True
        
        def mock_locator(selector):
            loc = MagicMock()
            if "التالي" in selector or "الخطوة التالية" in selector:
                loc.count.return_value = 1
                loc.first = next_button
                return loc
            if "أعد المحاولة" in selector:
                loc.count.return_value = 1
                loc.first = retry_button
                return loc
            loc.count.return_value = 0
            loc.last = editor
            loc.first = MagicMock()
            loc.first.is_visible.return_value = False
            return loc

        page.locator = Mock(side_effect=mock_locator)
        # Teacher dialog says "هذا صحيح" (already correct!)
        page.locator.return_value.inner_text.return_value = 'هذا صحيح، أحسنت!'
        solver.page = page

        solved = solver.solve_lecture_in_browser(511001030, "511001")
        self.assertTrue(solved)
        # Must advance with next button without clicking retry!
        next_button.click.assert_called()
        retry_button.click.assert_not_called()

    def test_qureo_lecture_talks_skips_dialogue_and_avoids_unbound_errors(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.answers = {
            "90001": {
                "90001030": ["description", 'console.log("Programming");'],
                "9000103012": ["code", 'console.log("Hello");'],
                "tests": {"90001030": ["description", 'console.log("Programming");']},
            }
        }
        solver.answer_file = "unused.json"
        solver._bank_lock = threading.Lock()
        solver._course_code = "javascript_ar"
        solver._req = Mock(return_value=SimpleNamespace(status=200))
        talks = [
            {"id": 9000103001, "type": "serif", "body": {"serif": "مرحبا"}},
            {"id": 9000103002, "type": "lecture", "body": {"serif": "شرح"}},
            {
                "id": 9000103005,
                "type": "choice_question",
                "value": {"choice_question": {"value": "1"}},
                "body": {"choices": [{"value": 1, "is_correct": True}]},
            },
            {
                "id": 9000103012,
                "type": "try",
                "value": {"try": {"answer": "console.log(0);"}},
                "body": {"codes": [{"default_code": "console.log(0);"}]},
            },
            {
                "id": 9000103017,
                "type": "try",
                "body": {"codes": [{"placeholders": [{"name": "fitbBlock1", "model_answer": 'console.log("Good morning");'}]}]},
            },
        ]

        cnt = solver._solve_lecture_talks(90001030, 90001, talks=talks)

        self.assertEqual(cnt, 3)
        put_paths = [c.args[1] for c in solver._req.call_args_list]
        self.assertNotIn("/api/study/students/lecture-talks/9000103001", put_paths)
        self.assertNotIn("/api/study/students/lecture-talks/9000103002", put_paths)
        self.assertIn("/api/study/students/lecture-talks/9000103012", put_paths)
        self.assertIn("/api/study/students/lecture-talks/9000103017", put_paths)

    def test_qureo_normalize_answer_code_and_save_key_skips_synthetic_aliases(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.answers = {
            "90021": {
                "9002102010": ["code", "let x = 1;"],
                "9002102012": ["code", "let y = 2;"],
            }
        }
        solver.answer_file = "unused.json"
        solver._bank_lock = threading.Lock()
        solver._save_answers = Mock()

        norm = solver._normalize_answer_item({"type": "description", "answer_code": "let number;"})
        self.assertEqual(norm["kind"], "code")
        self.assertEqual(norm["value"], "let number;")

        key = solver._stored_key("90021")
        key[90021099] = ("choice", 555)
        solver._save_key("90021", key)

        saved_keys = set(solver.answers["90021"].keys())
        self.assertIn("90021099", saved_keys)
        self.assertFalse(any("_step_" in k for k in saved_keys))
        self.assertNotIn("900210201", saved_keys)

    def test_qureo_solve_chapter_returns_none_when_test_fails(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.complete_chapter_lectures = Mock()
        solver.solve_test = Mock(return_value={"ok": False, "correct": 0, "reason": "لا توجد أسئلة"})

        with patch("qureo_solver.stop_requested", return_value=False):
            row = solver._solve_chapter({"id": 90001, "name": "مقدمة", "question_count": 6}, None, None)

        self.assertIsNone(row)

    def test_qureo_lecture_talks_skips_dialogue_snippet_and_extracts_try_code_and_lang(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.answers = {
            "90002": {
                "90002020": ["code", "TEST_SHOULD_NOT_LEAK"],
                "9000202003": ["code", "console.log(432+345);"],
                "9000202007": ["code", "if (10 > 5 && 3 < 7) {\n  console.log(100-50);\n}"],
                "tests": {"90002020": ["code", "TEST_SHOULD_NOT_LEAK"]},
            }
        }
        solver.answer_file = "unused.json"
        solver._bank_lock = threading.Lock()
        solver._course_code = "javascript_ar"
        submitted = []

        def fake_req(method, path, body=None):
            if method == "PUT":
                submitted.append((path, body))
            return SimpleNamespace(status=200)

        solver._req = fake_req
        solver.api_get_json = Mock(return_value=None)
        talks = [
            {"id": 9000202001, "type": "serif", "body": {"serif": "شرح"}},
            # شريحة شرح غير تفاعلية تعرض مثال كود في body.codes بدون model_answer ولا placeholders (نمط 9000202009)
            {"id": 9000202009, "type": "serif", "body": {"serif": "مثال:", "codes": [{"code": "console.log(2*3);"}]}},
            # فقرة من البنك بكود JS يحتوي على < و > و { } — يجب إرسال lang="javascript" وليس html/css
            {"id": 9000202007, "type": "try", "body": {"codes": [{}]}},
            # فقرة try تفاعلية كودها موجود في codes[0]["code"] فقط (تشغيل بدون تعديل)
            {"id": 9000202015, "type": "try", "body": {"codes": [{"code": "console.log(5*6);"}]}},
        ]

        cnt = solver._solve_lecture_talks(90002020, 90002, talks=talks)

        self.assertEqual(cnt, 2)
        paths = [p for p, _ in submitted]
        self.assertNotIn("/api/study/students/lecture-talks/9000202009", paths)
        by_path = {p: b for p, b in submitted}
        self.assertEqual(
            by_path["/api/study/students/lecture-talks/9000202007"]["value"]["try"]["lang"],
            "javascript",
        )
        self.assertEqual(
            by_path["/api/study/students/lecture-talks/9000202015"]["value"]["try"]["answer"],
            "console.log(5*6);",
        )

    def test_qureo_lecture_talks_handles_python_lang_and_choice_dict_format(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.answers = {
            "511011": {
                "talks": {
                    "51101101009": {
                        "kind": "code",
                        "value": 'age = 12\npeople = 2\nif age <= 12 and people >= 1:\n    print("Child fare")',
                    },
                    "51101101012": {"choice": "2"},
                    "51101101015": [
                        "partial",
                        [{"name": "fitbBlock1", "code": "age < 20:"}],
                    ],
                }
            }
        }
        solver.answer_file = "unused.json"
        solver._bank_lock = threading.Lock()
        solver._course_code = "python_ar"
        submitted = []
        solver._req = lambda method, path, body=None: (submitted.append((path, body)) or SimpleNamespace(status=200))
        solver.api_get_json = Mock(return_value=None)
        talks = [
            {"id": 51101101009, "type": "try", "body": {"codes": [{}]}},
            {
                "id": 51101101012,
                "type": "choice_question",
                "body": {"choices": [{"value": "1"}, {"value": "2"}]},
            },
            {
                "id": 51101101015,
                "type": "try",
                "body": {"codes": [{"placeholders": [{"name": "fitbBlock1"}]}]},
            },
        ]

        cnt = solver._solve_lecture_talks(511011010, 511011, talks=talks)

        self.assertEqual(cnt, 3)
        by_path = {p: b for p, b in submitted}
        self.assertEqual(
            by_path["/api/study/students/lecture-talks/51101101009"]["value"]["try"]["lang"],
            "python",
        )
        self.assertEqual(
            by_path["/api/study/students/lecture-talks/51101101012"]["value"]["choice_question"]["value"],
            "2",
        )
        self.assertEqual(
            by_path["/api/study/students/lecture-talks/51101101015"]["value"]["try_partial"]["lang"],
            "python",
        )

    def test_qureo_python_partial_bank_falls_back_to_full_code_and_step_order(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.answers = {
            "511001": {
                "talks": {
                    "51100105013": {
                        "kind": "partial",
                        "answers": [{"name": "fitbBlock1", "code": "#"}],
                        "code": '(  )\n#When executed, characters are print to the console\nprint("Hello")',
                    },
                    "5110010502": {
                        "kind": "code",
                        "value": 'print("Step Fallback Works")',
                    },
                }
            }
        }
        solver.answer_file = "unused.json"
        solver._bank_lock = threading.Lock()
        solver._course_code = "python_ar"
        submitted = []

        def fake_req(method, path, body=None):
            if method == "PUT":
                submitted.append((path, body))
                # محاكاة رفض try_partial على فقرة 51100105099 للتحقق من التحويل التلقائي إلى try بالكود الكامل
                if isinstance(body, dict) and "try_partial" in (body.get("value") or {}):
                    return SimpleNamespace(status=400)
            return SimpleNamespace(status=200)

        solver._req = fake_req
        solver.api_get_json = Mock(return_value=None)
        talks = [
            # 1) نمط 51100105013 بدون placeholders في API ولكن مخزن كـ partial في البنك
            {"id": 51100105013, "type": "try", "body": {"codes": [{}]}},
            # 2) فقرة بمعرف مختلف في Qureo وتُحل بالترتيب (5110010502)
            {"id": 51100105099, "type": "try", "body": {"codes": [{"placeholders": [{"name": "fitbBlock1"}]}]}},
        ]

        cnt = solver._solve_lecture_talks(511001050, 511001, talks=talks)

        self.assertEqual(cnt, 2)
        by_path = [(p, b) for p, b in submitted if isinstance(b, dict) and "try" in (b.get("value") or {})]
        self.assertEqual(
            by_path[0][1]["value"]["try"]["answer"],
            '#When executed, characters are print to the console\nprint("Hello")',
        )
        self.assertEqual(
            by_path[1][1]["value"]["try"]["answer"],
            'print("Step Fallback Works")',
        )

    def test_qureo_python_rejects_shifted_key_using_prompt_literals_and_retries_locked_wrong_talk(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.answers = {
            "511001": {
                "talks": {
                    # مفاتيح JS المنسوخة مزاحة +1 (نفس خلل لقطات الشاشة!)
                    "51100104013": {"kind": "code", "value": 'print("Good night")'},
                    "51100104021": {"kind": "code", "value": 'print("Let\'s do our best")'},
                    # مفاتيح lq_key المتسلسلة للدرس 4 صحيحة
                    "5110010401": {"kind": "choice", "value": 1, "text": "المحرر"},
                    "5110010402": {"kind": "code", "value": 'print("Good evening")'},
                    "5110010403": {"kind": "code", "value": 'print("Good night")'},
                    "5110010404": {"kind": "code", "value": "", "run_only": True},
                    "5110010405": {"kind": "code", "value": 'print("Let\'s do our best")'},
                }
            }
        }
        solver.answer_file = "unused.json"
        solver._bank_lock = threading.Lock()
        solver._course_code = "python_ar"
        reset_called = []
        submitted = {}
        locked_talks = {51100104013}

        def fake_req(method, path, body=None):
            if method == "DELETE" or "/retry" in str(path):
                reset_called.append((method, path))
                for tid in list(locked_talks):
                    if str(tid) in str(path):
                        locked_talks.discard(tid)
                return SimpleNamespace(status=200)
            if method == "PUT":
                tid_match = [tid for tid in (51100104013, 51100104021) if str(tid) in str(path)]
                if tid_match and tid_match[0] in locked_talks:
                    return SimpleNamespace(status=409)
                submitted[path] = body
                return SimpleNamespace(status=200)
            return SimpleNamespace(status=200)

        solver._req = fake_req
        solver.api_get_json = Mock(return_value=None)
        talks = [
            {
                "id": 51100104004,
                "type": "choice_question",
                "body": {"choices": [{"value": 1}]},
            },
            {
                "id": 51100104013,
                "type": "try",
                "value": {"try": {"lang": "python", "answer": 'print("Good night")'}},
                "body": {"question": {"text": 'أدخل البرنامج نفسه كما يلي: print("Good evening")'}},
            },
            {
                "id": 51100104021,
                "type": "try",
                "value": {"try": {"lang": "python", "answer": 'print("Let\'s do our best")'}},
                "body": {"question": {"text": '(1) اطبع "Good night" في وحدة التحكم'}},
            },
        ]

        cnt = solver._solve_lecture_talks(511001040, 511001, talks=talks)

        self.assertEqual(cnt, 3)
        self.assertTrue(any("51100104013" in p for _, p in reset_called))
        self.assertEqual(
            submitted["/api/study/students/lecture-talks/51100104013"]["value"]["try"]["answer"],
            'print("Good evening")',
        )
        self.assertEqual(
            submitted["/api/study/students/lecture-talks/51100104021"]["value"]["try"]["answer"],
            'print("Good night")',
        )

    def test_qureo_lecture_browser_clicks_retry_when_editor_has_wrong_code_despite_intro_text(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.answers = {"511001": {"5110010401": ["code", 'print("Good evening")']}}
        solver.answer_file = "unused.json"

        editor = MagicMock()
        retry_button = MagicMock()
        retry_button.count.return_value = 1
        retry_button.is_visible.return_value = True
        next_button = MagicMock()
        next_button.is_visible.return_value = True
        next_button.is_enabled.return_value = True
        run_btn = MagicMock()
        run_btn.is_visible.return_value = True
        run_btn.is_disabled.return_value = True

        def mock_locator(selector):
            loc = MagicMock()
            if "التالي" in selector or "الخطوة التالية" in selector:
                loc.count.return_value = 1
                loc.first = next_button
                return loc
            if "أعد المحاولة" in selector:
                loc.count.return_value = 1
                loc.first = retry_button
                return loc
            loc.count.return_value = 0
            loc.last = editor
            loc.first = MagicMock()
            loc.first.is_visible.return_value = False
            loc.inner_text.return_value = 'أحسنت! تمكنت من كتابة الأحرف. print("Good evening")'
            return loc

        page = MagicMock()
        page.locator = Mock(side_effect=mock_locator)
        page.get_by_text.return_value.count.return_value = 1
        page.get_by_text.return_value.nth.return_value = run_btn

        def fake_eval(script, *args):
            if "getValue" in script:
                return 'print("Good night")'
            return None

        page.evaluate = Mock(side_effect=fake_eval)
        solver.page = page

        solved = solver.solve_lecture_in_browser(511001040, "511001")
        self.assertTrue(solved)
        retry_button.click.assert_called()
        editor.fill.assert_called_with('print("Good evening")')

    def test_qureo_python_chapter12_multi_placeholder_and_snippet_no_false_reject(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.answers = {
            "511012": {
                "5110120401": {"kind": "code", "value": "", "run_only": True},
                "5110120402": {"kind": "code", "value": "import random\nprint(random.random())"},
                "5110120403": {
                    "kind": "code",
                    "value": "import random\nrandom.random() >= 0.5:",
                },
            }
        }
        solver.answer_file = "unused.json"
        solver._course_code = "python"
        solver.page = None
        submitted = {}

        def fake_req(method, path, data=None, retry=True):
            if method == "PUT":
                submitted[path] = data
            return SimpleNamespace(status=200, text="{}")

        solver._req = Mock(side_effect=fake_req)
        solver.api_get_json = Mock(return_value={})
        talks = [
            {"id": 51101204007, "type": "try", "body": {"serif": "انقر على تشغيل الكود دون تعديل البرنامج", "codes": [{"preset_code": "import random\nprint(1)"}]}},
            {"id": 51101204011, "type": "try", "body": {"serif": "استدع random.random", "codes": [{}]}},
            {
                "id": 51101204020,
                "type": "try",
                "body": {
                    "serif": 'if random.random() >= 0.5: print("A bright day") else: print("Take it slow and do your best")',
                    "codes": [{"placeholders": [{"name": "fitbBlock1"}, {"name": "fitbBlock2"}]}],
                },
            },
        ]

        cnt = solver._solve_lecture_talks(511012040, 511012, talks=talks)
        self.assertEqual(cnt, 3)
        self.assertEqual(
            submitted["/api/study/students/lecture-talks/51101204020"]["value"]["try_partial"]["answers"],
            [
                {"name": "fitbBlock1", "code": "import random"},
                {"name": "fitbBlock2", "code": "random.random() >= 0.5:"},
            ],
        )

    def test_qureo_solve_course_stops_locked_cascade_instead_of_looping_all_chapters(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.current_course = "Python"
        solver.max_chapters = None
        solver._bank_lock = threading.Lock()
        solver.resolve_section_id = Mock(return_value=42)
        chapters = [
            {"id": 511012, "name": "الدالة (1)", "seq": 12, "question_count": 6},
            {"id": 511013, "name": "الدالة (2)", "seq": 13, "question_count": 5},
            {"id": 511014, "name": "مراجعة الفهم", "seq": 14, "question_count": 8},
            {"id": 511015, "name": "المصفوفة (1)", "seq": 15, "question_count": 5},
        ]
        progress_rows = [{"chapter_id": c["id"], "best_correct_count": 0, "lecture_count": 3, "completed_lecture_count": 0} for c in chapters]
        solver.api_get_json = Mock(side_effect=[{"chapters": chapters}, progress_rows, progress_rows])

        def fake_solve_chapter(ch, *a):
            if ch["id"] >= 511013:
                solver._last_chapter_locked = True
            return None

        solver._solve_chapter = Mock(side_effect=fake_solve_chapter)
        with patch.object(qureo_solver, "emit_progress"):
            with self.assertRaisesRegex(RuntimeError, "الدالة \\(1\\)"):
                solver.solve_course()

        # Chapter 12 tries 1 + 2 retries = 3 calls; 511013 + 511014 detect lock once each (no retries); 511015 is skipped!
        called_ids = [call.args[0]["id"] for call in solver._solve_chapter.call_args_list]
        self.assertEqual(called_ids, [511012, 511012, 511012, 511013, 511014])

    def test_qureo_python_scores_numbers_and_identifiers_even_when_shifted_and_skips_display_description(self):
        solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
        solver.answers = {
            "511006": {
                "5110060401": {"kind": "code", "value": "", "code": ""},
                "5110060402": {
                    "kind": "partial",
                    "answers": [{"name": "fitbBlock1", "code": "height > 132"}],
                    "code": 'height = 91\nif height > 132:\n    print("Available")\nelse:\n    print("Unavailable")',
                },
                "5110060403": {
                    "kind": "partial",
                    "answers": [{"name": "fitbBlock1", "code": "height < 90"}],
                    "code": 'height = 91\nif height < 90:\n    print("Unavailable")\nelse:\n    print("Available")',
                },
            }
        }
        solver.answer_file = "unused.json"
        solver._course_code = "python"
        solver.page = None
        submitted = {}

        def fake_req(method, path, data=None, retry=True):
            if method == "PUT":
                submitted[path] = data
            return SimpleNamespace(status=200, text="{}")

        solver._req = Mock(side_effect=fake_req)
        solver.api_get_json = Mock(return_value={})
        talks = [
            # شريحة عرض فقط لا ينبغي أن تزيح العداد ولا أن تفشل عند رفض description
            {"id": 51100604001, "type": "description", "body": {"default_code": "demo = 1", "codes": [{"code": "demo = 1"}]}},
            # Qureo وضع سؤال height < 90 هنا بالخطأ في مكان خطوة 1 رغم أنه مخزن في 03
            {
                "id": 51100604027,
                "type": "try",
                "body": {
                    "serif": "إذا كانت قيمة المتغير height أقل من 90 فاطبع Unavailable",
                    "codes": [{"placeholders": [{"name": "fitbBlock1"}]}],
                },
            },
            {
                "id": 51100604020,
                "type": "try",
                "body": {
                    "serif": "إذا كانت قيمة المتغير height أكبر من 132 فاطبع Available",
                    "codes": [{"placeholders": [{"name": "fitbBlock1"}]}],
                },
            },
        ]

        cnt = solver._solve_lecture_talks(511006040, 511006, talks=talks)
        self.assertGreaterEqual(cnt, 2)
        self.assertEqual(
            submitted["/api/study/students/lecture-talks/51100604027"]["value"]["try_partial"]["answers"],
            [{"name": "fitbBlock1", "code": "height < 90"}],
        )
        self.assertEqual(
            submitted["/api/study/students/lecture-talks/51100604020"]["value"]["try_partial"]["answers"],
            [{"name": "fitbBlock1", "code": "height > 132"}],
        )

if __name__ == "__main__":
    unittest.main()
