"""One folder per Google account: its login and its journal, never mixed."""
import os
import re
from pathlib import Path

from . import gmail, secrets_store
from .config import ROOT
from .gmail import LoginNeeded
from .imap import ImapGmail
from .store import Store

FOLDER = ROOT / "conturi"
LOGIN_SECONDS = 240
PASSWORD_MARK = "parola-in-windows.txt"  # the password itself is in Credential Manager


def folder(address: str) -> Path:
    # The address becomes a folder name, so accept only a plain address.
    if not re.fullmatch(r"[A-Za-z0-9_+-][\w.+-]*@[A-Za-z0-9][A-Za-z0-9.-]*[A-Za-z0-9]", address):
        raise ValueError(f"Adresă nevalidă: {address}")
    return FOLDER / address.lower()


def addresses() -> list[str]:
    return sorted({p.parent.name for name in ("token.json", PASSWORD_MARK)
                   for p in FOLDER.glob(f"*/{name}")})


def check(address: str) -> str:
    address = address.strip().lower()
    if address not in addresses():
        raise LoginNeeded(f"Contul {address} nu este conectat.")
    return address


def uses_password(address: str) -> bool:
    return (folder(address) / PASSWORD_MARK).exists()


def connect(address: str) -> gmail.Gmail | ImapGmail:
    if uses_password(address):
        password = secrets_store.read(address)
        if not password:
            raise LoginNeeded("Parola de aplicație lipsește din Windows. Conectează din nou contul.")
        return ImapGmail(address, password)
    return gmail.connect(folder(address) / "token.json")


def open_store(address: str) -> Store:
    return Store(folder(address) / "mailcleaner.db")


def login() -> str:
    creds = gmail.authorize(LOGIN_SECONDS)
    address = gmail.from_credentials(creds).address()
    if uses_password(address):  # its journal has other label ids
        raise LoginNeeded(f"{address} este deja conectat cu parolă de aplicație.")
    folder(address).mkdir(parents=True, exist_ok=True)
    gmail.save_token(creds, folder(address) / "token.json")
    return address


def login_with_password(address: str, password: str) -> str:
    """Connect with an app password. An account connected through Google Cloud keeps its journal."""
    address, password = address.strip().lower(), "".join(password.split())
    place = folder(address)
    if not password:
        raise ValueError("Scrie parola de aplicație.")
    ImapGmail(address, password).close()  # proves that the password works
    token, names = place / "token.json", {}
    if token.exists() and not uses_password(address):
        try:
            names = gmail.connect(token).label_names()
        except LoginNeeded as e:
            raise LoginNeeded("Parola e bună, dar conectarea veche a expirat și am nevoie de ea o "
                              "singură dată, ca să poți anula și schimbările făcute până acum. "
                              "Conectează întâi contul prin Google Cloud, apoi repetă.") from e
    place.mkdir(parents=True, exist_ok=True)
    secrets_store.save(address, password)
    if names:
        store = open_store(address)
        try:
            store.rename_labels(names)
        finally:
            store.close()
    (place / PASSWORD_MARK).write_text(
        "Contul se conectează cu o parolă de aplicație, păstrată criptat de Windows.\n",
        encoding="utf-8")
    if token.exists():
        gmail.revoke(token)
        token.unlink()
    return address


def remove(address: str) -> None:
    """Forget an account on this PC. Its mails and labels stay in Gmail."""
    place = folder(check(address))
    if (place / "token.json").exists():
        gmail.revoke(place / "token.json")
        (place / "token.json").unlink()
    if uses_password(address):
        secrets_store.delete(place.name)
        (place / PASSWORD_MARK).unlink()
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
