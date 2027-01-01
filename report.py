import streamlit as st

from interview import CATEGORIES, score_summary
from utils import INTERVIEWER_NAME, show_chat_history


def encouraging_message(score):
    if score >= 85:
        return (
            "Excellent practice round. You gave clear, well-supported answers. "
            "Keep building on that strength in your next interview practice."
        )
    if score >= 70:
        return (
            "Nice work. You have a strong base; adding a little more detail and "
            "specific examples can make your answers even clearer."
        )
    if score >= 50:
        return (
            "Thank you for giving it a go. The notes below give you practical next "
            "steps, and another round is a good way to notice your progress."
        )
    return (
        "Thank you for trying. This score is feedback on one practice round, not "
        "a judgment about you. Review the example answers, focus on one next step, "
        "and try again when you feel ready."
    )


def render_results():
    result = st.session_state.result
    evaluations = sorted(
        result["evaluations"],
        key=lambda item: item.get("question_number", 0),
    )
    for item in evaluations:
        item["unanswered"] = not bool((item.get("answer") or "").strip())
        if item["unanswered"]:
            item["scores"] = {key: 0 for key in CATEGORIES}
    result["category_scores"], result["overall_score"] = score_summary(
        evaluations
    )
    st.header("Your interview scorecard")
    st.markdown(
        "Review what went well, where you can add more detail, and what to practise next."
    )
    has_video_answers = any(
        item.get("video_answer") for item in result["evaluations"]
    )
    has_text_answers = any(
        item.get("text_answer") for item in result["evaluations"]
    )
    interview_mode = (
        "Video + Text Interview"
        if has_video_answers and has_text_answers
        else "Video Interview"
        if has_video_answers
        else "Text Interview"
    )
    st.caption(
        f"{st.session_state.candidate_name} — {st.session_state.target_role} "
        f"({interview_mode})"
    )
    st.info(
        "This scorecard is AI-generated practice feedback. It is not a hiring "
        "decision or a prediction of employability."
    )
    left, right = st.columns([1, 2])
    with left:
        st.metric("Overall practice score", f"{result['overall_score']:.0f} / 100")
        count = sum(not item["unanswered"] for item in result["evaluations"])
        st.caption(f"{count} of {len(result['evaluations'])} questions answered")
    with right:
        message = encouraging_message(result["overall_score"])
        if result["overall_score"] >= 70:
            st.success(message)
        else:
            st.info(message)

    st.subheader("A few reminders for your next round")
    motivation_notes = (
        (
            "REMINDER 01",
            "A score is a snapshot",
            "It reflects this practice round, not your ability or potential.",
        ),
        (
            "REMINDER 02",
            "Take one step at a time",
            "Choose one suggestion and try it in your next answer.",
        ),
        (
            "REMINDER 03",
            "You can practise again",
            "Each new round is a fresh opportunity to build confidence.",
        ),
    )
    motivation_columns = st.columns(3, gap="medium")
    for column, (label, title, copy) in zip(motivation_columns, motivation_notes):
        with column:
            st.markdown(
                f'<div class="motivation-card"><span>{label}</span>'
                f'<h4>{title}</h4><p>{copy}</p></div>',
                unsafe_allow_html=True,
            )

    st.subheader("Your skill breakdown")
    st.caption(
        "Scores show how fully each answer addressed a practice skill. Use them "
        "as pointers, not as a judgment of your ability."
    )
    for key, label in CATEGORIES.items():
        score = result["category_scores"][key]
        st.write(f"**{label} — {score:.0f}%**")
        st.progress(int(score))

    st.subheader("Review each question")
    st.caption(
        "Open a question to see what you wrote, what a strong answer should cover, "
        "and a sample approach."
    )
    for position, item in enumerate(evaluations, 1):
        question_number = item.get("question_number", position)
        with st.expander(
            f"Question {question_number}: {item['question_text']}"
        ):
            if item["unanswered"]:
                st.warning(
                    "No response was received for this question. It is shown here "
                    "for practice and was not counted against your answered questions."
                )
            if item.get("video_answer"):
                st.markdown("**Video response**")
                st.write(item["video_answer"])
            if item.get("text_answer"):
                st.markdown("**Text response**")
                st.write(item["text_answer"])
            if not item.get("video_answer") and not item.get("text_answer"):
                st.markdown("**What you wrote**")
                st.write(item["answer"] or "No answer provided.")
            st.markdown(f"**What {INTERVIEWER_NAME} was looking for**")
            expected_points = (
                item.get("expected_points")
                or item.get("improvements")
                or [
                    "Answer the main point of the question directly.",
                    "Explain your reasoning or approach.",
                    "Add a relevant example or result where possible.",
                ]
            )
            for point in expected_points:
                st.write(f"- {point}")
            st.markdown("**What your answer communicated**")
            evidence = item.get("evidence", "")
            if item["answer"].strip() and "no answer" in evidence.casefold():
                evidence = (
                    "Your response was received. Use the expected points above to "
                    "see what you could explain or add next time."
                )
            st.write(
                evidence
                or "Use the expected points above as a guide for your next answer."
            )
            st.markdown("**Practice scores (0–5)**")
            st.write(" · ".join(
                f"{CATEGORIES[key]}: {value}/5"
                for key, value in item["scores"].items()
            ))
            for label, key in (
                ("What you did well", "strengths"),
                ("What was missed / how to improve", "improvements"),
            ):
                if item[key]:
                    st.markdown(f"**{label}**")
                    for point in item[key]:
                        st.write(f"- {point}")
            sample_answer = item.get("stronger_answer") or (
                "A concise response should cover: "
                + "; ".join(expected_points)
                + ". Add an honest example or explain how you would approach it "
                "if you have not done it before."
            )
            st.markdown("**Example of a strong answer**")
            st.write(sample_answer)

    st.subheader("Strengths to keep using")
    for point in result["strengths"] or ["Keep building on the examples you shared."]:
        st.write(f"- {point}")
    st.subheader("Areas to focus on next")
    for point in result["focus_areas"] or ["Practise adding specific evidence."]:
        st.write(f"- {point}")
    if result["suggested_topics"]:
        st.markdown("**Topics to revise:** " + " · ".join(result["suggested_topics"]))
    if result["next_practice"]:
        st.markdown("**Next practice:** " + result["next_practice"])

    project = result["project"]
    st.subheader("A project to practise these skills")
    st.markdown(f"### {project['title']}")
    st.write(project["goal"])
    st.markdown("**Skills:** " + ", ".join(project["skills"]))
    st.markdown("**Suggested steps**")
    for step in project["steps"]:
        st.write(f"- {step}")
    st.markdown("**Success criteria**")
    for item in project["success_criteria"]:
        st.write(f"- {item}")

    st.subheader("Ready for another round?")
    st.markdown(
        "Your next practice gives you another chance to apply this feedback and "
        "build confidence, one answer at a time."
    )
    if st.button(
        "Try another practice interview →",
        type="primary",
        use_container_width=True,
    ):
        for key in list(st.session_state.keys()):
            if key not in {"app_page", "auth_mode", "authenticated_email"}:
                del st.session_state[key]
        st.session_state.app_page = "dashboard"
        st.rerun()


def show_results_page():
    show_chat_history()
    render_results()
