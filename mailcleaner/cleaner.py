"""The main flow: read, decide, and (only with apply=True) label and move."""
import json
from collections import Counter, defaultdict
from datetime import datetime

from .classifier import ClassifyError
from .config import Config
from .mail import Mail, parse_message
from .rules import (IMPORTANT, NEWSLETTER, NOTIFICATION, READ, REVIEW, SPAM,
                    Decision, apply_rules, guard_spam, matches, raise_important)

DELETE = "de_sters"  # only a proposal: the user empties it
LABELS = {
    IMPORTANT: "Ordine/1 Important",
    READ: "Ordine/2 De citit",
    NOTIFICATION: "Ordine/3 Notificări",
    NEWSLETTER: "Ordine/4 Newsletter",
    REVIEW: "Ordine/5 De verificat",
    DELETE: "Ordine/6 De șters",
}
TOPICS = {
    "bani": "Subiecte/Bani și facturi",
    "contracte": "Subiecte/Contracte și acte",
    "conturi": "Subiecte/Conturi și parole",
    "munca": "Subiecte/Muncă și joburi",
    "scoala": "Subiecte/Cursuri și școală",
    "cumparaturi": "Subiecte/Cumpărături și livrări",
    "auto": "Subiecte/Auto și călătorii",
    "casa": "Subiecte/Casă și sănătate",
    "software": "Subiecte/Software și dezvoltare",
    "divertisment": "Subiecte/Jocuri și divertisment",
    "social": "Subiecte/Rețele sociale",
    "personal": "Subiecte/Personal",
    "altele": "Subiecte/Altele",
}
ICONS = {IMPORTANT: "🔴 Important", READ: "🟡 De citit", NOTIFICATION: "🔵 Notificare",
         NEWSLETTER: "⚪ Newsletter", REVIEW: "🟠 De verificat", SPAM: "🚫 Spam",
         DELETE: "🗑️ De șters"}
MAX_FAILURES_IN_A_ROW = 3
MANY = 20  # from here on, change mails in one Gmail call
SPAM_QUERY = "in:spam"
TRASH, UNTRASH, RESTORE = "cos", "scoate_din_cos", "original"
ACTIONS = (*LABELS, SPAM, TRASH, UNTRASH, RESTORE)


class Cleaner:
    def __init__(self, gmail, store, classifier, config: Config, out=print,
                 on_decision=lambda mail, decision: None, should_stop=lambda: False):
        self.gmail, self.store, self.classifier = gmail, store, classifier
        self.config, self.out = config, out
        self.on_decision, self.should_stop = on_decision, should_stop

    def decide(self, mail: Mail, own_address: str) -> Decision:
        decision = apply_rules(mail, self.config, self.store.answers())
        if decision:
            return decision
        verdict = self.store.get_verdict(mail.id)
        if verdict is None:
            verdict = self.classifier.classify(mail)
            self.store.save_verdict(mail.id, verdict)
        protected = False
        # Spammers forge your own address, and a forged address proves nothing.
        if verdict.categorie == SPAM and mail.dmarc != "fail" and mail.address != own_address:
            protected = (matches(mail.address, self.config.never_spam)
                         or self.gmail.has_written_to(mail.address))
        return raise_important(
            mail, guard_spam(verdict.categorie, verdict.sigur, protected, verdict.motiv))

    def plan_change(self, mail: Mail, decision: Decision, label_ids) -> tuple[list, list]:
        if decision.category == SPAM:
            add, remove = ["SPAM"], ["INBOX"]
        else:
            add, remove = [label_ids[LABELS[decision.category]]], []
            if decision.category == NEWSLETTER and self.config.archive_newsletters:
                remove = ["INBOX"]
        # Record only real changes, so undo restores exactly what was there.
        return ([x for x in add if x not in mail.labels],
                [x for x in remove if x in mail.labels])

    def _mails(self, ids, is_done, counts: Counter):
        """Yield (mail, decision) for new mails, within the limits of one run."""
        own_address = self.gmail.address()
        handled = failures = 0
        # Read the whole list first: moving mails while paging could skip some.
        for message_id in list(ids):
            if self.should_stop():
                self.out("Oprit la cererea ta.")
                return
            if is_done(message_id):
                continue
            if handled >= self.config.max_per_run:
                self.out(f"M-am oprit la limita de {self.config.max_per_run} mailuri pe rulare.")
                return
            message = self.gmail.get(message_id)
            if message is None:
                continue
            handled += 1
            mail = parse_message(message)
            try:
                decision = self.decide(mail, own_address)
            except ClassifyError as e:
                counts["erori"] += 1
                failures += 1
                self.out(f"⚠️  Sărit: {mail.subject[:60]} ({e})")
                if failures >= MAX_FAILURES_IN_A_ROW:
                    self.out("Prea multe erori la rând, mă opresc.")
                    return
                continue
            failures = 0
            yield mail, decision
            counts[decision.category] += 1
            self.on_decision(mail, decision)
            self.out(f"{ICONS[decision.category]:<16} {mail.sender[:35]:<35} | {mail.subject[:60]}"
                     f"\n{'':17}↳ {decision.reason} [{decision.source}]")

    def run(self, apply: bool) -> Counter:
        run_id = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        label_ids = self.gmail.ensure_labels(list(LABELS.values())) if apply else {}
        counts = Counter()
        for mail, decision in self._mails(
                self.gmail.message_ids(self.config.query), self.store.is_done, counts):
            if apply:
                added, removed = self.plan_change(mail, decision, label_ids)
                self.store.begin(run_id, mail, decision, added, removed)
                exists = not (added or removed) or self.gmail.modify(mail.id, added, removed)
                self.store.set_status(mail.id, "applied" if exists else "gone")
        return counts

    def check_spam(self) -> Counter:
        """Look for good mails in Gmail's Spam folder. Only the user moves them out."""
        def is_done(message_id):
            change = self.store.get_change(message_id)
            return (self.store.get_spam_check(message_id) is not None
                    or change is not None and change["status"] != "undone")
        counts = Counter()
        ids = self.gmail.message_ids(SPAM_QUERY, in_spam=True)
        for mail, decision in self._mails(ids, is_done, counts):
            self.store.add_spam_check(mail, decision)
        return counts

    def act(self, message_id: str, action: str) -> bool:
        """Do what the user chose for one mail. False if the mail no longer exists."""
        if action not in ACTIONS:
            raise ValueError(f"Acțiune necunoscută: {action}")
        old = self.store.get_change(message_id)
        source = old or self.store.get_spam_check(message_id)
        if source is None:
            raise ValueError("Mail necunoscut.")  # only mails this program has shown
        active = old is not None and old["status"] != "undone"
        added = set(json.loads(old["added"])) if active else set()
        removed = set(json.loads(old["removed"])) if active else set()
        if action == RESTORE and not active:
            return True
        now = self.gmail.current_labels(message_id)
        if now is None:
            if old:
                self.store.set_status(message_id, "gone")
            return False

        category, status = source["category"], "applied"
        if action == RESTORE:
            add, remove, status = removed, added, "undone"
        elif action == TRASH:
            add, remove, status = {"TRASH"}, {"INBOX", "SPAM"}, "trashed"
        else:
            if action == UNTRASH:
                action = category  # back to where it was sorted
            category = action
            label_ids = self.gmail.ensure_labels(list(LABELS.values()))
            ours = set(label_ids.values())
            if action == SPAM:
                add, remove = {"SPAM"}, ours | {"INBOX", "TRASH"}
            else:
                label = label_ids[LABELS[action]]
                add, remove = {label}, (ours - {label}) | {"SPAM", "TRASH"}
                kept = action not in (NEWSLETTER, DELETE)
                if now & {"SPAM", "TRASH"} or (kept and "INBOX" in removed):
                    add.add("INBOX")
        add, remove = add - now, remove & now

        # Keep the total difference from the original, so undo always gets back to it.
        if action != RESTORE:
            added, removed = ((added - remove) | (add - removed),
                              (removed - add) | (remove - added))
        self.store.put_change({
            "message_id": message_id, "run_id": "",  # not part of any automatic run
            "at": datetime.now().isoformat(timespec="seconds"),
            "sender": source["sender"], "subject": source["subject"], "category": category,
            "reason": source["reason"] if category == source["category"] else "ales de tine",
            "source": source["source"] if category == source["category"] else "tu",
            "added": json.dumps(sorted(added)), "removed": json.dumps(sorted(removed)),
            "status": status})
        try:
            exists = not (add or remove) or self.gmail.modify(message_id, sorted(add), sorted(remove))
        except Exception:
            if old:
                self.store.put_change(dict(old))
            else:
                self.store.delete_change(message_id)
            raise
        if not exists:
            self.store.set_status(message_id, "gone")
        return exists

    def undo(self, everything: bool) -> int:
        restored = 0
        groups = defaultdict(list)
        for row in self.store.undoable(everything):
            groups[row["added"], row["removed"]].append(row)
        for (added, removed), rows in groups.items():
            added, removed = json.loads(added), json.loads(removed)
            if len(rows) >= MANY:
                self._restore_many([r["message_id"] for r in rows], added, removed)
                restored += len(rows)
                self.out(f"↩️  {len(rows)} mailuri")
                continue
            for row in rows:
                exists = (not (added or removed)
                          or self.gmail.modify(row["message_id"], removed, added))
                self.store.set_status(row["message_id"], "undone" if exists else "gone")
                restored += exists
                self.out(f"↩️  {row['sender'][:35]:<35} | {row['subject'][:60]}")
        return restored

    def _restore_many(self, ids: list[str], added: list[str], removed: list[str]) -> None:
        if added or removed:
            self.gmail.modify_many(ids, removed, added)
        self.store.set_status_many(ids, "undone")

    def act_many(self, message_ids: list[str], action: str) -> int:
        """Trash or restore many mails at once; other actions go one by one."""
        if len(message_ids) < MANY or action not in (TRASH, RESTORE):
            return sum(self.act(m, action) for m in message_ids)
        groups, done = defaultdict(list), 0
        for message_id in message_ids:
            row = self.store.get_change(message_id)
            if row is None or row["status"] not in ("applied", "trashed"):
                done += self.act(message_id, action)
            elif action == RESTORE or row["status"] == "applied":
                groups[row["added"], row["removed"]].append(row)
        for (added, removed), rows in groups.items():
            ids = [r["message_id"] for r in rows]
            old_added, old_removed = json.loads(added), json.loads(removed)
            if action == RESTORE:
                self._restore_many(ids, old_added, old_removed)
            else:
                # These mails came from the Inbox, so it is a change unless already recorded.
                new = {"added": json.dumps(sorted({*old_added, "TRASH"})),
                       "removed": json.dumps(sorted({*old_removed, "INBOX"})),
                       "status": "trashed", "run_id": ""}
                self.store.update_many(ids, new)
                try:
                    self.gmail.modify_many(ids, ["TRASH"], ["INBOX"])
                except Exception:
                    for row in rows:
                        self.store.put_change(dict(row))
                    raise
            done += len(ids)
        return done
