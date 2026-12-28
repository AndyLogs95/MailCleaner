"""Local rules: free, and nothing leaves the PC. Unclear mails return None."""
import re
from collections.abc import Sequence
from dataclasses import dataclass

from difflib import SequenceMatcher

from .config import Config
from .mail import Mail

IMPORTANT, READ, NOTIFICATION, NEWSLETTER, SPAM, REVIEW = (
    "important", "de_citit", "notificare", "newsletter", "spam", "de_verificat")

# A "promotion" that mentions these may matter, so it goes to Claude instead.
SENSITIVE = re.compile(
    r"factur|scaden|restan|contract|parol|securitate|rezilier|somați|programare"
    r"|rechnung|mahnung|zahlung|kündigung|vertrag|passwort|sicherheit|termin|frist"
    r"|invoice|payment|overdue|password|security|appointment|deadline", re.I)


# Subjects that are important whatever a small model thinks. Each entry: (reason, words).
CLEARLY_IMPORTANT = [(reason, re.compile(words, re.I)) for reason, words in (
    ("alertă de securitate",
     r"alert[ăa] de securitate|security alert|sicherheits(warnung|alarm|hinweis)"
     r"|incident\w* de securitate|security (incident|breach|update from)|data breach|datenleck"
     r"|(new|unusual|suspicious) (sign-?in|log-?in|device)|(neue|ungewöhnliche) anmeldung"
     r"|neues gerät|(conectare|autentificare) nouă|dispozitiv nou"
     r"|(password|passwort|parola)\b.{0,30}(changed|reset|geändert|zurückgesetzt|schimbat|resetat)"
     r"|(account|konto|cont\w*)\b.{0,30}(recovered|wiederhergestellt|recuperat)"
     r"|schutz ihrer (persönlichen )?daten"),
    ("acces nou la cont",
     r"\b(ssh|gpg|deploy|public|api|access|security)[ -]?(key|token)s?\b.{0,40}"
     r"\b(added|created|generated|regenerated)\b"
     r"|\b(oauth|third-party) app(lication)?\b.{0,40}\b(added|authorized|connected)\b"
     r"|\bpasskey\b.{0,40}\b(added|created)\b"
     r"|\b(new|neuer|neues) (ssh key|api[ -]key|access token|passkey|zugriffstoken)\b"
     r"|\b(ssh|api)-(schlüssel|key)\b.{0,40}\b(hinzugefügt|erstellt)\b"
     r"|\b(passkey|zugriffstoken)\b.{0,40}\b(hinzugefügt|erstellt)\b"
     r"|\b(cheie|cheia) (ssh|api|de acces)\b.{0,40}\b(adăugată|creată|generată)"
     r"|\btoken\w* de acces\b.{0,40}\b(creat|generat|adăugat)"),
    ("plată sau factură",
     r"\bfactur[aăi]\b|(?<!auf )\brechnung\b|\binvoice\b|mahnung|zahlungserinnerung|zahlungsaufforderung"
     r"|(payment|zahlung|plata)\b.{0,20}(failed|declined|due|overdue|fehlgeschlagen|fällig|eșuat|respins)"
     r"|scadent|scadență|restanț"),
    ("cont sau abonament care se închide",
     r"(account|konto|cont\w*|abonament\w*|subscription|abo)\b.{0,40}"
     r"(will be (deleted|closed)|gelöscht|geschlossen|läuft ab|expir|se încheie|închis|șters)"),
    ("act sau termen",
     r"\b(contract\w*|vertrag\w*|kündigung|widerspruch|mandant|aktenzeichen|gericht\w*|instanț[ăa])\b"
     r"|\bihr verfahren\b|\b(termin|programare\w*|appointment)\b|\bprüfung\b"),
)]


@dataclass(frozen=True)
class Decision:
    category: str
    reason: str
    source: str  # "regulă" or "claude"


def matches(address: str, entries: tuple[str, ...]) -> bool:
    domain = address.rpartition("@")[2]
    return any(address == e if "@" in e else domain == e or domain.endswith("." + e)
               for e in entries)


def apply_rules(mail: Mail, config: Config, answers=()) -> Decision | None:
    if matches(mail.address, config.always_spam):
        return Decision(SPAM, "expeditor din lista mereu_spam", "regulă")
    # A failed DMARC check means the sender address may be forged.
    if mail.dmarc != "fail" and matches(mail.address, config.important):
        return Decision(IMPORTANT, "expeditor din lista mereu_important", "regulă")
    if learned := learn(mail, answers):
        return learned
    if mail.dmarc == "pass" and not SENSITIVE.search(mail.subject):
        if "CATEGORY_PROMOTIONS" in mail.labels and mail.has_unsubscribe:
            return Decision(NEWSLETTER, "promoție cu link de dezabonare", "regulă")
        if "CATEGORY_SOCIAL" in mail.labels:
            return Decision(NOTIFICATION, "notificare de la o rețea socială", "regulă")
    return None


# What an answer of the user in the interface means for sorting.
ANSWER_CATEGORY = {"important": IMPORTANT, "mai_putin": NOTIFICATION, "stiri": NEWSLETTER,
                   "neimportant": NOTIFICATION}
SAME_KIND = 0.75  # how alike two subjects must be
ENOUGH_ANSWERS = 2  # agreeing answers that settle a sender


def _kind(subject: str) -> str:
    """The subject without what changes from mail to mail."""
    return " ".join(re.sub(r"\d+", "0", subject.casefold()).split())


def learn(mail: Mail, answers: Sequence[tuple[str, str, str]]) -> Decision | None:
    """Follow the user's answers (address, subject, answer) for mails like this one."""
    if mail.dmarc != "pass":  # the sender may be forged
        return None
    same_sender = [(subject, answer) for address, subject, answer in answers
                   if address == mail.address]
    if not same_sender:
        return None
    kind = _kind(mail.subject)
    likeness, answer = max((SequenceMatcher(None, kind, _kind(subject)).ratio(), answer)
                           for subject, answer in same_sender)
    if likeness >= SAME_KIND:
        return Decision(ANSWER_CATEGORY[answer], "ai răspuns așa la un mail asemănător", "tu")
    if len(same_sender) >= ENOUGH_ANSWERS and len({a for _, a in same_sender}) == 1:
        # Still raise a security alert or a bill from a sender that is otherwise unimportant.
        return raise_important(mail, Decision(
            ANSWER_CATEGORY[answer], "ai răspuns așa la mailurile acestui expeditor", "tu"))
    return None


def raise_important(mail: Mail, decision: Decision) -> Decision:
    """Correct a verdict that is too low. Runs after the AI, which still decides about spam."""
    if (decision.category not in (READ, NOTIFICATION, NEWSLETTER) or mail.dmarc != "pass"
            or mail.labels & {"CATEGORY_PROMOTIONS", "CATEGORY_SOCIAL"}):
        return decision
    for reason, words in CLEARLY_IMPORTANT:
        if words.search(mail.subject):
            return Decision(IMPORTANT, f"{reason}: {decision.reason}", "regulă")
    return decision


def guard_spam(category: str, certain: bool, protected: bool, reason: str) -> Decision:
    """Only a certain verdict about an unknown sender may move a mail to Spam."""
    if category == SPAM and protected:
        return Decision(REVIEW, f"pare spam, dar cunoști expeditorul: {reason}", "claude")
    if category == SPAM and not certain:
        return Decision(REVIEW, f"posibil spam: {reason}", "claude")
    return Decision(category, reason, "claude")
