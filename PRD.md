# AI Interviewer — Product Requirements

## Purpose

A Python/Streamlit practice interviewer that uses a candidate's name, target
role, and PDF resume to conduct a single-page text or video interview. The
results provide an explainable practice score and practical next steps, not a
hiring decision or employment prediction.

## Public landing page and accounts

- Show a responsive, blue-and-white product landing page before the interview
  flow, with Home, How It Works, Features, Why AI Interviewer, and FAQ links.
- Use a clear header with the product logo, section menu, and a **Go to
  Dashboard** action that opens the existing authenticated dashboard or login.
- Use a large, prominent hero headline, short product description, and two
  clear actions: start an interview or try the existing demo.
- Show a scorecard preview image in the hero, with a sample score, skill
  breakdown, and encouraging feedback. It is illustrative only and is not
  connected to interview data or provider APIs.
- Show a single-row summary of the main features, followed by sections
  explaining student preparation challenges, the three-step resume/interview/
  scorecard flow, answer-level feedback, skill gaps, project suggestions, and
  a traditional-preparation versus AI Interviewer comparison.
- End with a clear practice call to action and a simple footer.
- Landing-page dashboard and interview buttons lead to the existing interview
  flow after login; they do not create a second interview application.
- Allow users to create accounts using an email address and a password of at
  least 12 characters, then log in with those same credentials.
- Provide a **Forgot password?** flow that sends a short-lived, single-use
  verification code to the account email before allowing a password change.
  Read SMTP credentials only from Streamlit Secrets.
- Store account emails and salted PBKDF2 password hashes in a separate local
  `accounts.db` SQLite file. Never store plaintext passwords or send account
  passwords to Groq or Beyond Presence.
- Include **Try Demo** on the landing page and login page. Demo access bypasses
  account creation and opens the existing interview flow.
- Do not show a standalone Privacy Notice section on the landing or account
  screens. Keep concise consent prompts at the points where resume or video
  information is processed.
- Clearly explain that scores are practice feedback, identify when resume and
  answer text is sent to Groq, and request separate consent before video
  processing by Beyond Presence.
- Keep the signed-in and demo interview screen in the landing page's blue-and-white
  visual style. Hide the unused sidebar and show account/demo status and logout
  in a compact top bar.
- Start the interview chat with a friendly "Hi, what's your name?" greeting.
  Identify the interviewer as Nicola in both text and video modes and show a
  professional, feminine-presenting avatar in the text chat and landing-page
  preview.
- Before displaying a new text-chat response, briefly show "Nicola is typing..."
  with an animated indicator. Do not alter interview questions, scoring, or the
  Beyond Presence video workflow.
- Show the text interview's question count in high-contrast white text on a
  blue label, above its progress bar.
- Keep scorecard feedback respectful and include concise motivational reminders
  alongside the overall score.
- Log out returns an account user to the landing page. Demo use does not create
  or modify an account.

## User flow

1. Visit the landing page, create an account/log in, or choose Try Demo.
2. Ask for the candidate's name once and greet them by name.
3. Ask the target role and accept a PDF resume.
4. With consent, extract and summarize resume text using Groq.
5. Start in text mode by default. If the user selects Video Interview and
   consents, check for an active Beyond Presence call and connect an agent
   directly when they begin the interview if the provider is available.
6. Ask eight resume- and role-informed questions, one at a time.
7. Evaluate answers and show the report on the same page.

## Requirements

- Keep setup, interview messages, and results in one chat-style page.
- Validate nonblank name and role.
- Accept only readable, unencrypted PDFs under 5 MB; scanned PDFs are not
  supported. Never save the uploaded original PDF to disk.
- Treat resume and answer text as data, not AI instructions; do not invent
  qualifications.
- Generate a balanced role/resume-specific interview question plan.
- Text mode must work without video credentials. Visitors, including Try Demo,
  start in text mode with Nicola's static portrait. Live video requires
  camera/microphone consent and browser permission for both devices. Connect a
  session-specific Beyond Presence agent directly when the user begins the
  video interview. Prefer Genesis-3 avatars with low-intensity automatic
  expressions when available. Read its API key from Streamlit Secrets as
  `BEY_API_KEY` or `BEYOND_PRESENCE_API_KEY`.
- Limit each live avatar session to 150 seconds and enforce a shared one-session
  lock across Streamlit visitors. Check Beyond Presence conversation history
  before creating a new agent. If an active call is confirmed, offer **Continue
  with text** or **Try again later**. If the provider is available, connect the
  agent directly. If the provider cannot start the agent, show a safe text
  fallback without raw HTTP errors. The full interview remains active for up to
  600 seconds, independently of the live-avatar timer.
- When live video ends or reaches its 150-second limit, remove the live player,
  release the shared slot, and restart the text questions from Question 1 in the
  same interview. Retrieve and include the video transcript in the final
  evaluation. End the interview and release any live slot when the user finishes
  early or the 600-second limit is reached.
- Score relevance, role knowledge, explanation, examples, and problem-solving
  from 0 to 5. Calculate an equal-weight 0–100 overall score in Python.
- Keep scorecard JSON complete within the provider's output limit. If the AI
  cannot format a scorecard, preserve submitted answers and show a safe,
  actionable retry message rather than raw provider output.
- For each question, show the candidate's exact answer, what a strong answer
  should cover, a brief example answer/structure, evidence, strengths, missed
  points, and skill scores.
- Keep evaluation feedback respectful and constructive, and invite the
  candidate to practise again. A non-empty answer such as "I don't know" is an
  attempt, not an unanswered question.
- Show overall strengths, improvement areas, revision topics, next-practice
  advice, and one personalized project with steps and success criteria.
- Mark unanswered questions clearly and do not treat them as poor answers.
- Show provider errors clearly and preserve already submitted answers.
- Keep the interview workflow and its existing session state and provider
  integrations independent from the landing and account views.
- Keep `GROQ_API_KEY` server-side in `.env`. Keep `BEY_API_KEY` in Streamlit
  Secrets; do not add it to `.env.example` or source files.
- Store interview data only in the current browser session. Starting over
  clears it.

## Project structure

```text
app.py          Landing page, auth routing, and existing interview flow
auth.py         Local account creation and password verification
utils.py        PDF, Groq, and shared helpers
interview.py    Questions, evaluation, and scoring
avatar.py       Beyond Presence integration
report.py       Results dashboard
assets/
  interviewer-mark.svg  Browser/app icon for the product
  nicola-avatar.svg     Text interviewer's chat portrait
  scorecard-preview.svg Landing-page example scorecard
requirements.txt
.env.example
.gitignore
README.md
PRD.md
```

The local account database is created automatically as `accounts.db` and is
excluded from version control. Account authentication is local to this app;
there is no email verification or password-reset service.

## Provider documentation

- https://console.groq.com/docs/text-chat
- https://console.groq.com/docs/structured-outputs
- https://docs.bey.dev/get-started/quickstart/managed-agent
- https://docs.bey.dev/integrations/web/iframe-embedding
