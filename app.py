from html import escape
from pathlib import Path
import time

import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError
from dotenv import load_dotenv

load_dotenv()

from avatar import (
    AVATAR_MAX_SECONDS,
    INTERVIEW_MAX_SECONDS,
    VIDEO_WRAPUP_SECONDS,
    begin_interview_avatar,
    check_avatar_timer_and_release,
    end_interview_cleanup,
    get_video_transcript,
    has_interview_expired,
    send_video_wrapup_once,
    switch_to_text_fallback,
)
from auth import (
    AuthError,
    authenticate,
    create_account,
    initialize_auth_db,
    request_password_reset,
    reset_password,
)
from interview import (
    evaluate_interview,
    generate_questions,
    is_candidate_backchannel,
    parse_video_qa_history,
)
from report import show_results_page
from utils import (
    INTERVIEWER_AVATAR,
    INTERVIEWER_NAME,
    MAX_RESUME_BYTES,
    add_message,
    analyze_resume,
    initialize_state,
    show_chat_history,
)

SCORECARD_PREVIEW_SVG = (
    Path(__file__).resolve().parent / "assets" / "scorecard-preview.svg"
).read_text(encoding="utf-8")
VIDEO_HANDOFF_LINE = "Let's continue with the text interview."


st.set_page_config(
    page_title="AI Interviewer",
    page_icon="assets/interviewer-mark.svg",
    layout="wide",
    initial_sidebar_state="collapsed",
)
initialize_state()
initialize_auth_db()
for key, default in (
    ("last_video_question", ""),
    ("last_video_question_idx", 0),
    ("video_resume_pending", False),
    ("video_resume_question_index", 0),
    ("video_qa_history", []),
    ("video_conversation_id", ""),
    ("video_wrapup_sent", False),
    ("video_wrapup_error", ""),
    ("user_ended_video_manually", False),
    ("video_auto_handoff_processed", False),
    ("video_handoff_notice_pending", False),
    ("video_handoff_speech_pending", False),
):
    st.session_state.setdefault(key, default)

def _get_beyond_presence_api_key():
    for secret_name in ("BEY_API_KEY", "BEYOND_PRESENCE_API_KEY"):
        try:
            api_key = st.secrets[secret_name]
        except (KeyError, StreamlitSecretNotFoundError):
            continue
        if isinstance(api_key, str) and api_key.strip():
            return api_key.strip()
    return ""


def _get_password_reset_email_settings():
    try:
        username = st.secrets["SMTP_USERNAME"]
        settings = {
            "host": st.secrets["SMTP_HOST"],
            "port": st.secrets["SMTP_PORT"],
            "username": username,
            "password": st.secrets["SMTP_PASSWORD"],
        }
    except (KeyError, StreamlitSecretNotFoundError):
        return None

    try:
        settings["sender"] = st.secrets["SMTP_SENDER"]
    except (KeyError, StreamlitSecretNotFoundError):
        settings["sender"] = username
    try:
        settings["use_tls"] = st.secrets["SMTP_USE_TLS"]
    except (KeyError, StreamlitSecretNotFoundError):
        settings["use_tls"] = True
    try:
        settings["use_ssl"] = st.secrets["SMTP_USE_SSL"]
    except (KeyError, StreamlitSecretNotFoundError):
        settings["use_ssl"] = False
    return settings


def _announce_text_restart():
    question_index = st.session_state.question_index
    questions = st.session_state.questions
    if question_index >= len(questions):
        add_message(
            "assistant",
            "Nicola has finished the planned video questions. Your video answers "
            "are saved; you can finish the interview and view your scorecard.",
        )
        return

    question_number = question_index + 1
    resume_item = next(
        (
            item
            for item in st.session_state.video_qa_history
            if item["question_number"] == question_number
        ),
        None,
    )
    question = (
        resume_item["question"]
        if resume_item and not resume_item["answer"].strip()
        else questions[question_index]["question_text"]
    )
    if resume_item and not resume_item["answer"].strip():
        introduction = (
            "The live video portion has ended. Nicola did not receive an answer "
            "to her last question, so continue with that same question."
        )
    elif st.session_state.video_qa_history:
        introduction = (
            "The live video portion has ended. Your completed video Q&A is saved "
            "above; continue with the next question."
        )
    else:
        introduction = (
            "The live video portion ended before an interview question was asked. "
            "Let's begin with the first question."
        )
    add_message(
        "assistant",
        f"{introduction}\n\n**Question {question_number}:** {question}",
    )


def _announce_automatic_video_handoff(session_status):
    if (
        st.session_state.user_ended_video_manually
        or st.session_state.video_auto_handoff_processed
    ):
        return

    st.session_state.video_auto_handoff_processed = True
    st.session_state.video_handoff_notice_pending = True

    transcript = st.session_state.video_transcript.casefold().replace("’", "'")
    line_was_spoken = VIDEO_HANDOFF_LINE.casefold().rstrip(".") in transcript
    live_cue_sent = (
        st.session_state.video_wrapup_sent
        and not st.session_state.video_wrapup_error
    )
    if (
        session_status not in ("completed", "transcript_pending")
        and not live_cue_sent
        and not line_was_spoken
    ):
        try:
            live_cue_sent = send_video_wrapup_once(
                _get_beyond_presence_api_key(),
                st.session_state.video_conversation_id,
            )
            if live_cue_sent:
                st.session_state.video_wrapup_error = ""
        except RuntimeError as exc:
            st.session_state.video_wrapup_error = str(exc)

    st.session_state.video_handoff_speech_pending = not (
        line_was_spoken or live_cue_sent
    )


def _continue_in_text_after_video(fallback=True, video_was_started=True):
    session_status = "not_started"
    if video_was_started:
        session_status = _refresh_video_transcript()
        if not st.session_state.user_ended_video_manually:
            _announce_automatic_video_handoff(session_status)
    switch_to_text_fallback(
        fallback=fallback,
        resumed_from_video=video_was_started,
    )
    if video_was_started:
        _announce_text_restart()
    else:
        add_message(
            "assistant",
            f"Let’s begin in text, {st.session_state.candidate_name}.\n\n"
            f"**Question 1:** {st.session_state.questions[0]['question_text']}",
        )


def _connect_live_avatar():
    api_key = _get_beyond_presence_api_key()
    if not api_key:
        return None, "not_configured"
    return begin_interview_avatar(
        api_key,
        st.session_state.candidate_name,
        st.session_state.target_role,
        st.session_state.resume_summary,
        st.session_state.questions,
    )


def _refresh_video_transcript():
    agent_id = st.session_state.video_agent_id
    if not agent_id or st.session_state.video_finished:
        return "completed" if st.session_state.video_finished else "not_started"

    api_key = _get_beyond_presence_api_key()
    if not api_key:
        return "unavailable"
    try:
        session = get_video_transcript(api_key, agent_id)
    except RuntimeError:
        return "unavailable"

    transcript = session["transcript"].strip()
    if session.get("conversation_id"):
        st.session_state.video_conversation_id = session["conversation_id"]
    if transcript:
        st.session_state.video_transcript = transcript
        history = parse_video_qa_history(
            transcript,
            st.session_state.questions,
        )
        st.session_state.video_qa_history = history
        if history:
            latest_question = history[-1]
            st.session_state.last_video_question = latest_question["question"]
            st.session_state.last_video_question_idx = (
                latest_question["question_number"] - 1
            )
        else:
            st.session_state.last_video_question = ""
            st.session_state.last_video_question_idx = 0
    if session["status"] == "completed":
        if not st.session_state.video_transcript:
            return "transcript_pending"
        st.session_state.video_finished = True
    return session["status"]


def _check_video_deadline():
    avatar_start = st.session_state.avatar_start
    if (
        avatar_start is None
        or time.time() - avatar_start < AVATAR_MAX_SECONDS
    ):
        return False

    session_status = _refresh_video_transcript()
    if not st.session_state.user_ended_video_manually:
        _announce_automatic_video_handoff(session_status)
    return check_avatar_timer_and_release()


def _finalize_interview(force=False):
    if st.session_state.video_agent_id and not st.session_state.video_finished:
        transcript_status = _refresh_video_transcript()
        if transcript_status != "completed" and not force:
            return False

    end_interview_cleanup()
    result = evaluate_interview(
        st.session_state.target_role,
        st.session_state.resume_summary,
        st.session_state.questions,
        st.session_state.answers,
        st.session_state.video_qa_history,
    )
    st.session_state.result = result
    add_message("assistant", "Thank you for practising! Your report is ready below.")
    return True


def add_design_styles():
    st.markdown(
        """
        <style>
        :root {
            --brand-blue: #2563EB;
            --navy: #0F172A;
            --pale-blue: #EFF6FF;
            --muted: #64748B;
            --line: #E2E8F0;
            --surface: #FFFFFF;
        }
        html, body, [data-testid="stApp"], button, input, textarea {
            font-family: Inter, "Segoe UI", -apple-system, BlinkMacSystemFont, sans-serif;
        }
        [data-testid="stAppViewContainer"] {
            background: linear-gradient(180deg, #F8FAFC 0%, #F3F7FC 100%);
            color: var(--navy);
        }
        [data-testid="stSidebar"],
        section[data-testid="stSidebar"],
        [data-testid="stSidebarCollapsedControl"] {
            display: none !important;
        }
        [data-testid="stAppViewContainer"] { overflow-x: hidden; }
        html { scroll-behavior: smooth; }
        [id] { scroll-margin-top: 100px; }
        [data-testid="stHeader"] { background: rgba(248, 250, 252, 0.92); }
        .main .block-container {
            max-width: 1180px;
            padding: 1rem 2rem 4rem;
        }
        h1, h2, h3, p, label { color: var(--navy); }
        h1, h2, h3 {
            font-weight: 700;
            letter-spacing: -0.03em;
            line-height: 1.2;
        }
        p { line-height: 1.65; }
        p, [data-testid="stCaptionContainer"] { color: var(--muted); }
        .stButton > button, .stFormSubmitButton > button {
            min-height: 2.8rem;
            border-radius: 8px;
            border: 1px solid #BFDBFE;
            background: #EFF6FF !important;
            color: #1D4ED8 !important;
            font-weight: 600;
            transition: border-color 150ms ease, background-color 150ms ease,
                        color 150ms ease, box-shadow 150ms ease, transform 150ms ease;
        }
        [data-testid="stBaseButton-primary"], button[kind="primary"] {
            background: #2563EB !important;
            border-color: #2563EB !important;
            color: #FFFFFF !important;
        }
        [data-testid="stBaseButton-primary"] *,
        button[kind="primary"] * {
            color: #FFFFFF !important;
            -webkit-text-fill-color: #FFFFFF !important;
        }
        [data-testid="stBaseButton-primary"]:hover, button[kind="primary"]:hover {
            background: #1D4ED8 !important;
            border-color: #1D4ED8 !important;
            color: #FFFFFF !important;
        }
        .stButton > button[data-testid="stBaseButton-primary"],
        .stFormSubmitButton > button[data-testid="stBaseButton-primary"],
        .stButton > button[kind="primary"],
        .stFormSubmitButton > button[kind="primary"] {
            background: #2563EB !important;
            border-color: #2563EB !important;
            color: #FFFFFF !important;
            box-shadow: 0 3px 8px rgba(37, 99, 235, 0.2);
        }
        .stButton > button[data-testid="stBaseButton-primary"]:hover,
        .stFormSubmitButton > button[data-testid="stBaseButton-primary"]:hover,
        .stButton > button[kind="primary"]:hover,
        .stFormSubmitButton > button[kind="primary"]:hover {
            background: #1D4ED8 !important;
            border-color: #1D4ED8 !important;
            color: #FFFFFF !important;
            box-shadow: 0 5px 14px rgba(37, 99, 235, 0.3);
            transform: translateY(-1px);
        }
        .stButton > button:not([data-testid="stBaseButton-primary"]):not([kind="primary"]):hover,
        .stFormSubmitButton > button:not([data-testid="stBaseButton-primary"]):not([kind="primary"]):hover {
            background: #DBEAFE !important;
            border-color: #60A5FA !important;
            color: #1E40AF !important;
            transform: translateY(-1px);
        }
        .stButton > button:focus-visible, .stFormSubmitButton > button:focus-visible {
            outline: 3px solid #93C5FD !important;
            outline-offset: 2px;
        }
        .stButton > button:disabled, .stFormSubmitButton > button:disabled {
            background: #E2E8F0 !important;
            border-color: #CBD5E1 !important;
            color: #475569 !important;
            opacity: 1 !important;
        }
        .stTextInput input, .stTextArea textarea {
            border-radius: 8px;
            border-color: #CBD5E1;
            background: #FFFFFF;
            color: #0F172A;
        }
        .stTextInput input:focus, .stTextArea textarea:focus {
            border-color: #2563EB;
            box-shadow: 0 0 0 2px rgba(37, 99, 235, 0.15);
        }
        [data-testid="stForm"] {
            padding: 1.1rem;
            border: 1px solid #E2E8F0;
            border-radius: 10px;
            background: #FFFFFF;
            box-shadow: 0 8px 22px rgba(15, 23, 42, 0.035);
        }
        [data-testid="stFileUploaderDropzone"] {
            border: 1px dashed #93C5FD;
            border-radius: 9px;
            background: #F8FBFF;
        }
        [data-testid="stExpander"] {
            border: 1px solid #E2E8F0;
            border-radius: 8px;
            background: #FFFFFF;
            transition: border-color 150ms ease, box-shadow 150ms ease;
        }
        [data-testid="stExpander"]:hover {
            border-color: #BFDBFE;
            box-shadow: 0 5px 14px rgba(37, 99, 235, 0.055);
        }
        [data-testid="stAlert"] {
            border: 1px solid #DBEAFE;
            border-radius: 9px;
        }
        [data-testid="stAlert"] p {
            color: #334155;
        }
        [data-testid="stMetric"] {
            padding: 1rem;
            border: 1px solid #DBEAFE;
            border-radius: 9px;
            background: #F8FBFF;
            box-shadow: 0 6px 18px rgba(37, 99, 235, 0.045);
        }
        [data-testid="stMetricLabel"] {
            color: #64748B;
            font-weight: 600;
        }
        [data-testid="stMetricValue"] {
            color: #1D4ED8;
            font-weight: 750;
        }
        .st-key-interview-timer {
            position: sticky;
            top: 0.5rem;
            z-index: 1000;
            padding: 0.4rem 0;
            background: rgba(248, 250, 252, 0.96);
        }
        [data-testid="stProgress"] > div > div {
            background: #2563EB;
        }
        input[type="checkbox"], input[type="radio"] { accent-color: #2563EB; }
        [data-testid="stChatMessage"] {
            border: 1px solid #E2E8F0;
            border-radius: 10px;
            background: #FFFFFF;
            box-shadow: 0 5px 16px rgba(15, 23, 42, 0.035);
        }
        [data-testid="stChatMessage"] img {
            border: 2px solid #FFFFFF;
            border-radius: 50%;
            box-shadow: 0 3px 9px rgba(15, 23, 42, 0.12);
        }
        [data-testid="stChatMessage"] [data-testid="stMarkdownContainer"] strong {
            color: #1D4ED8;
            font-weight: 750;
        }
        .chat-author {
            margin: 0 0 0.45rem;
            color: #0F172A;
            font-size: 0.84rem;
            font-weight: 700;
        }
        .chat-author span {
            margin-left: 0.4rem;
            color: #64748B;
            font-size: 0.72rem;
            font-weight: 500;
        }
        .interviewer-typing {
            display: inline-flex;
            align-items: center;
            min-height: 1.6rem;
            color: #475569;
            font-size: 0.9rem;
        }
        .typing-dots {
            display: inline-flex;
            align-items: center;
            gap: 4px;
            margin-left: 7px;
        }
        .typing-dots i {
            width: 5px;
            height: 5px;
            border-radius: 50%;
            background: #2563EB;
            animation: typing-bounce 0.9s infinite ease-in-out;
        }
        .typing-dots i:nth-child(2) { animation-delay: 0.15s; }
        .typing-dots i:nth-child(3) { animation-delay: 0.3s; }
        @keyframes typing-bounce {
            0%, 60%, 100% { opacity: 0.4; transform: translateY(0); }
            30% { opacity: 1; transform: translateY(-3px); }
        }
        .st-key-landing-nav, .st-key-auth-nav, .st-key-dashboard-nav {
            position: sticky;
            top: 0;
            z-index: 99;
            background: rgba(255, 255, 255, 0.97);
            border-bottom: 1px solid var(--line);
            padding: 0.65rem 1rem;
            margin: -1rem -2rem 2rem;
            backdrop-filter: blur(12px);
            box-shadow: 0 5px 18px rgba(15, 23, 42, 0.045);
        }
        .brand-lockup { display: flex; align-items: center; gap: 10px; }
        .brand-lockup svg { flex: none; }
        .brand-name {
            color: var(--navy);
            font-size: 1.02rem;
            font-weight: 700;
            letter-spacing: -0.02em;
            white-space: nowrap;
        }
        .account-label {
            display: flex;
            align-items: center;
            justify-content: center;
            gap: 9px;
            color: #334155;
            font-size: 0.82rem;
        }
        .account-chip {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            padding: 5px 9px;
            border: 1px solid #BFDBFE;
            border-radius: 999px;
            background: #EFF6FF;
            color: #1D4ED8;
            font-size: 0.68rem;
            font-weight: 700;
            letter-spacing: 0.04em;
            text-transform: uppercase;
            white-space: nowrap;
        }
        .account-dot {
            width: 7px;
            height: 7px;
            border-radius: 50%;
            background: #2563EB;
        }
        .account-email {
            overflow: hidden;
            max-width: 210px;
            color: #334155;
            text-overflow: ellipsis;
            white-space: nowrap;
        }
        .landing-links {
            display: flex;
            justify-content: center;
            align-items: center;
            gap: clamp(12px, 2.2vw, 30px);
            min-height: 2.6rem;
        }
        .landing-links a {
            color: #475569;
            font-size: 0.88rem;
            font-weight: 500;
            text-decoration: none;
            white-space: nowrap;
        }
        .landing-links a:hover { color: var(--brand-blue); }
        .st-key-landing-hero {
            padding: 2.6rem 1.5rem 3.5rem;
            border: 1px solid #E5EDFA;
            border-radius: 12px;
            background: linear-gradient(115deg, #FFFFFF 0%, #FFFFFF 48%, #EFF6FF 100%);
            box-shadow: 0 14px 34px rgba(15, 23, 42, 0.045);
        }
        .eyebrow {
            display: inline-flex;
            align-items: center;
            border: 1px solid #BFDBFE;
            border-radius: 6px;
            background: var(--pale-blue);
            color: #1D4ED8;
            padding: 6px 10px;
            font-size: 0.72rem;
            letter-spacing: 0.08em;
            font-weight: 700;
        }
        .hero-title {
            margin: 1.1rem 0 1rem;
            color: var(--navy);
            font-size: clamp(2.6rem, 5vw, 4.4rem);
            line-height: 1.06;
            letter-spacing: -0.055em;
            font-weight: 750;
        }
        .hero-title span { color: var(--brand-blue); }
        .hero-copy {
            max-width: 550px;
            color: #475569;
            font-size: 1.08rem;
            line-height: 1.75;
        }
        .trust-line {
            margin-top: 1.35rem;
            color: var(--muted);
            font-size: 0.85rem;
        }
        .st-key-landing-hero [data-testid="stImage"] img {
            border: 1px solid #DCE5F0;
            border-radius: 14px;
            box-shadow: 0 20px 44px rgba(15, 23, 42, 0.11);
        }
        .question-count-pill {
            display: inline-flex;
            align-items: center;
            margin: 0 0 0.65rem;
            padding: 0.42rem 0.75rem;
            border-radius: 7px;
            background: #1D4ED8;
            color: #FFFFFF;
            font-size: 0.82rem;
            font-weight: 700;
            letter-spacing: 0.01em;
        }
        .feature-strip {
            display: grid;
            grid-template-columns: repeat(5, minmax(0, 1fr));
            gap: 10px;
        }
        .feature-chip {
            display: flex;
            align-items: center;
            gap: 10px;
            min-height: 58px;
            padding: 10px 13px;
            border: 1px solid var(--line);
            border-radius: 8px;
            background: white;
            color: #1E293B;
            font-size: 0.84rem;
            font-weight: 650;
        }
        .feature-chip span {
            color: var(--brand-blue);
            font-size: 1rem;
            font-weight: 800;
        }
        .comparison-card {
            height: 100%;
            padding: 24px;
            border: 1px solid var(--line);
            border-radius: 10px;
            background: #FFFFFF;
        }
        .comparison-card.featured {
            border-color: #93C5FD;
            background: linear-gradient(145deg, #EFF6FF, #FFFFFF 72%);
            box-shadow: 0 12px 30px rgba(37, 99, 235, 0.09);
        }
        .comparison-card h3 { margin: 0 0 15px; font-size: 1.12rem; }
        .comparison-card ul { margin: 0; padding-left: 1.2rem; color: #475569; line-height: 1.9; }
        .st-key-final-cta-section h2 { max-width: 650px; margin: 0 0 8px; color: #FFFFFF; font-size: clamp(1.8rem, 3.4vw, 2.8rem); }
        .st-key-final-cta-section p { margin: 0; color: #CBD5E1; line-height: 1.65; }
        .st-key-final-cta-section .stButton { min-width: 190px; }
        .landing-section { padding: 4rem 0; border-top: 1px solid var(--line); }
        .st-key-feature-highlights, .st-key-problem-section, .st-key-how-section,
        .st-key-features-section, .st-key-why-section,
        .st-key-final-cta-section, .st-key-faq-section {
            padding: 3.5rem 0;
            border-top: 1px solid var(--line);
        }
        .st-key-final-cta-section {
            padding: clamp(24px, 4vw, 44px);
            border: 0;
            border-radius: 12px;
            background: #0F172A;
        }
        .st-key-faq-section { max-width: 850px; }
        .cta-link {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            min-height: 2.8rem;
            width: 100%;
            box-sizing: border-box;
            padding: 0.5rem 0.8rem;
            border: 1px solid var(--line);
            border-radius: 8px;
            background: white;
            color: var(--navy);
            font-size: 0.9rem;
            font-weight: 600;
            text-decoration: none;
            transition: border-color 150ms ease, transform 150ms ease;
        }
        .cta-link:hover { border-color: var(--brand-blue); transform: translateY(-1px); }
        .section-kicker {
            margin-bottom: 0.55rem;
            color: var(--brand-blue);
            font-size: 0.73rem;
            font-weight: 700;
            letter-spacing: 0.09em;
            text-transform: uppercase;
        }
        .section-title {
            max-width: 760px;
            margin: 0 0 0.8rem;
            color: var(--navy);
            font-size: clamp(1.8rem, 3.2vw, 2.65rem);
            line-height: 1.16;
            letter-spacing: -0.04em;
        }
        .section-copy { max-width: 720px; color: var(--muted); line-height: 1.75; }
        .info-card {
            height: 100%;
            padding: 22px;
            border: 1px solid var(--line);
            border-radius: 9px;
            background: white;
            transition: background-color 180ms ease, border-color 180ms ease,
                        box-shadow 180ms ease, transform 180ms ease;
        }
        .info-card:hover {
            border-color: #93C5FD;
            background: #F3F8FF;
            box-shadow: 0 10px 22px rgba(37, 99, 235, 0.11);
            transform: translateY(-4px);
        }
        .info-card .card-index {
            color: var(--brand-blue);
            font-size: 0.76rem;
            font-weight: 700;
        }
        .info-card h3 { margin: 14px 0 8px; font-size: 1.02rem; }
        .info-card:hover h3 { color: #1D4ED8; }
        .info-card p { margin: 0; color: var(--muted); font-size: 0.9rem; line-height: 1.65; }
        .motivation-card {
            height: 100%;
            padding: 18px;
            border: 1px solid #DBEAFE;
            border-top: 3px solid #2563EB;
            border-radius: 9px;
            background: #F8FBFF;
        }
        .motivation-card span {
            color: #2563EB;
            font-size: 0.7rem;
            font-weight: 750;
            letter-spacing: 0.07em;
            text-transform: uppercase;
        }
        .motivation-card h4 {
            margin: 9px 0 6px;
            color: #0F172A;
            font-size: 0.96rem;
        }
        .motivation-card p {
            margin: 0;
            color: #475569;
            font-size: 0.84rem;
            line-height: 1.6;
        }
        .why-panel {
            padding: 30px;
            border: 1px solid #DBEAFE;
            border-radius: 10px;
            background: linear-gradient(120deg, #EFF6FF, #FFFFFF 75%);
        }
        .faq-wrap { max-width: 850px; }
        .st-key-auth-card {
            max-width: 530px;
            margin: 2.4rem auto 3.5rem;
            padding: 2rem 2.2rem 1.4rem;
            border: 1px solid var(--line);
            border-radius: 12px;
            background: white;
            box-shadow: 0 12px 35px rgba(15, 23, 42, 0.07);
        }
        .auth-side-note {
            margin-top: 1rem;
            padding: 16px;
            border: 1px solid #DBEAFE;
            border-radius: 8px;
            background: var(--pale-blue);
            color: #334155;
            line-height: 1.6;
        }
        .landing-footer {
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            justify-content: space-between;
            gap: 0.75rem;
            padding: 1.5rem 0;
            border-top: 1px solid var(--line);
            color: var(--muted);
            font-size: 0.83rem;
        }
        .landing-footer span { float: none !important; }
        .landing-footer a { color: #1D4ED8; font-weight: 600; text-decoration: none; }
        .landing-footer a:hover { color: #1E40AF; text-decoration: underline; }
        @media (max-width: 800px) {
            .main .block-container { padding: 0.8rem 1rem 3rem; }
            .st-key-landing-nav, .st-key-auth-nav, .st-key-dashboard-nav {
                margin: -0.8rem -1rem 1.2rem;
                padding: 0.6rem 0.5rem;
            }
            .landing-links { justify-content: flex-start; gap: 9px; overflow-x: auto; }
            .landing-links a { font-size: 0.7rem; }
            .st-key-landing-hero { padding: 1.4rem 0.6rem 2.5rem; }
            .st-key-auth-card { padding: 1.4rem 1.2rem 1rem; }
            .feature-strip { grid-template-columns: repeat(2, minmax(0, 1fr)); }
            .st-key-final-cta-section { padding: 22px 16px; }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _logo_markup():
    return """
    <div class="brand-lockup">
      <svg width="34" height="34" viewBox="0 0 64 64" aria-hidden="true">
        <rect width="64" height="64" rx="14" fill="#2563EB"/>
        <path d="M20 13h18l9 9v27a3 3 0 0 1-3 3H20a3 3 0 0 1-3-3V16a3 3 0 0 1 3-3Z"
          fill="none" stroke="#fff" stroke-width="3" stroke-linejoin="round"/>
        <path d="M37 14v10h10M24 32h16M24 39h9"
          fill="none" stroke="#fff" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>
        <circle cx="39" cy="40" r="5" fill="#2563EB" stroke="#BFDBFE" stroke-width="2.5"/>
        <path d="M39 45v4" stroke="#BFDBFE" stroke-width="2.5" stroke-linecap="round"/>
      </svg>
      <span class="brand-name">AI Interviewer</span>
    </div>
    """


def _start_demo():
    st.session_state.app_page = "dashboard"
    st.session_state.auth_mode = "demo"
    st.session_state.authenticated_email = ""
    st.rerun()


def _open_dashboard():
    if (
        st.session_state.get("auth_mode") == "account"
        and st.session_state.get("authenticated_email")
    ):
        st.session_state.app_page = "dashboard"
    else:
        st.session_state.app_page = "login"
    st.rerun()


def _open_login_or_dashboard():
    if (
        st.session_state.get("auth_mode") == "account"
        and st.session_state.get("authenticated_email")
    ):
        st.session_state.app_page = "dashboard"
    else:
        st.session_state.app_page = "login"
    st.rerun()


def _render_landing_header():
    with st.container(key="landing-nav"):
        left, middle, right = st.columns([1.1, 2.5, 2.0], vertical_alignment="center")
        with left:
            st.markdown(_logo_markup(), unsafe_allow_html=True)
        with middle:
            st.markdown(
                """
                <nav class="landing-links" aria-label="Main navigation">
                  <a href="#home">Home</a>
                  <a href="#how-it-works">How It Works</a>
                  <a href="#features">Features</a>
                  <a href="#why-ai-interviewer">Why AI Interviewer</a>
                  <a href="#faq">FAQ</a>
                </nav>
                """,
                unsafe_allow_html=True,
            )
        with right:
            if (
                st.session_state.get("auth_mode") == "account"
                and st.session_state.get("authenticated_email")
            ):
                if st.button(
                    "Go to Dashboard →",
                    type="primary",
                    key="landing_dashboard",
                    use_container_width=True,
                ):
                    _open_dashboard()
            else:
                login_column, dashboard_column = st.columns([0.65, 1.35], gap="small")
                with login_column:
                    if st.button("Log in", key="landing_login", use_container_width=True):
                        st.session_state.app_page = "login"
                        st.rerun()
                with dashboard_column:
                    if st.button(
                        "Go to Dashboard →",
                        type="primary",
                        key="landing_dashboard",
                        use_container_width=True,
                    ):
                        _open_dashboard()


def _render_auth_header():
    with st.container(key="auth-nav"):
        left, right = st.columns([1, 1], vertical_alignment="center")
        with left:
            st.markdown(_logo_markup(), unsafe_allow_html=True)
        with right:
            if st.button("Back to Home", key="auth_home"):
                st.session_state.app_page = "landing"
                st.rerun()


def _render_auth_page(signup=False):
    _render_auth_header()
    if st.session_state.pop("password_reset_complete", False):
        st.success("Your password has been changed. You can log in now.")
    with st.container(key="auth-card"):
        if signup:
            st.markdown('<p class="section-kicker">CREATE YOUR ACCOUNT</p>', unsafe_allow_html=True)
            st.markdown("## Create your free account")
        else:
            st.markdown('<p class="section-kicker">WELCOME BACK</p>', unsafe_allow_html=True)
            st.markdown("## Log in to continue")
            st.markdown(
                "Enter the email address and password you used to create your account."
            )

        form_name = "signup_form" if signup else "login_form"
        with st.form(form_name):
            email = st.text_input("Email address", max_chars=254)
            password = st.text_input(
                "Password",
                type="password",
                max_chars=1024,
                help="Use at least 12 characters." if signup else None,
            )
            confirm_password = ""
            if signup:
                confirm_password = st.text_input(
                    "Confirm password",
                    type="password",
                    max_chars=1024,
                )
            submitted = st.form_submit_button(
                "Create account" if signup else "Log in",
                type="primary",
                use_container_width=True,
            )

        if submitted:
            if signup and password != confirm_password:
                st.error("Those passwords do not match.")
            else:
                try:
                    if signup:
                        account_email = create_account(email, password)
                    elif authenticate(email, password):
                        account_email = email.strip().casefold()
                    else:
                        account_email = ""
                    if account_email:
                        st.session_state.authenticated_email = account_email
                        st.session_state.auth_mode = "account"
                        st.session_state.app_page = "dashboard"
                        st.rerun()
                    st.error("Email or password is incorrect.")
                except AuthError as exc:
                    st.error(str(exc))

        st.markdown(
            '<div class="auth-side-note"><strong>Just looking around?</strong><br>'
            "Open the interview flow without registering. Demo sessions do not "
            "create an account.</div>",
            unsafe_allow_html=True,
        )
        if st.button(
            "Try Demo — no account needed",
            key=f"{form_name}_demo",
            use_container_width=True,
        ):
            _start_demo()
        if signup:
            st.markdown("Already registered?")
            if st.button("Log in", key="signup_to_login", use_container_width=True):
                st.session_state.app_page = "login"
                st.rerun()
        else:
            st.markdown("New here?")
            if st.button(
                "Create account",
                key="login_to_signup",
                type="primary",
                use_container_width=True,
            ):
                st.session_state.app_page = "signup"
                st.rerun()
            if st.button("Forgot password?", key="login_forgot_password"):
                st.session_state.password_reset_email = ""
                st.session_state.password_reset_requested = False
                st.session_state.app_page = "forgot_password"
                st.rerun()


def _render_password_reset_page():
    _render_auth_header()
    with st.container(key="auth-card"):
        st.markdown('<p class="section-kicker">ACCOUNT RECOVERY</p>', unsafe_allow_html=True)
        st.markdown("## Reset your password")
        email = st.session_state.get("password_reset_email", "")

        if email:
            if st.session_state.pop("password_reset_requested", False):
                st.info(
                    "If an account exists and email delivery is working, a "
                    "reset code will be sent. Check your spam folder; if no "
                    "code arrives, contact the app owner."
                )
            st.write(
                "Enter the 6-digit code sent to your email and choose a new "
                "password. The code expires after 10 minutes."
            )
            with st.form("password_reset_complete_form"):
                code = st.text_input("Email code", max_chars=6)
                new_password = st.text_input(
                    "New password",
                    type="password",
                    max_chars=1024,
                    help="Use at least 12 characters.",
                )
                confirm_password = st.text_input(
                    "Confirm new password",
                    type="password",
                    max_chars=1024,
                )
                submitted = st.form_submit_button(
                    "Change password",
                    type="primary",
                    use_container_width=True,
                )
            if submitted:
                if new_password != confirm_password:
                    st.error("Those passwords do not match.")
                else:
                    try:
                        if reset_password(email, code, new_password):
                            st.session_state.password_reset_email = ""
                            st.session_state.password_reset_requested = False
                            st.session_state.password_reset_complete = True
                            st.session_state.app_page = "login"
                            st.rerun()
                        st.error("That code is invalid or expired. Request a new code.")
                    except AuthError as exc:
                        st.error(str(exc))
            if st.button("Request another code", key="request_another_reset_code"):
                st.session_state.password_reset_email = ""
                st.session_state.password_reset_requested = False
                st.rerun()
        else:
            st.write(
                "Enter your account email. If an account exists, we’ll send a "
                "reset code. Check your spam folder too."
            )
            with st.form("password_reset_request_form"):
                email = st.text_input("Email address", max_chars=254)
                submitted = st.form_submit_button(
                    "Send reset code",
                    type="primary",
                    use_container_width=True,
                )
            if submitted:
                try:
                    request_password_reset(
                        email,
                        _get_password_reset_email_settings(),
                    )
                except AuthError as exc:
                    st.error(str(exc))
                else:
                    st.session_state.password_reset_email = email.strip().casefold()
                    st.session_state.password_reset_requested = True
                    st.rerun()

        if st.button("Back to log in", key="password_reset_to_login"):
            st.session_state.password_reset_email = ""
            st.session_state.password_reset_requested = False
            st.session_state.app_page = "login"
            st.rerun()


def _render_dashboard_header():
    with st.container(key="dashboard-nav"):
        left, middle, right = st.columns([1.2, 1.8, 1], vertical_alignment="center")
        with left:
            st.markdown(_logo_markup(), unsafe_allow_html=True)
        with middle:
            if st.session_state.get("auth_mode") == "demo":
                st.markdown(
                    '<div class="account-label"><span class="account-chip">'
                    '<span class="account-dot"></span>Demo session</span>'
                    '<span>No account needed</span></div>',
                    unsafe_allow_html=True,
                )
            else:
                email = escape(st.session_state.authenticated_email)
                st.markdown(
                    '<div class="account-label"><span class="account-chip">'
                    '<span class="account-dot"></span>Signed in</span>'
                    f'<span class="account-email">{email}</span></div>',
                    unsafe_allow_html=True,
                )
        with right:
            if st.button("Log out", key="dashboard_logout"):
                st.session_state.auth_mode = ""
                st.session_state.authenticated_email = ""
                st.session_state.app_page = "landing"
                st.rerun()


def _render_landing_page():
    _render_landing_header()
    st.markdown('<div id="home"></div>', unsafe_allow_html=True)
    with st.container(key="landing-hero"):
        left, right = st.columns([1.02, 0.98], gap="large", vertical_alignment="center")
        with left:
            st.markdown(
                '<span class="eyebrow">AI-POWERED INTERVIEW PREPARATION</span>'
                '<h1 class="hero-title">Your Next Interview.<br>'
                'Your <span>Best Performance.</span></h1>'
                '<p class="hero-copy">Practise role-specific questions based on your '
                'resume, choose text or video, and finish with a clear scorecard and '
                'practical next steps.</p>',
                unsafe_allow_html=True,
            )
            first, second = st.columns([1, 1], gap="small")
            with first:
                if st.button(
                    "Start an interview →",
                    type="primary",
                    key="hero_start",
                    use_container_width=True,
                ):
                    _open_login_or_dashboard()
            with second:
                if st.button(
                    "Try Demo →",
                    key="landing_demo",
                    use_container_width=True,
                ):
                    _start_demo()
            st.markdown(
                '<p class="trust-line">Resume-based practice &nbsp;·&nbsp; '
                'Text or video &nbsp;·&nbsp; Helpful, specific feedback</p>',
                unsafe_allow_html=True,
            )
        with right:
            st.image(
                SCORECARD_PREVIEW_SVG,
                caption=(
                    "Illustrative scorecard preview. Your report is based on your "
                    "own answers."
                ),
                use_container_width=True,
                alt="Sample interview scorecard with a practice score, skill breakdown, "
                "and encouraging feedback",
            )

    with st.container(key="feature-highlights"):
        highlights = (
            ("01", "Resume-aware questions"),
            ("02", "Text and video practice"),
            ("03", "Answer-by-answer feedback"),
            ("04", "Skill-gap insights"),
            ("05", "Personalized project ideas"),
        )
        st.markdown(
            '<div class="feature-strip" aria-label="AI Interviewer highlights">'
            + "".join(
                f'<div class="feature-chip"><span>{number}</span>{title}</div>'
                for number, title in highlights
            )
            + "</div>",
            unsafe_allow_html=True,
        )
    with st.container(key="problem-section"):
        st.markdown('<div id="problem"></div>', unsafe_allow_html=True)
        st.markdown(
            '<p class="section-kicker">The challenge</p>'
            '<h2 class="section-title">Preparation should build confidence, not guesswork.</h2>'
            '<p class="section-copy">Students often know their subject but have too few chances '
            'to practise explaining what they know and what to improve.</p>',
            unsafe_allow_html=True,
        )
        problem_columns = st.columns(3, gap="medium")
        problems = (
            ("01", "No real practice", "Reading interview tips is not the same as saying your answers out loud or in writing."),
            ("02", "Unclear skill gaps", "Without useful feedback, it is difficult to know which parts of an answer need work."),
            ("03", "No clear next step", "A score alone is not enough; learners need a practical way to keep improving."),
        )
        for column, (number, title, copy) in zip(problem_columns, problems):
            with column:
                st.markdown(
                    f'<div class="info-card"><span class="card-index">{number}</span>'
                    f'<h3>{title}</h3><p>{copy}</p></div>',
                    unsafe_allow_html=True,
                )

    with st.container(key="how-section"):
        st.markdown('<div id="how-it-works"></div>', unsafe_allow_html=True)
        st.markdown(
            '<p class="section-kicker">How it works</p>'
            '<h2 class="section-title">From resume to interview-ready in three steps.</h2>'
            '<p class="section-copy">A straightforward process turns your experience into focused practice.</p>',
            unsafe_allow_html=True,
        )
        steps = (
            ("01", "Upload your resume", "Add your target role and a readable PDF so questions can reflect your experience."),
            ("02", "Take the interview", "Practise with role-focused questions in text or video, at your own pace."),
            ("03", "Get your scorecard", "Review your score, answer feedback, skill gaps, and a practical next step."),
        )
        step_columns = st.columns(3, gap="medium")
        for column, (number, title, copy) in zip(step_columns, steps):
            with column:
                st.markdown(
                    f'<div class="info-card"><span class="card-index">{number}</span>'
                    f'<h3>{title}</h3><p>{copy}</p></div>',
                    unsafe_allow_html=True,
                )

    with st.container(key="features-section"):
        st.markdown('<div id="features"></div>', unsafe_allow_html=True)
        st.markdown(
            '<p class="section-kicker">More than a final score</p>'
            '<h2 class="section-title">A practical plan for what to improve next.</h2>'
            '<p class="section-copy">Every result is designed to help you understand your '
            'answers and choose a useful next step.</p>',
            unsafe_allow_html=True,
        )
        features = (
            ("Answer-by-answer feedback", "See what each response communicated, what was strong, and what could make it clearer."),
            ("Missing-skill detection", "Spot topics or examples to revisit based on the questions and your answers."),
            ("A personalized project", "Get a project idea with steps to practise a relevant skill in a practical way."),
        )
        feature_columns = st.columns(3, gap="medium")
        for column, (title, copy) in zip(feature_columns, features):
            with column:
                st.markdown(
                    f'<div class="info-card"><h3>{title}</h3><p>{copy}</p></div>',
                    unsafe_allow_html=True,
                )

    with st.container(key="why-section"):
        st.markdown('<div id="why-ai-interviewer"></div>', unsafe_allow_html=True)
        st.markdown(
            '<p class="section-kicker">Why AI Interviewer</p>'
            '<h2 class="section-title">Go beyond generic interview preparation.</h2>'
            '<p class="section-copy">Compare a familiar approach with practice that responds '
            'to your role, resume, and answers.</p>',
            unsafe_allow_html=True,
        )
        comparison_left, comparison_right = st.columns(2, gap="medium")
        with comparison_left:
            st.markdown(
                '<div class="comparison-card"><h3>Traditional preparation</h3>'
                '<ul><li>Generic question lists</li>'
                '<li>Practise alone with limited feedback</li>'
                '<li>Hard to identify what an answer missed</li>'
                '<li>Unclear what to work on next</li></ul></div>',
                unsafe_allow_html=True,
            )
        with comparison_right:
            st.markdown(
                '<div class="comparison-card featured"><h3>AI Interviewer</h3>'
                '<ul><li>Questions informed by your role and resume</li>'
                '<li>Text or video interview practice</li>'
                '<li>Question-level feedback and skill-gap insights</li>'
                '<li>A personalized project to guide your next practice</li></ul></div>',
                unsafe_allow_html=True,
            )

    with st.container(key="final-cta-section"):
        cta_copy, cta_button = st.columns([1.7, 1], vertical_alignment="center")
        with cta_copy:
            st.markdown(
                '<h2>Ready to practise your next interview?</h2>'
                '<p>Start with your resume, take it one question at a time, and finish '
                'with a clear plan for what to improve.</p>',
                unsafe_allow_html=True,
            )
        with cta_button:
            if st.button(
                "Start an interview →",
                type="primary",
                key="final_cta_demo",
                use_container_width=True,
            ):
                _open_login_or_dashboard()

    with st.container(key="faq-section"):
        st.markdown('<div id="faq"></div>', unsafe_allow_html=True)
        st.markdown(
            '<p class="section-kicker">Frequently asked questions</p>'
            '<h2 class="section-title">A few helpful details.</h2>',
            unsafe_allow_html=True,
        )
        with st.expander("Do I need an account to try the interview?"):
            st.write("No. Choose **Try Demo — no account needed** to open the interview flow without registering.")
        with st.expander("Can I choose how I practise?"):
            st.write("Yes. After resume analysis, choose a text interview or a video interview. Video requires camera/microphone permission and Beyond Presence.")
        with st.expander("Does the score make a hiring decision?"):
            st.write("No. Scores and suggestions are AI-generated practice feedback. They are not a hiring decision, employment prediction, or guarantee of a job.")
    st.markdown(
        '<footer class="landing-footer"><span><strong>AI Interviewer</strong>'
        ' &nbsp;·&nbsp; Practise with purpose.</span>'
        '<span><a href="#home">Back to top</a>'
        '&nbsp; · &nbsp; For interview preparation only</span></footer>',
        unsafe_allow_html=True,
    )


add_design_styles()
st.session_state.setdefault("app_page", "landing")
st.session_state.setdefault("auth_mode", "")
st.session_state.setdefault("authenticated_email", "")

if st.session_state.app_page == "landing":
    _render_landing_page()
    st.stop()
elif st.session_state.app_page == "login":
    _render_auth_page()
    st.stop()
elif st.session_state.app_page == "signup":
    _render_auth_page(signup=True)
    st.stop()
elif st.session_state.app_page == "forgot_password":
    _render_password_reset_page()
    st.stop()
elif st.session_state.app_page == "dashboard":
    if st.session_state.auth_mode != "demo" and not st.session_state.authenticated_email:
        st.session_state.app_page = "login"
        _render_auth_page()
        st.stop()
    _render_dashboard_header()
else:
    st.session_state.app_page = "landing"
    _render_landing_page()
    st.stop()

if not st.session_state.result and st.session_state.stage != "name":
    st.title("Your interview practice")
    st.markdown(
        "Share your role and resume, practise at your own pace, and use your "
        "scorecard to decide what to work on next."
    )


@st.fragment(run_every="8s")
def monitor_video_completion():
    if (
        st.session_state.stage != "interview"
        or not st.session_state.video_agent_id
        or st.session_state.video_finished
    ):
        return

    status = _refresh_video_transcript()
    if status in ("completed", "transcript_pending"):
        if st.session_state.mode == "Video Interview":
            _continue_in_text_after_video()
            st.rerun()
        if status == "transcript_pending":
            st.caption("Nicola’s completed video transcript is still being prepared.")
        return
    if status == "unavailable":
        st.caption("Nicola’s video transcript will be checked again automatically.")
    elif st.session_state.mode == "Video Interview":
        st.caption(
            "Live video is active. You can end the call to continue in text; "
            f"the app will also switch automatically after {AVATAR_MAX_SECONDS} seconds."
        )


@st.fragment(run_every="1s")
def render_interview_timer():
    if st.session_state.stage != "interview" or st.session_state.result:
        return
    interview_start = st.session_state.interview_start
    if interview_start is None:
        return
    remaining = max(
        0,
        int(INTERVIEW_MAX_SECONDS - (time.time() - interview_start) + 0.999),
    )
    with st.container(key="interview-timer"):
        st.metric(
            "Time remaining",
            f"{remaining // 60:02d}:{remaining % 60:02d}",
        )


@st.fragment(run_every="1s")
def monitor_video_wrapup_cue():
    avatar_start = st.session_state.avatar_start
    if (
        st.session_state.stage != "interview"
        or st.session_state.mode != "Video Interview"
        or avatar_start is None
    ):
        return

    elapsed = time.time() - avatar_start
    if elapsed < VIDEO_WRAPUP_SECONDS or elapsed >= AVATAR_MAX_SECONDS:
        return

    if not st.session_state.video_wrapup_sent:
        try:
            send_video_wrapup_once(
                _get_beyond_presence_api_key(),
                st.session_state.video_conversation_id,
            )
            st.session_state.video_wrapup_error = ""
        except RuntimeError as exc:
            st.session_state.video_wrapup_error = str(exc)

    if st.session_state.video_wrapup_error:
        st.caption("2:15 handoff: “Let's continue with the text interview.”")
        st.warning(st.session_state.video_wrapup_error)
    else:
        st.caption("Nicola: “Let's continue with the text interview.”")


@st.fragment(run_every="1s")
def monitor_interview_deadline():
    if st.session_state.stage != "interview" or st.session_state.result:
        return

    if _check_video_deadline():
        _announce_text_restart()
        st.rerun()
        return

    interview_start = st.session_state.interview_start
    if (
        not has_interview_expired(interview_start)
        or st.session_state.interview_deadline_reached
    ):
        return

    st.session_state.interview_deadline_reached = True
    try:
        with st.spinner("Your 10-minute practice is complete. Preparing your scorecard..."):
            _finalize_interview(force=True)
        st.rerun()
    except RuntimeError as exc:
        st.error(str(exc))

if st.session_state.result:
    show_results_page()
    st.stop()

if st.session_state.stage == "interview":
    render_interview_timer()

show_chat_history()

if st.session_state.stage == "name":
    with st.form("name_form"):
        name = st.text_input(
            "Your name",
            max_chars=100,
            placeholder=f"The name you'd like {INTERVIEWER_NAME} to use",
        )
        submitted = st.form_submit_button("Continue", type="primary")
    if submitted:
        if not name.strip():
            st.error("Please enter your name to continue.")
        else:
            st.session_state.candidate_name = name.strip()
            add_message("user", name.strip())
            add_message(
                "assistant",
                f"Hi {name.strip()}! I'm {INTERVIEWER_NAME}. "
                "It's great to meet you. What role "
                "are you preparing for? I'll tailor our practice to your goals.",
            )
            st.session_state.stage = "role"
            st.rerun()

elif st.session_state.stage == "role":
    with st.form("role_form"):
        role = st.text_input(
            "Target role",
            max_chars=150,
            placeholder="For example: Junior Data Analyst",
        )
        submitted = st.form_submit_button("Continue", type="primary")
    if submitted:
        if not role.strip():
            st.error("Please enter the role you want to practise for.")
        else:
            st.session_state.target_role = role.strip()
            add_message("user", role.strip())
            add_message(
                "assistant",
                f"Nice choice—let’s prepare for **{role.strip()}**. Upload your resume "
                "as a PDF so I can tailor the interview to your experience.",
            )
            st.session_state.stage = "resume"
            st.rerun()

elif st.session_state.stage == "resume":
    st.markdown(
        "Upload a readable PDF resume (up to 5 MB). The app extracts its text "
        "to prepare questions; scanned image-only PDFs may not work."
    )
    with st.form("resume_form"):
        uploaded = st.file_uploader("Select your resume (PDF)", type=["pdf"])
        consent = st.checkbox(
            "I agree to send my resume text to Groq for interview preparation and feedback."
        )
        submitted = st.form_submit_button("Review my resume", type="primary")
    if submitted:
        if not uploaded:
            st.error("Please choose a PDF resume.")
        elif (
            not uploaded.name.lower().endswith(".pdf")
            or not uploaded.getvalue().startswith(b"%PDF")
        ):
            st.error("That file does not look like a valid PDF.")
        elif len(uploaded.getvalue()) > MAX_RESUME_BYTES:
            st.error("The PDF is larger than 5 MB. Please upload a smaller file.")
        elif not consent:
            st.error("Please give consent before resume analysis.")
        else:
            try:
                with st.spinner("Reading and analysing your resume..."):
                    summary = analyze_resume(uploaded.getvalue())
                st.session_state.resume_summary = summary
                add_message("user", f"Uploaded resume: {uploaded.name}")
                details = [summary["candidate_summary"]]
                for key, label in (
                    ("skills", "Skills"),
                    ("experience", "Experience"),
                    ("projects", "Projects"),
                    ("education", "Education"),
                ):
                    values = summary.get(key, [])
                    details.append(
                        f"**{label}:** "
                        f"{', '.join(values) if values else 'Not found in the resume'}"
                    )
                add_message(
                    "assistant",
                    "I’ve reviewed the readable text in your resume. Here’s what I found:\n\n"
                    + "\n\n".join(details)
                    + "\n\nWould you like a **Text Interview** or a **Video Interview**?",
                )
                st.session_state.stage = "mode"
                st.rerun()
            except (RuntimeError, ValueError) as exc:
                st.error(str(exc))

elif st.session_state.stage == "mode":
    st.subheader("Choose how you would like to practise")
    st.caption(
        "Text is the default. To use live video, you must allow both camera and "
        "microphone access when your browser asks."
    )
    mode = st.radio(
        "Interview format",
        ["Text Interview", "Video Interview"],
        horizontal=True,
        key="mode_choice",
    )
    if mode == "Text Interview":
        preview, timer = st.columns([1.6, 1], vertical_alignment="center")
        with preview:
            portrait, welcome = st.columns([0.45, 1.55], vertical_alignment="center")
            with portrait:
                st.image(INTERVIEWER_AVATAR, width=88)
            with welcome:
                st.markdown(
                    f"**Meet {INTERVIEWER_NAME}**\n\n"
                    f"“Hi {st.session_state.candidate_name}, I’m {INTERVIEWER_NAME}. "
                    "I’ll ask one question at a time. Take a breath and answer in "
                    "your own words.”"
                )
        with timer:
            st.metric("Overall interview time", "10:00")
            st.caption("The countdown starts when you begin.")
    video_consent = True
    if mode == "Video Interview":
        st.caption(
            f"Live video is limited to {AVATAR_MAX_SECONDS} seconds. Your full "
            "interview can continue for up to 10 minutes, with the remaining "
            "questions in text mode."
        )
        video_consent = st.checkbox(
            "I agree to share my role, resume summary, question plan, and live "
            "audio/video with Beyond Presence, and understand camera and microphone "
            "access are required.",
            key="video_consent",
        )
    if st.button("Prepare questions and begin", type="primary"):
        if mode == "Video Interview" and not video_consent:
            st.error(
                "Please consent to the video provider processing before starting video mode."
            )
        else:
            try:
                with st.spinner("Preparing your questions..."):
                    questions = generate_questions(
                        st.session_state.target_role,
                        st.session_state.resume_summary,
                    )
                st.session_state.mode = mode
                st.session_state.questions = questions
                st.session_state.interview_start = time.time()
                st.session_state.question_index = 0
                st.session_state.answers = []
                st.session_state.avatar_start = None
                st.session_state.avatar_fallback = False
                st.session_state.video_url = ""
                st.session_state.video_agent_id = ""
                st.session_state.video_transcript = ""
                st.session_state.video_qa_history = []
                st.session_state.video_conversation_id = ""
                st.session_state.video_wrapup_sent = False
                st.session_state.video_wrapup_error = ""
                st.session_state.user_ended_video_manually = False
                st.session_state.video_auto_handoff_processed = False
                st.session_state.video_handoff_notice_pending = False
                st.session_state.video_handoff_speech_pending = False
                st.session_state.video_finished = False
                st.session_state.avatar_start_status = ""
                st.session_state.interview_deadline_reached = False
                st.session_state.last_video_question = ""
                st.session_state.last_video_question_idx = 0
                st.session_state.video_resume_pending = False
                st.session_state.video_resume_question_index = 0
                session_data = None
                failure_reason = None
                if mode == "Video Interview":
                    with st.spinner("Connecting Nicola’s live video..."):
                        session_data, failure_reason = _connect_live_avatar()
                    st.session_state.avatar_start_status = failure_reason or ""
                add_message("user", f"I choose a {mode.lower()}.")
                if mode == "Text Interview":
                    add_message(
                        "assistant",
                        f"Let’s begin, {st.session_state.candidate_name}. Take your time—"
                        f"there are {len(questions)} questions, and you can finish early. "
                        f"**Question 1:** {questions[0]['question_text']}",
                    )
                else:
                    if session_data:
                        add_message(
                            "assistant",
                            "Your questions are ready, and Nicola is connected. "
                            "Allow camera and microphone access in your browser to "
                            "begin. After the live portion, we’ll continue in text "
                            "from Nicola’s last video question.",
                        )
                    else:
                        add_message(
                            "assistant",
                            "I couldn’t connect Nicola’s live video right now. Your "
                            "questions are ready, and you can continue with the text "
                            "interview.",
                        )
                st.session_state.stage = "interview"
                st.rerun()
            except (RuntimeError, ValueError) as exc:
                st.error(str(exc))

elif st.session_state.stage == "interview":
    if _check_video_deadline():
        _announce_text_restart()

    if st.session_state.mode == "Video Interview":
        monitor_video_wrapup_cue()
        st.subheader("Your video interview")
        if not st.session_state.video_url:
            st.caption(
                "Nicola’s portrait is shown if live video could not connect. Camera "
                "and microphone access are required for a live interview. Live video switches to text after "
                f"{AVATAR_MAX_SECONDS} seconds."
            )
            st.image(INTERVIEWER_AVATAR, width=112)
            if st.session_state.avatar_start_status:
                if st.session_state.avatar_start_status == "busy":
                    st.info(
                        "Nicola is in another live interview right now. You can "
                        "continue with text or try live video again later."
                    )
                    continue_text, try_later = st.columns(2)
                    with continue_text:
                        if st.button("Continue with text"):
                            _continue_in_text_after_video(
                                fallback=False,
                                video_was_started=False,
                            )
                            st.rerun()
                    with try_later:
                        if st.button("Try again later"):
                            with st.spinner("Connecting Nicola’s live video..."):
                                session_data, failure_reason = _connect_live_avatar()
                            st.session_state.avatar_start_status = (
                                failure_reason or ""
                            )
                            st.rerun()
                elif st.session_state.avatar_start_status == "not_configured":
                    st.info(
                        "Live video is not configured yet. In Streamlit Cloud, open "
                        "your app menu → Settings → Secrets and add "
                        "BEY_API_KEY = \"your key\" (or "
                        "BEYOND_PRESENCE_API_KEY = \"your key\"), then save and "
                        "restart the app. Ensure the latest GitHub commit is "
                        "deployed. A local .env file is not used by the deployed "
                        "app. You can continue in text meanwhile."
                    )
                else:
                    st.info(
                        "Nicola’s live video could not connect. You can continue "
                        "with the text interviewer."
                    )
                if (
                    st.session_state.avatar_start_status != "busy"
                    and st.button("Continue with text")
                ):
                    _continue_in_text_after_video(
                        fallback=False,
                        video_was_started=False,
                    )
                    st.rerun()
            else:
                st.info("Nicola’s live video is connecting.")
        else:
            st.caption(
                "Camera and microphone access are required in the player. If you "
                "deny access, update this site’s browser permissions and reload. Live "
                f"video ends after {AVATAR_MAX_SECONDS} seconds; your 10-minute interview continues "
                "in text from Nicola’s last video question."
            )
            st.components.v1.iframe(
                st.session_state.video_url,
                height=560,
                scrolling=False,
            )
            if st.button("End live video and continue in text"):
                st.session_state.user_ended_video_manually = True
                _continue_in_text_after_video()
                st.rerun()
    else:
        question_index = st.session_state.question_index
        questions = st.session_state.questions
        if st.session_state.video_handoff_notice_pending:
            st.info(f"Nicola: “{VIDEO_HANDOFF_LINE}”")
            st.session_state.video_handoff_notice_pending = False
        if st.session_state.video_handoff_speech_pending:
            st.components.v1.html(
                """
                <script>
                if ("speechSynthesis" in window &&
                    "SpeechSynthesisUtterance" in window) {
                    const utterance = new SpeechSynthesisUtterance(
                        "Let's continue with the text interview."
                    );
                    utterance.rate = 0.95;
                    window.speechSynthesis.speak(utterance);
                }
                </script>
                """,
                height=1,
            )
            st.session_state.video_handoff_speech_pending = False
        st.subheader("Your text interview")
        st.image(INTERVIEWER_AVATAR, width=80)
        if st.session_state.avatar_fallback:
            st.info(
                "Nicola is continuing with her portrait in text. Your interview "
                "and scorecard are still available."
            )
        if st.session_state.video_resume_pending:
            st.info(
                "Your video answers are saved, and your overall interview timer "
                "continues without resetting."
            )
        completed_video_questions = sorted(
            (
                item
                for item in st.session_state.video_qa_history
                if item["answer"].strip()
            ),
            key=lambda item: item["question_number"],
        )
        for item in completed_video_questions:
            st.markdown(f"**Question {item['question_number']} (Video):**")
            st.write(item["question"])
            st.write(item["answer"])
        st.caption("Take your time. Answer in your own words; you can finish early.")
        current_question = min(question_index + 1, len(questions))
        st.markdown(
            f'<div class="question-count-pill">Question {current_question} '
            f'of {len(questions)}</div>',
            unsafe_allow_html=True,
        )
        st.progress(current_question / len(questions))
        if question_index < len(questions):
            question_text = questions[question_index]["question_text"]
            if (
                st.session_state.video_resume_pending
                and question_index == st.session_state.last_video_question_idx
                and st.session_state.last_video_question
            ):
                question_text = st.session_state.last_video_question
            with st.form(f"answer_form_{question_index}"):
                st.markdown(f"**Question {current_question}:** {question_text}")
                answer = st.text_area(
                    "Write your answer",
                    height=150,
                    placeholder="A clear example can help explain your experience.",
                    key=f"answer_input_{question_index}",
                )
                submitted = st.form_submit_button("Send answer", type="primary")
            if submitted:
                if not answer.strip():
                    st.error(
                        "Please write an answer. You can also choose to finish early."
                    )
                elif is_candidate_backchannel(answer):
                    st.error(
                        "Please provide a complete interview answer. Short "
                        "acknowledgements and transition phrases do not count as "
                        "answers. You can also choose to finish early."
                    )
                else:
                    question = questions[question_index]
                    st.session_state.answers.append(
                        {
                            "question_id": question["question_id"],
                            "question_number": question_index + 1,
                            "question": question_text,
                            "answer": answer.strip(),
                        }
                    )
                    add_message("user", answer.strip())
                    st.session_state.video_resume_pending = False
                    st.session_state.question_index += 1
                    if st.session_state.question_index < len(questions):
                        next_question = questions[st.session_state.question_index]
                        add_message(
                            "assistant",
                            f"Thank you. "
                            f"**Question {st.session_state.question_index + 1}:** "
                            f"{next_question['question_text']}",
                        )
                    st.rerun()

    if st.session_state.mode != "Video Interview":
        if st.button("End interview and view my scorecard", type="primary"):
            try:
                with st.spinner("Reviewing your answers..."):
                    finished = _finalize_interview()
                if finished:
                    st.rerun()
                else:
                    st.info(
                        "Nicola’s video transcript is still being prepared. Your "
                        "answers are saved; please try again in a moment."
                    )
            except RuntimeError as exc:
                st.error(str(exc))

if st.session_state.stage == "interview":
    monitor_video_completion()
    monitor_interview_deadline()

if st.session_state.result:
    show_results_page()
