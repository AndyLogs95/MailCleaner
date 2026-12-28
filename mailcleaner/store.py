"""Local journal (SQLite): what was changed, and Claude's cached verdicts."""
import json
import sqlite3
from contextlib import closing
from datetime import datetime
from email.utils import parseaddr
from pathlib import Path

from .classifier import Verdict
from .mail import Mail
from .rules import Decision

SCHEMA = """
CREATE TABLE IF NOT EXISTS verdicts (
    message_id TEXT PRIMARY KEY, verdict TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS changes (
    message_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, at TEXT NOT NULL,
    sender TEXT, subject TEXT, category TEXT, reason TEXT, source TEXT,
    added TEXT NOT NULL, removed TEXT NOT NULL,
    status TEXT NOT NULL);  -- pending, applied, undone, gone, trashed
CREATE TABLE IF NOT EXISTS spam_checks (  -- mails that Gmail itself put in Spam
    message_id TEXT PRIMARY KEY, at TEXT NOT NULL, sender TEXT, subject TEXT,
    category TEXT, reason TEXT, source TEXT);
CREATE TABLE IF NOT EXISTS mail_index (  -- headers, so that a big inbox is read once
    message_id TEXT PRIMARY KEY, sent_ms INTEGER, address TEXT, sender TEXT, subject TEXT,
    dmarc TEXT, unsubscribe INTEGER, labels TEXT, snippet TEXT);
CREATE TABLE IF NOT EXISTS protected (  -- never proposed for deletion
    message_id TEXT PRIMARY KEY, why TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bulk_verdicts (
    unit TEXT PRIMARY KEY, address TEXT, category TEXT, topic TEXT, keep INTEGER);
CREATE TABLE IF NOT EXISTS topics (message_id TEXT PRIMARY KEY, topic TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS opinions (  -- the user says how important these mails are
    message_id TEXT PRIMARY KEY, sender TEXT, subject TEXT, preview TEXT,
    answer TEXT);  -- one of ANSWERS, or NULL while there is no answer
"""
# One list of everything the interface can show.
SHOWN = """
SELECT c.message_id, c.at, c.sender, c.subject, c.category, c.reason, c.status,
       COALESCE(t.topic, '') AS topic, COALESCE(p.why, '') AS protected,
       COALESCE(i.sent_ms, 0) AS sent_ms
FROM changes c LEFT JOIN topics t USING (message_id) LEFT JOIN protected p USING (message_id)
     LEFT JOIN mail_index i USING (message_id)
UNION ALL
SELECT message_id, at, sender, subject, category, reason, 'in_spam', '', '', 0 FROM spam_checks
WHERE message_id NOT IN (SELECT message_id FROM changes WHERE status<>'undone')
"""
ANSWERS = ("important", "mai_putin", "stiri", "neimportant")
PLACES = ("in_spam", "trashed")  # filters by where a mail is, not by its category


class Store:
    def __init__(self, path: Path | str):
        self.db = sqlite3.connect(path, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.create_function("simple", 1, lambda text: (text or "").casefold(), deterministic=True)

    def close(self):
        self.db.close()

    def is_done(self, message_id: str) -> bool:
        # "pending" means a crash in the middle: do that mail again.
        with closing(self.db.execute(
                "SELECT 1 FROM changes WHERE message_id=? AND status<>'pending'",
                (message_id,))) as cur:
            return cur.fetchone() is not None

    def get_verdict(self, message_id: str) -> Verdict | None:
        row = self.db.execute(
            "SELECT verdict FROM verdicts WHERE message_id=?", (message_id,)).fetchone()
        return Verdict.model_validate_json(row["verdict"]) if row else None

    def save_verdict(self, message_id: str, verdict: Verdict) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO verdicts VALUES (?,?)",
                            (message_id, verdict.model_dump_json()))

    def begin(self, run_id: str, mail: Mail, decision: Decision,
              added: list[str], removed: list[str]) -> None:
        """Record the change before making it, so that it can always be undone."""
        with self.db:
            old = self.db.execute("SELECT added, removed FROM changes WHERE message_id=?",
                                  (mail.id,)).fetchone()
            if old:  # keep what an interrupted run may already have changed
                added = sorted(set(added) | set(json.loads(old["added"])))
                removed = sorted(set(removed) | set(json.loads(old["removed"])))
            self.db.execute(
                "INSERT OR REPLACE INTO changes VALUES (?,?,?,?,?,?,?,?,?,?,'pending')",
                (mail.id, run_id, datetime.now().isoformat(timespec="seconds"),
                 mail.sender, mail.subject, decision.category, decision.reason,
                 decision.source, json.dumps(added), json.dumps(removed)))

    def set_status(self, message_id: str, status: str) -> None:
        with self.db:
            self.db.execute("UPDATE changes SET status=? WHERE message_id=?", (status, message_id))

    def begin_many(self, run_id: str, items: list[tuple[Mail, Decision]],
                   added: list[str], removed: list[str]) -> None:
        for mail, decision in items:
            self.begin(run_id, mail, decision, added, removed)

    def set_status_many(self, message_ids: list[str], status: str) -> None:
        with self.db:
            self.db.executemany("UPDATE changes SET status=? WHERE message_id=?",
                                [(status, i) for i in message_ids])

    def update_many(self, message_ids: list[str], values: dict) -> None:
        with self.db:
            self.db.executemany(
                "UPDATE changes SET added=:added, removed=:removed, status=:status,"
                " run_id=:run_id WHERE message_id=:id", [values | {"id": i} for i in message_ids])

    def rename_labels(self, names: dict[str, str]) -> None:
        """Change label ids in the journal, so that undo works with another kind of login."""
        def new(text):
            return json.dumps(sorted(names.get(x, x) for x in json.loads(text)))
        with self.db:
            for row in self.db.execute("SELECT DISTINCT added, removed FROM changes").fetchall():
                self.db.execute(
                    "UPDATE changes SET added=?, removed=? WHERE added=? AND removed=?",
                    (new(row["added"]), new(row["removed"]), row["added"], row["removed"]))

    def set_topics(self, items: list[tuple[str, str]]) -> None:
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO topics VALUES (?,?)", items)

    def add_question(self, mail: Mail, preview: str) -> None:
        with self.db:  # an answer that was already given stays
            self.db.execute("INSERT OR IGNORE INTO opinions VALUES (?,?,?,?,NULL)",
                            (mail.id, mail.sender, mail.subject, preview))

    def questions(self) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM opinions ORDER BY rowid").fetchall()

    def answers(self) -> list[tuple[str, str, str]]:
        """(address, subject, answer) for every mail the user has judged."""
        return [(parseaddr(r["sender"])[1].lower(), r["subject"], r["answer"])
                for r in self.db.execute("SELECT * FROM opinions WHERE answer IS NOT NULL")]

    def answer(self, message_id: str, answer: str | None) -> bool:
        """Save what the user says. False if this mail was never asked about."""
        with self.db:
            return self.db.execute("UPDATE opinions SET answer=? WHERE message_id=?",
                                   (answer, message_id)).rowcount == 1

    def summary(self) -> list[sqlite3.Row]:
        return self.db.execute(f"SELECT status, category, topic, COUNT(*) AS n, MAX(at) AS last"
                               f" FROM ({SHOWN}) GROUP BY status, category, topic").fetchall()

    def find(self, chosen: str = "", topic: str = "", search: str = "") -> list[sqlite3.Row]:
        """Mails for one filter of the interface, newest first."""
        where, values = [], []
        if chosen in PLACES:
            where.append("status=?")
            values.append(chosen)
        else:
            where.append("status NOT IN ('in_spam','trashed')")
            if chosen:
                where.append("category=? AND status<>'undone'")
                values.append(chosen)
        if topic:
            where.append("topic=?")
            values.append(topic)
        if search:
            where.append("instr(simple(sender || ' ' || subject), ?) > 0")
            values.append(search.casefold())
        return self.db.execute(
            f"SELECT * FROM ({SHOWN}) WHERE {' AND '.join(where)}"
            " ORDER BY CASE WHEN sent_ms > 0 THEN sent_ms ELSE 1000 * unixepoch(at) END DESC",
            values).fetchall()

    def undoable(self, everything: bool) -> list[sqlite3.Row]:
        """Changes of the latest run that is not undone yet, or of all runs."""
        active = "status IN ('pending','applied','trashed')"
        if everything:
            return self.db.execute(f"SELECT * FROM changes WHERE {active}").fetchall()
        return self.db.execute(
            f"SELECT * FROM changes WHERE {active} AND run_id<>'' AND run_id="
            f"(SELECT MAX(run_id) FROM changes WHERE {active})").fetchall()

    def recent(self, limit: int) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT * FROM changes ORDER BY at DESC, rowid DESC LIMIT ?", (limit,)).fetchall()

    def get_change(self, message_id: str) -> sqlite3.Row | None:
        return self.db.execute(
            "SELECT * FROM changes WHERE message_id=?", (message_id,)).fetchone()

    def put_change(self, row: dict) -> None:
        """Write one full row; used by the actions the user takes by hand."""
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO changes VALUES (:message_id,:run_id,:at,:sender,"
                ":subject,:category,:reason,:source,:added,:removed,:status)", row)

    def delete_change(self, message_id: str) -> None:
        with self.db:
            self.db.execute("DELETE FROM changes WHERE message_id=?", (message_id,))

    def get_spam_check(self, message_id: str) -> sqlite3.Row | None:
        return self.db.execute(
            "SELECT * FROM spam_checks WHERE message_id=?", (message_id,)).fetchone()

    def add_spam_check(self, mail: Mail, decision: Decision) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO spam_checks VALUES (?,?,?,?,?,?,?)", (
                mail.id, datetime.now().isoformat(timespec="seconds"), mail.sender,
                mail.subject, decision.category, decision.reason, decision.source))

    def spam_checks(self, limit: int) -> list[sqlite3.Row]:
        """Checked mails that the user has not dealt with yet."""
        return self.db.execute(
            "SELECT * FROM spam_checks WHERE message_id NOT IN"
            " (SELECT message_id FROM changes WHERE status<>'undone')"
            " ORDER BY at DESC, rowid DESC LIMIT ?", (limit,)).fetchall()
