"""Optional Gmail read-only integration for Hackathon Radar.

Tokens are kept in memory and keyed by an HttpOnly session cookie. This keeps
the default deployment simple and avoids writing Gmail refresh tokens to the
repository or browser. A production multi-user deployment should replace the
in-memory store with encrypted server-side storage.
"""
from __future__ import annotations

import base64
import html
import json
import os
import re
import secrets
import time
from datetime import datetime, timezone
from email.header import decode_header
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlencode

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
SESSION_COOKIE = "hackathon_radar_gmail_session"
STATE_TTL_SECONDS = 10 * 60
DEFAULT_KEYWORDS = [
    "hackathon", "hack", "devpost", "competition", "contest", "challenge",
    "ideathon", "datathon", "buildathon", "smart india", "SIH", "MLH",
    "IEEE", "ACM", "register now", "deadline", "submit project"
]
_states: dict[str, tuple[str, float, str | None]] = {}
_credentials: dict[str, object] = {}
_client_configs: dict[str, dict] = {}
_redirect_overrides: dict[str, str] = {}


def _local_client_config() -> dict | None:
    candidates = []
    configured_file = os.getenv("GOOGLE_CLIENT_FILE")
    if configured_file:
        candidates.append(Path(configured_file))
    project_dir = Path(__file__).resolve().parent
    client_files = sorted(project_dir.glob("client_secret*.json"), key=lambda path: path.stat().st_mtime, reverse=True)
    candidates.extend([project_dir / "credentials.json", *client_files])
    for path in candidates:
        try:
            if not path.is_file():
                continue
            raw = json.loads(path.read_text(encoding="utf-8"))
            key = "web" if raw.get("web") else "installed" if raw.get("installed") else ""
            section = raw.get(key)
            if section and section.get("client_id") and section.get("client_secret"):
                return {key: dict(section)}
        except (OSError, ValueError, TypeError):
            continue
    return None


def _client_config_for(session_id: str | None = None) -> dict | None:
    client_id, client_secret = os.getenv("GOOGLE_CLIENT_ID"), os.getenv("GOOGLE_CLIENT_SECRET")
    if client_id and client_secret:
        return {"web": {"client_id": client_id, "client_secret": client_secret,
                         "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                         "token_uri": "https://oauth2.googleapis.com/token",
                         "redirect_uris": [redirect_uri(session_id)]}}
    return _client_configs.get(session_id or "") or _local_client_config()


def configured(session_id: str | None = None) -> bool:
    return bool(_client_config_for(session_id))


def redirect_uri(session_id: str | None = None) -> str:
    if session_id and session_id in _redirect_overrides:
        return _redirect_overrides[session_id]
    return os.getenv("GOOGLE_REDIRECT_URI") or (
        os.getenv("APP_BASE_URL", "http://localhost:8000").rstrip("/") + "/api/gmail/callback"
    )


def _client_config(session_id: str) -> dict:
    config = _client_config_for(session_id)
    if not config:
        return {}
    config = {key: dict(value) for key, value in config.items()}
    key = "web" if config.get("web") else "installed"
    section = config.get(key) or {}
    section["redirect_uris"] = [redirect_uri(session_id)]
    config[key] = section
    return config


def _flow(session_id: str, state: str | None = None):
    if not configured(session_id):
        raise RuntimeError("Gmail is not configured. Set Google OAuth environment variables or add a client JSON file.")
    try:
        from google_auth_oauthlib.flow import Flow
    except ImportError as exc:
        raise RuntimeError("Gmail dependencies are missing. Install requirements.txt and restart the app.") from exc
    flow = Flow.from_client_config(_client_config(session_id), scopes=SCOPES, state=state)
    flow.redirect_uri = redirect_uri(session_id)
    return flow


def begin_auth(session_id: str, callback_uri: str | None = None) -> str:
    if callback_uri:
        _redirect_overrides[session_id] = callback_uri
    state = secrets.token_urlsafe(32)
    flow = _flow(session_id, state)
    url, _ = flow.authorization_url(access_type="offline", include_granted_scopes="true", prompt="consent")
    # google-auth-oauthlib generates a PKCE verifier while building the
    # authorization URL. Persist it with the state so the callback can use
    # the exact same verifier when exchanging the authorization code.
    _states[state] = (session_id, time.time(), flow.code_verifier)
    return url


def finish_auth(session_id: str, state: str, code: str) -> None:
    record = _states.pop(state, None)
    if not record or record[0] != session_id or time.time() - record[1] > STATE_TTL_SECONDS:
        raise RuntimeError("Gmail authorization expired or failed state validation. Start again.")
    code_verifier = record[2]
    flow = _flow(session_id, state)
    flow.code_verifier = code_verifier
    flow.fetch_token(code=code)
    _credentials[session_id] = flow.credentials


def _get_credentials(session_id: str):
    credentials = _credentials.get(session_id)
    if not credentials:
        return None
    if getattr(credentials, "expired", False) and getattr(credentials, "refresh_token", None):
        try:
            from google.auth.transport.requests import Request
            credentials.refresh(Request())
        except Exception:
            _credentials.pop(session_id, None)
            return None
    return credentials if getattr(credentials, "valid", False) else None


def _service(session_id: str):
    credentials = _get_credentials(session_id)
    if not credentials:
        raise PermissionError("Connect Gmail before scanning your inbox.")
    try:
        from googleapiclient.discovery import build
    except ImportError as exc:
        raise RuntimeError("Gmail dependencies are missing. Install requirements.txt and restart the app.") from exc
    return build("gmail", "v1", credentials=credentials, cache_discovery=False)


def status(session_id: str) -> dict:
    if not configured(session_id): return {"configured": False, "connected": False}
    credentials = _get_credentials(session_id)
    if not credentials: return {"configured": True, "connected": False}
    try:
        profile = _service(session_id).users().getProfile(userId="me").execute()
        return {"configured": True, "connected": True, "email": profile.get("emailAddress")}
    except Exception:
        _credentials.pop(session_id, None)
        return {"configured": True, "connected": False}


def disconnect(session_id: str) -> None:
    _credentials.pop(session_id, None)
    _client_configs.pop(session_id, None)
    _redirect_overrides.pop(session_id, None)


def _decode_header(value: str) -> str:
    output = []
    for fragment, encoding in decode_header(value or ""):
        if isinstance(fragment, bytes):
            output.append(fragment.decode(encoding or "utf-8", errors="replace"))
        else:
            output.append(fragment)
    return "".join(output).strip()


def _decode_body(data: str) -> str:
    if not data: return ""
    padded = data + "=" * (-len(data) % 4)
    try: return base64.urlsafe_b64decode(padded).decode("utf-8", errors="replace")
    except Exception: return ""


def _strip_html(value: str) -> str:
    value = re.sub(r"<br\s*/?>", "\n", value or "", flags=re.I)
    value = re.sub(r"</p\s*>", "\n", value, flags=re.I)
    value = re.sub(r"<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", html.unescape(value)).strip()


def _body(payload: dict) -> tuple[str, str]:
    plain, markup = [], []
    def visit(part: dict):
        mime, body = part.get("mimeType", ""), part.get("body", {})
        data = _decode_body(body.get("data", ""))
        if mime == "text/plain" and data: plain.append(data)
        elif mime == "text/html" and data: markup.append(data)
        for child in part.get("parts", []) or []: visit(child)
    visit(payload)
    text = "\n".join(plain).strip() or _strip_html("\n".join(markup))
    return text, "\n".join(markup).strip()


def _urls(text: str) -> list[str]:
    found = re.findall(r"https?://[^\s<>\"')]+", text or "")
    return list(dict.fromkeys(item.rstrip(".,;:!?)]}") for item in found))


def _gmail_query(custom_query: str) -> str:
    keyword_query = " OR ".join(f'"{keyword}"' for keyword in DEFAULT_KEYWORDS)
    base = f"({keyword_query}) newer_than:365d"
    custom_query = (custom_query or "").strip()
    return f"{base} {custom_query}" if custom_query else base


def _event_from_message(message: dict, profile: dict) -> dict:
    # Imported lazily to avoid a module cycle while app.py is starting.
    from app import all_dates, clean, first_labelled_date
    headers = {item.get("name", "").lower(): _decode_header(item.get("value", ""))
               for item in message.get("payload", {}).get("headers", [])}
    body_text, body_html = _body(message.get("payload", {}))
    subject = headers.get("subject") or "Hackathon opportunity from Gmail"
    combined = f"{subject}\n{body_text}"
    tags = [keyword for keyword in DEFAULT_KEYWORDS if keyword.lower() in combined.lower()]
    deadline = first_labelled_date(combined, [
        "deadline", "last date", "due", "closes", "close", "ends", "submit by",
        "register by", "applications close", "application closes", "closing date",
    ])
    dates = all_dates(combined)
    start_date = next((date for date in dates if date != deadline), None)
    sender = headers.get("from", "")
    sender_name = re.sub(r"\s*<[^>]+>", "", sender).strip() or sender
    today = datetime.now(timezone.utc).date().isoformat()
    status = "closed" if deadline and deadline < today else "unverified"
    mail_status = "new"
    if deadline:
        try:
            days = (datetime.fromisoformat(deadline).date() - datetime.now(timezone.utc).date()).days
            mail_status = "urgent" if days <= 7 else "upcoming" if days >= 0 else "closed"
        except ValueError: pass
    links = [url for url in _urls(body_text + " " + body_html) if "mail.google.com" not in url]
    message_id = message.get("id", "")
    mail_url = f"https://mail.google.com/mail/u/0/#all/{message_id}"
    interest_tags = [interest for interest in profile.get("interests", []) if interest.lower() in combined.lower()]
    evidence = re.sub(r"\s+", " ", body_text).strip()[:600]
    return {
        "event_name": subject, "organiser": sender_name, "type": "Email opportunity",
        "start_date": start_date, "end_date": None, "registration_deadline": deadline,
        "mode": "unknown", "venue": None, "region": None, "eligibility_text": "Not stated",
        "eligibility_label": "unclear", "eligibility_reason": "Email evidence needs confirmation on the linked event page.",
        "team_size": None, "fee": None, "prize_pool": None, "themes": interest_tags or tags[:3],
        "event_url": mail_url, "registration_url": links[0] if links else mail_url,
        "sources": ["Gmail"], "all_source_urls": [mail_url] + links, "source_type": "Gmail message",
        "retrieved_at": datetime.now(timezone.utc).isoformat(), "status": status, "confidence": .55,
        "registration_verified": False, "evidence": evidence or message.get("snippet", ""),
        "match_score": min(100, 45 + len(interest_tags) * 15 + (10 if deadline else 0)),
        "match_rationale": "Found in Gmail; confirm the registration page before acting.",
        "email_id": message_id, "sender": sender, "email_date": headers.get("date", ""),
        "mail_status": mail_status, "mail_tags": tags[:8], "body_preview": evidence,
        "body_text": body_text[:8000], "body_html": body_html[:12000]
    }


def search(session_id: str, custom_query: str = "", profile: dict | None = None, max_results: int = 50) -> dict:
    profile = profile or {}
    service = _service(session_id)
    query = _gmail_query(custom_query)
    messages, page_token = [], None
    while len(messages) < max_results:
        response = service.users().messages().list(userId="me", q=query, maxResults=min(100, max_results - len(messages)), pageToken=page_token).execute()
        messages.extend(response.get("messages", []))
        page_token = response.get("nextPageToken")
        if not page_token or not response.get("messages"): break
    emails = []
    for item in messages[:max_results]:
        full = service.users().messages().get(userId="me", id=item["id"], format="full").execute()
        emails.append(_event_from_message(full, profile))
    emails.sort(key=lambda event: (event.get("status") != "closed", event.get("registration_deadline") or "9999-99-99"))
    return {"query": query, "count": len(emails), "emails": emails, "events": emails,
            "source": "Gmail", "retrieved_at": datetime.now(timezone.utc).isoformat()}
