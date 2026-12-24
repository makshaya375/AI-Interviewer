import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import auth


EMAIL_SETTINGS = {
    "host": "smtp.example.com",
    "port": 587,
    "username": "sender@example.com",
    "password": "test-smtp-password",
    "sender": "sender@example.com",
    "use_tls": True,
}


class PasswordResetTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_patch = patch.object(
            auth,
            "AUTH_DB_PATH",
            Path(self.temp_dir.name) / "accounts.db",
        )
        self.database_patch.start()
        auth.initialize_auth_db()
        auth.create_account("candidate@example.com", "original-password-123")

    def tearDown(self):
        self.database_patch.stop()
        self.temp_dir.cleanup()

    def test_email_code_changes_password_and_can_only_be_used_once(self):
        with patch("auth._send_password_reset_code") as send_email:
            auth.request_password_reset(
                "candidate@example.com",
                EMAIL_SETTINGS,
            )
            code = send_email.call_args.args[1]

        self.assertTrue(
            auth.reset_password(
                "candidate@example.com",
                code,
                "replacement-password-456",
            )
        )
        self.assertTrue(
            auth.authenticate("candidate@example.com", "replacement-password-456")
        )
        self.assertFalse(
            auth.reset_password(
                "candidate@example.com",
                code,
                "another-replacement-789",
            )
        )

    def test_invalid_code_does_not_prevent_a_valid_code(self):
        with patch("auth._send_password_reset_code") as send_email:
            auth.request_password_reset(
                "candidate@example.com",
                EMAIL_SETTINGS,
            )
            code = send_email.call_args.args[1]

        wrong_code = "000000" if code != "000000" else "000001"
        self.assertFalse(
            auth.reset_password(
                "candidate@example.com",
                wrong_code,
                "replacement-password-456",
            )
        )
        self.assertTrue(
            auth.reset_password(
                "candidate@example.com",
                code,
                "replacement-password-456",
            )
        )

    def test_reset_code_expires_after_ten_minutes(self):
        with patch("auth.time.time", return_value=100.0), patch(
            "auth._send_password_reset_code"
        ) as send_email:
            auth.request_password_reset(
                "candidate@example.com",
                EMAIL_SETTINGS,
            )
            code = send_email.call_args.args[1]

        with patch("auth.time.time", return_value=700.0):
            self.assertFalse(
                auth.reset_password(
                    "candidate@example.com",
                    code,
                    "replacement-password-456",
                )
            )
        self.assertTrue(
            auth.authenticate("candidate@example.com", "original-password-123")
        )

    def test_unknown_email_does_not_send_a_reset_code(self):
        with patch("auth._send_password_reset_code") as send_email:
            auth.request_password_reset(
                "unknown@example.com",
                EMAIL_SETTINGS,
            )

        send_email.assert_not_called()

    def test_reset_request_is_throttled_for_one_minute(self):
        with patch("auth.time.time", side_effect=[100.0, 120.0]), patch(
            "auth._send_password_reset_code"
        ) as send_email:
            auth.request_password_reset(
                "candidate@example.com",
                EMAIL_SETTINGS,
            )
            auth.request_password_reset(
                "candidate@example.com",
                EMAIL_SETTINGS,
            )

        send_email.assert_called_once()


if __name__ == "__main__":
    unittest.main()
