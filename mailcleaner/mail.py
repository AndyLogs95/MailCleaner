"""Turn a Gmail API message into the few fields the classifier needs."""
import base64
import re
from dataclasses import dataclass, field
from email.utils import parseaddr
from html.parser import HTMLParser


@dataclass
class Mail:
    id: str
    sender: str = ""
    address: str = ""
    reply_to: str = ""
    subject: str = ""
    date: str = ""
    body: str = ""
    dmarc: str = "necunoscut"
    has_unsubscribe: bool = False
    labels: frozenset[str] = frozenset()
    attachments: list[str] = field(default_factory=list)


class _TextExtractor(HTMLParser):
    SKIP = {"script", "style", "title"}
    BREAK = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "table"}

    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self.skipping = None

    def handle_starttag(self, tag, attrs):
        if self.skipping is None and tag in self.SKIP:
            self.skipping = tag
        elif tag in self.BREAK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == self.skipping:
            self.skipping = None

    def handle_data(self, data):
        if self.skipping is None:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _TextExtractor()
    parser.feed(html)
    parser.close()
    return "".join(parser.parts)


def clean_line(text: str) -> str:
    """One printable line: no control characters that could affect a terminal."""
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


def _tidy(text: str) -> str:
    # Marketing mails pad the preview with invisible characters.
    text = re.sub(r"[\u00ad\u034f\u200b-\u200f\u2060\ufeff]", "", text)
    lines = (" ".join(line.split()) for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def _headers(part: dict) -> list[tuple[str, str]]:
    return [(h["name"].lower(), h["value"]) for h in part.get("headers", [])]


def _decode(part: dict) -> str:
    data = part.get("body", {}).get("data")
    if not data:
        return ""
    raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    match = re.search(r'charset="?([\w.:-]+)', dict(_headers(part)).get("content-type", ""), re.I)
    try:
        return raw.decode(match.group(1) if match else "utf-8", errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def _walk(part: dict):
    yield part
    for child in part.get("parts", []):
        yield from _walk(child)


def parse_message(message: dict) -> Mail:
    payload = message.get("payload", {})
    header_list = _headers(payload)
    headers: dict[str, str] = {}
    for name, value in header_list:
        headers.setdefault(name, value)

    # Only trust the result Google itself added, not one the sender wrote.
    google_auth = next(
        (v for n, v in header_list
         if n == "authentication-results" and v.strip().lower().startswith("mx.google.com")), "")
    dmarc = re.search(r"\bdmarc=(\w+)", google_auth, re.I)

    plain, html, attachments = [], [], []
    for part in _walk(payload):
        if part.get("filename"):
            attachments.append(clean_line(part["filename"]))
        elif part.get("mimeType") == "text/plain":
            plain.append(_decode(part))
        elif part.get("mimeType") == "text/html":
            html.append(_decode(part))
    body = _tidy("\n".join(plain)) or _tidy(html_to_text("\n".join(html)))

    return Mail(
        id=message["id"],
        sender=clean_line(headers.get("from", "")),
        address=parseaddr(headers.get("from", ""))[1].lower(),
        reply_to=parseaddr(headers.get("reply-to", ""))[1].lower(),
        subject=clean_line(headers.get("subject", "")) or "(fără subiect)",
        date=clean_line(headers.get("date", "")),
        body=body or clean_line(message.get("snippet", "")),
        dmarc=dmarc.group(1).lower() if dmarc else "necunoscut",
        has_unsubscribe="list-unsubscribe" in headers,
        labels=frozenset(message.get("labelIds", [])),
        attachments=attachments,
    )
