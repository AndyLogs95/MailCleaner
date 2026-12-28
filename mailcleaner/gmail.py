"""Everything that touches Gmail. This module never deletes a mail."""
import os
import re
from pathlib import Path
from urllib.parse import urlencode

from google.auth.exceptions import RefreshError, TransportError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow, WSGITimeoutError
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from oauthlib.oauth2 import OAuth2Error

from .config import ROOT

# Read, label and move. It does not allow permanent deletion.
SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]
CREDENTIALS = ROOT / "credentials.json"
RETRIES = 6  # the Google client backs off by itself on rate limits and 5xx


class LoginNeeded(Exception):
    pass


def save_token(creds: Credentials, path: Path) -> None:
    temp = path.with_suffix(".tmp")
    temp.write_text(creds.to_json(), encoding="utf-8")
    os.replace(temp, path)


def authorize(timeout_seconds: int) -> Credentials:
    """Let the user pick a Google account in the browser."""
    if not CREDENTIALS.exists():
        raise LoginNeeded("Lipsește credentials.json. Vezi pasul 1 din README.md.")
    flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS), SCOPES)
    try:
        return flow.run_local_server(
            port=0, timeout_seconds=timeout_seconds, prompt="select_account consent")
    except WSGITimeoutError as e:
        raise LoginNeeded(
            "Conectarea nu a fost terminată. Dacă Google a refuzat accesul, "
            "adaugă adresa la Test users în Google Cloud.") from e
    except OAuth2Error as e:
        raise LoginNeeded(f"Google nu a dat acces: {e.error}") from e


def connect(token: Path) -> "Gmail":
    creds = Credentials.from_authorized_user_file(str(token), SCOPES)
    if not creds.valid:
        try:
            creds.refresh(Request())
        except RefreshError as e:
            raise LoginNeeded("Conectarea la Gmail a expirat. Conectează din nou contul.") from e
        save_token(creds, token)
    return from_credentials(creds)


def from_credentials(creds: Credentials) -> "Gmail":
    return Gmail(build("gmail", "v1", credentials=creds, cache_discovery=False))


def revoke(token: Path) -> None:
    """Best effort: tell Google that this program no longer needs access."""
    try:
        creds = Credentials.from_authorized_user_file(str(token), SCOPES)
        Request()(url="https://oauth2.googleapis.com/revoke", method="POST",
                  body=urlencode({"token": creds.refresh_token or creds.token}).encode(),
                  headers={"Content-Type": "application/x-www-form-urlencoded"})
    except (TransportError, ValueError, OSError):
        pass


class Gmail:
    def __init__(self, service):
        self.users = service.users()
        self._known: dict[str, bool] = {}

    def close(self) -> None:
        pass

    def label_names(self) -> dict[str, str]:
        """id -> name of every label."""
        result = self.users.labels().list(userId="me").execute(num_retries=RETRIES)
        return {label["id"]: label["name"] for label in result.get("labels", [])}

    def address(self) -> str:
        return self.users.getProfile(userId="me").execute(num_retries=RETRIES)["emailAddress"].lower()

    def message_ids(self, query: str, in_spam: bool = False):
        """Yield matching ids, newest first."""
        token = None
        while True:
            page = self.users.messages().list(
                userId="me", q=query, maxResults=500, pageToken=token,
                includeSpamTrash=in_spam).execute(num_retries=RETRIES)
            for message in page.get("messages", []):
                yield message["id"]
            token = page.get("nextPageToken")
            if not token:
                return

    def get(self, message_id: str) -> dict | None:
        try:
            return self.users.messages().get(
                userId="me", id=message_id, format="full").execute(num_retries=RETRIES)
        except HttpError as e:
            if e.resp.status == 404:
                return None
            raise

    def current_labels(self, message_id: str) -> set[str] | None:
        try:
            message = self.users.messages().get(
                userId="me", id=message_id, format="minimal").execute(num_retries=RETRIES)
        except HttpError as e:
            if e.resp.status == 404:
                return None
            raise
        return set(message.get("labelIds", []))

    def has_written_to(self, address: str) -> bool:
        if not re.fullmatch(r"[\w.+-]+@[\w.-]+", address):
            return False
        if address not in self._known:
            result = self.users.messages().list(
                userId="me", q=f"in:sent to:{address}", maxResults=1).execute(num_retries=RETRIES)
            self._known[address] = bool(result.get("messages"))
        return self._known[address]

    def ensure_labels(self, names: list[str]) -> dict[str, str]:
        """Return name -> id, creating the labels that do not exist yet."""
        result = self.users.labels().list(userId="me").execute(num_retries=RETRIES)
        found = {label["name"].lower(): label["id"] for label in result.get("labels", [])}
        ids = {}
        for name in names:
            if name.lower() not in found:
                body = {"name": name, "labelListVisibility": "labelShow",
                        "messageListVisibility": "show"}
                found[name.lower()] = self.users.labels().create(
                    userId="me", body=body).execute(num_retries=RETRIES)["id"]
            ids[name] = found[name.lower()]
        return ids

    def modify_many(self, message_ids: list[str], add: list[str], remove: list[str]) -> None:
        """Same change for many mails; Gmail accepts up to 1000 at once."""
        for start in range(0, len(message_ids), 1000):
            self.users.messages().batchModify(userId="me", body={
                "ids": message_ids[start:start + 1000],
                "addLabelIds": add, "removeLabelIds": remove}).execute(num_retries=RETRIES)

    def modify(self, message_id: str, add: list[str], remove: list[str]) -> bool:
        """Return False if the mail no longer exists."""
        try:
            self.users.messages().modify(
                userId="me", id=message_id,
                body={"addLabelIds": add, "removeLabelIds": remove}).execute(num_retries=RETRIES)
            return True
        except HttpError as e:
            if e.resp.status == 404:
                return False
            raise
