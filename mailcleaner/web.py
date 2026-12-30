"""Local web interface. It listens on this PC only (127.0.0.1)."""
import json
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import accounts, app_window
from .claude_code import make_classifier
from .bulk import BulkSorter
from .cleaner import ACTIONS, TRASH, Cleaner
from .config import load_config
from .errors import EXPECTED, explain
from .gmail import LoginNeeded
from .store import ANSWERS

PAGE = Path(__file__).with_name("ui.html")
MAX_ROWS = 300  # shown at once; actions can still cover a whole filter
MAX_BODY = 1_000_000
LINKS = ("https://mail.google.com/mail/", "https://myaccount.google.com/")  # the only pages it opens


class Server(ThreadingHTTPServer):
    # On Windows, address reuse would let a second copy share the port silently.
    allow_reuse_address = False


class Job:
    """At most one task at a time, in a background thread. Logins run beside it."""

    def __init__(self, accounts=accounts, classifier=make_classifier):
        self.accounts, self._classifier = accounts, classifier
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.kind = ""
        self.running = False
        self.progress = ""
        self.items: list[dict] = []
        self.messages: list[str] = []
        self.errors: list[str] = []
        self.login = {"active": False, "error": "", "address": "", "password": False}

    def start(self, kind: str, chosen: list[str], action: str = "", mails=()) -> bool:
        with self._lock:
            if self.running:
                return False
            self.running, self.kind = True, kind
            self.items, self.messages, self.errors, self.progress = [], [], [], ""
            self._stop.clear()
        threading.Thread(target=self._work, args=(kind, chosen, action, mails), daemon=True).start()
        return True

    def stop(self) -> None:
        self._stop.set()

    def start_login(self, address: str = "", password: str = "") -> None:
        # A new attempt replaces one that was abandoned in the browser.
        attempt = self.login = {"active": True, "error": "", "address": "",
                                "password": bool(password)}

        def work():
            try:
                attempt["address"] = (self.accounts.login_with_password(address, password)
                                      if password else self.accounts.login())
            except EXPECTED as e:
                attempt["error"] = explain(e)
            except Exception as e:
                attempt["error"] = f"Eroare neașteptată: {type(e).__name__}: {e}"
            finally:
                attempt["active"] = False
        threading.Thread(target=work, daemon=True).start()

    def _work(self, kind: str, chosen: list[str], action: str, mails) -> None:
        try:
            for address in chosen:
                if self._stop.is_set():
                    break
                try:
                    self._one_account(kind, address, action, [m for a, m in mails if a == address])
                except EXPECTED as e:
                    self.errors.append(f"{address}: {explain(e)}")
                except Exception as e:  # keep the interface usable and show what happened
                    self.errors.append(f"{address}: {type(e).__name__}: {e}")
        finally:
            self.running = False

    def _one_account(self, kind: str, address: str, action: str, message_ids: list[str]) -> None:
        if kind == "deconectare":
            self.accounts.remove(address)
            self.messages.append(f"Am deconectat {address}.")
            return

        def add(mail, decision):
            self.items.append({
                "account": address, "message_id": mail.id, "sender": mail.sender,
                "subject": mail.subject, "category": decision.category,
                "reason": decision.reason, "status": "simulated", "at": ""})

        def say(text):  # per-mail lines are shown as items
            if "↳" not in text:
                self.messages.append(text.strip())

        store, account = self.accounts.open_store(address), None
        try:
            account = self.accounts.connect(address)
            config = load_config()
            if kind == "ordine_tot":
                def show(text):
                    self.progress = text
                sorter = BulkSorter(account, store, self._classifier(config), config, out=say,
                                    progress=show, should_stop=self._stop.is_set)
                counts = sorter.run(apply=True)
                self.messages.append(f"{address}: {sum(counts.values())} mailuri sortate.")
                return
            needs_claude = kind in ("simulare", "ordine", "spam")
            cleaner = Cleaner(account, store, self._classifier(config) if needs_claude else None,
                              config, out=say, on_decision=add, should_stop=self._stop.is_set)
            if kind == "anulare":
                cleaner.out = lambda text: None
                self.messages.append(f"Am anulat schimbările la {cleaner.undo(False)} mailuri.")
            elif kind == "actiune":
                done = cleaner.act_many(message_ids, action)
                self.messages.append(f"{done} din {len(message_ids)} mailuri modificate.")
            else:
                counts = cleaner.check_spam() if kind == "spam" else cleaner.run(kind == "ordine")
                if not counts and not self._stop.is_set():
                    self.messages.append("Niciun mail nou.")
        finally:
            if account:
                account.close()
            store.close()

    def state(self) -> dict:
        running = self.running  # read before the rows, so "finished" means complete rows
        connected, counts, questions = self.accounts.addresses(), [], []
        for address in connected:
            store = self.accounts.open_store(address)
            try:
                counts += [dict(r) | {"account": address} for r in store.summary()]
                questions += [dict(r) | {"account": address} for r in store.questions()]
            finally:
                store.close()
        return {"running": running, "kind": self.kind, "items": list(self.items),
                "progress": self.progress, "messages": list(self.messages),
                "errors": list(self.errors), "accounts": connected,
                "login": dict(self.login), "counts": counts, "questions": questions}

    def answer(self, body: dict) -> None:
        """Save the user's opinion about one mail. Nothing changes in Gmail."""
        address, answer = body["account"], body["answer"]
        if address not in self.accounts.addresses():
            raise ValueError("cont neconectat")
        if answer is not None and answer not in ANSWERS:
            raise ValueError("răspuns necunoscut")
        store = self.accounts.open_store(address)
        try:
            if not store.answer(str(body["id"]), answer):
                raise ValueError("mail necunoscut")
        finally:
            store.close()

    def find(self, body: dict) -> list[dict]:
        """All mails that match the filters of the interface."""
        connected, account = self.accounts.addresses(), body.get("account")
        if account and account not in connected:
            raise ValueError("cont neconectat")
        rows = []
        for address in [account] if account else connected:
            store = self.accounts.open_store(address)
            try:
                rows += [dict(r) | {"account": address} for r in store.find(
                    str(body.get("filter", "")), str(body.get("topic", "")),
                    str(body.get("search", "")).strip())]
            finally:
                store.close()
        if not account:
            rows.sort(key=lambda r: r["sent_ms"], reverse=True)
        return rows


def make_server(port: int, job: Job) -> ThreadingHTTPServer:
    token = secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        def _reply(self, status: int, body: bytes, kind: str = "application/json") -> None:
            self.send_response(status)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; img-src data:; style-src 'unsafe-inline'; "
                             "script-src 'unsafe-inline'; connect-src 'self'; "
                             "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, data, status: int = 200) -> None:
            self._reply(status, json.dumps(data, ensure_ascii=False).encode())

        def _allowed(self, need_token: bool) -> bool:
            # Other websites open in the browser must not be able to use this server.
            port = self.server.server_address[1]
            host_ok = self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")
            token_ok = secrets.compare_digest(self.headers.get("X-Token", ""), token)
            if host_ok and (token_ok or not need_token):
                return True
            self._json({"error": "interzis"}, 403)
            return False

        def do_GET(self):
            if self.path == "/" and self._allowed(need_token=False):
                page = PAGE.read_text(encoding="utf-8").replace("__TOKEN__", token)
                self._reply(200, page.encode(), "text/html")
            elif self.path == "/api/state" and self._allowed(need_token=True):
                self._json(job.state())
            elif self.path not in ("/", "/api/state"):
                self._json({"error": "nu există"}, 404)

        def _body(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                raise ValueError("cerere prea mare")
            data = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(data, dict):
                raise ValueError("cerere nevalidă")
            return data

        def do_POST(self):
            if not self._allowed(need_token=True):
                # Windows drops the answer if the request was not read.
                self.rfile.read(min(int(self.headers.get("Content-Length") or 0), MAX_BODY))
                return
            kind = self.path.removeprefix("/api/")
            try:
                self._json(*self._command(kind, self._body()))
            except (ValueError, KeyError, TypeError, LoginNeeded) as e:
                self._json({"error": f"Cerere nevalidă: {e}"}, 400)

        def _command(self, kind: str, body: dict) -> tuple[dict, int]:
            if kind == "stop":
                job.stop()
                return {"ok": True}, 200
            if kind == "deschide":
                if not isinstance(body["url"], str) or not body["url"].startswith(LINKS):
                    raise ValueError("adresă nepermisă")
                webbrowser.open(body["url"])
                return {"ok": True}, 200
            if kind == "login":
                address, password = body.get("address", ""), body.get("password", "")
                if not isinstance(address, str) or not isinstance(password, str):
                    raise ValueError("date nevalide")
                if address and not password:
                    raise ValueError("lipsește parola de aplicație")
                if job.running:  # switching the login changes the journal of the account
                    return {"error": "Așteaptă să termin ce lucrez acum."}, 409
                job.start_login(address, password)
                return {"ok": True}, 200
            if kind == "raspuns":
                job.answer(body)
                return {"ok": True}, 200
            if kind == "mailuri":
                rows = job.find(body)
                return {"rows": rows[:MAX_ROWS], "total": len(rows)}, 200
            connected = job.accounts.addresses()
            action, mails = "", []
            if kind == "actiune":
                action = body["action"]
                if action not in ACTIONS:
                    raise ValueError("acțiune necunoscută")
                if "all" in body:  # everything that matches the filters
                    rows = job.find(body["all"])
                    if len(rows) != body["total"]:
                        raise ValueError("lista s-a schimbat între timp, încearcă din nou")
                    if action == TRASH:  # a mass delete never touches what must be kept
                        rows = [r for r in rows if not r["protected"]]
                    mails = [(r["account"], r["message_id"]) for r in rows]
                else:
                    mails = [(str(m["account"]), str(m["id"])) for m in body["mails"]]
                chosen = sorted({a for a, _ in mails})
            elif kind == "deconectare":
                chosen = [body["account"]]
            elif kind in ("simulare", "ordine", "ordine_tot", "anulare", "spam"):
                chosen = [body["account"]] if body.get("account") else connected
            else:
                return {"error": "nu există"}, 404
            if not chosen or not set(chosen) <= set(connected):
                raise ValueError("cont neconectat")
            started = job.start(kind, chosen, action, mails)
            return ({"ok": True}, 200) if started else ({"error": "Lucrez deja la ceva."}, 409)

        def log_message(self, *args):
            pass

    return Server(("127.0.0.1", port), Handler)


def serve(port: int, open_browser: bool = True) -> None:
    job = Job()
    try:
        server = make_server(port, job)
    except OSError:
        url = f"http://127.0.0.1:{port}"
        print(f"Portul {port} e deja folosit, probabil interfața e pornită: {url}")
        if open_browser:
            app_window.show("MailCleaner", url)
        return
    url = f"http://127.0.0.1:{server.server_address[1]}"
    print(f"Interfața e deschisă la {url}\nO oprești închizând fereastra sau cu Ctrl+C.")
    window = app_window.show("MailCleaner", url) if open_browser else None
    try:
        if window:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            app_window.wait(window, lambda: job.running)  # started work is finished first
        else:
            server.serve_forever()
    except KeyboardInterrupt:
        print("Oprit.")
    finally:
        server.server_close()
