import os
import unittest
from unittest.mock import patch

os.environ["QUIZORA_TEST_MODE"] = "1"

from backend import server
from backend.account_auth import hash_password, verify_password


class PhoneAuthTests(unittest.TestCase):
    def test_password_hash_is_salted_and_verified(self):
        encoded = hash_password("1234-abcd")

        self.assertTrue(encoded.startswith("pbkdf2_sha256$"))
        self.assertTrue(verify_password("1234-abcd", encoded))
        self.assertFalse(verify_password("wrong-password", encoded))

    def test_phone_session_is_restored_from_existing_cookie(self):
        handler_type = server.make_handler()
        handler = object.__new__(handler_type)
        handler.headers = {}
        handler._cookie = lambda name: "tok_existing_phone" if name == "quizora_session" else None

        users = {
            "474794017": {
                "id": "usr_phone",
                "name": "HOSSAM",
                "phone": "474794017",
                "token": "tok_existing_phone",
            }
        }
        with patch.object(server, "_load_auth_users", return_value=users):
            user = handler._phone_session_user()

        self.assertIsNotNone(user)
        self.assertEqual(user["phone"], "474794017")
        self.assertEqual(user["full_name"], "HOSSAM")

    def test_phone_session_is_restored_from_backup_cookie(self):
        handler_type = server.make_handler()
        handler = object.__new__(handler_type)

        def cookie(name):
            if name == "quizora_session":
                return None
            if name == "quizora_user_backup":
                return "%7B%22phone%22%3A%22474794017%22%2C%22name%22%3A%22HOSSAM%22%7D"
            return None

        handler.headers = {}
        handler._cookie = cookie
        users = {
            "474794017": {
                "id": "usr_phone",
                "name": "HOSSAM",
                "phone": "474794017",
                "token": "tok_existing_phone",
            }
        }
        with patch.object(server, "_load_auth_users", return_value=users):
            user = handler._phone_session_user()

        self.assertIsNotNone(user)
        self.assertEqual(user["phone"], "474794017")

    def test_banned_phone_session_is_rejected(self):
        handler_type = server.make_handler()
        handler = object.__new__(handler_type)
        handler.headers = {}
        handler._cookie = lambda name: "tok_banned" if name == "quizora_session" else None

        users = {
            "01000000000": {
                "id": "usr_banned",
                "name": "محظور",
                "phone": "01000000000",
                "token": "tok_banned",
                "banned": True,
            }
        }
        with patch.object(server, "_load_auth_users", return_value=users):
            user = handler._phone_session_user()

        self.assertIsNone(user)


if __name__ == "__main__":
    unittest.main()
