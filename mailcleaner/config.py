import os
import shutil
import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Config:
    query: str = "in:inbox newer_than:30d"
    max_per_run: int = 50
    archive_newsletters: bool = False
    use_plan: bool = True  # Claude Code on the user's plan; False = API key
    model: str = "claude-opus-5-6"
    max_chars: int = 4000
    important: tuple[str, ...] = ()
    never_spam: tuple[str, ...] = ()
    always_spam: tuple[str, ...] = ()


def _senders(section: dict, key: str) -> tuple[str, ...]:
    value = section.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ValueError(f"config.toml: „{key}” trebuie să fie o listă de adrese")
    return tuple(v.strip().lower().lstrip("@") for v in value if v.strip().lstrip("@"))


def load_config(path: Path = ROOT / "config.toml") -> Config:
    if not path.exists():  # first start: begin with the published defaults
        shutil.copyfile(ROOT / "config.example.toml", path)
    data = tomllib.loads(path.read_text(encoding="utf-8-sig"))
    general, claude, senders = (data.get(k, {}) for k in ("general", "claude", "expeditori"))
    mode = claude.get("mod", "abonament")
    if mode not in ("abonament", "api"):
        raise ValueError("config.toml: „mod” trebuie să fie \"abonament\" sau \"api\"")
    return Config(
        use_plan=mode == "abonament",
        query=general.get("cautare", Config.query),
        max_per_run=int(general.get("maxim_pe_rulare", Config.max_per_run)),
        archive_newsletters=bool(general.get("arhiveaza_newsletter", False)),
        model=claude.get("model", Config.model),
        max_chars=int(claude.get("maxim_caractere", Config.max_chars)),
        important=_senders(senders, "mereu_important"),
        never_spam=_senders(senders, "niciodata_spam"),
        always_spam=_senders(senders, "mereu_spam"),
    )


def load_env(path: Path = ROOT / ".env") -> None:
    """Load KEY=value lines; variables that are already set win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        key, sep, value = line.strip().partition("=")
        value = value.strip().strip("\"'")
        if sep and value and not key.startswith("#"):
            os.environ.setdefault(key.strip(), value)
