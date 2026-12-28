"""Local rules: free, and nothing leaves the PC. Unclear mails return None."""
import re
from dataclasses import dataclass

from .config import Config
from .mail import Mail

IMPORTANT, READ, NOTIFICATION, NEWSLETTER, SPAM, REVIEW = (
    "important", "de_citit", "notificare", "newsletter", "spam", "de_verificat")

# A "promotion" that mentions these may matter, so it goes to Claude instead.
SENSITIVE = re.compile(
    r"factur|scaden|restan|contract|parol|securitate|rezilier|somați|programare"
    r"|rechnung|mahnung|zahlung|kündigung|vertrag|passwort|sicherheit|termin|frist"
    r"|invoice|payment|overdue|password|security|appointment|deadline", re.I)


@dataclass(frozen=True)
class Decision:
    category: str
    reason: str
    source: str  # "regulă" or "claude"


def matches(address: str, entries: tuple[str, ...]) -> bool:
    domain = address.rpartition("@")[2]
    return any(address == e if "@" in e else domain == e or domain.endswith("." + e)
               for e in entries)


def apply_rules(mail: Mail, config: Config) -> Decision | None:
    if matches(mail.address, config.always_spam):
        return Decision(SPAM, "expeditor din lista mereu_spam", "regulă")
    # A failed DMARC check means the sender address may be forged.
    if mail.dmarc != "fail" and matches(mail.address, config.important):
        return Decision(IMPORTANT, "expeditor din lista mereu_important", "regulă")
    if mail.dmarc == "pass" and not SENSITIVE.search(mail.subject):
        if "CATEGORY_PROMOTIONS" in mail.labels and mail.has_unsubscribe:
            return Decision(NEWSLETTER, "promoție cu link de dezabonare", "regulă")
        if "CATEGORY_SOCIAL" in mail.labels:
            return Decision(NOTIFICATION, "notificare de la o rețea socială", "regulă")
    return None


def guard_spam(category: str, certain: bool, protected: bool, reason: str) -> Decision:
    """Only a certain verdict about an unknown sender may move a mail to Spam."""
    if category == SPAM and protected:
        return Decision(REVIEW, f"pare spam, dar cunoști expeditorul: {reason}", "claude")
    if category == SPAM and not certain:
        return Decision(REVIEW, f"posibil spam: {reason}", "claude")
    return Decision(category, reason, "claude")
