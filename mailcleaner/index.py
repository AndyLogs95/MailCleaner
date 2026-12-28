"""Local index of mail headers, so that a large inbox is read from Gmail once."""
import json
import time

from googleapiclient.errors import HttpError
from googleapiclient.http import BatchHttpRequest

from .imap import ImapGmail
from .mail import Mail, clean_line, parse_message

HEADERS = ["From", "Reply-To", "Subject", "Date", "List-Unsubscribe", "Authentication-Results"]
BATCH = 15  # Gmail refuses more parallel reads per user
# Gmail allows about 300 reads a minute per user. Asking faster only gets refusals.
SECONDS_PER_BATCH = 3.3
WAIT_AFTER_REFUSAL = 20
IMAP_BATCH = 100


def missing(store, ids: list[str]) -> list[str]:
    have = {r[0] for r in store.db.execute("SELECT message_id FROM mail_index")}
    return [i for i in ids if i not in have]


def _save(store, messages: list[dict]) -> None:
    rows = []
    for message in messages:
        mail: Mail = parse_message(message)
        rows.append((mail.id, int(message.get("internalDate", 0)), mail.address, mail.sender,
                     mail.subject, mail.dmarc, int(mail.has_unsubscribe),
                     json.dumps(sorted(mail.labels)), clean_line(message.get("snippet", ""))[:200]))
    with store.db:
        store.db.executemany("INSERT OR REPLACE INTO mail_index VALUES (?,?,?,?,?,?,?,?,?)", rows)


def build(gmail, store, ids: list[str], progress=lambda done, total: None,
          should_stop=lambda: False) -> None:
    """Read what is missing. It can be stopped and continued at any time."""
    todo = missing(store, ids)
    total = len(todo)
    if isinstance(gmail, ImapGmail):  # no limit per minute here
        for start in range(0, total, IMAP_BATCH):
            if should_stop():
                return
            _save(store, gmail.read_headers(todo[start:start + IMAP_BATCH]))
            progress(min(start + IMAP_BATCH, total), total)
        return
    while todo and not should_stop():
        chunk, todo = todo[:BATCH], todo[BATCH:]
        found, retry, started = [], [], time.monotonic()

        def receive(message_id, message, error):
            if error is None:
                found.append(message)
            elif isinstance(error, HttpError) and error.resp.status in (403, 429, 500, 502, 503):
                retry.append(message_id)
            elif not (isinstance(error, HttpError) and error.resp.status == 404):
                raise error

        batch = BatchHttpRequest(callback=receive,
                                 batch_uri="https://gmail.googleapis.com/batch/gmail/v1")
        for message_id in chunk:
            batch.add(gmail.users.messages().get(
                userId="me", id=message_id, format="metadata", metadataHeaders=HEADERS),
                request_id=message_id)
        batch.execute()
        _save(store, found)
        todo += retry
        progress(total - len(todo), total)
        pause = WAIT_AFTER_REFUSAL if retry else SECONDS_PER_BATCH
        time.sleep(max(0, pause - (time.monotonic() - started)))
