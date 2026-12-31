import base64
import hashlib
import io
import json
import os
import re
import stat
import sys
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qsl

import pytest
from conftest import TTY

from gitdig.chatgpt import SCOPES, USAGE_URL

NEED = ["live", "captions", "with", "timestamps"]


def saved(isolated) -> dict:
    path = isolated / "chatgpt.json"
    return json.loads(path.read_text()) if path.exists() else {}


def forms(world, path: str) -> list[dict]:
    return [dict(parse_qsl(r.content.decode())) for r in world.sent("auth.openai.com", path)]


@pytest.fixture
def terminal(monkeypatch):
    monkeypatch.setattr(sys, "stdin", TTY("\n"))


def test_first_sign_in_continues_the_need(scenario, isolated, terminal, run, monkeypatch):
    monkeypatch.setattr("webbrowser.open", scenario.browser())

    code, out, err = run(*NEED)

    assert code == 0, err
    assert out.splitlines()[0] == "Fits: acme/captions"
    assert "OpenAI" in err and "GitHub" in err
    assert "OpenAI will ask you to allow gitdig to use the plan" in err
    assert f"You're using your ChatGPT plan. Manage usage at {USAGE_URL}" in err
    asked = scenario.authorize
    record = saved(isolated)
    assert asked["client_id"] == "dynamic_agent_client"
    assert asked["agent_name_hint"] == "gitdig"
    assert asked["ext_agent_host_id"] == record["ext_agent_host_id"]
    assert record["ext_agent_host_id"].startswith("urn:uuid:")
    assert re.fullmatch(r"http://127\.0\.0\.1:\d+/auth/callback", asked["redirect_uri"])
    assert asked["scope"] == SCOPES
    assert asked["resource"] == "https://api.openai.com/v1"
    [exchange] = forms(scenario, "/api/accounts/oauth/token")
    digest = hashlib.sha256(exchange["code_verifier"].encode()).digest()
    assert asked["code_challenge"] == base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    assert exchange["client_id"] == "oaiapp_issued"
    assert exchange["redirect_uri"] == asked["redirect_uri"]
    assert record["client_id"] == "oaiapp_issued"
    assert record["subject"] == "user-1"
    assert record["access_token"] == "access-1"
    assert record["refresh_token"] == "refresh-1"
    assert asked["state"] in err  # the URL is printed in case the browser does not open


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_saved_sign_in_is_private(scenario, isolated, terminal, run, monkeypatch):
    monkeypatch.setattr("webbrowser.open", scenario.browser())

    code, _, err = run(*NEED)

    assert code == 0, err
    assert stat.S_IMODE((isolated / "chatgpt.json").stat().st_mode) == 0o600
    assert stat.S_IMODE(isolated.stat().st_mode) == 0o700


def test_wrong_state_is_rejected(scenario, isolated, terminal, run, monkeypatch):
    monkeypatch.setattr("webbrowser.open", scenario.browser(state="forged"))

    code, out, err = run(*NEED)

    assert code == 1
    assert out == ""
    assert "did not match this attempt" in err
    assert not forms(scenario, "/api/accounts/oauth/token")
    assert "access_token" not in saved(isolated)


def test_wrong_nonce_is_rejected(scenario, isolated, terminal, run, monkeypatch):
    monkeypatch.setattr("webbrowser.open", scenario.browser())
    scenario.id_nonce = "someone-elses-nonce"

    code, _, err = run(*NEED)

    assert code == 1
    assert "ID token is not from this attempt" in err
    assert "access_token" not in saved(isolated)
    assert not scenario.sent("api.openai.com")


def test_missing_plan_scope_is_rejected(scenario, isolated, terminal, run, monkeypatch):
    monkeypatch.setattr("webbrowser.open", scenario.browser())
    scenario.granted = "openid profile email offline_access resource.invoke"

    code, _, err = run(*NEED)

    assert code == 1
    assert "did not allow gitdig to use your ChatGPT plan" in err
    record = saved(isolated)
    assert "access_token" not in record
    assert record["client_id"] == "oaiapp_issued"
    assert record["ask_consent"] is True
    assert not scenario.sent("api.openai.com")


def test_returning_sign_in_keeps_its_registration(scenario, isolated, terminal, run, monkeypatch):
    isolated.mkdir(parents=True)
    host = "urn:uuid:11111111-1111-4111-8111-111111111111"
    (isolated / "chatgpt.json").write_text(
        json.dumps(
            {"ext_agent_host_id": host, "client_id": "oaiapp_issued", "id_token": "hint-token"}
        )
    )
    monkeypatch.setattr("webbrowser.open", scenario.browser(client_id="oaiapp_other"))

    code, _, err = run(*NEED)

    assert code == 1
    assert "different gitdig registration" in err
    assert scenario.authorize["client_id"] == "oaiapp_issued"
    assert scenario.authorize["ext_agent_host_id"] == host
    assert scenario.authorize["id_token_hint"] == "hint-token"
    assert "agent_name_hint" not in scenario.authorize
    assert "hint-token" not in err
    assert saved(isolated)["client_id"] == "oaiapp_issued"


def test_signed_out_without_a_terminal(scenario, run, monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))

    code, out, err = run(*NEED)

    assert code == 1
    assert out == ""
    assert "Run gitdig once in a terminal" in err
    assert scenario.requests == []


def test_rotated_refresh_token_is_saved(scenario, record, run, isolated):
    expiring = json.loads((isolated / "chatgpt.json").read_text())
    expiring["saved_at"] = (datetime.now(UTC) - timedelta(seconds=3500)).isoformat()
    (isolated / "chatgpt.json").write_text(json.dumps(expiring))
    scenario.refresh = (
        200,
        {"access_token": "access-2", "refresh_token": "refresh-2", "expires_in": 3600},
    )

    code, _, err = run(*NEED)

    assert code == 0, err
    [refresh] = forms(scenario, "/api/accounts/oauth/token")
    assert refresh == {
        "grant_type": "refresh_token",
        "client_id": "oaiapp_issued",
        "refresh_token": "refresh-1",
        "resource": "https://api.openai.com/v1",
    }
    assert record()["refresh_token"] == "refresh-2"
    assert record()["access_token"] == "access-2"
    assert {r.headers["authorization"] for r in scenario.sent("api.openai.com")} == {
        "Bearer access-2"
    }


def test_temporary_refresh_failure_keeps_credentials(scenario, record, run, isolated):
    expiring = json.loads((isolated / "chatgpt.json").read_text())
    expiring["saved_at"] = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
    (isolated / "chatgpt.json").write_text(json.dumps(expiring))
    scenario.refresh = (503, {"detail": "temporarily unavailable"})

    code, out, err = run(*NEED)

    assert code == 1
    assert out == ""
    assert "OpenAI is temporarily unavailable" in err
    assert record() == expiring


def test_unusable_refresh_token_asks_for_sign_in(scenario, record, run, isolated):
    expiring = json.loads((isolated / "chatgpt.json").read_text())
    expiring["saved_at"] = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
    (isolated / "chatgpt.json").write_text(json.dumps(expiring))
    scenario.refresh = (400, {"error": "invalid_grant"})

    code, _, err = run(*NEED)

    assert code == 1
    assert "Signed out of ChatGPT" in err
    assert "access_token" not in record() and "refresh_token" not in record()
    assert record()["client_id"] == "oaiapp_issued"
    assert record()["ext_agent_host_id"] == expiring["ext_agent_host_id"]


def test_revoked_access_is_confirmed_by_refresh_before_asking_to_sign_in(scenario, record, run):
    scenario.revoked.add("Bearer access-1")
    scenario.refresh = (400, {"error": "invalid_grant"})

    code, _, err = run(*NEED)

    assert code == 1
    assert "Signed out of ChatGPT" in err
    assert [f["refresh_token"] for f in forms(scenario, "/api/accounts/oauth/token")] == [
        "refresh-1"
    ]
    assert "access_token" not in record()


@pytest.mark.parametrize(
    ("status", "message"), [(200, "Signed out of ChatGPT."), (500, "did not confirm")]
)
def test_sign_out_revokes_then_forgets_tokens(scenario, record, run, status, message):
    scenario.revoke_status = status

    code, _, err = run("--sign-out")

    assert code == 0
    assert message in err
    [revoke] = forms(scenario, "/api/accounts/oauth/revoke")
    assert revoke == {
        "token": "refresh-1",
        "token_type_hint": "refresh_token",
        "client_id": "oaiapp_issued",
    }
    left = record()
    assert not {"access_token", "refresh_token", "id_token"} & set(left)
    assert left["client_id"] == "oaiapp_issued"
    assert left["ext_agent_host_id"]
