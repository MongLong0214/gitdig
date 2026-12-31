"""gitdig <need>: one verdict on stdout, progress and problems on stderr."""

import argparse
import os
import sys
from importlib.metadata import version

import httpx

from gitdig.chatgpt import USAGE_URL, ChatGPT, ChatGPTError
from gitdig.discover import clean, discover
from gitdig.github import GitHub, GitHubError

CONSENT = f"""gitdig answers with your ChatGPT plan. It sends your question and selected public code
to OpenAI under that plan, and search terms to GitHub.
OpenAI will ask you to allow gitdig to use the plan. That does not give gitdig access to your
ChatGPT conversations, and you can remove it any time at {USAGE_URL}
Press Enter to continue with ChatGPT in your browser, or Ctrl-C to cancel."""


def say(message: str) -> None:
    print(clean(message), file=sys.stderr, flush=True)


def main(argv: list[str] | None = None, transport: httpx.BaseTransport | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="gitdig", description="Find open source that fits a need, checked in its source."
    )
    parser.add_argument("need", nargs="*", help="what you need, in any language")
    parser.add_argument("--sign-out", action="store_true", help="sign out of ChatGPT")
    parser.add_argument("--version", action="version", version=f"gitdig {version('gitdig')}")
    args = parser.parse_args(argv)
    need = " ".join(args.need).strip()
    if not need and not args.sign_out:
        parser.error('say what you need, e.g. gitdig "live captions with timestamps"')

    try:
        timeout = httpx.Timeout(30.0, read=300.0)
        headers = {"User-Agent": f"gitdig/{version('gitdig')}"}
        with httpx.Client(transport=transport, timeout=timeout, headers=headers) as http:
            return _run(http, need, args.sign_out)
    except KeyboardInterrupt:
        say("Cancelled.")
        return 130
    except (ChatGPTError, GitHubError) as error:
        say(str(error))
        return 1
    except httpx.TimeoutException as error:
        say(f"{error.request.url.host} did not answer in time. Try again in a few minutes.")
        return 1
    except httpx.TransportError as error:
        say(
            f"Could not reach {error.request.url.host}. Check your internet connection and try again."
        )
        return 1


def _run(http: httpx.Client, need: str, sign_out: bool) -> int:
    chatgpt = ChatGPT(http)
    if sign_out:
        confirmed = chatgpt.sign_out()
        if confirmed is None:
            say("You are not signed in to ChatGPT.")
        elif confirmed:
            say("Signed out of ChatGPT.")
        else:
            say(
                "Signed out on this computer, but OpenAI did not confirm the revocation. "
                f"You can disconnect gitdig at {USAGE_URL}"
            )
        return 0

    if not chatgpt.signed_in:
        if not sys.stdin.isatty():
            say("Not signed in to ChatGPT. Run gitdig once in a terminal to sign in.")
            return 1
        say(CONSENT)
        if not sys.stdin.readline():
            raise KeyboardInterrupt
        if chatgpt.sign_in(say):
            say(f"You're using your ChatGPT plan. Manage usage at {USAGE_URL}")

    model = chatgpt.model()
    say(f"Using ChatGPT plan · {model.get('display_name') or model['slug']}")
    github = GitHub(http, os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN"))
    print(clean(discover(need, chatgpt.ask, github, say)))
    return 0
