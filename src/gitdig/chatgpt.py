"""Sign in with ChatGPT and answer structured questions on the person's ChatGPT plan."""

import base64
import hashlib
import json
import os
import secrets
import tempfile
import time
import uuid
import webbrowser
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import jwt
from filelock import FileLock

ISSUER = "https://auth.openai.com"
AUTHORIZE_URL = f"{ISSUER}/api/accounts/authorize"
TOKEN_URL = f"{ISSUER}/api/accounts/oauth/token"
REVOKE_URL = f"{ISSUER}/api/accounts/oauth/revoke"
JWKS_URL = f"{ISSUER}/.well-known/jwks.json"
API = "https://api.openai.com/v1"
SCOPES = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
USAGE_URL = "https://chatgpt.com/settings/usage"
SIGN_IN_SECONDS = 300
REFRESH_MARGIN_SECONDS = 300
UNUSABLE_REFRESH = {
    "invalid_grant",
    "invalid_refresh_token",
    "token_expired",
    "refresh_token_expired",
    "refresh_token_invalidated",
    "refresh_token_reused",
}

SIGNED_OUT = (
    "Signed out of ChatGPT: the sign-in ended or was revoked. "
    "Run gitdig in a terminal to sign in again."
)
PLAN_LIMIT = f"ChatGPT plan limit reached, so gitdig stopped. Review your limits at {USAGE_URL}"
NOT_ELIGIBLE = (
    "Your ChatGPT plan can't be used by gitdig (account, workspace or policy restriction). "
    f"Check your plan and app access at {USAGE_URL}"
)
UNAVAILABLE = "OpenAI is temporarily unavailable. Your sign-in is kept; try again in a few minutes."
NOT_ACCEPTED = (
    "ChatGPT did not accept this sign-in. Run gitdig --sign-out, then run gitdig again to sign in."
)
RETRY = "Run gitdig again."


class ChatGPTError(Exception):
    """Stops the run. The message says what happened and the one thing to do next."""


def config_dir() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "gitdig"


class ChatGPT:
    def __init__(self, http: httpx.Client):
        self.http = http
        self.dir = config_dir()
        self.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.dir.chmod(0o700)
        self.path = self.dir / "chatgpt.json"
        self.lock = FileLock(self.dir / "chatgpt.json.lock", timeout=60)
        self._model: dict | None = None

    def load(self) -> dict:
        try:
            return json.loads(self.path.read_text())
        except FileNotFoundError:
            return {}

    def _write(self, record: dict) -> None:
        fd, temp = tempfile.mkstemp(dir=self.dir, prefix=".chatgpt.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as file:
                json.dump(record, file, indent=2)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temp, self.path)
        except BaseException:
            Path(temp).unlink(missing_ok=True)
            raise

    def _change(self, **fields) -> dict:
        """Update the record under the lock; a field set to None is removed."""
        with self.lock:
            record = self.load() | fields
            record = {key: value for key, value in record.items() if value is not None}
            self._write(record)
            return record

    @property
    def signed_in(self) -> bool:
        return bool(self.load().get("access_token"))

    def sign_in(self, say) -> bool:
        """Run the browser sign-in. Returns True the first time plan use is enabled on this host."""
        with self.lock:
            record = self.load()
            if "ext_agent_host_id" not in record:
                record = self._change(ext_agent_host_id=f"urn:uuid:{uuid.uuid4()}")
        client_id = record.get("client_id")
        state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())

        # Threaded because browsers open spare connections that send nothing and would block the reply.
        server = ThreadingHTTPServer(("127.0.0.1", 0), _CallbackHandler)
        server.timeout = 1
        server.query = None
        redirect_uri = f"http://127.0.0.1:{server.server_port}/auth/callback"
        params = {"client_id": client_id or "dynamic_agent_client"}
        if not client_id:
            params["agent_name_hint"] = "gitdig"
        params |= {
            "ext_agent_host_id": record["ext_agent_host_id"],
            "response_type": "code",
            "redirect_uri": redirect_uri,
            "scope": SCOPES,
            "resource": API,
            "state": state,
            "nonce": nonce,
            "code_challenge_method": "S256",
            "code_challenge": challenge.rstrip(b"=").decode(),
        }
        if client_id and record.get("ask_consent"):
            params["prompt"] = "consent"
        hint = {"id_token_hint": record["id_token"]} if client_id and "id_token" in record else {}
        try:
            webbrowser.open(f"{AUTHORIZE_URL}?{urlencode(params | hint)}")
            # The printed copy leaves out id_token_hint; the sign-in works without it.
            say(f"If your browser did not open, visit:\n{AUTHORIZE_URL}?{urlencode(params)}")
            say("Waiting for you to finish in the browser...")
            deadline = time.monotonic() + SIGN_IN_SECONDS
            while server.query is None:
                if time.monotonic() > deadline:
                    raise ChatGPTError(f"Sign-in timed out. {RETRY}")
                server.handle_request()
            query = server.query
        finally:
            server.server_close()

        if query.get("state") != state:
            raise ChatGPTError(
                f"Sign-in failed: the browser reply did not match this attempt. {RETRY}"
            )
        if query.get("error") == "access_denied":
            if client_id:
                self._change(ask_consent=True)
            raise ChatGPTError(
                f"Sign-in was declined, so gitdig can't use your ChatGPT plan. {RETRY}"
            )
        if query.get("error"):
            raise ChatGPTError(f"Sign-in failed ({query['error']}). {RETRY}")
        returned = query.get("client_id")
        if client_id and returned and returned != client_id:
            raise ChatGPTError(
                f"Sign-in failed: ChatGPT answered for a different gitdig registration. {RETRY}"
            )
        if not client_id:
            if not returned or returned == "dynamic_agent_client":
                raise ChatGPTError(
                    f"Sign-in did not finish registering gitdig with ChatGPT. {RETRY}"
                )
            client_id = returned
            record = self._change(client_id=client_id)

        response = self.http.post(
            TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "client_id": client_id,
                "code": query.get("code", ""),
                "code_verifier": verifier,
                "redirect_uri": redirect_uri,
                "resource": API,
            },
        )
        if response.status_code >= 500:
            raise ChatGPTError(UNAVAILABLE)
        if response.status_code != 200:
            raise ChatGPTError(
                f"Sign-in failed ({_error_code(response) or response.status_code}). {RETRY}"
            )
        tokens = response.json()
        claims = self._verify_id_token(tokens.get("id_token", ""), client_id, nonce)
        if record.get("subject") and claims["sub"] != record["subject"]:
            raise ChatGPTError(
                "That is a different ChatGPT account from the one gitdig is registered with. "
                f"Run gitdig again and choose that account (to switch accounts, delete {self.path})."
            )
        identity = {
            "email": claims.get("email"),
            "issuer": ISSUER,
            "subject": claims["sub"],
            "client_id": client_id,
            "id_token": tokens["id_token"],
        }
        granted = (tokens.get("scope") or query.get("scope") or "").split()
        if PLAN_SCOPE not in granted:
            self._change(**identity, ask_consent=True)
            raise ChatGPTError(
                "You signed in but did not allow gitdig to use your ChatGPT plan. "
                "Run gitdig again and allow it."
            )
        first = not record.get("welcomed")
        self._change(
            **identity,
            access_token=tokens["access_token"],
            refresh_token=tokens.get("refresh_token"),
            token_type=tokens.get("token_type"),
            expires_in=tokens.get("expires_in", 3600),
            scopes=sorted(granted),
            saved_at=_now(),
            ask_consent=None,
            welcomed=True,
        )
        return first

    def _verify_id_token(self, token: str, client_id: str, nonce: str) -> dict:
        response = self.http.get(JWKS_URL)
        if response.status_code != 200:
            raise ChatGPTError(UNAVAILABLE)
        try:
            key = jwt.PyJWKSet.from_dict(response.json())[jwt.get_unverified_header(token)["kid"]]
            claims = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                audience=client_id,
                issuer=ISSUER,
                options={"require": ["exp", "iat", "sub"]},
            )
        except (jwt.PyJWTError, KeyError, ValueError) as error:
            raise ChatGPTError(
                f"Sign-in failed: the ID token is not valid ({error}). {RETRY}"
            ) from None
        if claims.get("nonce") != nonce:
            raise ChatGPTError(f"Sign-in failed: the ID token is not from this attempt. {RETRY}")
        return claims

    def sign_out(self) -> bool | None:
        """Revoke and forget the tokens. None if not signed in, else whether revocation was confirmed."""
        record = self.load()
        if not record.get("access_token") and not record.get("refresh_token"):
            return None
        confirmed = False
        if record.get("refresh_token"):
            try:
                response = self.http.post(
                    REVOKE_URL,
                    data={
                        "token": record["refresh_token"],
                        "token_type_hint": "refresh_token",
                        "client_id": record["client_id"],
                    },
                )
                confirmed = response.status_code == 200
            except httpx.TransportError:
                pass
        self._change(access_token=None, refresh_token=None, id_token=None)
        return confirmed

    def _access_token(self, rejected: str | None = None) -> str:
        record = self.load()
        if _usable(record, rejected):
            return record["access_token"]
        with self.lock:
            # Re-read under the lock: another gitdig may have rotated the refresh token meanwhile.
            record = self.load()
            if _usable(record, rejected):
                return record["access_token"]
            if not record.get("refresh_token"):
                raise ChatGPTError(SIGNED_OUT)
            response = self.http.post(
                TOKEN_URL,
                data={
                    "grant_type": "refresh_token",
                    "client_id": record["client_id"],
                    "refresh_token": record["refresh_token"],
                    "resource": API,
                },
            )
            if response.status_code == 200:
                tokens = response.json()
                record = self._change(
                    access_token=tokens["access_token"],
                    refresh_token=tokens.get("refresh_token", record["refresh_token"]),
                    expires_in=tokens.get("expires_in", 3600),
                    scopes=sorted(tokens["scope"].split())
                    if tokens.get("scope")
                    else record.get("scopes"),
                    saved_at=_now(),
                )
                return record["access_token"]
            code = _error_code(response)
            if code in UNUSABLE_REFRESH:
                self._change(access_token=None, refresh_token=None)
                raise ChatGPTError(SIGNED_OUT)
            if code == "invalid_client":
                # The registration itself is gone, so the next sign-in registers again.
                self._change(
                    access_token=None,
                    refresh_token=None,
                    id_token=None,
                    client_id=None,
                    subject=None,
                )
                raise ChatGPTError(SIGNED_OUT)
            if response.status_code >= 500:
                raise ChatGPTError(UNAVAILABLE)
            raise ChatGPTError(
                f"Could not renew the ChatGPT sign-in (HTTP {response.status_code} {code}). "
                "Try again later."
            )

    def _send(self, method: str, url: str, body: dict | None, token: str) -> httpx.Response:
        request = self.http.build_request(
            method, url, json=body, headers={"Authorization": f"Bearer {token}"}
        )
        return self.http.send(request, stream=True)

    def _call(self, method: str, url: str, body: dict | None = None) -> httpx.Response:
        token = self._access_token()
        response = self._send(method, url, body, token)
        if response.status_code == 401:
            response.close()
            response = self._send(method, url, body, self._access_token(rejected=token))
        if response.status_code >= 400:
            response.read()
            response.close()
            raise _failure(
                _error_code(response),
                response.status_code,
                f"HTTP {response.status_code}, request {response.headers.get('x-request-id', '-')}",
            )
        return response

    def model(self) -> dict:
        """The first model the account lists for display, read once per run."""
        if self._model is None:
            response = self._call("GET", f"{API}/models")
            try:
                models = json.loads(response.read()).get("models", [])
            finally:
                response.close()
            listed = [model for model in models if model.get("visibility") == "list"]
            if not listed:
                raise ChatGPTError(NOT_ELIGIBLE)
            self._model = listed[0]
        return self._model

    def ask(self, instructions: str, input_text: str, schema: dict, name: str) -> dict:
        body = {
            "model": self.model()["slug"],
            "instructions": instructions,
            "input": [{"role": "user", "content": input_text}],
            "store": False,
            "stream": True,
            "text": {
                "format": {"type": "json_schema", "name": name, "schema": schema, "strict": True}
            },
        }
        response = self._call("POST", f"{API}/responses", body)
        parts, completed = [], False
        try:
            for line in response.iter_lines():
                try:
                    event = json.loads(line[5:]) if line.startswith("data:") else {}
                except json.JSONDecodeError:
                    continue
                kind = event.get("type")
                if kind == "response.output_text.delta":
                    parts.append(event["delta"])
                elif kind == "response.completed":
                    completed = True
                    break
                elif kind == "response.failed":
                    error = (event.get("response") or {}).get("error") or {}
                    raise _failure(
                        error.get("code") or "", 0, error.get("message", "response failed")
                    )
                elif kind == "response.incomplete":
                    details = (event.get("response") or {}).get("incomplete_details") or {}
                    raise ChatGPTError(
                        f"OpenAI stopped the answer early ({details.get('reason', 'incomplete')}). "
                        "Try again."
                    )
                elif kind == "error":
                    error = event.get("error") or event
                    raise _failure(error.get("code") or "", 0, error.get("message", "stream error"))
        finally:
            response.close()
        if not completed:
            raise ChatGPTError("The answer from OpenAI was interrupted. Try again.")
        try:
            return json.loads("".join(parts))
        except json.JSONDecodeError:
            raise ChatGPTError(
                "OpenAI returned an answer gitdig could not read. Try again."
            ) from None


class _CallbackHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        if url.path != "/auth/callback":
            self.send_error(404)
            return
        body = b"gitdig: you can close this tab and return to your terminal.\n"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        self.server.query = {key: values[0] for key, values in parse_qs(url.query).items()}

    def log_message(self, format, *args):
        pass


def _usable(record: dict, rejected: str | None) -> bool:
    token = record.get("access_token")
    if not token or token == rejected:
        return False
    saved = datetime.fromisoformat(record["saved_at"]).timestamp()
    return saved + record.get("expires_in", 0) - time.time() > REFRESH_MARGIN_SECONDS


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _error_code(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return ""
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict):
        return str(error.get("code") or "")
    return str(error or "")


def _failure(code: str, status: int, detail: str) -> ChatGPTError:
    if code == "subscription_sharing_usage_limit_exceeded" or status == 429:
        return ChatGPTError(PLAN_LIMIT)
    if code == "subscription_sharing_user_not_eligible":
        return ChatGPTError(NOT_ELIGIBLE)
    unavailable = {
        "subscription_sharing_usage_unavailable",
        "subscription_sharing_user_unavailable",
        "server_error",
    }
    if code in unavailable or status >= 500:
        return ChatGPTError(UNAVAILABLE)
    if code == "subscription_sharing_invalid_user" or status == 401:
        return ChatGPTError(NOT_ACCEPTED)
    return ChatGPTError(f"OpenAI could not answer ({code or 'error'}: {detail}). Try again later.")
