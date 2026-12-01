"""Tests for the approval CLI and the park/approve/run round trip.

Issues #18 and #19. The round-trip test is the important one: before
#19, granting an approval updated a row and the task stayed dead, while
everything reported success.
"""

from __future__ import annotations

import io
import json
import sqlite3
import sys
import tomllib
from pathlib import Path

import pytest

from lab.cli import _redact, build_parser, cmd_deny, main
from lab.policy import PolicyEngine
from lab.queue import TaskQueue
from lab.supervisor import Supervisor, SupervisorConfig

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def db(tmp_path: Path) -> Path:
    path = tmp_path / "lab.db"
    TaskQueue(path, owner="setup").close()
    return path


def run(db: Path, *argv: str) -> int:
    return main(["--db", str(db), *argv])


# ------------------------------------------------- park, approve, run


@pytest.mark.asyncio
async def test_approved_task_actually_runs(tmp_path: Path) -> None:
    """The round trip that was broken. Issue #19.

    Before the fix the supervisor cancelled a task needing approval.
    Cancelled is terminal, so granting the approval did nothing at all
    while still reporting success.
    """
    path = tmp_path / "lab.db"
    config = SupervisorConfig(db_path=path, idle_poll_seconds=0.01,
                              owner="sup")
    ran: list[str] = []

    async def handler(task, tools):
        ran.append(task.id)
        return {"sent": True}

    # First pass: the task parks, nothing runs.
    sup = Supervisor(config)
    sup.register("mail", handler)
    task_id = sup.queue.add_task("send invoice", agent_kind="mail",
                                 capability_tier="approve",
                                 payload={"to": "alice@example.com"})
    await sup.run(max_tasks=1)
    assert ran == [], "unapproved work must not run"
    assert sup.queue.get(task_id).state == "awaiting_approval"

    # A human approves.
    pending = sup.policy.pending()
    assert len(pending) == 1
    released = sup.policy.grant(pending[0]["id"], decided_by="roshan")
    assert released == task_id
    assert sup.queue.get(task_id).state == "queued", "must return to the queue"
    sup.close()

    # Second pass: it runs.
    sup2 = Supervisor(config)
    sup2.register("mail", handler)
    await sup2.run(max_tasks=1)
    assert ran == [task_id], "approved work must actually run"
    assert sup2.queue.get(task_id).state == "succeeded"
    sup2.close()


@pytest.mark.asyncio
async def test_denied_task_is_cancelled_and_never_runs(tmp_path: Path) -> None:
    path = tmp_path / "lab.db"
    config = SupervisorConfig(db_path=path, idle_poll_seconds=0.01,
                              owner="sup")
    ran: list[str] = []

    async def handler(task, tools):
        ran.append(task.id)
        return {}

    sup = Supervisor(config)
    sup.register("mail", handler)
    task_id = sup.queue.add_task("send invoice", agent_kind="mail",
                                 capability_tier="approve")
    await sup.run(max_tasks=1)

    sup.policy.deny(sup.policy.pending()[0]["id"], decided_by="roshan",
                    reason="wrong recipient")
    assert sup.queue.get(task_id).state == "cancelled"
    sup.close()

    sup2 = Supervisor(config)
    sup2.register("mail", handler)
    await sup2.run(max_tasks=1)
    assert ran == [], "a denied task must never run"
    sup2.close()


def test_parking_is_not_terminal(db: Path) -> None:
    """The specific defect: awaiting_approval must have a way out."""
    from lab.queue import LEGAL_TRANSITIONS
    assert LEGAL_TRANSITIONS["awaiting_approval"], (
        "a parked task with no outgoing transition can never run"
    )
    assert "queued" in LEGAL_TRANSITIONS["awaiting_approval"]


# ------------------------------------------------------------- output


def test_approvals_lists_pending(db, capsys) -> None:
    with TaskQueue(db, owner="t") as q:
        policy = PolicyEngine(q._conn)
        task = q.get(q.add_task("send invoice", capability_tier="approve"))
        policy.request_approval(task, "sends real email")

    assert run(db, "approvals") == 0
    out = capsys.readouterr().out
    assert "1 waiting" in out
    assert "send invoice" in out
    assert "sends real email" in out


def test_approvals_when_empty(db, capsys) -> None:
    assert run(db, "approvals") == 0
    assert "Nothing waiting" in capsys.readouterr().out


def test_show_renders_the_exact_parameters(db, capsys) -> None:
    """Approving without seeing the parameters is rubber-stamping."""
    with TaskQueue(db, owner="t") as q:
        policy = PolicyEngine(q._conn)
        task = q.get(q.add_task("send invoice", capability_tier="approve",
                                payload={"to": "alice@example.com",
                                         "amount": 4200}))
        approval = policy.request_approval(task, "sends real email")

    assert run(db, "show", approval[:8]) == 0
    out = capsys.readouterr().out
    assert "alice@example.com" in out
    assert "4200" in out
    assert "Changing any parameter" in out and "invalidates this approval" in out


def test_show_redacts_credentials(db, capsys) -> None:
    """Approving an action must not become a way to read a secret."""
    with TaskQueue(db, owner="t") as q:
        policy = PolicyEngine(q._conn)
        task = q.get(q.add_task("call api", capability_tier="approve",
                                payload={"url": "https://example.com",
                                         "api_key": "sk-live-do-not-print",
                                         "nested": {"password": "hunter2"}}))
        approval = policy.request_approval(task, "calls an API")

    run(db, "show", approval[:8])
    out = capsys.readouterr().out
    assert "sk-live-do-not-print" not in out
    assert "hunter2" not in out
    assert "<redacted>" in out
    assert "https://example.com" in out, "non-secrets must still be visible"


def test_redact_masks_by_key_name() -> None:
    masked = _redact({"token": "abc", "url": "u", "inner": {"secret": "s"}})
    assert masked["token"] == "<redacted>"
    assert masked["url"] == "u"
    assert masked["inner"]["secret"] == "<redacted>"


@pytest.mark.safety
def test_redact_walks_nested_arrays_without_mutating_original() -> None:
    payload = {
        "actions": [
            {"url": "https://example.com", "api_key": "canary-in-array-1"},
            [
                {"headers": {"Authorization": "canary-nested-array-2"}},
                {"items": [{"password": "canary-deep-array-3", "amount": 42}]},
            ],
        ],
        "title": "request approval",
    }
    masked = _redact(payload)
    assert masked["actions"][0]["api_key"] == "<redacted>"
    assert masked["actions"][1][0]["headers"]["Authorization"] == "<redacted>"
    assert masked["actions"][1][1]["items"][0]["password"] == "<redacted>"
    assert masked["actions"][0]["url"] == "https://example.com"
    assert masked["actions"][1][1]["items"][0]["amount"] == 42
    assert masked["title"] == "request approval"
    # Redaction is only for display. Policy decisions use the original bytes.
    assert payload["actions"][0]["api_key"] == "canary-in-array-1"
    assert payload["actions"][1][0]["headers"]["Authorization"] == "canary-nested-array-2"
    assert masked is not payload
    assert masked["actions"] is not payload["actions"]


@pytest.mark.safety
def test_show_hides_credentials_inside_action_arrays(db: Path, capsys) -> None:
    payload = {
        "operations": [
            {"url": "https://example.com/invoices", "api_key": "canary-api-42"},
            [{"headers": {"authorization": "canary-bearer-84"},
              "password": "canary-password-126", "amount": 4200}],
        ],
    }
    with TaskQueue(db, owner="t") as q:
        policy = PolicyEngine(q._conn)
        task = q.get(q.add_task("review batch", capability_tier="approve",
                                payload=payload))
        approval = policy.request_approval(task, "approve this batch")
        bound_hash = q._conn.execute(
            "SELECT action_hash FROM approvals WHERE id = ?", (approval,)
        ).fetchone()["action_hash"]

    assert run(db, "show", approval[:8]) == 0
    out = capsys.readouterr().out
    for secret in ("canary-api-42", "canary-bearer-84", "canary-password-126"):
        assert secret not in out
    assert "<redacted>" in out
    assert "https://example.com/invoices" in out
    assert "4200" in out

    with TaskQueue(db, owner="t") as q:
        assert q.get(task.id).payload == payload
        assert q._conn.execute(
            "SELECT action_hash FROM approvals WHERE id = ?", (approval,)
        ).fetchone()["action_hash"] == bound_hash


@pytest.mark.safety
def test_redact_handles_nesting_deeper_than_the_recursion_limit() -> None:
    # A size-limited intent can still nest past Python's recursion limit;
    # the preview must not crash on it (it used to raise RecursionError).
    depth = sys.getrecursionlimit() + 200
    leaf: dict[str, object] = {"password": "canary-deepest", "amount": 7}
    payload: object = leaf
    for level in range(depth):
        payload = {"level": [payload]} if level % 2 else {"level": payload}
    masked = _redact(payload)  # type: ignore[arg-type]

    node: object = masked
    original: object = payload
    for level in reversed(range(depth)):
        assert isinstance(node, dict) and isinstance(original, dict)
        node, original = node["level"], original["level"]
        if level % 2:
            assert isinstance(node, list) and isinstance(original, list)
            assert node is not original
            node, original = node[0], original[0]
    assert node == {"password": "<redacted>", "amount": 7}
    assert original is leaf and leaf["password"] == "canary-deepest"


@pytest.mark.safety
def test_show_fails_closed_when_the_intent_cannot_be_rendered(
        db: Path, capsys, monkeypatch) -> None:
    with TaskQueue(db, owner="t") as q:
        policy = PolicyEngine(q._conn)
        task = q.get(q.add_task("deep call", capability_tier="approve",
                                payload={"api_key": "canary-unrendered"}))
        approval = policy.request_approval(task, "deep")

    def explode(_params: object) -> object:
        raise RecursionError("too deep")

    monkeypatch.setattr("lab.cli._redact", explode)
    assert run(db, "show", approval[:8]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert len(captured.err.splitlines()) == 1
    assert "canary-unrendered" not in captured.err
    assert "cannot be displayed safely" in captured.err


@pytest.mark.safety
def test_show_refuses_in_one_line_when_the_task_payload_cannot_be_decoded(
        db: Path, capsys) -> None:
    # SQLite's json_valid and 64 KiB checks accept an integer longer than
    # Python's int-to-string digit limit, but json.loads raises ValueError.
    default = sys.int_info.default_max_str_digits
    previous = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(default)
    try:
        with TaskQueue(db, owner="t") as q:
            policy = PolicyEngine(q._conn)
            task = q.get(q.add_task("huge number", capability_tier="approve",
                                    payload={"api_key": "canary-undecoded"}))
            approval = policy.request_approval(task, "huge")
            q._conn.execute(
                "UPDATE tasks SET payload = ? WHERE id = ?",
                ('{"api_key": "canary-undecoded", "amount": ' + "9" * (default + 1) + "}",
                 task.id))

        assert run(db, "show", approval[:8]) == 1
    finally:
        sys.set_int_max_str_digits(previous)
    captured = capsys.readouterr()
    assert captured.out == ""
    assert len(captured.err.splitlines()) == 1
    assert "canary-undecoded" not in captured.err
    assert "cannot be displayed safely" in captured.err
    assert "Traceback" not in captured.err


@pytest.mark.safety
@pytest.mark.parametrize("boundary", ["lab.cli._find_approval", "lab.queue.TaskQueue.get"])
@pytest.mark.parametrize("debug", [False, True])
def test_show_refuses_to_print_a_sqlite_text_decoding_diagnostic(
        db: Path, capsys, monkeypatch, boundary: str, debug: bool) -> None:
    canary = "canary-row-decoding"
    with TaskQueue(db, owner="t") as q:
        policy = PolicyEngine(q._conn)
        task = q.get(q.add_task("review call", capability_tier="approve",
                                payload={"api_key": canary}))
        approval = policy.request_approval(task, "review the call")

    def fail_to_read(*_args: object) -> None:
        raise sqlite3.OperationalError(f"Could not decode to UTF-8 column with text '{canary}'")

    monkeypatch.setattr(boundary, fail_to_read)
    flags = ["--debug"] if debug else []
    assert run(db, *flags, "show", approval[:8]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert len(captured.err.splitlines()) == 1
    assert "cannot be displayed safely" in captured.err
    assert canary not in captured.err


@pytest.mark.safety
def test_show_refuses_the_whole_preview_when_stdout_cannot_encode_the_title(
        db: Path, capsys, monkeypatch) -> None:
    with TaskQueue(db, owner="t") as q:
        policy = PolicyEngine(q._conn)
        task = q.get(q.add_task("send résumé", capability_tier="approve"))
        approval = policy.request_approval(task, "review the task")

    output = io.BytesIO()
    with io.TextIOWrapper(output, encoding="ascii", errors="strict") as stream:
        monkeypatch.setattr(sys, "stdout", stream)
        assert run(db, "show", approval[:8]) == 1
        stream.flush()
        assert output.getvalue() == b""
    captured = capsys.readouterr()
    assert len(captured.err.splitlines()) == 1
    assert "cannot be displayed safely" in captured.err


@pytest.mark.safety
def test_deny_can_act_without_reading_the_approval_intent(db: Path) -> None:
    with TaskQueue(db, owner="t") as q:
        policy = PolicyEngine(q._conn)
        task = q.get(q.add_task("review call", capability_tier="approve"))
        approval = policy.request_approval(task, "review the call")

        def authorize(action, table, column, _db_name, _trigger):
            if action == sqlite3.SQLITE_READ and (table, column) == ("approvals", "intent"):
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        q._conn.set_authorizer(authorize)
        args = build_parser().parse_args(["deny", approval[:8], "--by", "operator"])
        assert cmd_deny(q, policy, args) == 0
        state = q._conn.execute("SELECT state FROM approvals WHERE id = ?", (approval,))
        assert state.fetchone()["state"] == "denied"


# Each spelling a client, gateway or SDK uses for the same credential field.
CREDENTIAL_KEY_SPELLINGS = (
    "X-API-Key", "x-api-key", "X_API_KEY", "xApiKey", "api-key", "apiKey", "APIKey",
    "privateKey", "private-key", "PrivateKey", "PRIVATE_KEY", "private.key",
    "Authorization", "Proxy-Authorization", "proxyAuthorization", "Authorisation",
    "Author-Ization", "Author-Isation",
    "Cookie", "Set-Cookie", "setCookie",
    "clientSecret", "client_secret", "accessToken", "X-Auth-Token", "refresh-token",
    "db_password", "PASSWORD", "credentials", "passwd", "passPhrase", "signing-key",
    "auth", "Auth", "X-aUtH", "basicAuth", "basic_auth", "OAuth", "oauth2", "OAuth2", "authKey",
    "auth_order", "authentication", "X-Amz-Security-Token",
    # Run-together lower-case names the original substring rule masked: the
    # `author` fix must not unmask them.
    "proxyauth", "authcode", "authn", "authz", "xauth", "authheader", "httpauth",
    "authconfig", "X-Amz-CustomAuthorizer-Signature", "customauthorizer", "authorizer",
    "X-Amz-Custom-Author-Izer-Signature", "customAuthorIser",
    # Fullwidth letters, and a zero-width space inside a hint.
    "\uff21\uff35\uff34\uff28", "pass\u200bword",
)


@pytest.mark.safety
@pytest.mark.parametrize("key", CREDENTIAL_KEY_SPELLINGS)
def test_redact_masks_a_credential_key_however_it_is_spelled(key: str) -> None:
    canary = f"canary-{key}"
    payload = {"operations": [{"headers": {key: canary}, "url": "https://example.com"}]}
    masked = _redact(payload)
    assert masked["operations"][0]["headers"][key] == "<redacted>"
    assert canary not in json.dumps(masked)
    assert masked["operations"][0]["url"] == "https://example.com"


@pytest.mark.safety
def test_redact_keeps_author_fields_visible_next_to_a_masked_authorization() -> None:
    visible = {
        "author": "Alice", "authors": ["Bob"], "coauthor": "Carol",
        "authorName": "Dana", "Author-Email": "erin@example.com",
        "basic_author": "Frank", "authority": "example.com",
    }
    payload = {"operations": [{**visible, "Authorization": "Bearer canary-next-to-author"}]}
    masked = _redact(payload)
    assert masked["operations"] == [{**visible, "Authorization": "<redacted>"}]



@pytest.mark.safety
def test_show_hides_header_style_credentials_and_keeps_the_author(db: Path, capsys) -> None:
    payload = {"operations": [
        {"url": "https://example.com/upload", "authorName": "Alice",
         "author": {"name": "Bob", "passwd": "canary-author-passwd"},
         "authority": {"name": "Carol", "signingKey": "canary-authority-signing-key"},
         "headers": {"X-API-Key": "canary-x-api-key",
                     "X-Amz-CustomAuthorizer-Signature": "canary-authorizer-signature",
                     "Proxy-Authorization": "canary-proxy-auth",
                     "Cookie": "canary-cookie", "Set-Cookie": "canary-set-cookie"}},
        [{"privateKey": "canary-private-key", "private-key": "canary-kebab-key"}],
    ]}
    with TaskQueue(db, owner="t") as q:
        policy = PolicyEngine(q._conn)
        task = q.get(q.add_task("upload", capability_tier="approve", payload=payload))
        approval = policy.request_approval(task, "uploads with a key")

    assert run(db, "show", approval[:8]) == 0
    out = capsys.readouterr().out
    for canary in ("canary-x-api-key", "canary-proxy-auth", "canary-cookie",
                   "canary-set-cookie", "canary-private-key", "canary-kebab-key",
                   "canary-author-passwd", "canary-authority-signing-key",
                   "canary-authorizer-signature"):
        assert canary not in out
    assert '"authorName": "Alice"' in out
    assert '"name": "Bob"' in out and '"name": "Carol"' in out
    assert "https://example.com/upload" in out
    with TaskQueue(db, owner="t") as q:
        assert q.get(task.id).payload == payload

# ------------------------------------------------------------ decisions


def test_approve_records_who_decided(db, capsys) -> None:
    with TaskQueue(db, owner="t") as q:
        policy = PolicyEngine(q._conn)
        task = q.get(q.add_task("send", capability_tier="approve"))
        approval = policy.request_approval(task, "reason")

    assert run(db, "approve", approval[:8], "--by", "roshan") == 0
    with TaskQueue(db, owner="t") as q:
        row = q._conn.execute(
            "SELECT state, decided_by FROM approvals WHERE id = ?", (approval,)
        ).fetchone()
    assert row["state"] == "granted"
    assert row["decided_by"] == "roshan"


def test_deny_records_a_reason(db) -> None:
    with TaskQueue(db, owner="t") as q:
        policy = PolicyEngine(q._conn)
        task = q.get(q.add_task("send", capability_tier="approve"))
        approval = policy.request_approval(task, "reason")

    assert run(db, "deny", approval[:8], "--by", "roshan",
               "--reason", "wrong recipient") == 0
    with TaskQueue(db, owner="t") as q:
        row = q._conn.execute(
            "SELECT state FROM approvals WHERE id = ?", (approval,)
        ).fetchone()
    assert row["state"] == "denied"


def test_approving_twice_fails_clearly(db, capsys) -> None:
    with TaskQueue(db, owner="t") as q:
        policy = PolicyEngine(q._conn)
        task = q.get(q.add_task("send", capability_tier="approve"))
        approval = policy.request_approval(task, "reason")

    run(db, "approve", approval[:8], "--by", "roshan")
    capsys.readouterr()
    assert run(db, "approve", approval[:8], "--by", "roshan") == 1
    assert "already granted" in capsys.readouterr().err


def test_unknown_id_fails_clearly(db, capsys) -> None:
    assert run(db, "show", "deadbeef") == 1
    assert "No approval matching" in capsys.readouterr().err


def test_missing_database_fails_clearly(tmp_path, capsys) -> None:
    assert main(["--db", str(tmp_path / "nope.db"), "approvals"]) == 1
    assert "No database" in capsys.readouterr().err


def test_tasks_reports_counts(db, capsys) -> None:
    with TaskQueue(db, owner="t") as q:
        q.add_task("one")
        q.add_task("two")
    assert run(db, "tasks") == 0
    assert "queued" in capsys.readouterr().out


@pytest.mark.parametrize("arg", ["%", "_", ""])
def test_cancel_takes_a_literal_non_empty_prefix(db, capsys, arg) -> None:
    """`%` and `_` are not wildcards and an empty argument names nothing (#70)."""
    with TaskQueue(db, owner="t") as q:
        only = q.add_task("the only task")
    assert run(db, "cancel", arg, "--by", "roshan") == 1
    assert "no task matching" in capsys.readouterr().err
    assert run(db, "cancel", only[:6], "--by", "roshan") == 0
    with TaskQueue(db, owner="t") as q:
        assert q.get(only).state == "cancelled"


def test_resolve_refuses_an_empty_prefix(db, capsys) -> None:
    from lab.journal import OperationJournal
    with TaskQueue(db, owner="t") as q:
        task = q.add_task("sends something")
        OperationJournal(q._conn).begin("ab" * 32, task, "shell.run", "0" * 64, 0)
    assert run(db, "resolve", "", "--not-happened", "--by", "roshan") == 1
    assert "0 unresolved operations match" in capsys.readouterr().err
    assert run(db, "resolve", "abab", "--not-happened", "--by", "roshan") == 0


def test_version_flag_prints_the_version_in_pyproject(capsys) -> None:
    """`lab --version` names the version the project declares (#330)."""
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert capsys.readouterr().out == f"lab {project['version']}\n"
