import unittest
from unittest.mock import patch

import avatar
from interview import parse_video_qa_history


class FakeResponse:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self.payload = payload or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise avatar.requests.HTTPError(response=self)

    def json(self):
        return self.payload


class AvatarLifecycleTests(unittest.TestCase):
    def setUp(self):
        avatar.get_live_slot.clear()

    def tearDown(self):
        avatar.get_live_slot.clear()

    def test_live_slot_is_shared_and_expires_after_lease(self):
        with patch("avatar.time.time", side_effect=[100.0, 110.0, 250.0]):
            self.assertTrue(avatar.claim_live_slot("first"))
            self.assertFalse(avatar.claim_live_slot("second"))
            self.assertTrue(avatar.claim_live_slot("second"))

        self.assertEqual(avatar.get_live_slot()["owner"], "second")

    def test_interview_expires_at_600_seconds(self):
        with patch("avatar.time.time", return_value=699.0):
            self.assertFalse(avatar.has_interview_expired(100.0))
        with patch("avatar.time.time", return_value=700.0):
            self.assertTrue(avatar.has_interview_expired(100.0))
        self.assertFalse(avatar.has_interview_expired(None))

    def test_http_402_and_429_start_failures_return_cleanly(self):
        questions = [{"question_text": "Describe your approach."}]
        with patch("avatar.requests.get", return_value=FakeResponse(402)):
            self.assertEqual(
                avatar.create_video_agent("key", "Candidate", "Role", {}, questions),
                (None, "quota"),
            )

        with patch(
            "avatar.requests.get",
            side_effect=[
                FakeResponse(200, {"data": []}),
                FakeResponse(
                    200,
                    {
                        "data": [
                            {
                                "id": "avatar-id",
                                "model": "genesis-3",
                                "status": "available",
                            }
                        ]
                    },
                ),
                FakeResponse(200, {"data": []}),
            ],
        ), patch("avatar.requests.post", return_value=FakeResponse(429)):
            self.assertEqual(
                avatar.create_video_agent("key", "Candidate", "Role", {}, questions),
                (None, "unavailable"),
            )

    def test_active_provider_call_returns_busy_before_agent_creation(self):
        questions = [{"question_text": "Describe your approach."}]
        with patch(
            "avatar.requests.get",
            return_value=FakeResponse(
                200,
                {"data": [{"status": {"type": "ongoing"}}]},
            ),
        ), patch("avatar.requests.post") as create_agent:
            result = avatar.create_video_agent(
                "key", "Candidate", "Role", {}, questions
            )

        self.assertEqual(result, (None, "busy"))
        create_agent.assert_not_called()

    def test_rate_limited_agent_creation_checks_for_an_active_call(self):
        questions = [{"question_text": "Describe your approach."}]
        with patch(
            "avatar.requests.get",
            side_effect=[
                FakeResponse(200, {"data": []}),
                FakeResponse(
                    200,
                    {
                        "data": [
                            {
                                "id": "avatar-id",
                                "model": "genesis-3",
                                "status": "available",
                            }
                        ]
                    },
                ),
                FakeResponse(
                    200,
                    {"data": [{"status": {"type": "ongoing"}}]},
                ),
            ],
        ), patch("avatar.requests.post", return_value=FakeResponse(429)):
            result = avatar.create_video_agent(
                "key", "Candidate", "Role", {}, questions
            )

        self.assertEqual(result, (None, "busy"))

    def test_video_agent_is_created_when_no_provider_call_is_active(self):
        questions = [
            {"question_text": "Describe your approach."},
            {"question_text": "How would you improve the solution?"},
        ]
        with patch(
            "avatar.requests.get",
            side_effect=[
                FakeResponse(200, {"data": []}),
                FakeResponse(
                    200,
                    {
                        "data": [
                            {
                                "id": "avatar-id",
                                "model": "genesis-3",
                                "status": "available",
                            }
                        ]
                    },
                ),
            ],
        ), patch(
            "avatar.requests.post",
            return_value=FakeResponse(200, {"id": "agent-id"}),
        ) as create_agent:
            result = avatar.create_video_agent(
                "key", "Candidate", "Role", {}, questions
            )

        self.assertEqual(
            result,
            (
                {"agent_id": "agent-id", "url": "https://bey.chat/agent-id"},
                None,
            ),
        )
        self.assertEqual(
            create_agent.call_args.args[0],
            "https://api.bey.dev/v1/agents",
        )
        self.assertIn(
            "Let's continue with the text interview.",
            create_agent.call_args.kwargs["json"]["system_prompt"],
        )
        self.assertIn(
            "Question 1: Describe your approach.",
            create_agent.call_args.kwargs["json"]["system_prompt"],
        )
        prompt = create_agent.call_args.kwargs["json"]["system_prompt"]
        self.assertEqual(
            create_agent.call_args.kwargs["json"]["greeting"],
            "Hello Candidate, nice to meet you. Let's continue with the interview on Role.",
        )
        self.assertIn(
            "The configured opening greeting is already spoken once",
            prompt,
        )
        self.assertIn(
            "After any first brief candidate reply, immediately ask Question 1",
            prompt,
        )
        self.assertIn("Do not start a new planned question at or after 2:15", prompt)
        self.assertIn(
            "Right before you end or wrap up the live video call for any reason",
            prompt,
        )
        self.assertLess(
            prompt.index("Question 1: Describe your approach."),
            prompt.index("Question 2: How would you improve the solution?"),
        )

    def test_failed_live_start_releases_slot_and_reports_unavailable(self):
        state = {
            "avatar_fallback": False,
            "video_wrapup_sent": True,
            "user_ended_video_manually": True,
        }
        with patch.object(avatar.st, "session_state", state), patch(
            "avatar.claim_live_slot", return_value=True
        ), patch("avatar.create_video_agent", return_value=(None, "unavailable")), patch(
            "avatar.release_live_slot"
        ) as release:
            session, reason = avatar.begin_interview_avatar(
                "key",
                "Candidate",
                "Role",
                {},
                [{"question_text": "Describe your approach."}],
            )

        self.assertIsNone(session)
        self.assertEqual(reason, "unavailable")
        self.assertFalse(state["video_wrapup_sent"])
        self.assertFalse(state["user_ended_video_manually"])
        release.assert_called_once_with(state["visitor_id"])

    def test_busy_slot_returns_busy_without_creating_an_agent(self):
        state = {}
        with patch.object(avatar.st, "session_state", state), patch(
            "avatar.claim_live_slot", return_value=False
        ), patch("avatar.create_video_agent") as create_agent:
            session, reason = avatar.begin_interview_avatar(
                "key", "Candidate", "Role", {}, [{"question_text": "Question."}]
            )

        self.assertIsNone(session)
        self.assertEqual(reason, "busy")
        create_agent.assert_not_called()

    def test_avatar_deadline_releases_slot_and_resumes_without_losing_answers(self):
        state = {
            "visitor_id": "visitor",
            "avatar_start": 100.0,
            "interview_start": 50.0,
            "avatar_fallback": False,
            "video_url": "https://bey.chat/session",
            "mode": "Video Interview",
            "question_index": 3,
            "last_video_question_idx": 2,
            "answers": [{"answer": "saved before live mode"}],
        }
        slot = avatar.get_live_slot()
        slot["owner"] = "visitor"
        slot["expires_at"] = 400.0

        with patch.object(avatar.st, "session_state", state), patch(
            "avatar.time.time", return_value=250.0
        ):
            self.assertTrue(avatar.check_avatar_timer_and_release())

        self.assertIsNone(state["avatar_start"])
        self.assertEqual(state["interview_start"], 50.0)
        self.assertEqual(state["video_url"], "")
        self.assertTrue(state["avatar_fallback"])
        self.assertEqual(state["mode"], "Text Interview")
        self.assertEqual(state["question_index"], 2)
        self.assertEqual(state["answers"], [{"answer": "saved before live mode"}])
        self.assertTrue(state["video_resume_pending"])
        self.assertIsNone(slot["owner"])

    def test_text_resume_uses_next_question_after_answered_video_question(self):
        questions = [
            {"question_id": "Q1", "question_text": "First?"},
            {"question_id": "Q2", "question_text": "Second?"},
            {"question_id": "Q3", "question_text": "Third?"},
        ]
        state = {
            "questions": questions,
            "video_qa_history": [
                {
                    "question_number": 1,
                    "question": "First?",
                    "answer": "Answer one.",
                    "source": "video",
                },
                {
                    "question_number": 2,
                    "question": "Second?",
                    "answer": "Answer two.",
                    "source": "video",
                },
            ],
            "interview_start": 50.0,
        }

        with patch.object(avatar.st, "session_state", state):
            avatar.switch_to_text_fallback(resumed_from_video=True)

        self.assertEqual(state["question_index"], 2)
        self.assertEqual(state["video_resume_question_index"], 2)
        self.assertEqual(state["interview_start"], 50.0)

    def test_grouped_video_turns_resume_at_the_next_unique_question(self):
        questions = [
            {"question_id": f"Q{number}", "question_text": f"Planned {number}?"}
            for number in range(1, 9)
        ]
        transcript = (
            "Interviewer: Tell me about the Smart Event Registration Mailer?\n"
            "Candidate: I built an email reminder tool.\n"
            "Interviewer: How would you redesign the campus helpdesk UI?\n"
            "Candidate: Sorry?\n"
            "Interviewer: How would you redesign the campus helpdesk interface?\n"
            "Candidate: I don't know."
        )
        history = parse_video_qa_history(transcript, questions)
        state = {
            "questions": questions,
            "video_qa_history": history,
            "interview_start": 50.0,
        }

        with patch.object(avatar.st, "session_state", state):
            avatar.switch_to_text_fallback(resumed_from_video=True)

        self.assertEqual(len(history), 2)
        self.assertEqual(state["question_index"], 2)
        self.assertEqual(state["interview_start"], 50.0)

    def test_text_resume_repeats_the_unanswered_video_question(self):
        state = {
            "questions": [
                {"question_id": "Q1", "question_text": "First?"},
                {"question_id": "Q2", "question_text": "Second?"},
                {"question_id": "Q3", "question_text": "Third?"},
            ],
            "video_qa_history": [
                {
                    "question_number": 1,
                    "question": "First?",
                    "answer": "Answer one.",
                    "source": "video",
                },
                {
                    "question_number": 2,
                    "question": "Second, exactly as asked?",
                    "answer": "",
                    "source": "video",
                },
            ],
            "interview_start": 50.0,
        }

        with patch.object(avatar.st, "session_state", state):
            avatar.switch_to_text_fallback(resumed_from_video=True)

        self.assertEqual(state["question_index"], 1)
        self.assertEqual(state["video_resume_question_index"], 1)
        self.assertEqual(state["interview_start"], 50.0)

    def test_ongoing_video_transcript_is_available_for_question_tracking(self):
        with patch(
            "avatar.requests.get",
            side_effect=[
                FakeResponse(
                    200,
                    {
                        "data": [
                            {
                                "id": "conversation-id",
                                "agent_id": "agent-id",
                                "status": {"type": "ongoing"},
                            }
                        ]
                    },
                ),
                FakeResponse(
                    200,
                    [
                        {"sender": "agent", "message": "Tell me about your project?"},
                        {"sender": "user", "message": "I built a dashboard."},
                    ],
                ),
            ],
        ):
            result = avatar.get_video_transcript("key", "agent-id")

        self.assertEqual(result["status"], "ongoing")
        self.assertEqual(result["conversation_id"], "conversation-id")
        self.assertIn("Interviewer: Tell me about your project?", result["transcript"])
        self.assertIn("Candidate: I built a dashboard.", result["transcript"])

    def test_video_wrapup_context_is_sent_once_to_the_live_conversation(self):
        state = {"video_wrapup_sent": False}
        with patch.object(avatar.st, "session_state", state), patch(
            "avatar.requests.post",
            return_value=FakeResponse(202),
        ) as send_context:
            self.assertTrue(
                avatar.send_video_wrapup_once("key", "conversation-id")
            )
            self.assertFalse(
                avatar.send_video_wrapup_once("key", "conversation-id")
            )

        send_context.assert_called_once()
        self.assertEqual(
            send_context.call_args.args[0],
            "https://api.bey.dev/v1/conversations/conversation-id/context",
        )
        self.assertEqual(
            send_context.call_args.kwargs["json"]["respond"],
            True,
        )
        self.assertIn(
            "Let's continue with the text interview.",
            send_context.call_args.kwargs["json"]["text"],
        )

    def test_video_wrapup_context_failure_is_reported_and_not_retried(self):
        state = {"video_wrapup_sent": False}
        with patch.object(avatar.st, "session_state", state), patch(
            "avatar.requests.post",
            return_value=FakeResponse(402),
        ) as send_context:
            with self.assertRaisesRegex(RuntimeError, "system instructions"):
                avatar.send_video_wrapup_once("key", "conversation-id")
            self.assertFalse(
                avatar.send_video_wrapup_once("key", "conversation-id")
            )

        send_context.assert_called_once()


if __name__ == "__main__":
    unittest.main()
