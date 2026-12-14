# Hackathon Radar

Hackathon Radar is a live event discovery app for VIT students. It uses the installed TinyFish CLI for runtime search, fetch, browser-agent extraction, optional cited research and scheduled monitoring, then normalizes, de-duplicates, verifies, and ranks results locally.

## Run locally

```bash
cd /home/arhamshah01/coding/tinyfish
python3 app.py
```

Open http://localhost:8000.

The backend reads `TINYFISH_API_KEY` from the environment or TinyFish's local credential store. Never commit a real key.

## Deploy

This is deployable as a small Python web service. Render can use the included `render.yaml` or `Procfile`. Set `TINYFISH_API_KEY`, `SUPABASE_URL`, and `SUPABASE_ANON_KEY` as server-side environment variables. The app uses `PORT` when supplied by the host.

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

The app never registers a student, submits forms, bypasses CAPTCHAs, or invents missing fields.

## Deliberately not used

- TinySet is not used because the core product already returns a structured event table and the dataset API would duplicate the primary search flow.
- TinyBrowser is not used because TinyAgent is sufficient for the read-only page interaction required here; no logged-in or CAPTCHA-protected flow is automated.
- TinyResearch and TinyMonitor are user-triggered because they consume wallet credits; they are not run automatically during every search.
