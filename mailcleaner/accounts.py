"""One folder per Google account: its login and its journal, never mixed."""
import os
import re
from pathlib import Path

from . import gmail
from .config import ROOT
from .gmail import LoginNeeded
from .store import Store

FOLDER = ROOT / "conturi"
LOGIN_SECONDS = 240


def folder(address: str) -> Path:
    # The address becomes a folder name, so accept only a plain address.
    if not re.fullmatch(r"[A-Za-z0-9_+-][\w.+-]*@[A-Za-z0-9][A-Za-z0-9.-]*[A-Za-z0-9]", address):
        raise ValueError(f"Adresă nevalidă: {address}")
    return FOLDER / address.lower()


def addresses() -> list[str]:
    return sorted(p.parent.name for p in FOLDER.glob("*/token.json"))


def check(address: str) -> str:
    address = address.strip().lower()
    if address not in addresses():
        raise LoginNeeded(f"Contul {address} nu este conectat.")
    return address


def connect(address: str) -> gmail.Gmail:
    return gmail.connect(folder(address) / "token.json")


def open_store(address: str) -> Store:
    return Store(folder(address) / "mailcleaner.db")


def login() -> str:
    creds = gmail.authorize(LOGIN_SECONDS)
    address = gmail.from_credentials(creds).address()
    folder(address).mkdir(parents=True, exist_ok=True)
    gmail.save_token(creds, folder(address) / "token.json")
    return address


def remove(address: str) -> None:
    """Forget an account on this PC. Its mails and labels stay in Gmail."""
    place = folder(check(address))
    gmail.revoke(place / "token.json")
    (place / "token.json").unlink()
    (place / "mailcleaner.db").unlink(missing_ok=True)
    try:
        place.rmdir()
    except OSError:
        pass  # something else is in there; it is not ours to delete


def migrate(root: Path = ROOT) -> None:
    """Move the files of the first, single-account version into their folder."""
    token, journal = root / "token.json", root / "mailcleaner.db"
    if not token.exists():
        return
    place = folder(gmail.connect(token).address())
    place.mkdir(parents=True, exist_ok=True)
    if journal.exists() and not (place / "mailcleaner.db").exists():
        os.replace(journal, place / "mailcleaner.db")
    os.replace(token, place / "token.json")
