import unittest
from unittest.mock import patch

from interview import (
    CATEGORIES,
    TOTAL_QUESTIONS,
    combined_interview_transcript,
    evaluate_interview,
    find_last_video_question,
    generate_questions,
    is_candidate_backchannel,
    is_filler_turn,
    normalize_evaluation,
    parse_video_qa_history,
)


class VideoContinuationTests(unittest.TestCase):
    def setUp(self):
        self.questions = [
            {"question_id": "Q1", "question_text": "Tell me about your experience."},
            {
                "question_id": "Q2",
                "question_text": "How did you solve a difficult project problem?",
            },
            {
                "question_id": "Q3",
                "question_text": "What would you improve about your project?",
            },
        ]

    def test_last_video_question_returns_its_sequential_number(self):
        transcript = (
            "Interviewer: Tell me about your experience?\n"
            "Candidate: I worked on a reporting project.\n"
            "Interviewer: How did you solve a difficult project problem?"
        )

        question, index = find_last_video_question(transcript, self.questions)

        self.assertEqual(question, "How did you solve a difficult project problem?")
        self.assertEqual(index, 1)

    def test_first_real_video_question_is_always_numbered_one(self):
        transcript = (
            "Interviewer: Could you explain how you solved that project problem?"
        )

        _, index = find_last_video_question(transcript, self.questions)

        self.assertEqual(index, 0)
        self.assertEqual(
            self.questions[0]["question_text"],
            "Could you explain how you solved that project problem?",
        )

    def test_greeting_and_readiness_confirmation_are_not_question_one(self):
        transcript = (
            "Interviewer: Hello, can we start the interview?\n"
            "Candidate: Yes, I'm ready.\n"
            "Interviewer: Question 1: Tell me about your experience?\n"
            "Candidate: I worked on a reporting project.\n"
            "Interviewer: Question 2: How did you solve a difficult project problem?\n"
            "Candidate: I broke the work into smaller tasks."
        )

        history = parse_video_qa_history(transcript, self.questions)

        self.assertEqual(
            history,
            [
                {
                    "question_number": 1,
                    "question": "Tell me about your experience?",
                    "answer": "I worked on a reporting project.",
                    "source": "video",
                },
                {
                    "question_number": 2,
                    "question": "How did you solve a difficult project problem?",
                    "answer": "I broke the work into smaller tasks.",
                    "source": "video",
                },
            ],
        )

    def test_video_questions_use_capture_order_instead_of_plan_similarity(self):
        questions = [
            {"question_id": f"Q{number}", "question_text": f"Planned question {number}?"}
            for number in range(1, TOTAL_QUESTIONS + 1)
        ]
        questions[7]["question_text"] = "Which database powered Project Two?"
        transcript = (
            "Interviewer: Hello, can we start the interview?\n"
            "Candidate: Yes, let's continue.\n"
            "Interviewer: Which database powered Project One?\n"
            "Candidate: I used PostgreSQL.\n"
            "Interviewer: Let's continue with the text interview.\n"
            "Interviewer: Move to next question.\n"
            "Interviewer: Which database powered Project Two?\n"
            "Candidate: Move to next question."
        )

        history = parse_video_qa_history(transcript, questions)

        self.assertEqual(
            [item["question_number"] for item in history],
            [1, 2],
        )
        self.assertEqual(history[0]["answer"], "I used PostgreSQL.")
        self.assertEqual(history[1]["answer"], "")
        self.assertEqual(
            [item["question_text"] for item in questions[:2]],
            [
                "Which database powered Project One?",
                "Which database powered Project Two?",
            ],
        )
        self.assertEqual(
            questions[7]["question_text"],
            "Which database powered Project Two?",
        )
        self.assertTrue(is_filler_turn("Move to next question."))
        self.assertTrue(is_filler_turn("Let's continue with the text interview."))
        self.assertFalse(is_filler_turn("I didn't understand."))

    def test_backchannels_do_not_close_a_question_or_become_answers(self):
        for turn in (
            "Uh-huh",
            "Mm-hmm",
            "Yeah",
            "Okay",
            "And",
            "So",
            "Um",
            "Uh",
        ):
            self.assertTrue(is_candidate_backchannel(turn), turn)
        self.assertFalse(is_candidate_backchannel("I don't know"))
        self.assertFalse(is_candidate_backchannel("Sorry, I don't know"))
        self.assertFalse(is_candidate_backchannel("I use Streamlit for deployment."))

    def test_topic_rephrases_and_backchannels_form_one_video_question(self):
        questions = [
            {"question_id": f"Q{number}", "question_text": f"Planned {number}?"}
            for number in range(1, TOTAL_QUESTIONS + 1)
        ]
        transcript = (
            "Interviewer: Can you walk me through the Smart Event Registration "
            "Mailer project, focusing on how you used Streamlit and Groq API to "
            "automate email drafts?\n"
            "Candidate: Uh-huh.\n"
            "Interviewer: Would you like to tell me about how you used Streamlit\n"
            "Candidate: And\n"
            "Interviewer: Would you like to explain how you used Streamlit and "
            "the Groq API for your mailer project?\n"
            "Candidate: I use Streamlight for deploy my project and API to store "
            "my CSV file.\n"
            "Interviewer: Could you tell me about the UI design and ECE features "
            "of the campus helpdesk page?\n"
            "Candidate: Sorry. I don't know."
        )

        history = parse_video_qa_history(transcript, questions)

        self.assertEqual(
            [item["question_number"] for item in history],
            [1, 2],
        )
        self.assertEqual(
            history[0]["answer"],
            "I use Streamlight for deploy my project and API to store my CSV file.",
        )
        self.assertEqual(history[1]["answer"], "Sorry. I don't know.")
        self.assertEqual(questions[1]["question_text"], history[1]["question"])

    def test_shared_project_terms_do_not_merge_distinct_answered_questions(self):
        questions = [
            {"question_id": f"Q{number}", "question_text": f"Planned {number}?"}
            for number in range(1, TOTAL_QUESTIONS + 1)
        ]
        transcript = (
            "Interviewer: How did you use Streamlit and Groq API to automate "
            "email drafts?\n"
            "Candidate: I used both to generate email drafts.\n"
            "Interviewer: How did you test Streamlit and Groq API for failures?\n"
            "Candidate: I tested each integration with invalid inputs."
        )

        history = parse_video_qa_history(transcript, questions)

        self.assertEqual(
            [item["question_number"] for item in history],
            [1, 2],
        )
        self.assertEqual(history[0]["answer"], "I used both to generate email drafts.")
        self.assertEqual(
            history[1]["question"],
            "How did you test Streamlit and Groq API for failures?",
        )

    def test_repeated_video_question_merges_clarification_and_real_answer(self):
        questions = [
            {"question_id": f"Q{number}", "question_text": f"Planned {number}?"}
            for number in range(1, TOTAL_QUESTIONS + 1)
        ]
        transcript = (
            "Interviewer: Tell me about the Smart Event Registration Mailer?\n"
            "Candidate: I built it to send event reminders.\n"
            "Interviewer: How would you redesign the campus helpdesk page UI?\n"
            "Candidate: Sorry?\n"
            "Interviewer: How would you redesign the campus helpdesk page interface?\n"
            "Candidate: I don't know."
        )

        history = parse_video_qa_history(transcript, questions)

        self.assertEqual(len(history), 2)
        self.assertEqual(
            [item["question_number"] for item in history],
            [1, 2],
        )
        self.assertEqual(
            history[1]["question"],
            "How would you redesign the campus helpdesk page UI?",
        )
        self.assertEqual(history[1]["answer"], "I don't know.")
        self.assertEqual(questions[1]["question_text"], history[1]["question"])

    def test_clarification_only_responses_leave_repeated_question_unanswered(self):
        questions = [
            {"question_id": f"Q{number}", "question_text": f"Planned {number}?"}
            for number in range(1, TOTAL_QUESTIONS + 1)
        ]
        transcript = (
            "Interviewer: Tell me about your first project?\n"
            "Candidate: I built a reporting tool.\n"
            "Interviewer: How would you redesign the campus helpdesk page UI?\n"
            "Candidate: I didn't hear you.\n"
            "Interviewer: How would you redesign the campus helpdesk page UI?\n"
            "Candidate: Can you repeat?"
        )

        history = parse_video_qa_history(transcript, questions)

        self.assertEqual(len(history), 2)
        self.assertEqual(history[-1]["question_number"], 2)
        self.assertEqual(history[-1]["answer"], "")
        for clarification in (
            "Sorry?",
            "Pardon?",
            "Can you repeat?",
            "Come again?",
            "I didn't hear you",
        ):
            self.assertTrue(is_filler_turn(clarification))

    def test_repeated_question_appends_later_answer_to_partial_answer(self):
        questions = [
            {"question_id": f"Q{number}", "question_text": f"Planned {number}?"}
            for number in range(1, TOTAL_QUESTIONS + 1)
        ]
        transcript = (
            "Interviewer: Tell me about your first project?\n"
            "Candidate: I built a reporting tool.\n"
            "Interviewer: How would you redesign the campus helpdesk page UI?\n"
            "Candidate: I'd make navigation clearer.\n"
            "Interviewer: How would you redesign the campus helpdesk page UI?\n"
            "Candidate: I'd also simplify the categories."
        )

        history = parse_video_qa_history(transcript, questions)

        self.assertEqual(len(history), 2)
        self.assertEqual(
            history[-1]["answer"],
            "I'd make navigation clearer. I'd also simplify the categories.",
        )

    def test_combined_transcript_labels_video_and_text_responses(self):
        combined = combined_interview_transcript(
            [
                {
                    "question_id": "Q2",
                    "question_number": 2,
                    "question": "Problem?",
                    "answer": "Typed answer.",
                }
            ],
            [
                {
                    "question_number": 2,
                    "question": "Problem?",
                    "answer": "Video answer.",
                    "source": "video",
                }
            ],
        )

        self.assertIn("Question 2: Problem?", combined)
        self.assertIn("Video response: Video answer.", combined)
        self.assertIn("Text response: Typed answer.", combined)

    def test_combined_transcript_orders_video_and_text_by_question_number(self):
        combined = combined_interview_transcript(
            [
                {
                    "question_id": "Q3",
                    "question_number": 3,
                    "question": "Third question?",
                    "answer": "Text answer 3.",
                },
                {
                    "question_id": "Q2",
                    "question_number": 2,
                    "question": "Second question?",
                    "answer": "Text answer 2.",
                },
            ],
            [
                {
                    "question_number": 1,
                    "question": "First question?",
                    "answer": "Video answer 1.",
                    "source": "video",
                }
            ],
        )

        self.assertLess(
            combined.index("Question 1:"),
            combined.index("Question 2:"),
        )
        self.assertLess(
            combined.index("Question 2:"),
            combined.index("Question 3:"),
        )

    def test_groq_evaluation_receives_video_and_text_as_one_transcript(self):
        with patch(
            "interview.groq_json",
            return_value={"question_evaluations": [{"question_id": "Q1"}]},
        ) as groq_json:
            evaluate_interview(
                "Analyst",
                {},
                self.questions[:1],
                [
                    {
                        "question_id": "Q1",
                        "question": self.questions[0]["question_text"],
                        "answer": "Typed answer.",
                    }
                ],
                [
                    {
                        "question_number": 1,
                        "question": "Tell me about your experience?",
                        "answer": "Video answer.",
                        "source": "video",
                    }
                ],
            )

        prompt = groq_json.call_args.args[1]
        self.assertIn("Question 1: Tell me about your experience?", prompt)
        self.assertIn("Video response: Video answer.", prompt)
        self.assertIn("Text response: Typed answer.", prompt)

    def test_evaluation_preserves_video_and_exact_typed_answers_separately(self):
        raw = {
            "question_evaluations": [
                {
                    "question_id": "Q1",
                    "video_answer": "I planned and built a reporting tool.",
                    "text_answer": "Model paraphrase.",
                    "scores": {key: 4 for key in CATEGORIES},
                }
            ]
        }
        answers = [
            {
                "question_id": "Q1",
                "question": self.questions[0]["question_text"],
                "answer": "My exact typed response.",
            }
        ]

        result = normalize_evaluation(
            raw,
            self.questions[:1],
            answers,
            "Analyst",
            [
                {
                    "question_number": 1,
                    "question": "Tell me about your experience?",
                    "answer": "I planned and built a reporting tool.",
                    "source": "video",
                }
            ],
        )

        evaluation = result["evaluations"][0]
        self.assertEqual(evaluation["video_answer"], "I planned and built a reporting tool.")
        self.assertEqual(evaluation["text_answer"], "My exact typed response.")
        self.assertEqual(evaluation["response_source"], "video_and_text")
        self.assertFalse(evaluation["unanswered"])

    def test_question_generation_requires_eight_usable_questions(self):
        generated = [
            {"question_text": f"Interview question {number}?"}
            for number in range(1, TOTAL_QUESTIONS + 1)
        ]
        with patch(
            "interview.groq_json",
            return_value={
                "questions": [
                    {"question_text": "Hello, can we start?"}
                ] + generated
            },
        ):
            questions = generate_questions("Analyst", {})
        self.assertEqual(len(questions), TOTAL_QUESTIONS)
        self.assertEqual(questions[0]["question_text"], "Interview question 1?")

        with patch(
            "interview.groq_json",
            return_value={
                "questions": [
                    {"question_text": "Move to next question."}
                ] + generated[:-1]
            },
        ):
            with self.assertRaisesRegex(RuntimeError, "exactly 8 are required"):
                generate_questions("Analyst", {})


if __name__ == "__main__":
    unittest.main()
