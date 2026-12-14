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

## Product architecture

Hackathon Radar is intentionally a small Python service with a static browser client.

~~~~text
Browser
  └─ web/index.html + web/app.js + web/styles.css
       │
       │ JSON over HTTP
       v
Python HTTP server
  ├─ TinyFish orchestration
  ├─ event normalization and fallback extraction
  ├─ duplicate merging and ranking
  ├─ optional Supabase persistence
  └─ optional Gmail OAuth and inbox parsing
       │
       ├─ tinyfish CLI
       ├─ Supabase REST API
       └─ Gmail API
~~~~

The browser never receives the TinyFish API key or Google client secret. The server invokes external services and returns only the normalized data needed by the interface.

## Complete feature inventory

### Search experience

- Profile-driven query generation from interests, region, mode, and student context.
- Broad, selected-source, and hybrid source modes.
- Built-in source catalog plus custom domain input.
- Select all for the interest checklist.
- Select all for the source checklist.
- 30-day, 60-day, 90-day, and six-month windows.
- Current-month calendar default.
- Search results filtered without another network request.
- Status filtering after retrieval.
- Search cancellation using AbortController.
- Controls disabled while the search is in progress.
- A rotating loader that appears only after the search is submitted and stops when it finishes or is cancelled.

### Event data quality

- Search pagination with bounded page count.
- Per-source timeout handling.
- Retry for transient TinyFish CLI failures.
- Bounded concurrency across sources.
- TinyFish Fetch evidence and extracted links.
- TinyAgent structured extraction when available.
- Local regex/date fallback extraction when agent extraction is unavailable.
- Registration link verification.
- Conservative open, closed, cancelled, and unverified status derivation.
- Conservative eligibility classification.
- Fuzzy duplicate detection using event name plus date or organiser.
- Source provenance retained after duplicate merging.
- Match score and human-readable match rationale.
- Failed source names returned in the search response.

### Planning and export

- List view for comparing many opportunities.
- Calendar view with fixed-size day cells.
- Compact event previews in calendar cells.
- Detail modal for calendar events.
- Month navigation.
- JSON export for programmatic use.
- CSV export for spreadsheets.
- ICS export for calendar applications.
- Copyable digest for sharing.
- Optional cited brief from TinyResearch.
- Optional daily monitor from TinyMonitor.

### Email discovery

- Gmail OAuth with read-only scope.
- Connected email address shown in the dashboard.
- Default keyword query for hackathons and competitions.
- Optional user-provided Gmail query.
- Parsing of subject, sender, body, HTML, links, dates, deadlines, and message ID.
- Gmail message deep link and external registration link.
- Gmail records are clearly marked as unverified leads until the user confirms the linked event page.

## How a normal search works

1. The browser sends the profile and selected source options to POST /api/search.
2. The backend creates a search phrase from the profile.
3. The source catalog is resolved, including any valid custom domains.
4. A bounded thread pool starts one source task at a time.
5. Each task calls TinyFish Search for up to two pages.
6. Candidate URLs are deduplicated within that source.
7. Candidate pages are fetched through TinyFish Fetch.
8. Fetch evidence and links are passed to TinyAgent when available.
9. If TinyAgent is unavailable, local fallback parsing extracts dates and common fields.
10. Fields are normalized into the event schema.
11. Status and eligibility are derived from published evidence.
12. Similar events are merged while preserving source URLs.
13. Events are filtered to the requested time window.
14. Results are ranked by match score and deadline relevance.
15. The completed run is optionally written to Supabase.
16. The browser renders summary metrics, cards, or the calendar.

A result can therefore be useful even when one extraction stage fails. The UI shows an unverified status or source failure rather than silently presenting an unsupported fact.

## Recreate from scratch

### Prerequisites

- Python 3.10 or newer.
- Node.js and npm, for installing or running the TinyFish CLI setup.
- A TinyFish account and API key.
- Optional: a Supabase project.
- Optional: a Google Cloud project with Gmail API enabled.

### Install the application

~~~~bash
git clone <repository-url>
cd tinyfish
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
~~~~

### Connect TinyFish

Use a shell on the machine where the app will run. Keep the key in an environment variable:

~~~~bash
export TINYFISH_API_KEY='<your-tinyfish-api-key>'

npx -y @tiny-fish/cli@latest connect \
  --all \
  --api-key "$TINYFISH_API_KEY" \
  --skip-launch \
  --url "https://agent.tinyfish.ai/mcp"

npx -y @tiny-fish/cli@latest doctor --pretty
~~~~

The connect command may pause for a browser sign-in that only the account owner can complete. Complete the sign-in, then run doctor. If doctor reports repairs, apply them in the order shown and run doctor again.

The application itself expects this command to work from the project directory:

~~~~bash
tinyfish --help
~~~~

If the binary is not on PATH, install it using the TinyFish instructions for the target environment or use a deployment image that includes it. The server cannot perform live discovery without the CLI.

### Configure and run

Create a local .env file or export the variables:

~~~~env
TINYFISH_API_KEY=<your-tinyfish-api-key>
SUPABASE_URL=https://<project-ref>.supabase.co
SUPABASE_ANON_KEY=<server-side-anon-key>
GOOGLE_CLIENT_ID=<google-client-id>
GOOGLE_CLIENT_SECRET=<google-client-secret>
GOOGLE_REDIRECT_URI=http://localhost:8000/api/gmail/callback
APP_BASE_URL=http://localhost:8000
~~~~

Only TINYFISH_API_KEY is needed for the core search. Start the server:

~~~~bash
.venv/bin/python app.py
~~~~

Then open http://localhost:8000.

### Configure Supabase

Run supabase/schema.sql in the Supabase SQL editor. Add SUPABASE_URL and SUPABASE_ANON_KEY to the server environment. The app writes completed runs through the Supabase REST endpoint.

Supabase persistence is best-effort. Missing or unavailable Supabase configuration does not stop a live search.

### Configure Gmail

1. Enable Gmail API in Google Cloud.
2. Configure the OAuth consent screen.
3. Add the Gmail read-only scope.
4. Create a Web application OAuth client for a deployed app.
5. Add the exact callback URL ending in /api/gmail/callback.
6. Configure GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_REDIRECT_URI, and APP_BASE_URL.
7. Restart the server.
8. Click Connect Gmail.
9. Approve read-only access.
10. Confirm that the connected address appears in the Inbox Radar panel.
11. Click Scan mail.

For local development, credentials.json or client_secret*.json can be placed in the project root. The application prefers the newest client_secret file. These files must remain untracked.

## TinyFish integration reference

The main integration lives in app.py.

### CLI wrapper

run_cli centralizes:

- environment forwarding;
- JSON parsing;
- nested output unwrapping;
- short-lived in-memory caching;
- timeout handling;
- one retry for normal search and fetch calls;
- error propagation for the UI.

The wrapper prevents the browser from having to understand TinyFish response shapes.

### Search and fetch functions

search_pages performs source-restricted Search calls and collects unique URLs.

fetch_pages sends the candidate URLs to Fetch with links enabled. Registration verification is based on whether the page and link evidence can be retrieved.

### Agent extraction

agent_extract sends the page URL, profile context, read-only goal, and EVENT_SCHEMA to TinyAgent. The schema asks for event name, dates, deadline, eligibility, team size, fee, prize pool, themes, URLs, status, evidence, and confidence.

normalise_agent_fields merges agent fields with search and fetch evidence. Empty agent values are not filled with guesses.

Search and Fetch run for every selected source and candidate. TinyAgent is an optional enrichment step and is disabled by default, so a slow browser extraction cannot block the main search. Fetched page evidence and local fallback parsing still produce results. Enable bounded agent enrichment with server-side variables:

~~~~env
TINYFISH_AGENT_RESULTS_PER_SOURCE=0
TINYFISH_AGENT_TIMEOUT_SECONDS=35
~~~~

Set TINYFISH_AGENT_RESULTS_PER_SOURCE=1 when agent enrichment is wanted for one candidate per source.

The result-count setting is capped at four and the timeout is capped at 70 seconds. If an agent extraction times out, later candidates use the fallback pipeline instead of repeatedly waiting on the same unavailable agent path.

### Local normalization

The local pipeline owns:

- date parsing;
- status derivation;
- eligibility labels;
- match scoring;
- duplicate merging;
- time-window filtering;
- source provenance.

This makes the final result predictable and lets the app degrade gracefully if TinyAgent is unavailable.

### Optional user-triggered tools

research_brief calls TinyResearch only when the user clicks Cited brief.

create_monitor calls TinyMonitor only when the user clicks Watch daily. The default schedule is 09:00 in Asia/Kolkata, and the current profile becomes the monitor query.

The monitor endpoints expose list, create, and cancel operations. Monitor ownership and durable user authentication are future production work.

## API contract summary

### POST /api/search

Request fields:

~~~~json
{
  "mode": "hybrid",
  "institution": "VIT Vellore",
  "year": "3",
  "team_size": "2-4",
  "window_days": "60",
  "preferred_mode": "online",
  "region": "India",
  "interests": ["AI", "Web"],
  "target_sources": ["Devfolio", "MLH"],
  "custom_sources": ["example.org"]
}
~~~~

The response includes run_id, retrieved_at, profile, mode, window_days, events, failures, source_count, and source_names.

### POST /api/gmail/emails

Request fields:

~~~~json
{
  "query": "from:organiser@example.com newer_than:90d",
  "profile": {
    "institution": "VIT Vellore",
    "interests": ["AI", "Web"],
    "region": "India"
  }
}
~~~~

The response includes the effective Gmail query, email count, normalized email events, source, and retrieval time.

## Deployment notes

The repository contains render.yaml and Procfile. A deployment must provide a Python runtime and a TinyFish CLI executable. The current Render build command installs Python requirements; it does not install a TinyFish binary automatically.

Set these as server-side variables:

~~~~text
TINYFISH_API_KEY
SUPABASE_URL
SUPABASE_ANON_KEY
GOOGLE_CLIENT_ID
GOOGLE_CLIENT_SECRET
GOOGLE_REDIRECT_URI
APP_BASE_URL
~~~~

Only TINYFISH_API_KEY is required for live event search. Supabase and Gmail variables are optional.

For a deployed Gmail flow, use a Web application OAuth client and set:

~~~~text
GOOGLE_REDIRECT_URI=https://your-domain.example/api/gmail/callback
APP_BASE_URL=https://your-domain.example
~~~~

The callback URI in Google Cloud must match exactly. Do not use a Desktop OAuth client for a hosted HTTPS callback.

Before a public launch, add application authentication, per-user Supabase policies, encrypted Gmail token storage, request rate limits, and a background queue for long TinyFish jobs.

## Troubleshooting

### TinyFish

Symptom: tinyfish command not found.

Fix: install or connect the TinyFish CLI in the same runtime that starts app.py, then verify tinyfish --help.

Symptom: search returns source failures.

Fix: inspect the failure text in the summary, verify the TinyFish session and API key, then retry with fewer sources. A single source failure should not prevent other sources from returning.

Symptom: the loader is visible before search.

Expected behavior: the loader should have the hidden class on initial page load and appear only after Scan the web is clicked.

### Gmail

Symptom: Gmail dependencies are missing.

Fix:

~~~~bash
.venv/bin/pip install -r requirements.txt
~~~~

Restart the application after installing.

Symptom: invalid_client or invalid client secret.

Fix: rotate or recreate the OAuth client secret, download a fresh client configuration, update the server environment or local JSON, and restart.

Symptom: invalid_grant: Missing code verifier.

Fix: restart the server, start a new Connect Gmail flow, and complete it without reusing an old callback URL. The application stores the PKCE verifier with the OAuth state.

Symptom: redirect_uri_mismatch.

Fix: add the exact callback URL for the environment to the Google OAuth client. Check localhost versus 127.0.0.1, HTTP versus HTTPS, port, and path.

Symptom: Gmail shows connected, but Scan mail fails after a restart.

Expected behavior for the MVP: Gmail credentials are held in memory. Reconnect Gmail after a process restart. Persistent encrypted token storage is required for production.

### Supabase

Symptom: the app runs but no run is persisted.

Fix: verify SUPABASE_URL and SUPABASE_ANON_KEY, run supabase/schema.sql, and inspect the Supabase table and API logs. Persistence errors are intentionally not allowed to break search.

### Calendar

Symptom: the calendar opens on an old year or the wrong month.

Expected behavior: switching to calendar view resets the month to the current local month. Events without a start date are omitted from the calendar and remain visible in list view.

## Verification checklist

Run the static checks:

~~~~bash
PYTHONPATH=. .venv/bin/python -m py_compile app.py gmail_integration.py
node --check web/app.js
git diff --check
~~~~

Then verify manually:

1. Start the app and open the dashboard.
2. Run a search with the default profile.
3. Confirm the loader appears only after submission.
4. Confirm filters are disabled while the search is active.
5. Confirm Stop searching returns the UI to an idle state.
6. Confirm results show source, status, eligibility, dates, deadline, mode, prize, team size, and themes.
7. Confirm list and calendar views use the same event data.
8. Confirm the calendar opens on the current month.
9. Click a calendar event and confirm the detail modal opens.
10. Export JSON, CSV, and ICS.
11. If Gmail is configured, connect it and confirm the email address appears.
12. Scan mail and confirm Gmail leads include a Gmail link and external link when present.
13. If Supabase is configured, confirm a radar_runs row is created.
14. Stop the server and verify that a subsequent request fails cleanly, then restart it.

## Security and data boundaries

- Keep TinyFish and Google secrets on the server.
- Never put API keys in web/app.js, web/index.html, or a public repository.
- Keep OAuth client JSON files out of version control.
- Gmail uses only gmail.readonly.
- Gmail tokens are currently in process memory and are cleared on restart or disconnect.
- TinyFish tasks are instructed to be read-only.
- The app never registers, submits forms, logs into event platforms, bypasses CAPTCHA, or changes external pages.
- Missing source fields remain missing or are marked unclear.
- Supabase policies in the prototype are intentionally permissive and must be tightened for a public deployment.

## Suggested production roadmap

1. Add user authentication and per-user result ownership.
2. Store Gmail refresh tokens encrypted at rest.
3. Replace the in-memory CLI cache with a durable job/cache layer.
4. Move long TinyFish searches and monitors to background workers.
5. Add authenticated Supabase RLS policies.
6. Add rate limiting and abuse protection.
7. Add extraction fixtures and regression tests for source layouts.
8. Add source health metrics and retry visibility.
9. Add saved events and notification preferences.
10. Add a review workflow for Gmail leads before they enter a user's saved calendar.
