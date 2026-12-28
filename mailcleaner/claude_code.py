"""Classify through Claude Code, on the user's own Claude plan (no API key).

The mail is untrusted, so Claude Code gets no tools, no MCP servers, none of
the user's settings, and an empty folder. The mail goes in through stdin only.
"""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from pydantic import BaseModel, ValidationError

from .classifier import SYSTEM, Classifier, ClassifyError, FatalClassifyError, Verdict, build_prompt
from .config import Config
from .local_ai import LocalClassifier
from .mail import Mail

TIMEOUT_SECONDS = 180
LOGIN = "Claude Code nu este conectat. Rulează o dată: claude.cmd auth login"
KEEP_ENV = {"CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CONFIG_DIR"}


def find_claude() -> str:
    found = shutil.which("claude.exe")
    if found:
        return found
    # npm installs a .cmd wrapper; call the program behind it, because cmd.exe
    # would mangle the quotes in the JSON schema.
    wrapper = shutil.which("claude")
    if wrapper:
        exe = Path(wrapper).parent / "node_modules/@anthropic-ai/claude-code/bin/claude.exe"
        if exe.exists():
            return str(exe)
    raise FatalClassifyError("Nu găsesc Claude Code pe acest PC. Vezi README.md.")


def clean_env() -> dict[str, str]:
    """Drop variables that would switch to an API key or to another session."""
    return {k: v for k, v in os.environ.items()
            if k in KEEP_ENV or not k.upper().startswith(("ANTHROPIC", "CLAUDE"))}


class ClaudeCodeClassifier:
    units_per_call = 35
    parallel_calls = 3

    def __init__(self, model: str, max_chars: int, run=subprocess.run):
        self.max_chars = max_chars
        self.calls = 0
        self._run = run
        self._folder = tempfile.TemporaryDirectory(prefix="mailcleaner-")
        self._model, self._claude = model, find_claude()
        self.command = self._command(SYSTEM, Verdict)

    def _command(self, system: str, answer: type[BaseModel]) -> list[str]:
        return [
            self._claude, "-p", "--model", self._model, "--effort", "low",
            "--tools", "", "--disallowedTools", "mcp__*", "--strict-mcp-config",
            "--setting-sources", "", "--disable-slash-commands",
            "--no-session-persistence", "--permission-mode", "dontAsk",
            "--system-prompt", system, "--output-format", "json",
            "--json-schema", json.dumps(answer.model_json_schema()),
        ]

    def classify(self, mail: Mail) -> Verdict:
        result = self._call(self.command, build_prompt(mail, self.max_chars))
        if result.get("stop_reason") == "refusal":
            return Verdict(motiv="Claude nu a putut evalua mailul", categorie="spam", sigur=False)
        return self._parse(Verdict, result)

    def ask(self, system: str, answer: type[BaseModel], prompt: str) -> BaseModel:
        """One question with its own instructions and answer format."""
        result = self._call(self._command(system, answer), prompt)
        if result.get("stop_reason") == "refusal":
            raise ClassifyError("Claude nu a putut evalua grupul")
        return self._parse(answer, result)

    def _call(self, command: list[str], prompt: str) -> dict:
        try:
            done = self._run(
                command, input=prompt, capture_output=True,
                encoding="utf-8", errors="replace", timeout=TIMEOUT_SECONDS,
                cwd=self._folder.name, env=clean_env(),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired as e:
            raise ClassifyError("Claude Code nu a răspuns la timp") from e
        try:
            result = json.loads(done.stdout)
        except json.JSONDecodeError as e:
            detail = (done.stderr or done.stdout).strip()[:200]
            raise FatalClassifyError(f"Claude Code nu a pornit corect: {detail}") from e

        if result.get("is_error"):
            self._raise(result)
        self.calls += 1
        return result

    @staticmethod
    def _parse(answer: type[BaseModel], result: dict) -> BaseModel:
        try:
            return answer.model_validate(result.get("structured_output"))
        except ValidationError as e:
            raise ClassifyError("răspuns incomplet de la Claude Code") from e

    @staticmethod
    def _raise(result: dict) -> None:
        text = str(result.get("result") or result.get("subtype") or "eroare necunoscută")[:200]
        status = result.get("api_error_status")
        if result.get("api_error") == "no_credential" or status == 401:
            raise FatalClassifyError(LOGIN)
        if status in (403, 404, 429) or "limit" in text.lower():
            raise FatalClassifyError(f"Claude Code s-a oprit: {text}")
        raise ClassifyError(f"Claude Code: {text}")

    def cost(self) -> None:
        return None  # counted against the plan's usage limits, not billed per mail


def make_classifier(config: Config):
    if config.mode == "local":
        return LocalClassifier(config.local_model, config.max_chars)
    backend = ClaudeCodeClassifier if config.mode == "abonament" else Classifier
    return backend(config.model, config.max_chars)
