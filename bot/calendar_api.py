import json
import os
from typing import Optional

from bot.models import Task

_GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")
_GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")
_REDIRECT_URI = os.getenv("GOOGLE_REDIRECT_URI", "")

_SCOPES = ["https://www.googleapis.com/auth/calendar.events"]


def is_configured() -> bool:
    return bool(_GOOGLE_CLIENT_ID and _GOOGLE_CLIENT_SECRET)


def get_auth_url(state: str) -> str:
    from google_auth_oauthlib.flow import Flow

    flow = _build_flow()
    auth_url, _ = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        state=state,
        prompt="consent",
    )
    return auth_url


async def exchange_code(code: str) -> str:
    from google_auth_oauthlib.flow import Flow

    flow = _build_flow()
    flow.fetch_token(code=code)
    return flow.credentials.to_json()


async def create_event(task: Task, token_json: str) -> Optional[str]:
    from googleapiclient.discovery import build
    from google.oauth2.credentials import Credentials

    creds = Credentials.from_authorized_user_info(json.loads(token_json), _SCOPES)
    service = build("calendar", "v3", credentials=creds, cache_discovery=False)

    event_body = {
        "summary": task.title,
        "description": task.description,
        "start": {"dateTime": task.start_time.isoformat(), "timeZone": "Europe/Moscow"},
        "end": {
            "dateTime": (task.end_time or task.start_time).isoformat(),
            "timeZone": "Europe/Moscow",
        },
        "reminders": {
            "useDefault": False,
            "overrides": [{"method": "popup", "minutes": m} for m in task.reminders],
        },
    }

    event = service.events().insert(calendarId="primary", body=event_body).execute()
    return event.get("id")


async def delete_event(event_id: str, token_json: str):
    from googleapiclient.discovery import build
    from google.oauth2.credentials import Credentials

    creds = Credentials.from_authorized_user_info(json.loads(token_json), _SCOPES)
    service = build("calendar", "v3", credentials=creds, cache_discovery=False)
    service.events().delete(calendarId="primary", eventId=event_id).execute()


def _build_flow():
    from google_auth_oauthlib.flow import Flow

    client_config = {
        "web": {
            "client_id": _GOOGLE_CLIENT_ID,
            "client_secret": _GOOGLE_CLIENT_SECRET,
            "redirect_uris": [_REDIRECT_URI],
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
        }
    }
    return Flow.from_client_config(client_config, scopes=_SCOPES, redirect_uri=_REDIRECT_URI)
