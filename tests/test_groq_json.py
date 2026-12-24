import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
from groq import BadRequestError

import utils


class GroqJsonTests(unittest.TestCase):
    def test_request_sets_completion_token_limit(self):
        client = Mock()
        client.chat.completions.create.return_value = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content='{"question_evaluations": []}')
                )
            ]
        )
        with patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}), patch(
            "utils.Groq", return_value=client
        ):
            result = utils.groq_json(
                "system", "user", max_completion_tokens=8192
            )

        self.assertEqual(result, {"question_evaluations": []})
        self.assertEqual(
            client.chat.completions.create.call_args.kwargs["max_completion_tokens"],
            8192,
        )

    def test_request_reads_groq_key_from_streamlit_secrets(self):
        client = Mock()
        client.chat.completions.create.return_value = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content='{"question_evaluations": []}')
                )
            ]
        )
        with patch.object(
            utils.st, "secrets", {"GROQ_API_KEY": "streamlit-secret"}
        ), patch.dict(os.environ, {"GROQ_API_KEY": ""}), patch(
            "utils.Groq", return_value=client
        ) as groq_client:
            utils.groq_json("system", "user")

        groq_client.assert_called_once_with(api_key="streamlit-secret")

    def test_json_validation_error_is_safe_and_actionable(self):
        request = httpx.Request("POST", "https://api.groq.com")
        response = httpx.Response(400, request=request)
        error = BadRequestError(
            "Failed to generate JSON",
            response=response,
            body={
                "error": {
                    "code": "json_validate_failed",
                    "failed_generation": "private answer text",
                }
            },
        )
        client = Mock()
        client.chat.completions.create.side_effect = error

        with patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}), patch(
            "utils.Groq", return_value=client
        ):
            with self.assertRaises(RuntimeError) as raised:
                utils.groq_json("system", "user")

        self.assertIn("answers are saved", str(raised.exception))
        self.assertNotIn("private answer text", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
