"""gitdig ask's model, run on this computer through Ollama. Nothing of a question may leave the
computer this way: the address must be this computer, the client takes no proxy from the
environment, follows no redirect and carries no GitHub token, and a model Ollama would forward to
its cloud is refused."""

import ipaddress
import json
import os
import shutil
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from gitdig import device
from gitdig.github import Problem
from gitdig.verdict import Say, one_line

ADDRESS = "http://127.0.0.1:11434"
CONTEXT = 32_768  # Tokens Ollama holds for one request, the answer included.
ANSWER = 3_000  # The most tokens an answer takes.
# Ollama silently drops the start of a prompt longer than its context, so each request's input is
# kept under this many UTF-8 bytes.
INPUT_BYTES = 84_000
FREE_GB = 10  # Disk left free after a download, where Ollama keeps models.
WAIT = 1_500  # Seconds an answer may take: a cold computer first loads the model.
OPTIONS = {"num_ctx": CONTEXT, "temperature": 0, "num_predict": ANSWER}
ELSEWHERE = (
    "Use gitdig in Codex or Claude Code instead: gitdig setup, then /gitdig in Claude Code "
    "or $gitdig in Codex."
)


@dataclass(frozen=True)
class Model:
    name: str  # The Ollama tag.
    download_gb: float
    memory_gb: float  # Total memory the computer needs.
    tested: str  # The date it was measured.
    why: str  # One line.


# Best first. Empty until a model has been measured answering well enough.
MODELS: tuple[Model, ...] = ()


def address() -> str:
    """Where Ollama answers: 127.0.0.1:11434, or OLLAMA_HOST read as the ollama command reads it
    when it names this computer. Any other host would receive the question and the code read, so
    it is refused, never replaced by the default."""
    value = os.environ.get("OLLAMA_HOST", "").strip()
    if not value:
        return ADDRESS
    scheme, given, rest = value.partition("://")
    scheme = scheme.lower() if given else "http"
    # As the ollama command reads it: without a scheme port 11434, with one its usual port.
    default = {"http": 80, "https": 443}.get(scheme, 0) if given else 11434
    try:
        parts = urlsplit(f"{scheme}://{rest if given else value}")
        host, port = parts.hostname or "", parts.port or default
    except ValueError:
        host, port = "", 0
    if not (default and port and _loopback(host)):
        named = f" names {host}, which" if host and not _loopback(host) else ""
        raise Problem(
            f"OLLAMA_HOST{named} is not an http address on this computer. gitdig ask sends the "
            "question and the code it reads only to Ollama on this computer: unset OLLAMA_HOST, "
            "or set it to 127.0.0.1:11434 or another local address."
        )
    where = f"[{host}]" if ":" in host else host
    return f"{scheme}://{where}:{port}{parts.path.rstrip('/')}"


def _loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def store() -> Path:
    """Where Ollama keeps models, or the nearest folder above it that exists: the disk it fills."""
    path = Path(os.environ.get("OLLAMA_MODELS") or Path.home() / ".ollama" / "models").expanduser()
    while not path.exists() and path != path.parent:
        path = path.parent
    return path


def choose(
    models: tuple[Model, ...], memory: float, free: float, installed: set[str]
) -> tuple[Model, list[str]]:
    """The first model that fits this computer's memory and, unless installed, leaves FREE_GB of
    disk after its download; and why each better one was passed over. A Problem if none fits."""
    passed = []
    for model in models:
        if model.memory_gb > memory:
            passed.append(
                f"{model.name} needs {model.memory_gb:g} GB of memory; this computer has {memory:g} GB"
            )
        elif _tag(model.name) not in installed and free - model.download_gb < FREE_GB:
            passed.append(
                f"{model.name} needs {model.download_gb + FREE_GB:g} GB of free disk "
                f"({model.download_gb:g} GB to download and {FREE_GB} GB left free); "
                f"there is {free:.1f} GB"
            )
        else:
            return model, passed
    reasons = "\n".join(f"  {reason}." for reason in passed)
    raise Problem(
        f"No local model gitdig ask has tested fits this computer:\n{reasons}\n{ELSEWHERE}"
    )


def _tag(name: str) -> str:
    """The name as Ollama lists it: a name without a tag means :latest."""
    return name if ":" in name.rsplit("/", 1)[-1] else f"{name}:latest"


class Ollama:
    """The chosen model on this computer, asked for one JSON answer at a time."""

    def __init__(self, transport: httpx.BaseTransport | None, say: Say):
        if not MODELS:
            raise Problem(f"No local model has been good enough for gitdig ask yet. {ELSEWHERE}")
        self.base = address()
        self.say = say
        self.model = ""
        # Its own client: GitHub's carries a token and follows redirects.
        self.http = httpx.Client(
            base_url=self.base,
            transport=transport,
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(30.0, read=WAIT),
        )

    def __enter__(self) -> "Ollama":
        return self

    def __exit__(self, *exc: object) -> None:
        self.http.close()

    def ready(self) -> None:
        """Chooses the model for this computer, downloads it once the person agrees, and refuses
        it if Ollama would run it elsewhere."""
        facts = device.facts()
        if facts["os"] != "macos" or facts["chip"] != "arm64":
            system = f"{facts['os'] or 'an unknown system'} on {facts['chip'] or 'an unknown chip'}"
            raise Problem(
                f"gitdig ask is tested only on Macs with Apple silicon; this computer reads as "
                f"{system}. {ELSEWHERE}"
            )
        if not facts["memory_gb"]:
            raise Problem(
                f"gitdig could not read this computer's memory, so it cannot tell which local "
                f"model fits. {ELSEWHERE}"
            )
        listed = self._json("GET", "/api/tags", None, "list its models").get("models")
        installed = {
            _tag(entry["name"])
            for entry in listed or []
            if isinstance(entry, dict) and isinstance(entry.get("name"), str)
        }
        where = store()
        free = shutil.disk_usage(where).free / 1e9
        model, passed = choose(MODELS, facts["memory_gb"], free, installed)
        for reason in passed:
            self.say(f"Not using a better model: {reason}.")
        if _tag(model.name) not in installed:
            self._download(model, free, where)
        shown = self._json("POST", "/api/show", {"model": model.name}, f"describe {model.name}")
        _here(model.name, shown)
        self.model = model.name
        self.say(f"Using {model.name} on this computer through Ollama.")

    def _download(self, model: Model, free: float, where: Path) -> None:
        facts = (
            f"{model.name} is not on this computer yet: a {model.download_gb:g} GB download.\n"
            f"Why this model: {model.why} (tested {model.tested}).\n"
            f"Free disk where Ollama keeps models: {free:.1f} GB ({where})."
        )
        if not sys.stdin.isatty():
            raise Problem(
                f"{facts}\nWithout a terminal to agree, nothing was downloaded. "
                f"To download it yourself: ollama pull {model.name}"
            )
        self.say(f"{facts}\nPress Enter to download it, or Ctrl-C to cancel.")
        if not sys.stdin.readline():
            raise KeyboardInterrupt
        self._pull(model.name)

    def _pull(self, name: str) -> None:
        """Downloads the model, with progress on stderr in steps of ten percent."""
        doing = f"download {name}"
        sizes: dict[str, tuple[int, int]] = {}
        shown, finished = 0, False
        self.say(f"Downloading {name}.")
        with (
            self._talk(doing),
            self.http.stream("POST", "/api/pull", json={"model": name}) as response,
        ):
            if not response.is_success:
                response.read()
                _body(response, doing)
            for line in response.iter_lines():
                if not line.strip():
                    continue
                event = _object(line, doing)
                if event.get("error"):
                    raise Problem(f"Ollama could not {doing}: {one_line(str(event['error']))}")
                total, completed = event.get("total"), event.get("completed")
                if event.get("digest") and type(total) is int and total > 0:
                    sizes[str(event["digest"])] = (
                        completed if type(completed) is int else 0,
                        total,
                    )
                    done = sum(part for part, _ in sizes.values())
                    percent = 100 * done // sum(whole for _, whole in sizes.values())
                    if percent >= shown + 10:
                        shown = percent // 10 * 10
                        self.say(f"Downloading {name}: {shown}%")
                finished = event.get("status") == "success"
        if not finished:
            raise Problem(
                f"Ollama stopped downloading {name} before it finished. Ask again to go on with "
                "the download."
            )

    def ask(self, system: str, user: str, schema: dict, step: str) -> dict:
        """The model's answer in the shape of schema, or a Problem saying why it cannot be used."""
        size = len(system.encode()) + len(user.encode())
        if size > INPUT_BYTES:
            raise Problem(
                f"To {step}, gitdig would send {size:,} bytes, more than the {INPUT_BYTES:,} "
                f"{self.model} is given at once. Say the need in fewer words."
            )
        self.say(f"Asking {self.model} to {step}.")
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "stream": False,
            "think": False,
            "format": schema,
            "options": OPTIONS,
        }
        answer = self._json("POST", "/api/chat", body, f"run {self.model} to {step}")
        _here(self.model, answer)
        if answer.get("done_reason") == "length":
            raise Problem(
                f"{self.model}'s answer was cut off at {ANSWER:,} tokens when asked to {step}, "
                "so gitdig stopped. Try again."
            )
        if (answer.get("prompt_eval_count") or 0) >= CONTEXT - ANSWER:
            raise Problem(
                f"What gitdig sent to {step} filled {self.model}'s {CONTEXT:,}-token context, so "
                "Ollama may have cut it and the answer cannot be trusted. gitdig stopped."
            )
        message = answer.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        try:
            value = json.loads(content)
        except (TypeError, ValueError):
            raise Problem(
                f"{self.model} did not answer in JSON when asked to {step}, so gitdig stopped. "
                "Try again."
            ) from None
        if wrong := _mismatch(value, schema, "the answer"):
            raise Problem(
                f"{self.model}'s answer when asked to {step} is not what gitdig asked for: "
                f"{wrong} is missing or of the wrong kind. gitdig stopped. Try again."
            )
        return value

    def _json(self, method: str, path: str, body: dict | None, doing: str) -> dict:
        with self._talk(doing):
            response = self.http.request(method, path, json=body)
        return _body(response, doing)

    @contextmanager
    def _talk(self, doing: str) -> Iterator[None]:
        """Ollama's connection errors as messages for the person."""
        try:
            yield
        except httpx.ConnectError:
            raise Problem(
                f"Ollama is not running at {self.base}, or it is not installed. Install it from "
                "https://ollama.com/download, open it, then ask again."
            ) from None
        except httpx.TimeoutException:
            raise Problem(
                f"Ollama did not answer in time when asked to {doing} (an answer may take up to "
                f"{WAIT // 60} minutes). Close other apps and try again."
            ) from None
        except httpx.TransportError:
            raise Problem(f"Ollama stopped answering when asked to {doing}. Try again.") from None


def _here(name: str, answer: dict) -> None:
    """Refuses a model, or an answer, that Ollama forwards to another host such as its cloud."""
    if answer.get("remote_host") or answer.get("remote_model"):
        where = one_line(str(answer.get("remote_host") or "another computer"))
        raise Problem(
            f"Ollama runs {name} on {where}, not on this computer, so gitdig ask will not use it. "
            f"{ELSEWHERE}"
        )


def _body(response: httpx.Response, doing: str) -> dict:
    """The JSON object Ollama answered, or a Problem with the error it gave."""
    try:
        body = response.json()
    except ValueError:
        body = None
    error = body.get("error") if isinstance(body, dict) else None
    if error:
        raise Problem(f"Ollama could not {doing}: {one_line(str(error))}")
    if not response.is_success or not isinstance(body, dict):
        raise Problem(
            f"Ollama gave an unexpected answer (HTTP {response.status_code}) when asked to {doing}."
        )
    return body


def _object(line: str, doing: str) -> dict:
    try:
        event = json.loads(line)
    except ValueError:
        event = None
    if not isinstance(event, dict):
        raise Problem(f"Ollama gave an unexpected answer when asked to {doing}.")
    return event


def _mismatch(value: object, schema: dict, where: str) -> str | None:
    """Where the value first departs from the schema, for the parts of JSON Schema gitdig uses."""
    kind = schema["type"]
    if kind == "object":
        if not isinstance(value, dict):
            return where
        for key in schema["required"]:
            if key not in value:
                return f"{where}.{key}"
            if wrong := _mismatch(value[key], schema["properties"][key], f"{where}.{key}"):
                return wrong
        return None
    if kind == "array":
        if not isinstance(value, list):
            return where
        for index, item in enumerate(value):
            if wrong := _mismatch(item, schema["items"], f"{where}[{index}]"):
                return wrong
        return None
    if type(value) is not {"string": str, "integer": int}[kind]:
        return where
    return where if "enum" in schema and value not in schema["enum"] else None
