"""Gmail over IMAP with an app password. Same methods and ids as gmail.Gmail.

This module never deletes a mail: it sends no EXPUNGE and sets no \\Deleted flag.
"""
import base64
import email
import functools
import imaplib
import re
import ssl
import time
from email.header import decode_header, make_header
from email.utils import parseaddr

from .gmail import LoginNeeded
from .mail import clean_line, parse_message

HOST = "imap.gmail.com"
TIMEOUT_SECONDS = 60
CHUNK = 500
FULL_BYTES = 400_000  # enough for the text; attachments may be cut
PREVIEW_BYTES = 12_000
HEADERS = ("FROM REPLY-TO SUBJECT DATE LIST-UNSUBSCRIBE AUTHENTICATION-RESULTS"
           " CONTENT-TYPE CONTENT-TRANSFER-ENCODING")
ALL, SPAM, TRASH = "\\all", "\\junk", "\\trash"  # folder flags, the same in every language
SYSTEM = {"INBOX": "\\Inbox", "STARRED": "\\Starred", "IMPORTANT": "\\Important",
          "SENT": "\\Sent", "DRAFT": "\\Draft"}
FROM_SYSTEM = {v.lower(): k for k, v in SYSTEM.items()} | {"\\drafts": "DRAFT", "important": "IMPORTANT"}
CATEGORIES = ("promotions", "social", "updates", "forums")
imaplib._MAXLINE = max(imaplib._MAXLINE, 20_000_000)  # one line lists all found mails


# --- the text format of IMAP ---

def encode_name(name: str) -> str:
    """Label names use a modified UTF-7 (RFC 3501)."""
    def pack(match):
        data = base64.b64encode(match[0].encode("utf-16-be")).decode().rstrip("=")
        return f"&{data.replace('/', ',')}-"
    return re.sub(r"[^\x20-\x7e]+", pack, name.replace("&", "&-"))


def decode_name(name: str) -> str:
    def unpack(match):
        if not match[1]:
            return "&"
        data = match[1].replace(",", "/")
        return base64.b64decode(data + "=" * (-len(data) % 4)).decode("utf-16-be", "replace")
    return re.sub(r"&([A-Za-z0-9+,]*)-", unpack, name)


def quote(text: str) -> str:
    if "\r" in text or "\n" in text:
        raise ValueError("text nevalid")
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def parse(data) -> list:
    """Turn the pieces returned by imaplib into nested lists of bytes."""
    text = b"".join(b"\r\n".join(d) if isinstance(d, tuple) else (d or b"") + b" " for d in data)
    stack, i = [[]], 0
    while i < len(text):
        c = text[i:i + 1]
        if c.isspace():
            i += 1
        elif c == b"(":
            stack.append([])
            i += 1
        elif c == b")":
            if len(stack) > 1:
                done = stack.pop()
                stack[-1].append(done)
            i += 1
        elif c == b'"':
            match = re.compile(rb'"((?:[^"\\]|\\.)*)"', re.S).match(text, i)
            if not match:
                raise imaplib.IMAP4.error("răspuns neclar de la Gmail")
            stack[-1].append(re.sub(rb"\\(.)", rb"\1", match[1], flags=re.S))
            i = match.end()
        elif match := re.compile(rb"\{(\d+)\}\r\n").match(text, i):
            end = match.end() + int(match[1])
            stack[-1].append(text[match.end():end])
            i = end
        else:  # an atom; BODY[...] may hold spaces and brackets
            match = re.compile(rb"(?:[^\s()\[\]]|\[[^\]]*\])+").match(text, i)
            i = match.end() if match else i + 1
            if match:
                stack[-1].append(match[0])
    return stack[0]


def fetched(data) -> list[dict]:
    """One dict per mail: b"UID", b"X-GM-MSGID", ... and b"BODY" parts by their name."""
    result = []
    for item in parse(data):
        if isinstance(item, list):
            fields = {k: v for k, v in zip(item[::2], item[1::2]) if isinstance(k, bytes)}
            if b"UID" in fields and b"X-GM-MSGID" in fields:
                result.append(fields)
    return result


# --- a mail in the shape of the Gmail API, so that parse_message reads both ---

def _readable(value: str) -> str:
    try:
        return str(make_header(decode_header(value)))
    except (LookupError, ValueError, email.errors.HeaderParseError):
        return value


def _header(name: str, value) -> str:
    value = str(value)
    if name.lower() not in ("from", "reply-to"):
        return _readable(value)
    # Find the address before decoding: a decoded name could hold a false one.
    shown, address = parseaddr(value)
    shown = _readable(shown).replace("\\", "").replace('"', "")
    if re.search(r"[\[\]()<>@,:;.]", shown):
        shown = f'"{shown}"'
    return f"{shown} <{address}>" if shown else address


def _part(message) -> dict:
    part = {"mimeType": message.get_content_type(), "filename": _readable(message.get_filename() or ""),
            "headers": [{"name": n, "value": _header(n, v)} for n, v in message.items()]}
    if message.is_multipart():
        part["parts"] = [_part(p) for p in message.get_payload()]
    elif part["mimeType"].startswith("text/") and not part["filename"]:
        data = message.get_payload(decode=True) or b""
        part["body"] = {"data": base64.urlsafe_b64encode(data).decode()}
    return part


def to_message(message_id: str, raw: bytes, labels: set[str], sent_ms: int) -> dict:
    message = {"id": message_id, "labelIds": sorted(labels), "internalDate": str(sent_ms),
               "payload": _part(email.message_from_bytes(raw))}
    text = parse_message(message).body
    return message | {"snippet": clean_line(re.sub(r"https?://\S+", "", text[:2000]))[:200]}


def _again(method):
    """Gmail closes idle connections: connect again and repeat once."""
    @functools.wraps(method)
    def call(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except (imaplib.IMAP4.abort, OSError):
            self._connect()
            return method(self, *args, **kwargs)
    return call


def _open():
    return imaplib.IMAP4_SSL(HOST, ssl_context=ssl.create_default_context(), timeout=TIMEOUT_SECONDS)


class ImapGmail:
    def __init__(self, address: str, password: str, open_imap=_open):
        self._address, self._password, self._open = address, password, open_imap
        self._known: dict[str, bool] = {}
        self._uids: dict[str, bytes] = {}  # mails of the last searches in All Mail
        self._categories: dict[str, set[bytes]] = {}
        self._categories_up_to = -1
        self._connect()

    # --- connection ---

    def _connect(self) -> None:
        self.imap, self._folder = self._open(), None
        try:
            self.imap.login(self._address, self._password)
        except imaplib.IMAP4.abort:
            raise
        except imaplib.IMAP4.error as e:
            self.close()
            if "imap access" in str(e).lower() or "not enabled" in str(e).lower():
                raise LoginNeeded("Accesul IMAP este oprit la acest cont. Pornește-l în Gmail: "
                                  "Setări → Redirecționare și POP/IMAP.") from None
            raise LoginNeeded(
                "Google nu acceptă adresa sau parola de aplicație. Parola are 16 litere și se "
                "anulează când schimbi parola contului; parola obișnuită nu merge aici.") from None
        self._folders = {}
        for flags, _, name in zip(*[iter(parse(self._ok(self.imap.list())))] * 3):
            for flag in flags:
                self._folders[flag.decode().lower()] = name.decode("ascii", "replace")
        if missing := {ALL, SPAM, TRASH} - self._folders.keys():
            self.close()
            names = {ALL: "Toate mesajele", SPAM: "Spam", TRASH: "Coș"}
            raise LoginNeeded("Gmail ascunde dosare de care am nevoie. În Setări → Etichete, bifează "
                              "„Afișează în IMAP” la: " + ", ".join(names[m] for m in sorted(missing)) + ".")

    def close(self) -> None:
        try:
            self.imap.logout()
        except (imaplib.IMAP4.error, OSError):
            pass

    @staticmethod
    def _ok(answer):
        status, data = answer
        if status != "OK":
            text = b" ".join(d for d in data if isinstance(d, bytes)).decode("utf-8", "replace")
            raise imaplib.IMAP4.error(f"Gmail a refuzat: {text}")
        return [d for d in data if d is not None]

    def _select(self, folder: str) -> None:
        if self._folder != folder:
            self._folder = None
            self._ok(self.imap.select(quote(self._folders[folder])))
            self._folder = folder

    def _uid(self, *command) -> list:
        return self._ok(self.imap.uid(*command))

    def _search(self, folder: str, *what: str) -> list[bytes]:
        self._select(folder)
        return b" ".join(self._uid("SEARCH", *what)).split()

    def _raw_search(self, query: str) -> list[bytes]:
        """The same search language as the Gmail search box, over All Mail."""
        if query.isascii():
            return self._search(ALL, "X-GM-RAW", quote(query))
        self._select(ALL)
        self.imap.literal = query.encode("utf-8")
        return b" ".join(self._uid("SEARCH", "CHARSET", "UTF-8", "X-GM-RAW")).split()

    def _fetch(self, folder: str, uids: list[bytes], what: str) -> list[dict]:
        self._select(folder)
        rows = []
        for start in range(0, len(uids), CHUNK):
            rows += fetched(self._uid("FETCH", b",".join(uids[start:start + CHUNK]).decode(), what))
        return rows

    @staticmethod
    def _id(row: dict) -> str:
        return f"{int(row[b'X-GM-MSGID']):x}"  # the id that the Gmail API uses

    def _locate(self, message_id: str) -> tuple[str, bytes] | None:
        for folder in (ALL, SPAM, TRASH):
            if found := self._search(folder, "X-GM-MSGID", str(int(message_id, 16))):
                return folder, found[0]
        return None

    # --- reading ---

    def address(self) -> str:
        return self._address

    @_again
    def _find(self, query: str, in_spam: bool) -> list[str]:
        folder = SPAM if in_spam else ALL
        uids = self._search(SPAM, "ALL") if in_spam else self._raw_search(query)
        rows = {r[b"UID"]: self._id(r) for r in self._fetch(folder, uids, "(X-GM-MSGID)")}
        if not in_spam:
            self._uids |= {i: uid for uid, i in rows.items()}
        return [rows[uid] for uid in sorted(rows, key=int, reverse=True)]

    def message_ids(self, query: str, in_spam: bool = False):
        """Yield matching ids, newest first."""
        yield from self._find(query, in_spam)

    def _labels(self, folder: str, row: dict) -> set[str]:
        names = [n.decode("utf-8", "replace") for n in row.get(b"X-GM-LABELS", [])]
        labels = {FROM_SYSTEM.get(n.lower()) or decode_name(n) for n in names}
        if b"\\Seen" not in row.get(b"FLAGS", []):
            labels.add("UNREAD")
        if folder == ALL:
            uid = row[b"UID"]
            if int(uid) > self._categories_up_to:  # first use, or a mail that has just arrived
                self._categories = {c: set(self._raw_search(f"category:{c}")) for c in CATEGORIES}
                self._categories_up_to = int(uid)
            labels |= {f"CATEGORY_{c.upper()}" for c, uids in self._categories.items() if uid in uids}
        return labels | ({"SPAM"} if folder == SPAM else {"TRASH"} if folder == TRASH else set())

    def _messages(self, folder: str, uids: list[bytes], body: str) -> list[dict]:
        rows = self._fetch(folder, uids, f"(X-GM-MSGID X-GM-LABELS FLAGS INTERNALDATE {body})")
        rows.sort(key=lambda r: int(r[b"UID"]), reverse=True)
        result = []
        for row in rows:
            # "BODY[HEADER..." sorts before "BODY[TEXT]"; Gmail may send the text first.
            raw = b"".join(row[k] for k in sorted(row) if k.startswith(b"BODY[")
                           and isinstance(row[k], bytes))
            sent = imaplib.Internaldate2tuple(b'INTERNALDATE "' + row[b"INTERNALDATE"] + b'"')
            result.append(to_message(self._id(row), raw, self._labels(folder, row),
                                     int(time.mktime(sent) * 1000) if sent else 0))
        return result

    @_again
    def get(self, message_id: str) -> dict | None:
        what = f"BODY.PEEK[]<0.{FULL_BYTES}>"
        if uid := self._uids.get(message_id):
            if found := self._messages(ALL, [uid], what):
                return found[0]
        place = self._locate(message_id)
        found = self._messages(place[0], [place[1]], what) if place else []
        return found[0] if found else None

    @_again
    def read_headers(self, message_ids: list[str]) -> list[dict]:
        """Headers and the first lines of many mails of the last search."""
        uids = [self._uids[i] for i in message_ids if i in self._uids]
        return self._messages(ALL, uids, f"BODY.PEEK[HEADER.FIELDS ({HEADERS})]"
                                         f" BODY.PEEK[TEXT]<0.{PREVIEW_BYTES}>")

    @_again
    def current_labels(self, message_id: str) -> set[str] | None:
        place = self._locate(message_id)
        rows = self._fetch(place[0], [place[1]], "(X-GM-MSGID X-GM-LABELS FLAGS)") if place else []
        return self._labels(place[0], rows[0]) if rows else None

    @_again
    def has_written_to(self, address: str) -> bool:
        if not re.fullmatch(r"[\w.+-]+@[\w.-]+", address):
            return False
        if address not in self._known:
            self._known[address] = bool(self._raw_search(f"in:sent to:{address}"))
        return self._known[address]

    # --- changing ---

    @_again
    def ensure_labels(self, names: list[str]) -> dict[str, str]:
        """Return name -> id. Over IMAP the name itself is the id."""
        rows = parse(self._ok(self.imap.list()))
        found = {decode_name(n.decode("utf-8", "replace")).lower(): decode_name(n.decode("utf-8", "replace"))
                 for n in rows[2::3]}
        for name in names:
            if name.lower() not in found:
                self._ok(self.imap.create(quote(encode_name(name))))
                found[name.lower()] = name
        return {name: found[name.lower()] for name in names}

    def _store(self, uids: list[bytes], sign: str, labels) -> None:
        if uids and labels:
            names = " ".join(SYSTEM.get(x) or quote(encode_name(x)) for x in sorted(labels))
            self._uid("STORE", b",".join(uids).decode(), f"{sign}X-GM-LABELS", f"({names})")

    def _change(self, folder: str, mails: dict[str, bytes], add: set[str], remove: set[str]) -> None:
        """One change for mails (id -> uid) that are in the same folder."""
        target = (SPAM if "SPAM" in add else TRASH if "TRASH" in add
                  else ALL if (folder == SPAM and "SPAM" in remove)
                  or (folder == TRASH and "TRASH" in remove) else folder)
        labels, unwanted = add - {"SPAM", "TRASH"}, remove - {"SPAM", "TRASH"}
        self._select(folder)
        uids = list(mails.values())
        if target == folder or target != ALL:
            self._store(uids, "+", labels)
            self._store(uids, "-", unwanted)
            if target != folder:
                self._uid("MOVE", b",".join(uids).decode(), quote(self._folders[target]))
            return
        # Out of Spam or Trash. Set the labels again, in case the move loses them.
        had = {self._id(r): {x for x in self._labels(folder, r)
                             if x not in ("UNREAD", "SPAM", "TRASH", "SENT", "DRAFT")}
               for r in self._fetch(folder, uids, "(X-GM-MSGID X-GM-LABELS FLAGS)")}
        place = "INBOX" if "INBOX" in add else self._folders[ALL]
        self._uid("MOVE", b",".join(uids).decode(), quote(place))
        self._folder = None  # look at All Mail afresh, with the moved mails in it
        now = self._where(list(mails), ALL)
        self._store(list(now.values()), "+", labels)
        for label in set().union(*had.values()) - labels - unwanted:
            self._store([now[i] for i, names in had.items() if label in names and i in now], "+", {label})
        self._store(list(now.values()), "-", unwanted)

    def _where(self, message_ids: list[str], folder: str) -> dict[str, bytes]:
        """id -> uid for those of the mails that are in this folder."""
        if len(message_ids) <= 20:
            found = {i: self._search(folder, "X-GM-MSGID", str(int(i, 16))) for i in message_ids}
            return {i: uids[0] for i, uids in found.items() if uids}
        wanted = set(message_ids)
        rows = self._fetch(folder, self._search(folder, "ALL"), "(X-GM-MSGID)")
        return {i: r[b"UID"] for r in rows if (i := self._id(r)) in wanted}

    @_again
    def modify_many(self, message_ids: list[str], add: list[str], remove: list[str]) -> None:
        """Same change for many mails. Repeating it after a lost connection is safe."""
        left = list(message_ids)
        places = {}
        for folder in (ALL, SPAM, TRASH):  # find all first: a move changes the folders
            if left:
                places[folder] = self._where(left, folder)
                left = [i for i in left if i not in places[folder]]
        for folder, mails in places.items():
            items = list(mails.items())
            for start in range(0, len(items), CHUNK):
                self._change(folder, dict(items[start:start + CHUNK]), set(add), set(remove))

    @_again
    def modify(self, message_id: str, add: list[str], remove: list[str]) -> bool:
        """Return False if the mail no longer exists."""
        place = self._locate(message_id)
        if place is None:
            return False
        self._change(place[0], {message_id: place[1]}, set(add), set(remove))
        return True
