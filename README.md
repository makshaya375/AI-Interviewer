# AI Interviewer

AI Interviewer is a Streamlit app for interview practice. Candidates can try
the demo, create an account, or log in; upload a resume; practise by text; and
review a supportive scorecard with suggested next steps. Nicola's live video
interview is optional.

## Features

- Resume-based interview questions for the candidate's target role
- Text interview with Nicola's static portrait
- Optional Beyond Presence live video, capped at 150 seconds
- A 10-minute maximum interview, with text practice continuing after live video
- Question-by-question feedback, skill-gap analysis, and project suggestions
- Landing page, account creation, sign-in, and Try Demo

## Run locally on Windows

Open a PowerShell terminal in the project folder and run:

```powershell
python -m venv .venv-app
.\.venv-app\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Edit `.env` and set your Groq key:

```text
GROQ_API_KEY=your_groq_api_key
```

Live video is optional. To enable it locally, create
`.streamlit\secrets.toml` and add:

```toml
BEY_API_KEY = "your_beyond_presence_api_key"
```

Run the app:

```powershell
streamlit run app.py
```

Open the local URL printed in the terminal, usually
`http://localhost:8501`. Stop the app with Ctrl+C.

## Publish to GitHub and deploy

1. Push the project source to a GitHub repository.
2. Before committing, run `git status --short`. Do not commit `.env`,
   `.streamlit\secrets.toml`, API keys, or `accounts.db`. The project's
   `.gitignore` excludes these local files.
3. In Streamlit Community Cloud, create an app from the GitHub repository and
   select `app.py` as the main file.
4. In the deployed app's **Settings → Secrets**, add the keys your deployment
   needs:

   ```toml
   GROQ_API_KEY = "your_groq_api_key"
   BEY_API_KEY = "your_beyond_presence_api_key"
   ```

Groq is needed for resume analysis and scorecards. Beyond Presence is only
needed when a candidate chooses **Start live video**. Never put real keys in
the repository, README, or `.env.example`.

## Video session behaviour

The app checks Beyond Presence conversation history before creating a live
session. If Nicola is already in a call, the candidate can continue with text
or try live video later. Otherwise, the app attempts to start the call. If live
video cannot start, text practice remains available. After 150 seconds of live
video, the app returns to text at Question 1; the overall interview can
continue for up to 10 minutes, and the video transcript is included in the
final evaluation when available.

## Accounts and data

Accounts use a local SQLite database. Passwords are stored as salted PBKDF2
hashes. This account system does not provide email verification or password
resets and is intended for a project/demo, not as a production identity
provider. On hosted platforms, local database files may not persist across
restarts or redeployments.

Interview details are kept in the active Streamlit session and are not saved
to the account database. The original uploaded PDF is not saved to disk.
Resume text and answers are sent to Groq for preparation and evaluation. If
live video is enabled, the required interview context and live audio/video are
also processed by Beyond Presence. Review provider privacy policies before
using the app with sensitive information.

## Project files

- `app.py` — landing page, account screens, and interview flow
- `auth.py` — local account creation and password verification
- `avatar.py` — Beyond Presence live-video integration
- `interview.py` — question generation and answer evaluation
- `utils.py` — resume processing and shared helpers
- `report.py` — scorecard and feedback display
- `PRD.md` — product requirements
- `assets/` — app logo and interviewer/scorecard illustrations
