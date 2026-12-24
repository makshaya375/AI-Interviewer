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

   # Optional: enables Forgot password email codes
   SMTP_HOST = "smtp.gmail.com"
   SMTP_PORT = 587
   SMTP_USERNAME = "your_sender_email"
   SMTP_PASSWORD = "your_email_provider_app_password"
   SMTP_SENDER = "your_sender_email"
   ```

   `BEY_API_KEY` is the recommended name. The app also accepts
   `BEYOND_PRESENCE_API_KEY` in Streamlit Secrets for compatibility. Save the
   secrets and restart the deployed app after updating them.
   Password reset also accepts optional `SMTP_USE_TLS` and `SMTP_USE_SSL`
   boolean settings; defaults are TLS on and SSL off. Use an email-provider
   app password where required, not your personal account password.

   These are Streamlit Cloud secrets; local `.env` or
   `.streamlit\secrets.toml` files are not uploaded with the app.

Groq is needed for resume analysis and scorecards. Beyond Presence is only
needed when a candidate chooses **Video Interview**. Live video requires
camera and microphone permission. Never put real keys in the repository,
README, or `.env.example`.

## Video session behaviour

After the candidate chooses **Video Interview** and begins, the app checks for
an ongoing Beyond Presence call and connects the agent if the slot is free. If
another call is active, the candidate can continue in text or try the video
again later. The app also prevents overlapping starts from its own visitors.
After 150 seconds of live video, the app returns to text at Question 1; the
overall interview can continue for up to 10 minutes, and the video transcript
is included in the final evaluation when available.

## Accounts and data

Accounts use a local SQLite database. Passwords are stored as salted PBKDF2
hashes. Forgot password sends a short-lived, one-time code by email and
requires the SMTP secrets above. This account system does not provide email
verification and is intended for a project/demo, not as a production identity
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
- `auth.py` — local account creation, sign-in, and email password resets
- `avatar.py` — Beyond Presence live-video integration
- `interview.py` — question generation and answer evaluation
- `utils.py` — resume processing and shared helpers
- `report.py` — scorecard and feedback display
- `PRD.md` — product requirements
- `assets/` — app logo and interviewer/scorecard illustrations
