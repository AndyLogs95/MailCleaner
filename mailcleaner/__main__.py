import argparse
import getpass
import sys
from datetime import datetime

from . import accounts, app_window, web
from .bulk import BulkSorter
from .claude_code import make_classifier
from .cleaner import ICONS, Cleaner
from .config import ROOT, load_config, load_env
from .errors import EXPECTED, explain

LOG = ROOT / "mailcleaner.log"
MAX_LOG_BYTES = 1_000_000


def _setup_output() -> None:
    if sys.stdout is None:  # started by Task Scheduler through pythonw: no console
        mode = "w" if LOG.exists() and LOG.stat().st_size > MAX_LOG_BYTES else "a"
        sys.stdout = sys.stderr = open(LOG, mode, encoding="utf-8", buffering=1)
        print(f"\n=== {datetime.now():%Y-%m-%d %H:%M:%S} ===")
    else:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mailcleaner", description="Face ordine în Gmail.")
    commands = parser.add_subparsers(dest="command", required=True)
    login = commands.add_parser("login", help="conectează un cont Google")
    login.add_argument("--parola", metavar="ADRESA",
                       help="cu parolă de aplicație, fără proiect în Google Cloud")
    commands.add_parser("conturi", help="arată conturile conectate")
    run = commands.add_parser("run", help="simulare; cu --aplica face și schimbările")
    run.add_argument("--aplica", action="store_true", help="pune etichete și mută spamul")
    everything = commands.add_parser(
        "tot", help="sortează tot Inboxul pe importanță și subiecte; poate dura peste o oră")
    undo = commands.add_parser("undo", help="anulează ultima rulare")
    undo.add_argument("--tot", action="store_true", help="anulează toate rulările")
    ui = commands.add_parser("interfata", help="deschide interfața în fereastra ei")
    ui.add_argument("--port", type=int, default=8765)
    ui.add_argument("--fara-consola", action="store_true", help="fără fereastra neagră (pentru dublu clic)")
    ui.add_argument("--fara-browser", action="store_true", help="nu deschide browserul")
    log = commands.add_parser("jurnal", help="arată ultimele schimbări")
    log.add_argument("-n", type=int, default=30, help="câte (implicit 30)")
    spam = commands.add_parser("spam", help="caută mailuri bune în Spam, fără să mute nimic")
    for command in (run, everything, undo, log, spam):
        command.add_argument("--cont", help="doar acest cont (implicit: toate)")
    return parser


def _run(args, address: str, store) -> None:
    config = load_config()
    classifier = make_classifier(config)
    cleaner = Cleaner(accounts.connect(address), store, classifier, config)
    if args.command == "spam":
        print("Verific folderul Spam. Nu mut nimic; decizi tu, din interfață.\n")
    elif not args.aplica:
        print("SIMULARE: nu se schimbă nimic în Gmail.\n")
    try:
        counts = cleaner.check_spam() if args.command == "spam" else cleaner.run(args.aplica)
    finally:
        cost = classifier.cost()
        if classifier.calls:
            estimate = f", aproximativ ${cost:.4f}" if cost is not None else ""
            print(f"\nAI-ul a citit {classifier.calls} mailuri{estimate}.")
    print("\nRezumat:" if counts else "\nNiciun mail nou.")
    for category, count in counts.most_common():
        print(f"  {ICONS.get(category, category)}: {count}")
    if counts and args.command == "run" and not args.aplica:
        print("\nDacă arată bine, rulează: .\\mailcleaner.cmd run --aplica")


def _sort_everything(address: str, store) -> None:
    config = load_config()
    sorter = BulkSorter(accounts.connect(address), store, make_classifier(config), config,
                        progress=lambda text: print(f"\r{text:<70}", end="", flush=True))
    counts = sorter.run(apply=True)
    print("\nRezumat:" if counts else "\nNimic nou de sortat.")
    for category, count in counts.most_common():
        print(f"  {ICONS.get(category, category)}: {count}")


def _for_account(args, address: str) -> None:
    store = accounts.open_store(address)
    try:
        if args.command in ("run", "spam"):
            _run(args, address, store)
        elif args.command == "tot":
            _sort_everything(address, store)
        elif args.command == "undo":
            restored = Cleaner(accounts.connect(address), store, None, load_config()).undo(args.tot)
            print(f"Am anulat schimbările la {restored} mailuri.")
        else:
            for row in store.recent(args.n):
                print(f"{row['at']}  {ICONS.get(row['category'], row['category'])}"
                      f"  [{row['status']}]\n    {row['sender']} | {row['subject']}\n"
                      f"    ↳ {row['reason']}")
    finally:
        store.close()


def main() -> int:
    _setup_output()
    args = _parser().parse_args()
    load_env()
    failed = False
    try:
        accounts.migrate()
        if args.command == "login":
            if args.parola:
                password = getpass.getpass("Parola de aplicație (nu se vede când o scrii): ")
                print(f"Conectat la {accounts.login_with_password(args.parola, password)}")
            else:
                print(f"Conectat la {accounts.login()}")
        elif args.command == "interfata":
            if args.fara_consola:
                app_window.without_console("MailCleaner")
            web.serve(args.port, open_browser=not args.fara_browser)
        elif args.command == "conturi":
            print("\n".join(accounts.addresses()) or "Niciun cont conectat.")
        else:
            chosen = [accounts.check(args.cont)] if args.cont else accounts.addresses()
            if not chosen:
                raise accounts.LoginNeeded(
                    "Niciun cont conectat. Rulează: .\\mailcleaner.cmd login")
            for address in chosen:
                print(f"\n── {address} ──")
                try:
                    _for_account(args, address)
                except EXPECTED as e:  # the other accounts still get their turn
                    print(f"\n❌ {explain(e)}")
                    failed = True
    except EXPECTED as e:
        print(f"\n❌ {explain(e)}")
        failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
