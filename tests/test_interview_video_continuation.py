import unittest
from unittest.mock import patch

from interview import (
    CATEGORIES,
    combined_interview_transcript,
    evaluate_interview,
    find_last_video_question,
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

    def test_last_video_question_is_matched_to_the_active_question_plan(self):
        transcript = (
            "Interviewer: Tell me about your experience?\n"
            "Candidate: I worked on a reporting project.\n"
            "Interviewer: How did you solve a difficult project problem?"
        )

        question, index = find_last_video_question(transcript, self.questions)

        self.assertEqual(question, "How did you solve a difficult project problem?")
        self.assertEqual(index, 1)

    def test_follow_up_question_uses_the_closest_planned_question(self):
        transcript = (
            "Interviewer: Could you explain how you solved that project problem?"
        )

        _, index = find_last_video_question(transcript, self.questions)

        self.assertEqual(index, 1)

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


if __name__ == "__main__":
    unittest.main()
