#!/usr/bin/env python3
"""Hackathon Radar: a dependency-free web app backed by the TinyFish CLI."""
from __future__ import annotations
import json, os, re, subprocess, time, uuid
from urllib.request import Request, urlopen
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from difflib import SequenceMatcher
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from http.cookies import SimpleCookie
from urllib.parse import parse_qs, quote, urlparse
from threading import Lock

ROOT = Path(__file__).parent
WEB = ROOT / "web"


def load_local_env():
    """Load simple KEY=value entries for local runs without overriding exports."""
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    try:
        for raw_line in env_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, value = line.split("=", 1)
            name, value = name.strip(), value.strip()
            if name and name not in os.environ:
                os.environ[name] = value.strip("\"'")
    except OSError:
        return


load_local_env()
CLI_TIMEOUT = 35
MAX_RESULTS_PER_SOURCE = 8
MAX_SEARCH_PAGES = 2


def bounded_int_setting(name, default, minimum, maximum):
    try:
        return max(minimum, min(maximum, int(os.getenv(name, str(default)))))
    except (TypeError, ValueError):
        return default


# Search and Fetch remain the primary pipeline for every candidate. TinyAgent
# is enrichment, so keep it bounded to prevent a slow browser extraction from
# making the whole multi-source search appear stuck.
MAX_AGENT_RESULTS_PER_SOURCE = bounded_int_setting("TINYFISH_AGENT_RESULTS_PER_SOURCE", 0, 0, 4)
AGENT_TIMEOUT_SECONDS = bounded_int_setting("TINYFISH_AGENT_TIMEOUT_SECONDS", 35, 15, 70)
CACHE_TTL_SECONDS = 15 * 60
CLI_CACHE, CLI_CACHE_LOCK = {}, Lock()
AGENT_AVAILABLE = None
SOURCES = [
    {"name": "Devfolio", "domain": "devfolio.co"},
    {"name": "Unstop", "domain": "unstop.com"},
    {"name": "Luma", "domain": "lu.ma"},
    {"name": "MLH", "domain": "mlh.io"},
    {"name": "HackerEarth", "domain": "hackerearth.com"},
    {"name": "VIT / GDG", "domain": "vit.ac.in"},
    {"name": "Devpost", "domain": "devpost.com"},
    {"name": "Hack Club", "domain": "hackclub.com"},
    {"name": "Eventbrite", "domain": "eventbrite.com"},
    {"name": "Kaggle", "domain": "kaggle.com"},
    {"name": "TechGig", "domain": "techgig.com"},
    {"name": "HackerNoon", "domain": "hackernoon.com"},
]

def source_catalog(custom=None):
    catalog = list(SOURCES)
    for item in custom or []:
        raw = str(item).strip()
        if not raw: continue
        domain = re.sub(r"^https?://", "", raw).split("/")[0].lower()
        if re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", domain) and not any(s["domain"] == domain for s in catalog):
            catalog.append({"name": domain.split(".")[0].replace("-", " ").title(), "domain": domain, "custom": True})
    return catalog

def _json_value(value):
    if isinstance(value, str):
        try: return json.loads(value)
        except json.JSONDecodeError: return value
    return value

def _unwrap_cli(value):
    value = _json_value(value)
    if isinstance(value, dict):
        for key in ("structured_output", "structuredOutput", "output", "result", "data"):
            if key in value and value[key] not in (None, ""):
                candidate = _unwrap_cli(value[key])
                if isinstance(candidate, (dict, list)): return candidate
    return value

def run_cli(args, timeout=CLI_TIMEOUT, cache_ttl=CACHE_TTL_SECONDS, retries=1):
    key = json.dumps(args, sort_keys=True)
    now = time.monotonic()
    with CLI_CACHE_LOCK:
        cached = CLI_CACHE.get(key)
        if cached and now - cached[0] < cache_ttl:
            return cached[1]
    last_error = None
    for attempt in range(retries + 1):
        try:
            proc = subprocess.run(["tinyfish", *args], cwd=ROOT, text=True, capture_output=True,
                                  env=os.environ.copy(), timeout=timeout)
            if proc.returncode:
                raise RuntimeError((proc.stderr or proc.stdout or "TinyFish command failed").strip())
            parsed = _unwrap_cli(proc.stdout)
            if not isinstance(parsed, (dict, list)):
                raise RuntimeError(f"TinyFish returned non-JSON output: {proc.stdout[:300]}")
            with CLI_CACHE_LOCK:
                CLI_CACHE[key] = (time.monotonic(), parsed)
            return parsed
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            last_error = exc
            if attempt < retries:
                time.sleep(.4 * (attempt + 1))
    raise last_error or RuntimeError("TinyFish command failed")

def clean(value):
    if not value: return None
    value = re.sub(r"\s+", " ", value).strip(" -|•")
    return value or None

def source_for(url, fallback, catalog=None):
    host = urlparse(url).netloc.lower()
    return next((s["name"] for s in (catalog or source_catalog()) if s["domain"] in host), fallback["name"])

def parse_date(text):
    for fmt in ("%d %b %Y", "%d %B %Y", "%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(text.strip().replace(",", ""), fmt.replace(",", "" )).replace(tzinfo=timezone.utc).date().isoformat()
        except ValueError: pass
    month_names = "January|February|March|April|May|June|July|August|September|October|November|December"
    for pattern in (rf"\b({month_names})\s+(\d{{1,2}})(?:st|nd|rd|th)?[,]?\s+(20\d{{2}})\b", rf"\b(\d{{1,2}})\s+({month_names})[,]?\s+(20\d{{2}})\b"):
        match = re.search(pattern, text, re.I)
        if match:
            try:
                if match.group(1).isalpha():
                    month, day, year = match.groups()
                else:
                    day, month, year = match.groups()
                month_number = list(__import__('calendar').month_name).index(month.capitalize())
                return datetime(int(year), month_number, int(day), tzinfo=timezone.utc).date().isoformat()
            except (ValueError, IndexError): pass
    for pattern in (r"\b(20\d{2})[-/](\d{1,2})[-/](\d{1,2})\b", r"\b(\d{1,2})[/-](\d{1,2})[/-](20\d{2})\b"):
        match = re.search(pattern, text)
        if match:
            try:
                a, b, c = map(int, match.groups())
                if len(match.group(1)) == 4: return datetime(a, b, c, tzinfo=timezone.utc).date().isoformat()
                return datetime(c, b, a, tzinfo=timezone.utc).date().isoformat()
            except ValueError: pass
    return None

def all_dates(text):
    text = str(text or "")
    patterns = (
        r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December|Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{1,2}(?:st|nd|rd|th)?[,]?\s+20\d{2}\b",
        r"\b\d{1,2}\s+(?:January|February|March|April|May|June|July|August|September|October|November|December|Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)[,]?\s+20\d{2}\b",
        r"\b20\d{2}[-/]\d{1,2}[-/]\d{1,2}\b",
        r"\b\d{1,2}[/-]\d{1,2}[/-]20\d{2}\b",
    )
    return sorted({parsed for pattern in patterns for match in re.finditer(pattern, text, re.I) if (parsed := parse_date(match.group(0)))})

def first_labelled_date(text, labels):
    text = str(text or "")
    label_pattern = "|".join(re.escape(label) for label in labels)
    match = re.search(rf"(?:{label_pattern})[^.\n]{{0,100}}?((?:January|February|March|April|May|June|July|August|September|October|November|December|Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{{1,2}}(?:st|nd|rd|th)?[,]?\s+20\d{{2}}|\d{{1,2}}\s+(?:January|February|March|April|May|June|July|August|September|October|November|December|Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)[,]?\s+20\d{{2}}|20\d{{2}}[-/]\d{{1,2}}[-/]\d{{1,2}})", text, re.I)
    return parse_date(match.group(1)) if match else None

def first_value(value):
    if isinstance(value, list): return first_value(value[0]) if value else None
    if isinstance(value, dict): return first_value(value.get("value") or value.get("text") or value.get("name"))
    return clean(value)

def list_value(value):
    if isinstance(value, list): return [clean(item) for item in value if clean(item)]
    if isinstance(value, str): return [clean(item) for item in re.split(r",|;|\||\n", value) if clean(item)]
    return []

def flatten_text(value):
    if isinstance(value, str): return value
    if isinstance(value, list): return " ".join(flatten_text(item) for item in value)
    if isinstance(value, dict):
        if "text" in value: return flatten_text(value["text"])
        if "children" in value: return flatten_text(value["children"])
        if "items" in value: return flatten_text(value["items"])
        return " ".join(flatten_text(item) for item in value.values())
    return str(value or "")

def fetched_ok(record):
    return isinstance(record, dict) and not record.get("error") and bool(record.get("text") or record.get("title") or record.get("final_url"))

def status_for(text, date):
    lower = text.lower()
    if re.search(r"cancelled|canceled|postponed indefinitely", lower): return "cancelled"
    if re.search(r"registration closed|closed|past hackathon|ended", lower): return "closed"
    today = datetime.now(timezone.utc).date().isoformat()
    month_names = "January|February|March|April|May|June|July|August|September|October|November|December"
    month_tokens = "Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?"
    date_patterns = (rf"\b(?:{month_names}|{month_tokens})\s+\d{{1,2}}(?:st|nd|rd|th)?[,]?\s+20\d{{2}}\b", rf"\b\d{{1,2}}\s+(?:{month_names}|{month_tokens})[,]?\s+20\d{{2}}\b", r"\b20\d{2}[-/]\d{1,2}[-/]\d{1,2}\b", r"\b\d{1,2}[/-]\d{1,2}[/-]20\d{2}\b")
    all_dates = sorted({parsed for pattern in date_patterns for match in re.finditer(pattern, text, re.I) if (parsed := parse_date(match.group(0)))})
    if all_dates and all_dates[-1] < today: return "closed"
    if re.search(r"upcoming|register|registration|opens|join|apply", lower): return "open"
    if date and date < today: return "closed"
    return "unverified"

def derive_status(text, start_date, end_date, deadline, status_hint, fetched, registration_verified):
    today = datetime.now(timezone.utc).date().isoformat()
    hint = str(status_hint or "").lower()
    lower = str(text or "").lower()
    if "cancel" in hint or re.search(r"cancelled|canceled|postponed indefinitely", lower): return "cancelled"
    if deadline and deadline < today: return "closed"
    if end_date and end_date < today: return "closed"
    if "closed" in hint or "ended" in hint or re.search(r"registration closed|applications closed", lower): return "closed"
    if not fetched or not registration_verified: return "unverified"
    if "open" in hint or re.search(r"register|registration|apply|join|open now|upcoming", lower): return "open"
    if start_date and start_date >= today: return "open"
    return "unverified"

def eligibility(profile, text):
    lower, institution = text.lower(), profile.get("institution", "").lower()
    if institution and institution in lower: return "eligible", f"The source mentions {profile['institution']}."
    if re.search(r"open to all|everyone|no restrictions|students|student", lower):
        return "likely eligible", "The source describes the event as open to students or broadly open."
    if re.search(r"invite only|invitation only|employees only|restricted", lower):
        return "not eligible", "The source indicates restricted participation."
    return "unclear", "The source does not provide enough eligibility detail to decide confidently."

def rank_event(event, profile):
    haystack = " ".join(str(event.get(k) or "") for k in ("event_name", "themes", "eligibility_text", "organiser")).lower()
    interests = [x.strip().lower() for x in profile.get("interests", []) if x.strip()]
    matched = [x for x in interests if x in haystack]
    score = min(100, 35 + len(matched) * 15)
    if event["eligibility_label"] in ("eligible", "likely eligible"): score += 20
    if event["status"] == "open": score += 15
    deadline = event.get("registration_deadline")
    if deadline:
        try:
            days = (datetime.fromisoformat(deadline).date() - datetime.now(timezone.utc).date()).days
            if 0 <= days <= 7: score += 10
            elif 0 <= days <= 30: score += 5
        except ValueError: pass
    if event.get("prize_pool"): score += 3
    reasons = (["Interest match: " + ", ".join(matched)] if matched else [])
    if event["eligibility_label"] != "unclear": reasons.append(event["eligibility_reason"])
    if event["status"] == "open": reasons.append("Registration appears open in the live source.")
    return min(score, 100), (reasons or ["Ranked from the available live evidence."])

def dedupe(events):
    output = []
    for event in events:
        duplicate = next((old for old in output if SequenceMatcher(None, event["event_name"].lower(), old["event_name"].lower()).ratio() >= .86 and (event.get("start_date") == old.get("start_date") or event["organiser"].lower() == old["organiser"].lower())), None)
        if not duplicate:
            output.append(event); continue
        duplicate["sources"] = sorted(set(duplicate["sources"] + event["sources"]))
        duplicate["all_source_urls"] = sorted(set(duplicate["all_source_urls"] + event["all_source_urls"]))
        for field in ("registration_url", "registration_deadline", "end_date", "mode", "venue", "region", "team_size", "fee", "prize_pool"):
            if not duplicate.get(field) and event.get(field): duplicate[field] = event[field]
        if duplicate["status"] != "open" and event["status"] == "open" and event.get("registration_verified"): duplicate["status"] = "open"
        duplicate["registration_verified"] = duplicate.get("registration_verified") or event.get("registration_verified", False)
        duplicate["confidence"] = max(duplicate.get("confidence", 0), event.get("confidence", 0))
    return output

EVENT_SCHEMA = {
    "type": "object",
    "properties": {
        "event_name": {"type": "string"}, "organiser": {"type": "string"}, "type": {"type": "string"},
        "start_date": {"type": "string"}, "end_date": {"type": "string"}, "registration_deadline": {"type": "string"},
        "mode": {"type": "string"}, "venue": {"type": "string"}, "region": {"type": "string"},
        "eligibility_text": {"type": "string"}, "team_size": {"type": "string"}, "fee": {"type": "string"},
        "prize_pool": {"type": "string"}, "themes": {"type": "array", "items": {"type": "string"}},
        "event_url": {"type": "string"}, "registration_url": {"type": "string"}, "status": {"type": "string"},
        "evidence": {"type": "string"}, "confidence": {"type": "number"}
    },
    "required": ["event_name", "start_date", "registration_deadline", "event_url", "registration_url"]
}

def search_pages(source, query):
    collected, seen = [], set()
    for page in range(MAX_SEARCH_PAGES):
        data = run_cli(["search", "query", query, "--include-domains", source["domain"], "--page", str(page)], cache_ttl=CACHE_TTL_SECONDS)
        page_results = data.get("results", []) if isinstance(data, dict) else []
        for result in page_results:
            url = result.get("url")
            if url and url not in seen:
                seen.add(url); collected.append(result)
        if len(page_results) < MAX_RESULTS_PER_SOURCE: break
    return collected[:MAX_RESULTS_PER_SOURCE]

def fetch_pages(urls):
    if not urls: return {}
    data = run_cli(["fetch", "content", "get", "--format", "json", "--links", "--per-url-timeout-ms", "12000", *urls], CLI_TIMEOUT + 10, retries=1)
    return {item.get("url"): item for item in data.get("results", []) if isinstance(item, dict) and item.get("url")}

def agent_extract(url, profile):
    global AGENT_AVAILABLE
    if AGENT_AVAILABLE is False: return {}
    goal = ("Read this event page without registering, submitting forms, logging in, or changing anything. "
            "Extract only facts explicitly present on the page. Use ISO dates when possible, otherwise return an empty string. "
            f"The student profile is institution={profile.get('institution')}, year={profile.get('year')}, team size={profile.get('team_size')}. "
            "Return the requested structured fields, preserve eligibility wording, and never guess missing values.")
    args = ["agent", "run", "--url", url, "--sync", "--browser-profile", "lite", "--output-schema", json.dumps(EVENT_SCHEMA), goal]
    try:
        raw = run_cli(args, timeout=AGENT_TIMEOUT_SECONDS, cache_ttl=CACHE_TTL_SECONDS, retries=0)
        AGENT_AVAILABLE = True
        return raw if isinstance(raw, dict) else {}
    except Exception as exc:
        message = str(exc).lower()
        if ("403" in message or "not enabled" in message or "beta" in message
                or "timeout" in message or "timed out" in message):
            AGENT_AVAILABLE = False
        raise

def fallback_fields(evidence, result, profile):
    text = str(evidence or "")
    lower = text.lower()
    dates = all_dates(text)
    fields = {}
    fields["start_date"] = first_labelled_date(text, ["event date", "starts", "start date", "happening"]) or (dates[0] if dates else None)
    fields["end_date"] = first_labelled_date(text, ["end date", "ends", "ending"]) or (dates[1] if len(dates) > 1 else None)
    fields["registration_deadline"] = first_labelled_date(text, ["deadline", "register by", "registration closes", "applications close"])
    for pattern, key in ((r"(?:prize pool|prizes?|worth)\s*[:\-]?\s*([^\.\n]{1,80})", "prize_pool"),
                         (r"(?:registration cost|registration fee|entry fee|fee|cost)\s*[:\-]?\s*([^\.\n]{1,50})", "fee"),
                         (r"(?:team size|team of|teams? of)\s*[:\-]?\s*([^\.\n]{1,35})", "team_size")):
        match = re.search(pattern, text, re.I)
        if match: fields[key] = clean(match.group(1))
    if "hybrid" in lower: fields["mode"] = "hybrid"
    elif "online" in lower or "virtual" in lower: fields["mode"] = "online"
    elif re.search(r"in[- ]person|on[- ]site|offline", lower): fields["mode"] = "on-site"
    host = re.search(r"(?:hosted by|organised by|organized by|presented by)\s+([^\.\n]{2,80})", text, re.I)
    if host: fields["organiser"] = clean(host.group(1))
    fields["themes"] = [interest for interest in profile.get("interests", []) if interest.lower() in lower]
    return fields

def normalise_agent_fields(fields, evidence, result, source, profile, fetched, catalog):
    fields = fields or {}
    title = first_value(fields.get("event_name")) or clean(result.get("title")) or "Untitled event"
    if title.lower() in {"hackathons", "upcoming hackathons", "home", "search"}: title = clean(result.get("snippet")) or title
    start = parse_date(first_value(fields.get("start_date")) or "") or first_labelled_date(evidence, ["event date", "starts", "start date", "happening"])
    end = parse_date(first_value(fields.get("end_date")) or "") or first_labelled_date(evidence, ["end date", "ends", "ending"])
    deadline = parse_date(first_value(fields.get("registration_deadline")) or "") or first_labelled_date(evidence, ["deadline", "register by", "registration closes", "applications close"])
    eligibility_text = first_value(fields.get("eligibility_text")) or clean(result.get("snippet")) or "Not stated"
    label, reason = eligibility(profile, eligibility_text + " " + evidence)
    event_url = first_value(fields.get("event_url")) or result.get("url")
    registration_url = first_value(fields.get("registration_url")) or event_url
    source_name = source_for(event_url or result.get("url", ""), source, catalog)
    return {
        "event_name": title, "organiser": first_value(fields.get("organiser")) or source_name,
        "type": first_value(fields.get("type")) or "Hackathon or technical event", "start_date": start,
        "end_date": end, "registration_deadline": deadline, "mode": first_value(fields.get("mode")) or "unknown",
        "venue": first_value(fields.get("venue")), "region": first_value(fields.get("region")),
        "eligibility_text": eligibility_text, "eligibility_label": label, "eligibility_reason": reason,
        "team_size": first_value(fields.get("team_size")), "fee": first_value(fields.get("fee")),
        "prize_pool": first_value(fields.get("prize_pool")), "themes": list_value(fields.get("themes")) or profile.get("interests", []),
        "event_url": event_url, "registration_url": registration_url, "source_type": source_name,
        "sources": [source_name], "all_source_urls": [url for url in (event_url, registration_url) if url],
        "retrieved_at": datetime.now(timezone.utc).isoformat(), "evidence": first_value(fields.get("evidence")) or clean(result.get("snippet")) or "No evidence returned.",
        "agent_extracted": bool(fields.get("_agent_extracted")), "agent_confidence": fields.get("confidence")
    }

def search_source(source, query, profile, catalog):
    try:
        results = search_pages(source, query)
        urls = [r.get("url") for r in results if r.get("url")]
        fetched = fetch_pages(urls)
        events = []
        for index, result in enumerate(results):
            url = result.get("url")
            page_text = flatten_text(fetched.get(url, {}).get("text", ""))
            evidence = " ".join(filter(None, [result.get("title"), result.get("snippet"), page_text]))
            fields = fallback_fields(evidence, result, profile)
            if index < MAX_AGENT_RESULTS_PER_SOURCE and url:
                try:
                    agent_fields = agent_extract(url, profile)
                    if agent_fields: fields["_agent_extracted"] = True
                    fields.update({key: value for key, value in agent_fields.items() if value not in (None, "", [], {})})
                except Exception as exc: fields["agent_error"] = str(exc)
            event = normalise_agent_fields(fields, evidence, result, source, profile, fetched, catalog)
            registration_url = event["registration_url"]
            if registration_url and registration_url not in fetched:
                try: fetched.update(fetch_pages([registration_url]))
                except Exception: pass
            event["registration_verified"] = bool(registration_url and fetched_ok(fetched.get(registration_url)))
            event["status"] = derive_status(evidence + " " + str(fields), event["start_date"], event["end_date"], event["registration_deadline"], fields.get("status"), fetched_ok(fetched.get(url)), event["registration_verified"])
            confidence = fields.get("confidence")
            event["confidence"] = float(confidence) if isinstance(confidence, (int, float)) else (.9 if fields and event["registration_verified"] else .65 if fetched_ok(fetched.get(url)) else .4)
            event["match_score"], reasons = rank_event(event, profile)
            if event["registration_deadline"]:
                reasons.append(f"Registration deadline: {event['registration_deadline']}.")
            if event["registration_verified"]: reasons.append("Registration link was fetched successfully.")
            else: reasons.append("Registration link could not be verified at retrieval time.")
            event["match_rationale"] = " ".join(reasons)
            if fields.get("agent_error"): event["verification_note"] = "TinyAgent detail extraction failed; showing available search/fetch evidence."
            events.append(event)
        return events, None
    except Exception as exc:
        return [], f"{source['name']}: {exc}"

def build_query(profile):
    interests = ", ".join(profile.get("interests", [])) or "technology"
    mode = profile.get("preferred_mode") or "online, hybrid or on-site"
    region = profile.get("region") or "India"
    return f"upcoming hackathons and technical events for students {interests} {region} {mode} registration deadline prize"

def apply_window(events, window_days):
    today = datetime.now(timezone.utc).date()
    cutoff = today.fromordinal(today.toordinal() + window_days)
    for event in events:
        start = event.get("start_date")
        end = event.get("end_date") or start
        deadline = event.get("registration_deadline")
        known_dates = [value for value in (start, end, deadline) if value]
        event["window_days"] = window_days
        if not known_dates:
            event["in_window"] = True
            event["window_reason"] = "No event date was published; retained for review."
            continue
        event["in_window"] = any(today.isoformat() <= value <= cutoff.isoformat() for value in known_dates)
        event["window_reason"] = f"Default search window: {today.isoformat()} to {cutoff.isoformat()}."
    return [event for event in events if event.get("in_window") or event.get("status") in ("closed", "cancelled")]

def persist_run(result):
    supabase_url, supabase_key = os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_ANON_KEY")
    if not (supabase_url and supabase_key): return
    payload = json.dumps({"id": result["run_id"], "mode": result["mode"], "profile": result["profile"], "events": result["events"], "failures": result["failures"], "retrieved_at": result["retrieved_at"]}).encode()
    try:
        request = Request(supabase_url.rstrip("/") + "/rest/v1/radar_runs", data=payload, method="POST", headers={"apikey": supabase_key, "Authorization": f"Bearer {supabase_key}", "Content-Type": "application/json", "Prefer": "resolution=merge-duplicates"})
        with urlopen(request, timeout=8): pass
    except Exception:
        # Persistence is optional and must never break a live discovery run.
        pass

def create_monitor(payload):
    profile = payload.get("profile") or {}
    query = build_query(profile)
    name = clean(payload.get("name")) or "Hackathon Radar daily scan"
    schedule = clean(payload.get("schedule")) or "CRON_TZ=Asia/Kolkata 0 9 * * *"
    return run_cli(["monitor", "create", "--query", query, "--schedule", schedule, "--name", name,
                    "--purpose", "Find new live hackathons and technical events matching this Hackathon Radar profile.",
                    "--result-limit", "10"], timeout=45, cache_ttl=0, retries=0)

def research_brief(payload):
    profile = payload.get("profile") or {}
    events = payload.get("events") or []
    names = ", ".join(clean(event.get("event_name")) for event in events[:12] if clean(event.get("event_name")))
    query = (f"Create a concise, cited briefing of current hackathons and technical events for a student at "
             f"{profile.get('institution', 'VIT Vellore')} interested in {', '.join(profile.get('interests', [])) or 'technology'} "
             f"in {profile.get('region', 'India')}. Prioritise upcoming deadlines, eligibility, prize pools and official registration links. "
             f"These are the current candidate names to cross-check: {names or 'none'}. Do not invent missing details.")
    return run_cli(["research", "run", "--mode", "deep", query], timeout=90, cache_ttl=0, retries=0)

def search_events(payload):
    try: window_days = max(7, min(180, int(payload.get("window_days") or 60)))
    except (TypeError, ValueError): window_days = 60
    profile = {"institution": clean(payload.get("institution")) or "VIT Vellore", "year": clean(payload.get("year")) or "",
               "team_size": clean(payload.get("team_size")) or "", "interests": payload.get("interests") or ["AI", "web"],
               "preferred_mode": clean(payload.get("preferred_mode")) or "", "region": clean(payload.get("region")) or "India",
               "window_days": window_days}
    mode = payload.get("mode", "hybrid")
    catalog = source_catalog(payload.get("custom_sources"))
    custom_catalog = [source for source in catalog if source.get("custom")]
    requested = catalog if mode == "broad" else catalog[:6] + custom_catalog
    if mode == "target" and payload.get("target_sources"):
        wanted = {x.lower() for x in payload["target_sources"]}
        requested = [s for s in catalog if s["name"].lower() in wanted or s["domain"].lower() in wanted]
        requested += [source for source in custom_catalog if source not in requested]
        requested = requested or catalog[:3]
    events, failures = [], []
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(search_source, source, build_query(profile), profile, catalog) for source in requested]
        for future in as_completed(futures):
            found, failure = future.result(); events.extend(found)
            if failure: failures.append(failure)
    events = dedupe(events)
    events = apply_window(events, window_days)
    events.sort(key=lambda x: (-x["match_score"], x["start_date"] or "9999-99-99", x["event_name"]))
    result = {"run_id": str(uuid.uuid4()), "retrieved_at": datetime.now(timezone.utc).isoformat(), "profile": profile,
              "mode": mode, "window_days": window_days, "events": events, "failures": failures,
              "source_count": len(requested), "source_names": [source["name"] for source in requested]}
    persist_run(result)
    return result

class Handler(BaseHTTPRequestHandler):
    def send_json(self, payload, status=200):
        body = json.dumps(payload).encode(); self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def gmail_session(self, create=False):
        cookies = SimpleCookie(self.headers.get("Cookie", ""))
        cookie = cookies.get("hackathon_radar_gmail_session")
        if cookie: return cookie.value, None
        if not create: return "", None
        session_id = str(uuid.uuid4())
        secure = "; Secure" if os.getenv("APP_BASE_URL", "").startswith("https://") else ""
        return session_id, f"hackathon_radar_gmail_session={session_id}; Path=/; HttpOnly; SameSite=Lax{secure}"

    def send_redirect(self, location, cookie=None):
        self.send_response(302); self.send_header("Location", location)
        if cookie: self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Length", "0"); self.end_headers()

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/health":
            from gmail_integration import configured as gmail_configured
            self.send_json({"ok": True, "supabase_configured": bool(os.getenv("SUPABASE_URL") and os.getenv("SUPABASE_ANON_KEY")), "gmail_configured": gmail_configured()}); return
        if path == "/api/sources": self.send_json({"sources": source_catalog()}); return
        if path == "/api/monitors":
            try: self.send_json(run_cli(["monitor", "list"], timeout=25, cache_ttl=0, retries=0))
            except Exception as exc: self.send_json({"error": str(exc)}, 500)
            return
        if path == "/api/gmail/status":
            from gmail_integration import status as gmail_status
            session_id, _ = self.gmail_session(); self.send_json(gmail_status(session_id)); return
        if path == "/api/gmail/auth":
            try:
                from gmail_integration import begin_auth
                session_id, cookie = self.gmail_session(create=True)
                callback_uri = None
                host = self.headers.get("Host", "")
                configured_uri = os.getenv("GOOGLE_REDIRECT_URI") or os.getenv("APP_BASE_URL", "")
                configured_host = urlparse(configured_uri).netloc
                local_host = host.startswith(("localhost", "127.0.0.1", "[::1]"))
                if local_host and configured_host and configured_host != host:
                    callback_uri = f"http://{host}/api/gmail/callback"
                self.send_redirect(begin_auth(session_id, callback_uri), cookie)
            except Exception as exc: self.send_json({"error": str(exc)}, 500)
            return
        if path == "/api/gmail/callback":
            params = parse_qs(urlparse(self.path).query)
            if params.get("error"): self.send_redirect("/?gmail=denied"); return
            try:
                from gmail_integration import finish_auth
                session_id, cookie = self.gmail_session()
                finish_auth(session_id, params.get("state", [""])[0], params.get("code", [""])[0])
                self.send_redirect("/?gmail=connected", cookie)
            except Exception as exc:
                print(f"Gmail OAuth callback failed: {exc}", flush=True)
                self.send_redirect(f"/?gmail=error&message={quote(str(exc))}")
            return
        if path == "/api/gmail/emails":
            try:
                from gmail_integration import search as gmail_search
                session_id, _ = self.gmail_session(); params = parse_qs(urlparse(self.path).query)
                self.send_json(gmail_search(session_id, params.get("q", [""])[0], max_results=50))
            except PermissionError as exc: self.send_json({"error": str(exc)}, 401)
            except Exception as exc: self.send_json({"error": str(exc)}, 500)
            return
        file = WEB / ("index.html" if path == "/" else path.removeprefix("/"))
        if file.exists() and file.is_file():
            body = file.read_bytes(); self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8" if file.suffix == ".html" else "text/css; charset=utf-8" if file.suffix == ".css" else "application/javascript; charset=utf-8"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); return
        self.send_json({"error": "Not found"}, 404)
    def do_POST(self):
        path = urlparse(self.path).path
        try:
            length = int(self.headers.get("Content-Length", "0")); payload = json.loads(self.rfile.read(length) or "{}")
            if path == "/api/search": self.send_json(search_events(payload)); return
            if path == "/api/research": self.send_json(research_brief(payload)); return
            if path == "/api/monitors": self.send_json(create_monitor(payload)); return
            if path == "/api/gmail/emails":
                from gmail_integration import search as gmail_search
                session_id, _ = self.gmail_session(); self.send_json(gmail_search(session_id, payload.get("query", ""), payload.get("profile") or {}, 50)); return
            if path == "/api/gmail/disconnect":
                from gmail_integration import disconnect
                session_id, _ = self.gmail_session(); disconnect(session_id); self.send_json({"ok": True}); return
            self.send_json({"error": "Not found"}, 404)
        except PermissionError as exc: self.send_json({"error": str(exc)}, 401)
        except subprocess.TimeoutExpired: self.send_json({"error": "A TinyFish source timed out; rerun with fewer sources."}, 504)
        except Exception as exc: self.send_json({"error": str(exc)}, 500)

    def do_DELETE(self):
        path = urlparse(self.path).path
        if not path.startswith("/api/monitors/"):
            self.send_json({"error": "Not found"}, 404); return
        monitor_id = path.rsplit("/", 1)[-1]
        try: self.send_json(run_cli(["monitor", "cancel", monitor_id], timeout=25, cache_ttl=0, retries=0))
        except Exception as exc: self.send_json({"error": str(exc)}, 500)

if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    print(f"Hackathon Radar running at http://127.0.0.1:{port}")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
