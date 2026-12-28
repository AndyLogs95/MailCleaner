"""Classify with a model that runs on this PC, through Ollama. No mail leaves the PC."""
import json
import urllib.error
import urllib.request

from pydantic import BaseModel, ValidationError

from .classifier import SYSTEM, ClassifyError, FatalClassifyError, Verdict, build_prompt
from .mail import Mail

URL = "http://127.0.0.1:11434/api/chat"  # fixed on purpose: never another computer
TIMEOUT_SECONDS = 300  # the first question also loads the model
CONTEXT_TOKENS = 4096
VERDICT_TOKENS, LIST_TOKENS = 300, 1000  # stop a model that would never finish
MAX_CHARS = 1500  # enough to judge a mail, and much faster than the full text
NOT_RUNNING = "Ollama nu răspunde. Pornește Ollama (ollama.com) și încearcă din nou."

# No proxy, so that the mail text cannot take a detour through another machine.
_open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open


class LocalClassifier:
    units_per_call = 6  # small models lose track of long lists
    parallel_calls = 1

    def __init__(self, model: str, max_chars: int, open_url=_open):
        if "cloud" in model.lower():
            raise FatalClassifyError(
                f"Modelul „{model}” rulează pe serverele Ollama, nu pe acest PC. Alege altul.")
        self.model, self.max_chars = model, min(max_chars, MAX_CHARS)
        self.calls = 0
        self._open = open_url

    def classify(self, mail: Mail) -> Verdict:
        verdict = self._question(
            SYSTEM, Verdict, build_prompt(mail, self.max_chars), VERDICT_TOKENS)
        # Small models are sometimes "certain" that a good mail is spam, so the user decides.
        if verdict.categorie == "spam":
            return verdict.model_copy(update={"sigur": False})
        # They also take a friendly newsletter for a personal mail.
        if verdict.categorie == "de_citit" and (
                mail.has_unsubscribe or "CATEGORY_PROMOTIONS" in mail.labels):
            return verdict.model_copy(update={"categorie": "newsletter"})
        return verdict

    def ask(self, system: str, answer: type[BaseModel], prompt: str) -> BaseModel:
        return self._question(system, answer, prompt, LIST_TOKENS)

    def _question(self, system: str, answer: type[BaseModel], prompt: str, limit: int) -> BaseModel:
        body = {
            "model": self.model, "stream": False, "think": False,
            "format": answer.model_json_schema(),
            "options": {"temperature": 0, "num_ctx": CONTEXT_TOKENS,
                        "num_predict": limit},
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": prompt}],
        }
        request = urllib.request.Request(
            URL, json.dumps(body).encode(), {"Content-Type": "application/json"})
        try:
            with self._open(request, timeout=TIMEOUT_SECONDS) as response:
                text = json.load(response)["message"]["content"]
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise FatalClassifyError(
                    f"Modelul local lipsește. Rulează: ollama pull {self.model}") from e
            raise ClassifyError(f"Ollama a răspuns cu eroarea {e.code}") from e
        except TimeoutError as e:
            raise ClassifyError("modelul local nu a răspuns la timp") from e
        except urllib.error.URLError as e:
            if isinstance(e.reason, TimeoutError):
                raise ClassifyError("modelul local nu a răspuns la timp") from e
            raise FatalClassifyError(NOT_RUNNING) from e
        except (KeyError, json.JSONDecodeError) as e:
            raise ClassifyError("răspuns neclar de la Ollama") from e
        self.calls += 1
        try:
            return answer.model_validate_json(text)
        except ValidationError as e:
            raise ClassifyError("răspuns incomplet de la modelul local") from e

    def cost(self) -> None:
        return None
