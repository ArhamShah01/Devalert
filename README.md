# Hackathon Radar

Hackathon Radar is a live event discovery app for VIT students. It uses the installed TinyFish CLI for runtime search, fetch, browser-agent extraction, optional cited research and scheduled monitoring, then normalizes, de-duplicates, verifies, and ranks results locally.

## Run locally

```bash
cd /home/arhamshah01/coding/tinyfish
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python app.py
```

Open http://localhost:8000.

The backend reads `TINYFISH_API_KEY` from the environment or TinyFish's local credential store. Never commit a real key.
For local runs, the app also reads the ignored `.env` file without overriding environment variables already exported by the shell.

## Deploy

This is deployable as a small Python web service. Render can use the included `render.yaml` or `Procfile`. Set `TINYFISH_API_KEY`, `SUPABASE_URL`, and `SUPABASE_ANON_KEY` as server-side environment variables. For inbox radar, also set `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`, and `APP_BASE_URL`. The app uses `PORT` when supplied by the host.

The Supabase integration boundary is prepared in `supabase/schema.sql`; run that SQL in the Supabase SQL editor before adding persistence. The current MVP is safe to run without Supabase and reports whether Supabase variables are configured from `/api/health`.

## Implemented

- Broad, target-source, and hybrid search modes
- Live TinyFish Search across Devfolio, Unstop, Luma, MLH, HackerEarth, VIT/GDG, Devpost, Hack Club, Eventbrite, Kaggle, TechGig and HackerNoon
- Paginated TinyFish Search with session caching and bounded concurrency
- TinyFish Fetch for page evidence, extracted links and registration-link verification
- TinyAgent detail extraction for event metadata, with a read-only goal and no registration or form submission
- Next-30, 60, 90-day and six-month windows, preferred mode, region, institution, year, team-size and interest filters
- Conservative status and eligibility labels, fuzzy duplicate merging with source provenance, urgency-aware ranking and source failure reporting
- JSON, CSV, and iCalendar export
- List and calendar result views
- Configurable dashboard width
- Additional sources plus user-added source domains
- Per-source timeouts, retry-on-transient-failure and bounded concurrency
- Optional TinyResearch cited brief, TinyMonitor daily watch and shareable digest controls
- Optional Supabase run persistence
- Optional Gmail OAuth inbox search with read-only access, deadline extraction, email tags and Gmail detail links

The app never registers a student, submits forms, bypasses CAPTCHAs, or invents missing fields.

## Optional Gmail inbox radar

Hackathon Radar can also scan the user's Gmail for hackathon and competition announcements. It requests only the read-only `gmail.readonly` scope, uses Gmail `messages.list` and `messages.get`, extracts deadlines and links, and labels those records as Gmail leads. It never sends, deletes, archives or labels mail.

### Google Cloud setup

1. Open [Google Cloud Console](https://console.cloud.google.com/) and sign in with the VIT account that will use the inbox search.
2. Create a project named `Devalert` (or choose the existing Hackathon Radar project).
3. Go to **APIs & Services → Library**, search for **Gmail API**, and click **Enable**.
4. Open **OAuth consent screen** (or **Google Auth Platform → Branding**), choose **Internal** when the Google Workspace organisation allows it, and set the app name to `Devalert`.
5. In **Data Access**, add the `gmail.readonly` scope, then save the consent-screen configuration.
6. Go to **Credentials → Create Credentials → OAuth client ID**.

For the deployed Hackathon Radar callback, choose **Web application**, not Desktop app. Add the exact callback URL:

```text
https://your-domain.com/api/gmail/callback
```

For local development, add:

```text
http://localhost:8000/api/gmail/callback
```

Desktop OAuth clients are designed for local loopback applications and do not reliably authorize a hosted HTTPS callback. Downloading the JSON is optional for this app; copy the client ID and client secret into the server environment instead:

```env
GOOGLE_CLIENT_ID=...
GOOGLE_CLIENT_SECRET=...
GOOGLE_REDIRECT_URI=https://your-domain.com/api/gmail/callback
APP_BASE_URL=https://your-domain.com
```

For local-only development, the app also auto-detects `credentials.json` or `client_secret*.json` in the project directory. Keep that file local; it is ignored by Git. You can also set `GOOGLE_CLIENT_FILE` to an explicit path.

If Google reports `invalid_client` or says the client secret is invalid, create or rotate the OAuth client secret in Google Cloud Console, download a fresh JSON file, replace the old local file, and restart the app. The app prefers the newest `client_secret*.json` file.

Install dependencies with `pip install -r requirements.txt`, start or redeploy the app, click `Connect Gmail` in the Inbox Radar panel, approve read-only access, and then click `Scan mail`.

Tokens are held in server memory and are not returned to the browser or written to the repository. The current simple deployment requires reconnecting after a process restart; a multi-user production deployment should add encrypted per-user token storage.

## Deliberately not used

- TinySet is not used because the core product already returns a structured event table and the dataset API would duplicate the primary search flow.
- TinyBrowser is not used because TinyAgent is sufficient for the read-only page interaction required here; no logged-in or CAPTCHA-protected flow is automated.
- TinyResearch and TinyMonitor are user-triggered because they consume wallet credits; they are not run automatically during every search.
