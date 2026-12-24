# AI Interviewer

AI Interviewer is a Streamlit interview-practice app. Visitors can explore a
professional landing page with a scorecard preview, create an
account or log in, or use **Try Demo** without an account. The existing
interview flow accepts a name and target
role, analyzes a PDF resume, offers text or video practice, and provides a
scorecard with question-specific expectations, sample answer approaches,
constructive feedback, and a personalized project idea.
In text and video mode, the interviewer is named Nicola. Text mode shows a brief typing
indicator before each new reply.

## Start on Windows

In VS Code, open **Terminal → New Terminal**, then run:

```powershell
cd C:\Users\Admin\Desktop\AI-Interviewer
python -m venv .venv-app
.\.venv-app\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Edit `.env` and add your Groq API key. For live video, create
`.streamlit\secrets.toml` with this setting:

```toml
BEY_API_KEY = "your_beyond_presence_api_key"
```

Keep that secrets file private; it is excluded from Git. On Streamlit hosting,
add `BEY_API_KEY` in the app's Secrets settings instead. The landing page and
Try Demo do not need an account. Groq is required for resume analysis and
reports; Beyond Presence is only required if a user explicitly starts live
video. Then:

```powershell
streamlit run app.py
```

Open the local URL shown in PowerShell, usually `http://localhost:8501`.
Stop the app with Ctrl+C.

## Project files

- `app.py` — landing page, account screens, and interview flow
- `auth.py` — account creation and password verification
- `utils.py` — PDF processing, resume analysis, and Nicola's chat display
- `interview.py` — question generation, evaluation, and scoring
- `avatar.py` — Beyond Presence video integration
- `report.py` — score and feedback display
- `PRD.md` — requirements and product behaviour
- `assets/interviewer-mark.svg` — app and browser icon
- `assets/nicola-avatar.svg` — portrait shown beside Nicola's text responses
- `assets/scorecard-preview.svg` — illustrative landing-page scorecard image

## Accounts and demo access

Accounts are stored locally in `accounts.db`. Passwords are stored as salted
PBKDF2 hashes, never as readable text. New passwords must be at least 12
characters. The database is excluded from Git. This local account system does
not send verification emails and does not provide password resets. New accounts
must acknowledge the Privacy Notice shown in the app. **Try Demo**
opens the existing interview flow without creating an account.

The app explains that practice scores are not hiring decisions and that resume
text is processed by Groq. Video interviews require separate consent and use
Beyond Presence for live audio/video and transcript processing. Provider data
retention is governed by the providers' own policies. The full interview lasts
at most 10 minutes; live video is optional and capped at 150 seconds. After the
live portion ends, the interview restarts in text at Question 1 and keeps the
video transcript for the final review. A shared one-session lock prevents
simultaneous live avatar sessions, and exhausted or busy video service falls
back to text.

The embedded video does not send its transcript directly to the app; the
server checks Beyond Presence for the completed conversation and retrieves the
transcript automatically. The interview continues after the video ends, and
the scorecard appears when the candidate finishes or the 10-minute limit is
reached. Interview data is held in the current browser session; uploaded PDFs
are not saved to disk.
