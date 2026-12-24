"""Stage dispatch and the configuration the stages need."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.parse
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from sphragis.corpus import hosts
from sphragis.corpus.cli import GERRIT, STAGES, build_parser, main, require_salt
from sphragis.corpus.rules import BUILD_RULES


def test_every_stage_is_accepted() -> None:
    parser = build_parser()
    for stage in STAGES:
        assert parser.parse_args([stage]).stage == stage


def test_main_exits_for_an_unknown_stage() -> None:
    with pytest.raises(SystemExit):
        main(["nonsense"])


def test_every_organization_has_its_gerrit_instance() -> None:
    # Exact, so an organization added or dropped is a deliberate edit here too.
    assert GERRIT == {
        "aosp": "https://android-review.googlesource.com",
        "chromium": "https://chromium-review.googlesource.com",
        "fuchsia": "https://fuchsia-review.googlesource.com",
        "lineageos": "https://review.lineageos.org",
        "openstack": "https://review.opendev.org",
        "qt": "https://codereview.qt-project.org",
        "wikimedia": "https://gerrit.wikimedia.org/r",
    }


def test_chromium_is_an_org_choice() -> None:
    assert build_parser().parse_args(["fetch", "--org", "chromium"]).org == "chromium"


def test_org_choices_come_from_the_instance_table() -> None:
    # A typo in --org should fail at parse time rather than fetch from nowhere.
    with pytest.raises(SystemExit):
        build_parser().parse_args(["fetch", "--org", "openstak"])


def test_require_salt_reads_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "s3cret")
    assert require_salt() == "s3cret"


def test_require_salt_exits_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    # Without a salt the pseudonyms would not be stable across runs, so a corpus built
    # today would not compare with one built tomorrow.
    monkeypatch.delenv("SPHRAGIS_CORPUS_SALT", raising=False)
    with pytest.raises(SystemExit, match="SPHRAGIS_CORPUS_SALT"):
        require_salt()


def test_require_salt_rejects_an_empty_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "   ")
    with pytest.raises(SystemExit, match="SPHRAGIS_CORPUS_SALT"):
        require_salt()


def test_defaults_are_set() -> None:
    args = build_parser().parse_args(["fetch"])
    assert args.org == "openstack"
    assert args.root == Path("datasets/gerrit")


def test_fetch_writes_a_snapshot_and_reports_the_cutoff_drop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import json

    from sphragis.corpus import cli
    from sphragis.corpus.storage import read_snapshot, snapshot_path

    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "salt")
    payload = [
        {
            "_number": 1,
            "change_id": "I1",
            "created": "2024-10-05 00:00:00.000000000",
            "updated": "2024-10-06 00:00:00.000000000",
            "owner": {"_account_id": 7, "name": "Alice"},
        },
        {
            "_number": 2,
            "change_id": "I2",
            "created": "2024-08-01 00:00:00.000000000",
            "updated": "2024-10-02 00:00:00.000000000",
            "owner": {"_account_id": 8},
        },
    ]

    def transport(url: str) -> tuple[int, dict[str, str], str]:
        return 200, {}, ")]}'\n" + json.dumps(payload)

    monkeypatch.setattr(cli, "http_transport", lambda **_: transport)
    rc = cli.main(["fetch", "--org", "openstack", "--month", "2024-10", "--root", str(tmp_path)])
    assert rc == 0
    rows = read_snapshot(snapshot_path(tmp_path, "openstack", "2024-10"))
    assert [r["change_id"] for r in rows] == ["I1"], "the pre-cutoff change is dropped"
    assert rows[0]["owner"] == {"_account_id": cli_pseudonym(7, "salt")}
    out = capsys.readouterr().out
    assert "dropped 1" in out and "kept 1" in out


def cli_pseudonym(value: object, salt: str) -> str:
    from sphragis.corpus.scrub import pseudonym

    return pseudonym(value, salt)


def test_fetch_refuses_without_a_salt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SPHRAGIS_CORPUS_SALT", raising=False)
    with pytest.raises(SystemExit, match="SPHRAGIS_CORPUS_SALT"):
        main(["fetch", "--root", str(tmp_path)])


def test_verify_is_clean_on_a_freshly_frozen_corpus(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from sphragis.corpus.cli import main
    from sphragis.corpus.pipeline import freeze_windows

    windows = {
        "pilot": [{"id": "a", "change_id": "I1", "created": "2024-10-02"}],
        "train": [],
        "dev": [],
        "test": [],
    }
    from sphragis.corpus.refine import RULES_VERSION

    freeze_windows(
        tmp_path, "openstack", windows, stats={"rules": RULES_VERSION, "build_rules": BUILD_RULES}
    )
    assert main(["verify", "--org", "openstack", "--root", str(tmp_path)]) == 0
    assert "clean" in capsys.readouterr().out


def test_verify_fails_on_a_corpus_frozen_under_other_rules(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from sphragis.corpus.cli import main
    from sphragis.corpus.pipeline import freeze_windows

    windows = {"pilot": [{"id": "a", "change_id": "I1", "created": "2024-10-02"}]}
    freeze_windows(
        tmp_path, "openstack", windows, stats={"rules": "old", "build_rules": BUILD_RULES}
    )
    assert main(["verify", "--org", "openstack", "--root", str(tmp_path)]) == 1
    assert "frozen under rules old" in capsys.readouterr().err


def test_verify_fails_when_a_window_no_longer_matches_its_manifest(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from sphragis.corpus.cli import main
    from sphragis.corpus.pipeline import freeze_windows

    windows = {
        "pilot": [{"id": "a", "change_id": "I1", "created": "2024-10-02"}],
        "train": [],
        "dev": [],
        "test": [],
    }
    from sphragis.corpus.refine import RULES_VERSION

    freeze_windows(
        tmp_path, "openstack", windows, stats={"rules": RULES_VERSION, "build_rules": BUILD_RULES}
    )
    splits = tmp_path / "openstack" / "splits"
    (splits / "pilot.jsonl").write_text('{"id": "tampered", "change_id": "I1"}\n')
    assert main(["verify", "--org", "openstack", "--root", str(tmp_path)]) == 1
    assert "pilot" in capsys.readouterr().err


def test_verify_reports_a_missing_manifest_rather_than_raising(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from sphragis.corpus.cli import main

    assert main(["verify", "--org", "qt", "--root", str(tmp_path)]) == 1
    assert "no manifest" in capsys.readouterr().err


class _FakeResponse:
    def __init__(self, status: int, body: str = "", headers: dict[str, str] | None = None) -> None:
        self.status, self._body, self._headers = status, body, headers or {}

    def read(self) -> bytes:
        return self._body.encode()

    def getheaders(self) -> list[tuple[str, str]]:
        return list(self._headers.items())


def _scripted_connections(
    monkeypatch: pytest.MonkeyPatch, script: list[object] | Callable[[str], object]
) -> list[Any]:
    """Replace HTTPSConnection with one that plays `script`: responses, or exceptions to raise, in
    order, or the one a function of the request path returns.

    The mechanics tests address the placeholder hosts `g` and `h`, which are permitted here and
    nowhere else; every real review host keeps the permission the module records for it.
    """
    import http.client

    from sphragis.corpus import cli

    test_host = cli.RestPermission("test placeholder", 0.0)
    monkeypatch.setattr(
        cli, "REST_PERMITTED", {**cli.REST_PERMITTED, "g": test_host, "h": test_host}
    )

    instances: list[Any] = []

    class FakeConnection:
        def __init__(self, host: str, timeout: float | None = None) -> None:
            self.host, self.timeout, self.paths, self.closed = host, timeout, [], False
            self._pending: object = None
            instances.append(self)

        def request(self, method: str, path: str, headers: dict[str, str] | None = None) -> None:
            action = script(path) if callable(script) else script.pop(0)
            if isinstance(action, BaseException):
                raise action
            self.paths.append(path)
            self._pending = action

        def getresponse(self) -> object:
            return self._pending

        def close(self) -> None:
            self.closed = True

    monkeypatch.setattr(http.client, "HTTPSConnection", FakeConnection)
    return instances


def test_a_scoped_host_is_asked_about_one_change_only_once_it_is_admitted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A path that forgets the grant check fails closed: its by-number request is refused, and
    so is any path the client does not build for a scoped host."""
    from sphragis.corpus import cli

    instances = _scripted_connections(monkeypatch, [_FakeResponse(200, "ok")] * 4)
    scope = cli.GrantScope(("p",), "2024-10-01", "2025-03-27", None)
    scoped = cli.RestPermission("scoped placeholder", 0.0, scope=scope)
    monkeypatch.setitem(cli.REST_PERMITTED, "g", scoped)
    admitted: cli.Admitted = {}
    transport = cli.http_transport(admitted=admitted)
    with pytest.raises(SystemExit, match="change 5 was not admitted"):
        transport("https://g/changes/5/comments")
    inside = "2024-11-01 00:00:00.000000000"
    cli.admit(
        admitted,
        "g",
        [
            {"_number": 5, "project": "p", "created": inside},
            {"_number": 6, "project": "q", "created": inside},
            {"_number": 7, "project": "p", "created": "2024-09-30 23:59:59.000000000"},
            {"_number": 8, "project": "p"},
        ],
    )
    assert admitted == {"g": {"5"}}
    assert transport("https://g/changes/5/comments")[2] == "ok"
    assert transport("https://g/changes/5/revisions/a/files/f.py/diff?base=1")[2] == "ok"
    month = "status%3Amerged+after%3A2024-11-01+before%3A2024-12-01+%28project%3Ap%29"
    assert transport(f"https://g/changes/?q={month}&n=500&S=0")[2] == "ok"
    with pytest.raises(SystemExit, match="was not admitted"):
        transport("https://g/changes/6/comments")
    # A path the client does not build is refused whatever change it names.
    for unbuilt in (
        "5",
        "5/detail",
        "7/revisions/a/files",
        "?q=project:p",
        "p~5/comments",
        "p%7E5/comments",
    ):
        with pytest.raises(SystemExit, match="refusing g"):
            transport(f"https://g/changes/{unbuilt}")
    # A host without a scope needs no admission.
    assert transport("https://h/changes/9/comments")[2] == "ok"
    assert [len(c.paths) for c in instances] == [3, 1]


def test_http_transport_reuses_one_connection_across_requests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sphragis.corpus import cli

    instances = _scripted_connections(
        monkeypatch, [_FakeResponse(200, "a"), _FakeResponse(200, "b")]
    )
    transport = cli.http_transport()
    assert transport("https://g/changes/?q=x&n=1")[2] == "a"
    assert transport("https://g/changes/2/comments")[2] == "b"
    assert len(instances) == 1, "a fresh handshake per request is what stalled the build"
    assert instances[0].paths == ["/changes/?q=x&n=1", "/changes/2/comments"]
    assert instances[0].timeout == 15.0


def test_http_transport_returns_error_statuses_instead_of_raising(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Raising on a 500 would bypass gerrit._get's retry budget and Retry-After handling.
    from sphragis.corpus import cli

    _scripted_connections(monkeypatch, [_FakeResponse(500, "", {"Retry-After": "1"})])
    status, headers, body = cli.http_transport()("https://g/x")
    assert (status, headers.get("Retry-After"), body) == (500, "1", "")


def test_http_transport_keeps_a_fatal_client_error_as_itself(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sphragis.corpus import cli

    _scripted_connections(monkeypatch, [_FakeResponse(404)])
    assert cli.http_transport()("https://g/x")[0] == 404


@pytest.mark.parametrize(
    "error", [TimeoutError("timed out"), ConnectionRefusedError("refused"), OSError("no route")]
)
def test_http_transport_makes_connection_failures_retryable_and_replaces_the_connection(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    from sphragis.corpus import cli
    from sphragis.corpus.gerrit import _RETRYABLE

    instances = _scripted_connections(monkeypatch, [error, _FakeResponse(200, "ok")])
    transport = cli.http_transport()
    status, headers, body = transport("https://g/x")
    assert status in _RETRYABLE and (headers, body) == ({}, "")
    assert instances[0].closed
    assert transport("https://g/x")[2] == "ok"
    assert len(instances) == 2, "a failed connection must not be reused"


def test_http_transport_reconnects_once_when_the_server_closed_an_idle_keep_alive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import http.client

    from sphragis.corpus import cli

    instances = _scripted_connections(
        monkeypatch, [http.client.RemoteDisconnected("closed"), _FakeResponse(200, "fresh")]
    )
    assert cli.http_transport()("https://g/x") == (200, {}, "fresh")
    assert len(instances) == 2 and instances[0].closed


def test_http_transport_paces_requests_to_one_host(monkeypatch: pytest.MonkeyPatch) -> None:
    from sphragis.corpus import cli

    _scripted_connections(monkeypatch, [_FakeResponse(200)] * 3)
    now, slept = [100.0], []

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        now[0] += seconds

    transport = cli.http_transport(min_interval=0.5, clock=lambda: now[0], sleep=sleep)
    transport("https://g/a")
    now[0] += 0.1
    transport("https://g/b")
    transport("https://g/c")
    assert slept == pytest.approx([0.4, 0.5])


def test_http_transport_paces_each_host_independently(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hosts outside one answer, Qt's and OpenStack's among them, keep paces of their own."""
    from sphragis.corpus import cli

    monkeypatch.setattr(cli, "unheld_grant", lambda host: None)
    _scripted_connections(monkeypatch, [_FakeResponse(200)] * 4)
    slept: list[float] = []
    transport = cli.http_transport(min_interval=1.0, clock=lambda: 0.0, sleep=slept.append)
    transport("https://codereview.qt-project.org/a")
    transport("https://review.opendev.org/a")
    transport("https://g/a")
    transport("https://h/a")
    assert slept == []


def test_http_transport_paces_chrome_infras_hosts_as_one_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One client at one request a second for chromium-review, android-review and fuchsia-review
    together (research log, 2026-10-19), so one process alternating them waits between them."""
    from sphragis.corpus import cli

    monkeypatch.setattr(cli, "unheld_grant", lambda host: None)
    _scripted_connections(monkeypatch, [_FakeResponse(200)] * 3)
    now, slept = [0.0], []

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        now[0] += seconds

    transport = cli.http_transport(min_interval=0.0, clock=lambda: now[0], sleep=sleep)
    days = "/changes/?q=status%3Amerged+after%3A2025-01-01+before%3A2025-01-03&n=100&S=0"
    transport(f"https://chromium-review.googlesource.com{days}")
    transport(f"https://fuchsia-review.googlesource.com{days}")
    transport(f"https://chromium-review.googlesource.com{days}")
    assert slept == [1.0, 1.0]


def test_http_transport_without_an_interval_never_sleeps(monkeypatch: pytest.MonkeyPatch) -> None:
    from sphragis.corpus import cli

    _scripted_connections(monkeypatch, [_FakeResponse(200)] * 3)
    slept: list[float] = []
    transport = cli.http_transport(clock=lambda: 0.0, sleep=slept.append)
    for _ in range(3):
        transport("https://g/a")
    assert slept == []


def test_the_cli_paces_gerrit_by_default() -> None:
    from sphragis.corpus.cli import build_parser

    # One request a second. Two community Gerrits banned this client at five a second.
    assert build_parser().parse_args(["build"]).request_interval == 1.0


def _snapshot(tmp_path: Path, org: str, month: str, rows: list[dict[str, object]]) -> None:
    from sphragis.corpus.storage import write_snapshot

    write_snapshot(tmp_path, org, month, rows, record={}, overwrite=True)


def test_build_reads_every_snapshot_and_writes_examples(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import json

    from sphragis.corpus import cli

    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "salt")
    _snapshot(
        tmp_path,
        "openstack",
        "2024-10",
        [
            {
                "_number": 1,
                "change_id": "I1",
                "created": "2024-10-05 00:00:00.000000000",
                "owner": {"_account_id": "owner"},
                "revisions": {"a": {}, "b": {}},
            },
        ],
    )
    monkeypatch.setattr(cli, "http_transport", lambda **_: lambda url: (200, {}, ")]}'\n{}"))
    monkeypatch.setattr(
        cli,
        "scrubbed_comment_fetcher",
        lambda base, salt, transport: (
            lambda n: {
                "f.py": [
                    {"patch_set": 1, "line": 1, "message": "fix", "author": {"_account_id": "rev"}}
                ]
            }
        ),
    )
    monkeypatch.setattr(
        cli,
        "scrubbed_diff_fetcher",
        lambda base, transport: lambda n, r, p, b: {"content": [{"a": ["x=1"], "b": ["x = 1"]}]},
    )
    assert cli.main(["build", "--org", "openstack", "--root", str(tmp_path)]) == 0
    path = tmp_path / "openstack" / "examples" / "2024-10.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines() if line]
    assert len(rows) == 1 and rows[0]["comments"] == ["fix"]
    assert "1 examples" in capsys.readouterr().out
    # The drop profile survives the run. It used to be printed and lost, and the examples
    # on disk are post-filter, so the discard rate could not be reconstructed.
    drops = json.loads((path.parent / "2024-10.drops.json").read_text())
    assert drops["author_comment"] == 0 and set(drops) >= {"no_anchored_hunk", "metadata_file"}


def _open_snapshot_record(tmp_path: Path, org: str, month: str) -> None:
    import json

    record = tmp_path / org / "raw" / f"{month}.record.json"
    record.write_text(json.dumps({**json.loads(record.read_text()), "complete": False}))


def test_build_skips_a_month_whose_fetch_did_not_finish_and_builds_the_rest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "salt")
    _snapshot(tmp_path, "openstack", "2024-10", [])
    _snapshot(tmp_path, "openstack", "2024-11", [])
    _open_snapshot_record(tmp_path, "openstack", "2024-10")
    assert main(["build", "--org", "openstack", "--root", str(tmp_path)]) == 3
    assert "2024-10: its fetch did not finish" in capsys.readouterr().err
    examples = tmp_path / "openstack" / "examples"
    assert (examples / "2024-11.jsonl").exists() and not (examples / "2024-10.jsonl").exists()


def _zero_body(snapshot: Path) -> None:
    """Keep the gzip header, zero the rest: what a hard stop leaves in a pre-atomic write."""
    data = snapshot.read_bytes()
    snapshot.write_bytes(data[:20] + b"\0" * (len(data) - 20))


def test_build_skips_a_month_whose_body_is_zeroed_and_builds_the_rest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "salt")
    _snapshot(tmp_path, "openstack", "2024-10", [{"n": i, "pad": "x" * 40} for i in range(3000)])
    _snapshot(tmp_path, "openstack", "2024-11", [])
    _zero_body(tmp_path / "openstack" / "raw" / "2024-10.ndjson.gz")
    assert main(["build", "--org", "openstack", "--root", str(tmp_path)]) == 3
    assert "2024-10.ndjson.gz: unreadable" in capsys.readouterr().err
    assert (tmp_path / "openstack" / "examples" / "2024-11.jsonl").exists()


def test_refine_names_every_refused_month_at_once(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _built_corpus(tmp_path)
    _snapshot(tmp_path, "openstack", "2099-01", [])
    _snapshot(tmp_path, "openstack", "2099-02", [])
    _open_snapshot_record(tmp_path, "openstack", "2099-01")
    _open_snapshot_record(tmp_path, "openstack", "2099-02")
    assert main(["refine", "--org", "openstack", "--root", str(tmp_path)]) == 1
    err = capsys.readouterr().err
    assert "2099-01.ndjson.gz: its fetch did not finish" in err
    assert "2099-02.ndjson.gz: its fetch did not finish" in err


def test_refine_refuses_a_zeroed_body_by_name_without_a_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _built_corpus(tmp_path)
    snapshot = sorted((tmp_path / "openstack" / "raw").glob("*.ndjson.gz"))[0]
    _zero_body(snapshot)
    assert main(["refine", "--org", "openstack", "--root", str(tmp_path)]) == 1
    assert f"{snapshot.name}: unreadable" in capsys.readouterr().err


def test_two_fetches_of_one_org_month_never_run_together(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sphragis.corpus import cli
    from sphragis.durable import exclusive

    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "salt")
    monkeypatch.setattr(cli, "_fetch_month", lambda args, salt: 0)
    argv = ["fetch", "--org", "openstack", "--month", "2024-10", "--root", str(tmp_path)]
    with exclusive(tmp_path / ".locks" / "openstack" / "2024-10.lock"):
        with pytest.raises(SystemExit, match="held by another process"):
            main(argv)
        assert main([*argv[:4], "2024-11", *argv[5:]]) == 0, "another month is not held"
    assert main(argv) == 0


def test_build_gives_the_expected_months_own_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Build walks the whole org; --expect-month answers for one month, so old examples left
    # beside a since-refused snapshot never pass for a build of it.
    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "salt")
    _snapshot(tmp_path, "openstack", "2024-10", [])
    _snapshot(tmp_path, "openstack", "2024-11", [])
    argv = ["build", "--org", "openstack", "--root", str(tmp_path), "--expect-month"]
    assert main([*argv, "2024-10"]) == 0
    _open_snapshot_record(tmp_path, "openstack", "2024-11")
    assert main([*argv, "2024-10"]) == 0, "another month's refusal is not this month's"
    assert main([*argv, "2024-11"]) == 3, "its examples are from a snapshot since refused"
    assert main([*argv, "2024-12"]) == 3, "never fetched: fetch it"
    # A month the loop skips as already built is current to the verdict too, whatever its
    # record says; and examples whose snapshot is gone send the month to be fetched.
    (tmp_path / "openstack" / "examples" / "2024-10.source.json").write_text('{"snapshot_sha')
    assert main([*argv, "2024-10"]) == 0
    (tmp_path / "openstack" / "raw" / "2024-10.ndjson.gz").unlink()
    assert main([*argv, "2024-10"]) == 3


def test_build_reports_a_missing_snapshot_rather_than_raising(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "salt")
    assert main(["build", "--org", "qt", "--root", str(tmp_path)]) == 1
    assert "no snapshots" in capsys.readouterr().err


def test_dedup_and_split_report_without_writing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:

    _built_corpus(tmp_path)
    assert main(["refine", "--org", "openstack", "--root", str(tmp_path)]) == 0
    assert main(["dedup", "--org", "openstack", "--root", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "exact" in out
    assert not (tmp_path / "openstack" / "splits").exists(), "dedup must not write"

    assert main(["split", "--org", "openstack", "--root", str(tmp_path)]) == 0
    assert "pilot" in capsys.readouterr().out
    assert not (tmp_path / "openstack" / "manifest.json").exists(), "split must not write"


def test_build_skips_months_already_built_so_it_can_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # A month of OpenStack takes minutes over the network and Qt needs ~400 requests per
    # month. Without resume, any interruption discards the work already done.
    from sphragis.corpus import cli

    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "salt")
    _snapshot(
        tmp_path,
        "openstack",
        "2024-10",
        [
            {
                "_number": 1,
                "change_id": "I1",
                "created": "2024-10-05 00:00:00.000000000",
                "owner": {"_account_id": "o"},
                "revisions": {"a": {}, "b": {}},
            },
        ],
    )
    examples = tmp_path / "openstack" / "examples"
    examples.mkdir(parents=True)
    (examples / "2024-10.jsonl").write_text('{"id": "already-built"}\n')

    called: list[int] = []

    def fetcher(*args: object, **kwargs: object):  # noqa: ANN202
        def fetch(*inner: object) -> dict[str, object]:
            called.append(1)
            return {}

        return fetch

    monkeypatch.setattr(cli, "http_transport", lambda **_: lambda url: (200, {}, ")]}'\n{}"))
    monkeypatch.setattr(cli, "scrubbed_comment_fetcher", fetcher)
    monkeypatch.setattr(cli, "scrubbed_diff_fetcher", fetcher)

    assert cli.main(["build", "--org", "openstack", "--root", str(tmp_path)]) == 0
    assert called == [], "an already-built month must not be re-fetched"
    assert "skip" in capsys.readouterr().out.lower()
    assert (examples / "2024-10.jsonl").read_text() == '{"id": "already-built"}\n'


def test_build_overwrite_rebuilds_a_month(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from sphragis.corpus import cli

    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "salt")
    _snapshot(tmp_path, "openstack", "2024-10", [])
    examples = tmp_path / "openstack" / "examples"
    examples.mkdir(parents=True)
    (examples / "2024-10.jsonl").write_text('{"id": "stale"}\n')
    monkeypatch.setattr(cli, "http_transport", lambda **_: lambda url: (200, {}, ")]}'\n{}"))
    monkeypatch.setattr(cli, "scrubbed_comment_fetcher", lambda *a, **k: lambda n: {})
    monkeypatch.setattr(cli, "scrubbed_diff_fetcher", lambda *a, **k: lambda *i: {})

    assert cli.main(["build", "--org", "openstack", "--root", str(tmp_path), "--overwrite"]) == 0
    assert (examples / "2024-10.jsonl").read_text() == ""


def test_a_resumed_build_reports_the_whole_corpus_not_just_its_own_months(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The summary is the sampling section's figure, so a resume must not under-state it."""
    import json

    from sphragis.corpus import cli

    examples = tmp_path / "openstack" / "examples"
    examples.mkdir(parents=True)
    raw = tmp_path / "openstack" / "raw"
    raw.mkdir(parents=True)
    # One month already built, with its drop profile beside it.
    (examples / "2024-10.jsonl").write_text('{"id": "a"}\n{"id": "b"}\n')
    (examples / "2024-10.drops.json").write_text(json.dumps({"metadata_file": 7}))
    _snapshot(tmp_path, "openstack", "2024-10", [])

    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "salt")
    monkeypatch.setattr(cli, "http_transport", lambda **_: lambda url: (200, {}, ")]}'\n{}"))
    monkeypatch.setattr(cli, "scrubbed_comment_fetcher", lambda *a, **k: lambda n: {})
    monkeypatch.setattr(cli, "scrubbed_diff_fetcher", lambda *a, **k: lambda *args: {})
    assert cli.main(["build", "--org", "openstack", "--root", str(tmp_path)]) == 0

    out = capsys.readouterr().out
    assert "skip, already built (2 examples)" in out
    assert "openstack: 2 examples over 1 months" in out
    assert "'metadata_file': 7" in out, "a skipped month's drops belong in the total too"


def test_drops_path_sits_beside_its_month() -> None:
    from sphragis.corpus.cli import drops_path

    assert drops_path(Path("x/examples/2024-10.jsonl")) == Path("x/examples/2024-10.drops.json")


def _fetch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, month: str) -> list[str]:
    """Run the fetch stage with the network replaced; return the queries that reached it."""
    from sphragis.corpus import cli

    queries: list[str] = []

    def fake_fetch(base, query, *, transport, options):
        queries.append(query)
        return [], {"pages": 0}

    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "salt")
    monkeypatch.setattr(cli, "fetch_changes", fake_fetch)
    cli.main(["fetch", "--org", "openstack", "--month", month, "--root", str(tmp_path)])
    return queries


@pytest.mark.parametrize("month", ["2025-11", "2026-03", "2026-08"])
def test_fetch_refuses_a_test_window_month_while_sealed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, month: str
) -> None:
    with pytest.raises(SystemExit, match="sealed test window"):
        _fetch(tmp_path, monkeypatch, month)


def test_fetch_refuses_a_month_after_the_window_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Gerrit filters on last update: a later month returns changes created inside the window."""
    with pytest.raises(SystemExit, match="sealed test window"):
        _fetch(tmp_path, monkeypatch, "2026-09")


def test_every_route_drops_what_was_created_after_the_registered_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The test window's stragglers come from the months after it, which list later changes too; one
    in the corpus belongs to no window, and the corpus then refuses to load."""
    from sphragis.corpus import cli

    days = {
        "early": "2024-09-30",
        "first": "2024-10-01",
        "last": "2026-10-31",
        "late": "2026-11-01",
    }
    rows = [
        {"id": name, "_number": n, "created": f"{day} 12:00:00.000000000", "project": "p"}
        for n, (name, day) in enumerate(days.items())
    ]
    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "salt")
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    monkeypatch.setattr(cli, "fetch_changes", lambda *a, **k: (rows, {"pages": 1, "query": "q"}))
    stats = {"listed": 4, "agent_authored": 0, "withdrawn": 0}
    monkeypatch.setattr(cli, "collect_month", lambda *a, **k: (rows, stats))
    git = {"http_requests": 0, "git_operations": 0}
    monkeypatch.setattr(cli, "fetch_month", lambda *a, **k: (rows, git))
    for via, org in (("rest", "openstack"), ("github", "apache"), ("git", "aosp")):
        argv = ["fetch", "--via", via, "--org", org, "--month", "2025-10", "--root", str(tmp_path)]
        cli.main([*argv, "--project", "platform/art"] if via == "git" else argv)
        kept = list(cli.iter_snapshot(tmp_path / org / "raw" / "2025-10.ndjson.gz"))
        assert [row["id"] for row in kept] == ["first", "last"], via
        record = json.loads((tmp_path / org / "raw" / "2025-10.record.json").read_text())
        outside = ("before_cutoff", "before_test_window", "after_windows")
        assert [record[f"created_{where}"] for where in outside] == [1, 1, 1], via


def test_fetch_allows_the_last_dev_month(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _fetch(tmp_path, monkeypatch, "2025-10")


def test_fetch_unlocks_once_the_seal_records_acceptance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    from sphragis.corpus import split
    from sphragis.corpus.split import seal

    monkeypatch.setattr(split, "today_utc", lambda: "2027-02-04")
    (tmp_path / "openstack").mkdir(parents=True)
    record = {**seal({"after": "2025-11-01"}), "accepted_at": "2027-02-04"}
    (tmp_path / "openstack" / "seal.json").write_text(json.dumps(record))
    assert _fetch(tmp_path, monkeypatch, "2025-11")


@pytest.mark.parametrize("text", ['["osf_update_at"]', "{not json"])
def test_a_malformed_seal_refuses_the_fetch_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    (tmp_path / "openstack").mkdir(parents=True)
    (tmp_path / "openstack" / "seal.json").write_text(text)
    with pytest.raises(SystemExit, match=r"refusing to fetch openstack 2026-10: .*seal\.json"):
        _fetch(tmp_path, monkeypatch, "2026-10")


def test_a_filed_osf_update_opens_the_fetch_only_from_the_horizon(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    from sphragis.corpus import split
    from sphragis.corpus.split import SEAL_OPENERS, seal

    (tmp_path / "openstack").mkdir(parents=True)
    record = {**seal({"after": "2025-11-01"}), "osf_update_at": SEAL_OPENERS["osf_update_at"]}
    (tmp_path / "openstack" / "seal.json").write_text(json.dumps(record))
    monkeypatch.setattr(split, "today_utc", lambda: "2027-01-31")
    with pytest.raises(SystemExit, match="registered fetch horizon is 2027-02-01"):
        _fetch(tmp_path, monkeypatch, "2026-10")
    monkeypatch.setattr(split, "today_utc", lambda: "2027-02-01")
    assert _fetch(tmp_path, monkeypatch, "2026-10")


@pytest.mark.parametrize("filed", ["2026-12-19", "2026-12-22", "2026-12-23"])
def test_a_date_before_the_second_osf_update_fetches_no_test_month_and_every_frozen_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, filed: str
) -> None:
    import json

    from sphragis.corpus import split

    (tmp_path / "openstack").mkdir(parents=True)
    (tmp_path / "openstack" / "seal.json").write_text(json.dumps({"osf_update_at": filed}))
    monkeypatch.setattr(split, "today_utc", lambda: "2027-02-01")
    for month in ("2025-11", "2026-10", "2027-01"):
        with pytest.raises(SystemExit, match=f"osf_update_at {filed} is before 2026-12-24"):
            _fetch(tmp_path, monkeypatch, month)
    assert _fetch(tmp_path, monkeypatch, "2025-10")


@pytest.mark.parametrize("month", ["2025-11", "2026-10", "2026-11", "2027-01"])
def test_the_git_route_refuses_the_test_window_and_later_even_with_the_seal_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, month: str
) -> None:
    """It drops every change updated in the window, so the month would come back empty."""
    from sphragis.corpus import cli, split

    monkeypatch.setattr(split, "today_utc", lambda: "2027-02-01")
    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "salt")
    monkeypatch.setattr(cli, "fetch_month", lambda *a, **k: pytest.fail("fetched"))
    (tmp_path / "aosp").mkdir()
    opened = {"osf_update_at": split.SEAL_OPENERS["osf_update_at"]}
    (tmp_path / "aosp" / "seal.json").write_text(json.dumps(opened))
    argv = ["fetch", "--via", "git", "--org", "aosp", "--project", "platform/art"]
    with pytest.raises(SystemExit, match="open seal or not"):
        cli.main([*argv, "--month", month, "--root", str(tmp_path)])


def test_a_seal_without_acceptance_stays_locked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    from sphragis.corpus.split import seal

    (tmp_path / "openstack").mkdir(parents=True)
    (tmp_path / "openstack" / "seal.json").write_text(json.dumps(seal({"after": "2025-11-01"})))
    with pytest.raises(SystemExit, match="sealed test window"):
        _fetch(tmp_path, monkeypatch, "2025-11")


def test_build_rebuilds_a_month_built_from_a_different_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Resume must not mistake examples from a replaced snapshot for finished work.

    Refetching a month under different fetch parameters leaves examples derived from a
    snapshot that no longer exists. Skipping them mixes months built under different rules
    into one corpus, which is what happened to the control window's 2024-01.
    """
    from sphragis.corpus import cli

    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "salt")
    examples = tmp_path / "openstack" / "examples"
    examples.mkdir(parents=True)
    built = examples / "2024-10.jsonl"
    built.write_text('{"id": "from-the-old-snapshot"}\n')
    cli.source_path(built).write_text(json.dumps({"snapshot_sha256": "a-snapshot-since-replaced"}))

    _snapshot(tmp_path, "openstack", "2024-10", [])

    monkeypatch.setattr(cli, "http_transport", lambda **_: lambda url: (200, {}, ")]}'\n{}"))
    monkeypatch.setattr(cli, "scrubbed_comment_fetcher", lambda *a, **k: lambda n: {})
    monkeypatch.setattr(cli, "scrubbed_diff_fetcher", lambda *a, **k: lambda *i: {})

    assert cli.main(["build", "--org", "openstack", "--root", str(tmp_path)]) == 0
    assert "built from a different snapshot, rebuilding" in capsys.readouterr().out
    assert built.read_text() == "", "the stale examples must not survive the rebuild"


def test_build_resumes_a_month_built_from_the_snapshot_on_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The ordinary resume, which the staleness check must not turn into a rebuild."""
    from sphragis.corpus import cli

    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "salt")
    _snapshot(tmp_path, "openstack", "2024-10", [])
    snapshot = tmp_path / "openstack" / "raw" / "2024-10.ndjson.gz"
    examples = tmp_path / "openstack" / "examples"
    examples.mkdir(parents=True)
    built = examples / "2024-10.jsonl"
    built.write_text('{"id": "already-built"}\n')
    cli.source_path(built).write_text(
        json.dumps({"snapshot_sha256": cli.snapshot_digest(snapshot), "build_rules": BUILD_RULES})
    )

    monkeypatch.setattr(cli, "http_transport", lambda **_: lambda url: (200, {}, ")]}'\n{}"))
    monkeypatch.setattr(cli, "scrubbed_comment_fetcher", lambda *a, **k: lambda n: {})
    monkeypatch.setattr(cli, "scrubbed_diff_fetcher", lambda *a, **k: lambda *i: {})

    assert cli.main(["build", "--org", "openstack", "--root", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "skip, already built" in out
    assert "rebuilding" not in out
    assert built.read_text() == '{"id": "already-built"}\n'


def test_build_records_the_snapshot_it_built_from(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sphragis.corpus import cli

    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "salt")
    _snapshot(tmp_path, "openstack", "2024-10", [])
    monkeypatch.setattr(cli, "http_transport", lambda **_: lambda url: (200, {}, ")]}'\n{}"))
    monkeypatch.setattr(cli, "scrubbed_comment_fetcher", lambda *a, **k: lambda n: {})
    monkeypatch.setattr(cli, "scrubbed_diff_fetcher", lambda *a, **k: lambda *i: {})

    assert cli.main(["build", "--org", "openstack", "--root", str(tmp_path)]) == 0
    built = tmp_path / "openstack" / "examples" / "2024-10.jsonl"
    snapshot = tmp_path / "openstack" / "raw" / "2024-10.ndjson.gz"
    recorded = json.loads(cli.source_path(built).read_text())["snapshot_sha256"]
    assert recorded == cli.snapshot_digest(snapshot)


def test_examples_with_no_recorded_snapshot_still_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Corpora built before the digest existed must not all rebuild; say so instead."""
    from sphragis.corpus import cli

    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "salt")
    _snapshot(tmp_path, "openstack", "2024-10", [])
    examples = tmp_path / "openstack" / "examples"
    examples.mkdir(parents=True)
    (examples / "2024-10.jsonl").write_text('{"id": "built-before-the-digest"}\n')

    monkeypatch.setattr(cli, "http_transport", lambda **_: lambda url: (200, {}, ")]}'\n{}"))
    monkeypatch.setattr(cli, "scrubbed_comment_fetcher", lambda *a, **k: lambda n: {})
    monkeypatch.setattr(cli, "scrubbed_diff_fetcher", lambda *a, **k: lambda *i: {})

    assert cli.main(["build", "--org", "openstack", "--root", str(tmp_path)]) == 0
    captured = capsys.readouterr()
    assert "no snapshot digest recorded" in captured.err
    assert "skip, already built" in captured.out


def _offline(monkeypatch: pytest.MonkeyPatch) -> None:
    from sphragis.corpus import cli

    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "salt")
    monkeypatch.setattr(cli, "http_transport", lambda **_: lambda url: (200, {}, ")]}'\n{}"))
    monkeypatch.setattr(cli, "scrubbed_comment_fetcher", lambda *a, **k: lambda n: {})
    monkeypatch.setattr(cli, "scrubbed_diff_fetcher", lambda *a, **k: lambda *i: {})


def _change(number: int, created: str = "2024-10-05 00:00:00.000000000") -> dict[str, object]:
    return {
        "_number": number,
        "change_id": f"I{number}",
        "created": created,
        "owner": {"_account_id": "o"},
        "revisions": {"a": {}, "b": {}},
    }


def test_refetching_the_same_path_with_different_content_rebuilds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The digest must be of the snapshot's CONTENT, not of its name or its size.

    Every other test either records a literal fake digest or computes the expected one with
    the function under test, so any self-consistent digest passes them -- including one that
    hashes the filename, which would reproduce the original bug exactly.
    """
    from sphragis.corpus import cli

    _offline(monkeypatch)
    _snapshot(tmp_path, "openstack", "2024-10", [_change(1)])
    assert cli.main(["build", "--org", "openstack", "--root", str(tmp_path)]) == 0
    capsys.readouterr()

    # Same organization, same month, same path: only the content differs.
    _snapshot(tmp_path, "openstack", "2024-10", [_change(2), _change(3)])
    assert cli.main(["build", "--org", "openstack", "--root", str(tmp_path)]) == 0
    assert "built from a different snapshot, rebuilding" in capsys.readouterr().out


def test_an_unreadable_record_resumes_rather_than_aborting_the_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A truncated record is what a kill or a full disk leaves during the final write.

    Raising made one bad month abort the build for every month after it, and --overwrite
    could not clear it because the guard ran first.
    """
    from sphragis.corpus import cli

    _offline(monkeypatch)
    _snapshot(tmp_path, "openstack", "2024-10", [])
    examples = tmp_path / "openstack" / "examples"
    examples.mkdir(parents=True)
    built = examples / "2024-10.jsonl"
    built.write_text('{"id": "a"}\n')

    for broken in ('{"snapshot_sha256": "abc', "", "null", "[]"):
        cli.source_path(built).write_text(broken)
        assert cli.main(["build", "--org", "openstack", "--root", str(tmp_path)]) == 0
        assert "no snapshot digest recorded" in capsys.readouterr().err


def test_a_month_whose_write_was_interrupted_is_not_certified_complete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The record is the completion marker, so a half-written month must rebuild."""
    from sphragis.corpus import cli

    _offline(monkeypatch)
    _snapshot(tmp_path, "openstack", "2024-10", [])
    snapshot = tmp_path / "openstack" / "raw" / "2024-10.ndjson.gz"
    examples = tmp_path / "openstack" / "examples"
    examples.mkdir(parents=True)
    built = examples / "2024-10.jsonl"
    built.write_text('{"id": "truncated-tai\n')
    # The digest is right: the snapshot never changed. Only `complete` says otherwise.
    cli.source_path(built).write_text(
        json.dumps({"snapshot_sha256": cli.snapshot_digest(snapshot), "complete": False})
    )

    assert cli.main(["build", "--org", "openstack", "--root", str(tmp_path)]) == 0
    assert "skip, already built" not in capsys.readouterr().out
    assert built.read_text() == ""


def test_a_record_written_before_complete_existed_still_resumes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The months already on disk were backfilled without the marker; they must not rebuild."""
    from sphragis.corpus import cli

    _offline(monkeypatch)
    _snapshot(tmp_path, "openstack", "2024-10", [])
    snapshot = tmp_path / "openstack" / "raw" / "2024-10.ndjson.gz"
    examples = tmp_path / "openstack" / "examples"
    examples.mkdir(parents=True)
    built = examples / "2024-10.jsonl"
    built.write_text('{"id": "a"}\n')
    cli.source_path(built).write_text(
        json.dumps({"snapshot_sha256": cli.snapshot_digest(snapshot)})
    )

    assert cli.main(["build", "--org", "openstack", "--root", str(tmp_path)]) == 0
    assert "skip, already built" in capsys.readouterr().out
    assert built.read_text() == '{"id": "a"}\n'


def test_fetch_restricted_to_projects_asks_for_those_and_records_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    from sphragis.corpus import cli
    from sphragis.corpus.storage import snapshot_path

    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "salt")
    asked: list[str] = []

    def transport(url: str) -> tuple[int, dict[str, str], str]:
        asked.append(url)
        return 200, {}, ")]}'\n" + json.dumps([])

    monkeypatch.setattr(cli, "http_transport", lambda **_: transport)
    # An unscoped host takes one listing of every project; a scoped one lists each alone.
    argv = ["fetch", "--org", "openstack", "--month", "2025-03", "--root", str(tmp_path)]
    argv += ["--project", "openstack/nova", "--project", "openstack/neutron"]
    assert cli.main(argv) == 0
    query = (
        "status:merged after:2025-03-01 before:2025-04-01"
        " (project:openstack/nova OR project:openstack/neutron)"
    )
    assert asked and asked[0].startswith("https://review.opendev.org/changes/?q=")
    from urllib.parse import quote

    assert quote(query) in asked[0]
    raw = snapshot_path(tmp_path, "openstack", "2025-03")
    record = json.loads((raw.parent / "2025-03.record.json").read_text())
    assert record["query"] == query


def test_the_module_entry_runs_the_cli_rather_than_exiting_silently() -> None:
    """`python -m sphragis.corpus.cli` used to import, run nothing and exit 0.

    A fetch invoked that way reported success and wrote no snapshot, which is the one failure
    shape this repository treats as worse than a crash.
    """
    result = subprocess.run(
        [sys.executable, "-m", "sphragis.corpus.cli", "--help"],
        capture_output=True,
        text=True,
        cwd=Path(__file__).resolve().parents[3],
    )
    assert result.returncode == 0, result.stderr
    assert "fetch" in result.stdout, result.stdout


def test_the_module_entry_refuses_an_unknown_stage() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "sphragis.corpus.cli", "nonsense"],
        capture_output=True,
        text=True,
        cwd=Path(__file__).resolve().parents[3],
    )
    assert result.returncode != 0, "an unknown stage must not look like a clean run"


def _built_corpus(root: Path, kind: str = "REWORK") -> Path:
    """One built month of two duplicate examples, and the raw snapshot they came from."""
    import json

    from sphragis.corpus.cli import snapshot_digest
    from sphragis.corpus.load import write_build_record
    from sphragis.corpus.storage import write_snapshot

    base = {"change_id": "I1", "project": "openstack/nova", "created": "2024-10-05"}
    rows = [
        {**base, "id": i, "patch_set": 1, "comments": ["rename"], "before": "x", "after": "y"}
        for i in ("a", "b")
    ]
    examples = root / "openstack" / "examples"
    examples.mkdir(parents=True, exist_ok=True)
    (examples / "2024-10.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    revisions = {"p1": {"_number": 1}, "p2": {"_number": 2, "kind": kind}}
    change = {**base, "_number": 7, "revisions": revisions}
    write_snapshot(root, "openstack", "2024-10", [change], record={"query": "test"})
    snapshot = root / "openstack" / "raw" / "2024-10.ndjson.gz"
    write_build_record(examples / "2024-10.jsonl", snapshot_digest(snapshot), complete=True)
    return examples / "2024-10.jsonl"


def test_dedup_refuses_a_corpus_that_was_never_refined(tmp_path: Path) -> None:
    _built_corpus(tmp_path)
    with pytest.raises(SystemExit, match="not refined"):
        main(["dedup", "--org", "openstack", "--root", str(tmp_path)])


def test_refine_writes_examples_drops_and_a_source_record(tmp_path: Path) -> None:
    import json

    _built_corpus(tmp_path)
    assert main(["refine", "--org", "openstack", "--root", str(tmp_path)]) == 0
    refined = tmp_path / "openstack" / "refined"
    assert len((refined / "2024-10.jsonl").read_text().splitlines()) == 2
    assert json.loads((refined / "2024-10.drops.json").read_text())["not_rework_successor"] == 0
    assert "examples_sha256" in json.loads((refined / "2024-10.source.json").read_text())


def test_refine_refuses_cleanly_while_a_months_fetch_is_unfinished(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _built_corpus(tmp_path)
    month = sorted((tmp_path / "openstack" / "raw").glob("*.ndjson.gz"))[0].name[:7]
    _open_snapshot_record(tmp_path, "openstack", month)
    assert main(["refine", "--org", "openstack", "--root", str(tmp_path)]) == 1
    assert "did not finish" in capsys.readouterr().err


def test_refine_drops_examples_whose_successor_only_rebased(tmp_path: Path) -> None:
    _built_corpus(tmp_path, kind="TRIVIAL_REBASE")
    assert main(["refine", "--org", "openstack", "--root", str(tmp_path)]) == 0
    assert (tmp_path / "openstack" / "refined" / "2024-10.jsonl").read_text() == ""


def test_a_rebuilt_month_makes_its_refinement_stale(tmp_path: Path) -> None:
    built = _built_corpus(tmp_path)
    assert main(["refine", "--org", "openstack", "--root", str(tmp_path)]) == 0
    built.write_text(built.read_text() + "\n")
    with pytest.raises(SystemExit, match="rebuilt since it was refined"):
        main(["split", "--org", "openstack", "--root", str(tmp_path)])


def test_a_refinement_under_other_rules_is_stale(tmp_path: Path) -> None:
    import json

    _built_corpus(tmp_path)
    assert main(["refine", "--org", "openstack", "--root", str(tmp_path)]) == 0
    record = tmp_path / "openstack" / "refined" / "2024-10.source.json"
    record.write_text(json.dumps({**json.loads(record.read_text()), "rules": "old"}))
    with pytest.raises(SystemExit, match="refined under other rules"):
        main(["freeze", "--org", "openstack", "--root", str(tmp_path)])


def test_a_month_built_under_other_build_rules_is_rebuilt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Refining it again would stamp the old build's output as current."""
    from sphragis.corpus import cli

    _offline(monkeypatch)
    _snapshot(tmp_path, "openstack", "2024-10", [])
    snapshot = tmp_path / "openstack" / "raw" / "2024-10.ndjson.gz"
    built = tmp_path / "openstack" / "examples" / "2024-10.jsonl"
    built.parent.mkdir(parents=True)
    built.write_text('{"id": "old-build"}\n')
    cli.source_path(built).write_text(
        json.dumps({"snapshot_sha256": cli.snapshot_digest(snapshot), "build_rules": "old"})
    )
    assert cli.main(["build", "--org", "openstack", "--root", str(tmp_path)]) == 0
    assert "built under other build rules, rebuilding" in capsys.readouterr().out
    assert built.read_text() == ""
    assert json.loads(cli.source_path(built).read_text())["build_rules"] == BUILD_RULES


def _unstamped(root: Path, monkeypatch: pytest.MonkeyPatch, **allowlist: Any) -> Path:
    """One month built before build rules were recorded, and an audit allowlist covering it."""
    from sphragis.corpus import cli

    built = _built_corpus(root)
    record = built.with_name("2024-10.source.json")
    digest = json.loads(record.read_text())["snapshot_sha256"]
    record.write_text(json.dumps({"snapshot_sha256": digest}))
    covered = {"build_rules": BUILD_RULES, "snapshots": {digest: "openstack/2024-10"}}
    monkeypatch.setattr(cli, "_stamp_allowlist", lambda: {**covered, **allowlist})
    return record


def test_an_unstamped_month_is_refused_until_stamped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sphragis.corpus.load import refined_examples

    record = _unstamped(tmp_path, monkeypatch)
    assert main(["refine", "--org", "openstack", "--root", str(tmp_path)]) == 0
    with pytest.raises(SystemExit, match="other build rules"):
        refined_examples(tmp_path, "openstack")
    assert main(["stamp", "--org", "openstack", "--root", str(tmp_path)]) == 0
    stamped = json.loads(record.read_text())
    assert stamped["build_rules"] == BUILD_RULES and stamped["stamped"]
    assert stamped["without_context"] == 2, "the fixture's rows carry no context"
    assert len(refined_examples(tmp_path, "openstack")) == 2


@pytest.mark.parametrize(
    ("damage", "reason"),
    [
        (lambda record: {**record, "build_rules": "old"}, "rebuild it"),
        (lambda record: {**record, "complete": False}, "did not complete"),
        (lambda record: {k: v for k, v in record.items() if k != "snapshot_sha256"}, "refetched"),
        (lambda record: {**record, "snapshot_sha256": "0" * 64}, "refetched"),
    ],
)
def test_stamp_refuses_a_month_it_cannot_vouch_for_and_writes_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    damage: Any,
    reason: str,
) -> None:
    record = _unstamped(tmp_path, monkeypatch)
    record.write_text(json.dumps(damage(json.loads(record.read_text()))))
    before = record.read_text()
    assert main(["stamp", "--org", "openstack", "--root", str(tmp_path)]) == 1
    assert reason in capsys.readouterr().err
    assert record.read_text() == before


def test_stamp_refuses_a_month_the_audit_did_not_cover(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _unstamped(tmp_path, monkeypatch, snapshots={})
    assert main(["stamp", "--org", "openstack", "--root", str(tmp_path)]) == 1
    assert "not a month the audit covered" in capsys.readouterr().err


def test_stamp_refuses_once_the_build_rules_move(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _unstamped(tmp_path, monkeypatch, build_rules="the audited build")
    assert main(["stamp", "--org", "openstack", "--root", str(tmp_path)]) == 1
    assert "rebuild instead" in capsys.readouterr().err


def test_stamp_checks_every_month_before_writing_any(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record = _unstamped(tmp_path, monkeypatch)
    later = record.with_name("2024-11.jsonl")
    later.write_text("{not json\n")
    later.with_name("2024-11.source.json").write_text("")
    before = record.read_text()
    assert main(["stamp", "--org", "openstack", "--root", str(tmp_path)]) == 1
    assert record.read_text() == before


def test_the_audit_allowlist_names_the_build_rules_of_this_code() -> None:
    """Stamping stays possible exactly while the build is the one the audit judged."""
    from sphragis.corpus import cli

    allowed = cli._stamp_allowlist()
    assert allowed["build_rules"] == BUILD_RULES
    assert all(len(digest) == 64 for digest in allowed["snapshots"])


def test_freeze_records_both_rule_digests(tmp_path: Path) -> None:
    from sphragis.corpus.refine import RULES_VERSION

    _built_corpus(tmp_path)
    assert main(["refine", "--org", "openstack", "--root", str(tmp_path)]) == 0
    assert main(["freeze", "--org", "openstack", "--root", str(tmp_path)]) == 0
    stats = json.loads((tmp_path / "openstack" / "manifest.json").read_text())["stats"]
    assert (stats["build_rules"], stats["rules"]) == (BUILD_RULES, RULES_VERSION)


def test_verify_fails_on_a_corpus_frozen_under_other_build_rules(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from sphragis.corpus.pipeline import freeze_windows
    from sphragis.corpus.refine import RULES_VERSION

    windows = {"pilot": [{"id": "a", "change_id": "I1", "created": "2024-10-02"}]}
    freeze_windows(
        tmp_path, "openstack", windows, stats={"rules": RULES_VERSION, "build_rules": "old"}
    )
    assert main(["verify", "--org", "openstack", "--root", str(tmp_path)]) == 1
    assert "frozen under build_rules old" in capsys.readouterr().err


def _frozen_corpus(tmp_path: Path) -> None:
    _built_corpus(tmp_path)
    assert main(["refine", "--org", "openstack", "--root", str(tmp_path)]) == 0
    assert main(["freeze", "--org", "openstack", "--root", str(tmp_path)]) == 0


def test_verify_reproduce_is_clean_when_the_code_still_yields_the_frozen_windows(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _frozen_corpus(tmp_path)
    capsys.readouterr()
    assert main(["verify", "--org", "openstack", "--root", str(tmp_path), "--reproduce"]) == 0
    assert "reproduced" in capsys.readouterr().out


def test_verify_reproduce_catches_a_dedup_change_that_plain_verify_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from sphragis.corpus import cli

    _frozen_corpus(tmp_path)
    real = cli.run_dedup

    def drops_one_more(examples, **options):
        kept, removed = real(examples, **options)
        return kept[1:], {**removed, "exact": removed.get("exact", 0) + 1}

    monkeypatch.setattr(cli, "run_dedup", drops_one_more)
    capsys.readouterr()
    assert main(["verify", "--org", "openstack", "--root", str(tmp_path)]) == 0
    assert main(["verify", "--org", "openstack", "--root", str(tmp_path), "--reproduce"]) == 1
    err = capsys.readouterr().err
    assert "DRIFT reproduce" in err and "deduped" in err


def test_verify_reproduce_catches_same_ids_with_different_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from sphragis.corpus import cli

    _frozen_corpus(tmp_path)
    real = cli.run_dedup

    def keeps_another_copy(examples, **options):
        kept, removed = real(examples, **options)
        return [{**row, "comments": ["a different copy"]} for row in kept], removed

    monkeypatch.setattr(cli, "run_dedup", keeps_another_copy)
    capsys.readouterr()
    assert main(["verify", "--org", "openstack", "--root", str(tmp_path), "--reproduce"]) == 1
    assert "DRIFT reproduce" in capsys.readouterr().err


def test_verify_reproduce_catches_a_window_dropped_from_the_bounds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from sphragis.corpus import cli

    _frozen_corpus(tmp_path)
    monkeypatch.setattr(cli, "WINDOWS", {k: v for k, v in cli.WINDOWS.items() if k != "test"})
    capsys.readouterr()
    assert main(["verify", "--org", "openstack", "--root", str(tmp_path), "--reproduce"]) == 1
    assert "test" in capsys.readouterr().err


@pytest.mark.parametrize(
    "host",
    [
        "go-review.googlesource.com",
        "gerrit.example.org",
    ],
)
def test_http_transport_refuses_a_host_without_recorded_rest_permission(
    monkeypatch: pytest.MonkeyPatch, host: str
) -> None:
    """A googlesource review host no grant names, and an unknown host, are refused by default."""
    from sphragis.corpus import cli

    opened = _scripted_connections(monkeypatch, [_FakeResponse(200)])
    transport = cli.http_transport()
    with pytest.raises(SystemExit, match="robots.txt"):
        transport(f"https://{host}/changes/?q=status:merged")
    assert opened == [], "refused before any connection opened"


def test_a_rest_fetch_of_aosp_past_its_grant_opens_no_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only the census's projects, created before aosp-main went read-only."""
    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "salt")
    opened = _scripted_connections(monkeypatch, [_FakeResponse(200)] * 5)
    with pytest.raises(SystemExit, match="grant covers"):
        main(["fetch", "--org", "aosp", "--month", "2025-10", "--root", str(tmp_path)])
    with pytest.raises(SystemExit, match="grant covers"):
        main(
            [
                "fetch",
                "--org",
                "aosp",
                "--month",
                "2025-01",
                "--root",
                str(tmp_path),
                "--project",
                "platform/not-in-the-census",
            ]
        )
    assert opened == []


def test_aosps_rest_host_is_refused_on_a_machine_without_its_grant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sphragis.corpus import cli

    opened = _scripted_connections(monkeypatch, [_FakeResponse(200)])
    transport = cli.http_transport()
    with pytest.raises(SystemExit, match="written grant"):
        transport("https://android-review.googlesource.com/changes/1/comments")
    assert opened == []


def test_fuchsias_rest_host_is_refused_on_a_machine_without_its_grant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sphragis.corpus import cli

    opened = _scripted_connections(monkeypatch, [_FakeResponse(200)])
    transport = cli.http_transport()
    with pytest.raises(SystemExit, match="written grant"):
        transport("https://fuchsia-review.googlesource.com/changes/1/comments")
    assert opened == []


def test_a_rest_fetch_of_fuchsia_past_its_grant_opens_no_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A month is listed naming no project or only projects the grant covers, each named as
    itself, and only a month the grant covers."""
    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "salt")
    opened = _scripted_connections(monkeypatch, [_FakeResponse(200)] * 5)
    fetch = ["fetch", "--org", "fuchsia", "--root", str(tmp_path), "--cutoff", "2024-11-01"]
    for project in ("All-Projects", "{fuchsia}OR{All-Users}", "OR", "^fuchsia.*", "a b"):
        with pytest.raises(SystemExit, match="may not name"):
            main([*fetch, "--month", "2025-01", "--project", "fuchsia", "--project", project])
    # Before the grant by the grant's months; the sealed test window by the seal, earlier still.
    for month, why in (("2024-10", "grant covers"), ("2025-11", "sealed test window")):
        with pytest.raises(SystemExit, match=why):
            main([*fetch, "--month", month])
    assert opened == []


def test_a_whole_month_of_fuchsia_drops_the_hosts_own_projects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One listing for the month, through the real transport; All-Projects' and access-rule changes
    are dropped."""
    import json as json_module

    from sphragis.corpus import cli

    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "salt")
    monkeypatch.setattr(cli, "unheld_grant", lambda host: None)
    created = "2025-01-02 00:00:00.000000000"
    rows = [
        {
            "_number": 1,
            "id": "a",
            "project": "fuchsia",
            "branch": "main",
            "created": created,
            "updated": created,
        },
        {
            "_number": 2,
            "id": "b",
            "project": "All-Projects",
            "branch": "master",
            "created": created,
            "updated": created,
        },
        {
            "_number": 3,
            "id": "c",
            "project": "fuchsia",
            "branch": "refs/meta/config",
            "created": created,
            "updated": created,
        },
    ]
    opened = _scripted_connections(
        monkeypatch, [_FakeResponse(200, ")]}'\n" + json_module.dumps(rows))] * 4
    )
    assert (
        main(
            [
                "fetch",
                "--org",
                "fuchsia",
                "--root",
                str(tmp_path),
                "--month",
                "2025-01",
                "--cutoff",
                "2024-11-01",
            ]
        )
        == 0
    )
    asked = [path for c in opened for path in c.paths]
    assert asked and all("project" not in urllib.parse.unquote(p) for p in asked), asked
    from sphragis.corpus.storage import iter_snapshot

    kept = list(iter_snapshot(tmp_path / "fuchsia" / "raw" / "2025-01.ndjson.gz"))
    assert [r["_number"] for r in kept] == [1]
    record = json_module.loads((tmp_path / "fuchsia" / "raw" / "2025-01.record.json").read_text())
    assert record["not_code_changes"] == 2


def _change_row(number: int, updated: str) -> dict[str, object]:
    return {
        "_number": number,
        "id": f"c{number}",
        "project": "chromium/src",
        "branch": "main",
        "created": "2025-01-20 00:00:00.000000000",
        "updated": updated,
    }


def _ranged_host(
    monkeypatch: pytest.MonkeyPatch, served: dict[tuple[str, str], list[dict[str, object]]]
) -> list[str]:
    """chromium-review through the real transport: each listing of a range answers `served`'s
    rows for it, at most one of them, so a range of two or more rows is cut short and its
    truncation probe finds the rest; a range not in `served` holds no change."""
    from sphragis.corpus import cli

    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "salt")
    monkeypatch.setattr(cli, "unheld_grant", lambda host: None)
    real = cli.http_transport
    monkeypatch.setattr(cli, "http_transport", lambda **kw: real(**kw, sleep=lambda _: None))
    asked: list[str] = []

    def answer(path: str) -> _FakeResponse:
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(path).query)["q"][0]
        asked.append(query)
        probe = cli._TRUNCATION_PROBE.fullmatch(query)
        listed = cli.month_listing(probe.group("listing") if probe else query)
        assert listed is not None, query
        rows = served.get(listed[:2], [])
        page = rows[1:] if probe else rows[:1]
        return _FakeResponse(200, ")]}'\n" + json.dumps(page))

    _scripted_connections(monkeypatch, answer)
    return asked


def test_a_ranged_fetch_lists_a_truncated_range_again_as_its_halves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Chromium's two-day range the host would cut short is read as two one-day listings
    (research log, 2026-10-19), each through the grant's allowlist."""
    first, second = (
        _change_row(1, "2025-02-02 10:00:00.000000000"),
        _change_row(2, "2025-02-01 05:00:00.000000000"),
    )
    asked = _ranged_host(
        monkeypatch,
        {
            ("2025-02-01", "2025-02-03"): [first, second],
            ("2025-02-01", "2025-02-02"): [second],
            ("2025-02-02", "2025-02-03"): [first],
        },
    )
    fetch = ["fetch", "--org", "chromium", "--root", str(tmp_path), "--cutoff", "2024-11-01"]
    assert main([*fetch, "--month", "2025-02"]) == 0
    record = json.loads((tmp_path / "chromium" / "raw" / "2025-02.record.json").read_text())
    from sphragis.corpus import cli

    ranges = [
        ("2025-02-01", "2025-02-02"),
        ("2025-02-02", "2025-02-03"),
        *cli.day_ranges("2025-02", 2)[1:],
    ]
    assert [r["query"] for r in record["listings"]] == [
        f"status:merged after:{a} before:{b}" for a, b in ranges
    ]
    assert record["count"] == 2
    assert asked[0] == "status:merged after:2025-02-01 before:2025-02-03"
    # The attempt the host would have cut short is recorded, and its page counted.
    truncated = "status:merged after:2025-02-01 before:2025-02-03"
    assert record["truncated"] == [{"query": truncated, "pages": 1}]
    assert record["pages"] == len(ranges) + 1
    from sphragis.corpus.storage import iter_snapshot

    kept = list(iter_snapshot(tmp_path / "chromium" / "raw" / "2025-02.ndjson.gz"))
    assert sorted(r["_number"] for r in kept) == [1, 2]


def test_a_day_the_host_would_still_truncate_fails_the_month(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = [_change_row(n, f"2025-02-01 0{n}:00:00.000000000") for n in (3, 2, 1)]
    _ranged_host(
        monkeypatch,
        {("2025-02-01", "2025-02-03"): rows, ("2025-02-01", "2025-02-02"): rows},
    )
    fetch = ["fetch", "--org", "chromium", "--root", str(tmp_path), "--cutoff", "2024-11-01"]
    with pytest.raises(SystemExit, match="2025-02-01 to 2025-02-02 is one day"):
        main([*fetch, "--month", "2025-02"])
    assert not (tmp_path / "chromium" / "raw" / "2025-02.ndjson.gz").exists()


def test_every_permitted_rest_host_says_why() -> None:
    from sphragis.corpus import cli

    assert set(cli.REST_PERMITTED) == {
        "android-review.googlesource.com",
        "chromium-review.googlesource.com",
        "codereview.qt-project.org",
        "fuchsia-review.googlesource.com",
        "review.lineageos.org",
        "review.opendev.org",
        "gerrit.wikimedia.org",
    }
    for permission in cli.REST_PERMITTED.values():
        assert "robots.txt" in permission.reason and "checked 20" in permission.reason
        assert permission.crawl_delay > 0


def test_http_transport_paces_a_permitted_host_at_its_crawl_delay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """review.opendev.org asks for 2 s; a 1 s request interval must not undercut it."""
    from sphragis.corpus import cli

    _scripted_connections(monkeypatch, [_FakeResponse(200)] * 2)
    now, slept = [0.0], []

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        now[0] += seconds

    transport = cli.http_transport(min_interval=1.0, clock=lambda: now[0], sleep=sleep)
    transport("https://review.opendev.org/a")
    transport("https://Review.OpenDev.org:443/b")
    assert slept == [2.0], "a port or letter case must not open a second pace"


def test_http_transport_paces_the_keep_alive_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    import http.client

    from sphragis.corpus import cli

    _scripted_connections(
        monkeypatch, [http.client.RemoteDisconnected("idle close"), _FakeResponse(200)]
    )
    now, slept = [0.0], []

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        now[0] += seconds

    transport = cli.http_transport(clock=lambda: now[0], sleep=sleep)
    assert transport("https://review.opendev.org/a")[0] == 200
    assert slept == [2.0]


def test_http_transport_admits_qt_paced_at_its_grant_and_claimed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from sphragis.corpus import cli

    Path(os.environ["SPHRAGIS_GRANTS"]).write_text("codereview.qt-project.org\n")
    opened = _scripted_connections(monkeypatch, [_FakeResponse(200), _FakeResponse(200)])
    now, slept = [0.0], []

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        now[0] += seconds

    transport = cli.http_transport(
        clock=lambda: now[0], sleep=sleep, wall=lambda: now[0], lock_dir=tmp_path
    )
    assert transport("https://codereview.qt-project.org/changes/?q=status:merged")[0] == 200
    assert transport("https://codereview.qt-project.org/changes/1/comments")[0] == 200
    assert len(opened) == 1 and slept == [2.0]
    assert (tmp_path / "codereview.qt-project.org.lock").exists()


@pytest.mark.parametrize("org", ["nonesuch"])
def test_the_resume_script_refuses_a_host_without_rest_permission(org: str) -> None:
    script = Path(__file__).resolve().parents[3] / "scripts" / "resume_when_allowed.sh"
    result = subprocess.run(
        ["bash", str(script), org, "2024-10"], capture_output=True, text=True, timeout=10
    )
    assert result.returncode == 1
    assert "disallows automated clients" in result.stderr


def _fetch_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, month: str, *extra: str
) -> list[str]:
    """Run the git-route fetch with NoteDb replaced; return the months that reached it."""
    from sphragis.corpus import cli

    months: list[str] = []

    def fake_fetch_month(org, projects, month, salt, *, pacer, branches):
        months.append(month)
        return [], {"http_requests": 0, "git_operations": 0}

    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "salt")
    monkeypatch.setattr(cli, "fetch_month", fake_fetch_month)
    cli.main(
        [
            "fetch",
            "--via",
            "git",
            "--org",
            "aosp",
            "--month",
            month,
            "--root",
            str(tmp_path),
            *extra,
        ]
    )
    return months


@pytest.mark.parametrize("month", ["2025-11", "2026-03", "2026-09"])
def test_the_git_route_refuses_a_sealed_month_before_any_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, month: str
) -> None:
    """The seal guards the confirmatory window whichever transport is asked to fetch it."""
    with pytest.raises(SystemExit, match="sealed test window"):
        _fetch_git(tmp_path, monkeypatch, month, "--project", "p")


def test_the_git_route_fetches_the_last_dev_month(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _fetch_git(tmp_path, monkeypatch, "2025-10", "--project", "p") == ["2025-10"]


def test_the_git_route_needs_a_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(SystemExit, match="--project"):
        _fetch_git(tmp_path, monkeypatch, "2025-10")


def test_build_answers_a_notedb_row_from_its_own_data_without_the_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    from sphragis.corpus import cli

    def no_network(**_: object) -> object:
        raise AssertionError("a NoteDb row must not reach the REST transport")

    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "salt")
    monkeypatch.setattr(cli, "http_transport", no_network)
    row: dict[str, object] = {
        "_number": 1,
        "change_id": "I1",
        "project": "p",
        "created": "2024-10-05 00:00:00.000000000",
        "owner": {"_account_id": "owner"},
        "revisions": {"a": {}, "b": {}},
        "notedb": {
            "comments": {
                "f.py": [
                    {"patch_set": 1, "line": 1, "message": "fix", "author": {"_account_id": "rev"}}
                ]
            },
            "diffs": {"1:f.py": {"content": [{"a": ["x=1"], "b": ["x = 1"]}]}},
        },
    }
    _snapshot(tmp_path, "chromium", "2024-10", [row])
    assert cli.main(["build", "--org", "chromium", "--root", str(tmp_path)]) == 0
    built = (tmp_path / "chromium" / "examples" / "2024-10.jsonl").read_text().splitlines()
    assert [json.loads(line)["comments"] for line in built] == [["fix"]]


# Route mixing


def test_refuse_mixed_routes_blocks_the_other_route(tmp_path: Path) -> None:
    from sphragis.corpus import cli

    raw = tmp_path / "org" / "raw"
    raw.mkdir(parents=True)
    (raw / "2024-10.record.json").write_text(json.dumps({"route": "rest"}))
    with pytest.raises(SystemExit, match="already fetched via"):
        cli.refuse_mixed_routes(tmp_path, "org", "notedb", allow=False)
    cli.refuse_mixed_routes(tmp_path, "org", "notedb", allow=True)  # explicit override
    cli.refuse_mixed_routes(tmp_path, "org", "rest", allow=False)  # same route, never refused


def test_a_record_naming_no_route_is_treated_as_rest(tmp_path: Path) -> None:
    """`_fetched_routes` ignored a record with no `route` key entirely, so an existing REST
    corpus fetched before the field existed was invisible to the guard, and a git-route fetch
    into that same org-month went through unrefused: not mixed routes on record, but a REST
    corpus mixed with a git one on disk."""
    from sphragis.corpus import cli

    raw = tmp_path / "org" / "raw"
    raw.mkdir(parents=True)
    (raw / "2024-10.record.json").write_text(json.dumps({"pages": 1}))  # no "route" at all
    assert cli._fetched_routes(tmp_path, "org") == {"rest"}
    with pytest.raises(SystemExit, match="already fetched via"):
        cli.refuse_mixed_routes(tmp_path, "org", "notedb", allow=False)
    cli.refuse_mixed_routes(tmp_path, "org", "rest", allow=False)  # same route, never refused


def test_the_git_route_refuses_to_mix_with_an_existing_rest_month(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = tmp_path / "aosp" / "raw"
    raw.mkdir(parents=True)
    (raw / "2024-09.record.json").write_text(json.dumps({"route": "rest"}))
    with pytest.raises(SystemExit, match="already fetched via"):
        _fetch_git(tmp_path, monkeypatch, "2024-10", "--project", "p")


def test_the_rest_route_refuses_to_mix_with_an_existing_git_route_month(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sphragis.corpus import cli

    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "salt")
    raw = tmp_path / "openstack" / "raw"
    raw.mkdir(parents=True)
    (raw / "2024-09.record.json").write_text(json.dumps({"route": "notedb"}))
    with pytest.raises(SystemExit, match="already fetched via"):
        cli.main(["fetch", "--org", "openstack", "--month", "2024-10", "--root", str(tmp_path)])


def test_allow_mixed_routes_lets_the_git_route_write_beside_a_rest_month(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = tmp_path / "aosp" / "raw"
    raw.mkdir(parents=True)
    (raw / "2024-09.record.json").write_text(json.dumps({"route": "rest"}))
    months = _fetch_git(tmp_path, monkeypatch, "2024-10", "--project", "p", "--allow-mixed-routes")
    assert months == ["2024-10"]


def test_fetch_chromium_script_refuses_before_any_request() -> None:
    """chromium.googlesource.com is not yet in GIT_PERMITTED; the script must read that from
    Python and refuse before ever fetching, without a fixed-up duplicate of the permission."""
    script = Path(__file__).resolve().parents[3] / "scripts" / "fetch_chromium.sh"
    result = subprocess.run(
        ["bash", str(script)],
        capture_output=True,
        text=True,
        timeout=30,
        env={**os.environ, "PROJECTS": "v8/v8"},
    )
    assert result.returncode == 1
    assert "not permitted" in result.stderr
    assert "GIT_PERMITTED" in result.stderr


def test_fetch_chromium_script_sorts_projects_with_the_c_locale() -> None:
    """The recorded project set is compared against Python's `sorted()` (ordinal, locale-free);
    the shell side must sort the same way rather than under whatever locale the machine runs
    under, or the two can disagree on projects whose names collate differently -- a false
    "already fetched under a different project set" refusal on an unchanged rerun."""
    script = Path(__file__).resolve().parents[3] / "scripts" / "fetch_chromium.sh"
    text = script.read_text()
    (sort_line,) = [line for line in text.splitlines() if "current_projects=$(printf" in line]
    assert "LC_ALL=C sort" in sort_line, (
        f"the projects sort must pin LC_ALL=C to match Python's ordinal sorted(): {sort_line!r}"
    )


WIKIMEDIA = "https://gerrit.wikimedia.org/r"
WIKIMEDIA_ROBOTS = (
    "/g",
    "/r/a/",
    "/r/plugins/gitiles",
    "/r/login/",
    "/r/q/",
    "/r/changes/*/revisions/*/patch?*",
    "/r/changes/*/revisions/*/archive?format=*",
)


class _Clocks:
    """A monotonic clock and a wall clock that a fake sleep advances together."""

    def __init__(self) -> None:
        self.now, self.slept = 0.0, []

    def clock(self) -> float:
        return self.now

    def wall(self) -> float:
        return 1_000_000.0 + self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(round(seconds, 6))
        self.now += seconds


def _wikimedia(clocks: _Clocks, lock_dir: Path) -> Any:
    from sphragis.corpus import cli

    return cli.http_transport(
        clock=clocks.clock, sleep=clocks.sleep, wall=clocks.wall, lock_dir=lock_dir
    )


def test_wikimedia_permission_pins_the_policy() -> None:
    """robots.txt and the Wikitech Robot policy, as read 2026-09-26."""
    from sphragis.corpus import cli

    permission = cli.REST_PERMITTED["gerrit.wikimedia.org"]
    assert permission.disallow == WIKIMEDIA_ROBOTS
    assert permission.crawl_delay >= 1.0 and permission.idle_gap >= 1.0
    assert permission.error_pause >= 900.0 and permission.single_client


def test_lineageos_permission_pins_the_policy() -> None:
    """robots.txt as read 2026-09-29 names only other crawlers, so nothing is disallowed."""
    from sphragis.corpus import cli

    permission = cli.REST_PERMITTED["review.lineageos.org"]
    assert permission.disallow == ()
    assert permission.crawl_delay >= 2.0
    assert permission.error_pause >= 300.0 and permission.single_client


def test_qt_permission_pins_the_written_terms() -> None:
    """Qt's Gerrit administrators granted 2 s from one client on 2026-10-15; robots.txt stays
    Disallow: /, so the grant, not robots.txt, opens the host."""
    from sphragis.corpus import cli

    permission = cli.REST_PERMITTED["codereview.qt-project.org"]
    assert permission.crawl_delay >= 2.0 and permission.single_client
    assert permission.error_pause >= 900.0
    assert "QTQAINFRA-8064" in permission.reason


def test_written_grants_are_qt_chromium_aosp_and_fuchsia_alone() -> None:
    """The other hosts open themselves to any polite client in robots.txt or a published policy;
    Qt's and Chromium's administrators answered one collector's request by email, and AJ reads
    Chromium's answer as covering AOSP and Fuchsia."""
    from sphragis.corpus import cli

    granted = {host for host, p in cli.REST_PERMITTED.items() if p.written_grant}
    assert granted == {
        "codereview.qt-project.org",
        "chromium-review.googlesource.com",
        "android-review.googlesource.com",
        "fuchsia-review.googlesource.com",
    }


def _granted_placeholder(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    from sphragis.corpus import cli

    instances = _scripted_connections(monkeypatch, [_FakeResponse(200)])
    monkeypatch.setitem(
        cli.REST_PERMITTED, "w", cli.RestPermission("test placeholder", 0.0, written_grant=True)
    )
    return instances


def test_a_written_grant_is_refused_on_a_machine_that_does_not_hold_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sphragis.corpus import cli

    opened = _granted_placeholder(monkeypatch)
    with pytest.raises(SystemExit, match="written grant to this study's collector"):
        cli.http_transport()("https://w/changes/1/comments")
    assert opened == []


def test_a_written_grant_is_read_on_the_machine_that_lists_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sphragis.corpus import cli

    opened = _granted_placeholder(monkeypatch)
    Path(os.environ["SPHRAGIS_GRANTS"]).write_text("# held by the study's collector\n  W  # x\n")
    assert cli.http_transport()("https://w/changes/1/comments")[0] == 200
    assert len(opened) == 1


@pytest.mark.parametrize("unreadable", ["directory", "not utf-8", "set but empty"])
def test_an_unreadable_grants_file_stops_the_process(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, unreadable: str
) -> None:
    """`build` counts an exception per change, so an OSError here would write empty months; the
    refusal is a SystemExit, which no per-change handler catches."""
    from sphragis.corpus import cli

    opened = _granted_placeholder(monkeypatch)
    if unreadable == "directory":
        monkeypatch.setenv("SPHRAGIS_GRANTS", str(tmp_path))
    elif unreadable == "not utf-8":
        (tmp_path / "grants").write_bytes(b"w\n\xff\xfe\n")
        monkeypatch.setenv("SPHRAGIS_GRANTS", str(tmp_path / "grants"))
    else:
        monkeypatch.setenv("SPHRAGIS_GRANTS", "")
        monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit, match="cannot be read|set but empty") as refused:
        cli.http_transport()("https://w/changes/1/comments")
    assert not isinstance(refused.value, Exception)
    assert opened == []


def test_the_grants_file_defaults_to_the_xdg_config_directory_then_home(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from sphragis.corpus import grants

    monkeypatch.delenv("SPHRAGIS_GRANTS")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert grants.grants_file() == tmp_path / "xdg" / "sphragis" / "grants"
    monkeypatch.setenv("XDG_CONFIG_HOME", "")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    assert grants.grants_file() == tmp_path / "home" / ".config" / "sphragis" / "grants"


def test_the_resume_script_refuses_a_grant_this_machine_does_not_hold(tmp_path: Path) -> None:
    """Qt passes the permission and scope checks, so only the held-grant check stands between the
    script and its curl probes. Stubs on PATH record a curl call instead of sending it, and a
    `sleep` (the probe loop's wait) ends the script so a regression fails at once."""
    stub = tmp_path / "bin"
    stub.mkdir()
    called = tmp_path / "curl-called"
    (stub / "curl").write_text(f"#!/bin/sh\ntouch {called}\nexit 1\n")
    (stub / "sleep").write_text("#!/bin/sh\nkill -TERM $PPID\nexit 1\n")
    for name in ("curl", "sleep"):
        (stub / name).chmod(0o755)
    script = Path(__file__).resolve().parents[3] / "scripts" / "resume_when_allowed.sh"
    result = subprocess.run(
        ["bash", str(script), "qt", "2024-10"],
        capture_output=True,
        text=True,
        timeout=30,
        env={**os.environ, "PATH": f"{stub}:{os.environ['PATH']}"},
    )
    assert result.returncode == 1
    assert "written grant to this study's collector" in result.stderr
    assert not called.exists()


def test_the_git_route_asks_for_a_held_grant_before_a_permitted_host() -> None:
    """A git host opens only by written grant, and `notedb.refused_by_permission`, which every
    network command passes through, asks `grants.unheld` for it, as the REST route does."""
    import inspect

    from sphragis.corpus import cli, grants, notedb

    assert all(p.written_grant for p in notedb.GIT_PERMITTED.values() if p.permitted)
    assert "unheld(host, permission.written_grant)" in inspect.getsource(
        notedb.refused_by_permission
    )
    assert "unheld(host, permission.written_grant)" in inspect.getsource(cli.unheld_grant)
    assert "holds_grant(host)" in inspect.getsource(grants.unheld)
    assert "refused_by_permission(" in inspect.getsource(notedb.Repo._network)


@pytest.mark.parametrize(
    ("path", "disallowed"),
    [
        ("/r/changes/?q=status:merged&n=100", False),
        ("/r/changes/12/revisions/3/files/a.py/diff?base=1", False),
        ("/r/changes/12/comments", False),
        ("/r/changes/12/revisions/3/patch?zip", True),
        ("/r/changes/12/revisions/3/archive?format=tgz", True),
        ("/r/q/status:merged", True),
        ("/r/a/changes/", True),
        ("/r/login/x", True),
        ("/r/plugins/gitiles/mediawiki/core", True),
        ("/g/mediawiki/core", True),
    ],
)
def test_wikimedia_robots_paths_are_refused_before_a_connection(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, path: str, disallowed: bool
) -> None:
    opened = _scripted_connections(monkeypatch, [_FakeResponse(200)])
    transport = _wikimedia(_Clocks(), tmp_path)
    url = f"https://gerrit.wikimedia.org{path}"
    if disallowed:
        with pytest.raises(SystemExit, match="robots.txt disallows the path"):
            transport(url)
        assert opened == []
    else:
        assert transport(url)[0] == 200


def test_robots_patterns_match_as_rfc_9309_does() -> None:
    from sphragis.corpus.cli import robots_disallows

    assert robots_disallows("/private/x", ("/private",))
    assert not robots_disallows("/public/private", ("/private",))
    assert robots_disallows("/a/b/c.pdf", ("/*.pdf$",))
    assert not robots_disallows("/a/b/c.pdf?x", ("/*.pdf$",))
    assert not robots_disallows("/a/b/c.pdf\n", ("/*.pdf$",))
    assert not robots_disallows("/anything", ("",)), "an empty Disallow allows everything"


@pytest.mark.parametrize("status", [500, 501, 502, 503, 505])
def test_any_5xx_holds_wikimedia_for_fifteen_minutes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, status: int
) -> None:
    """Wikitech's Robot policy: pause at least 15 minutes after any 5xx."""
    _scripted_connections(monkeypatch, [_FakeResponse(status), _FakeResponse(200)])
    clocks = _Clocks()
    transport = _wikimedia(clocks, tmp_path)
    assert transport(f"{WIKIMEDIA}/changes/1/comments")[0] == status
    clocks.now += 100.0
    assert transport(f"{WIKIMEDIA}/changes/1/comments")[0] == 200
    assert sum(clocks.slept) == pytest.approx(800.0), "the pause runs from the 5xx, not the retry"


def test_a_connection_failure_holds_wikimedia(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _scripted_connections(monkeypatch, [OSError("reset"), _FakeResponse(200)])
    clocks = _Clocks()
    transport = _wikimedia(clocks, tmp_path)
    assert transport(f"{WIKIMEDIA}/changes/1/comments")[0] == 503
    transport(f"{WIKIMEDIA}/changes/1/comments")
    assert sum(clocks.slept) == pytest.approx(900.0)


def test_a_keep_alive_dropped_twice_holds_wikimedia(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import http.client

    drop = http.client.RemoteDisconnected
    _scripted_connections(monkeypatch, [drop("closed"), drop("closed"), _FakeResponse(200)])
    clocks = _Clocks()
    transport = _wikimedia(clocks, tmp_path)
    assert transport(f"{WIKIMEDIA}/changes/1/comments")[0] == 503
    before = sum(clocks.slept)
    transport(f"{WIKIMEDIA}/changes/1/comments")
    assert sum(clocks.slept) - before == pytest.approx(900.0)


def test_a_pause_outlives_the_process_that_saw_the_5xx(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A loop starts a fresh process per month; the next one still waits the pause out."""

    _scripted_connections(monkeypatch, [_FakeResponse(502), _FakeResponse(200)])
    clocks = _Clocks()
    assert _wikimedia(clocks, tmp_path)(f"{WIKIMEDIA}/changes/1/comments")[0] == 502
    hosts.release_host("gerrit.wikimedia.org", tmp_path)
    later = _Clocks()
    later.now = clocks.now + 60.0  # the next process starts a minute later, with a fresh pacer
    assert _wikimedia(later, tmp_path)(f"{WIKIMEDIA}/changes/1/comments")[0] == 200
    assert later.slept == [pytest.approx(840.0)]


CHROMIUM_DAYS = (
    "https://chromium-review.googlesource.com/changes/"
    "?q=status%3Amerged+after%3A2025-01-01+before%3A2025-01-03&n=100&S=0"
)
MEMBERS = (
    "chromium-review.googlesource.com",
    "android-review.googlesource.com",
    "fuchsia-review.googlesource.com",
    "android.googlesource.com",
)


def test_a_pause_in_a_member_hosts_own_lock_is_waited_out(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Code from before the shared claim keeps a 5xx pause in the host's own file."""
    from sphragis.corpus import cli

    monkeypatch.setattr(cli, "unheld_grant", lambda host: None)
    _scripted_connections(monkeypatch, [_FakeResponse(200)])
    clocks = _Clocks()
    (tmp_path / "fuchsia-review.googlesource.com.lock").write_text(f"{clocks.wall() + 300.0}\n")
    transport = cli.http_transport(
        clock=clocks.clock, sleep=clocks.sleep, wall=clocks.wall, lock_dir=tmp_path
    )
    assert transport(CHROMIUM_DAYS)[0] == 200
    assert clocks.slept == [pytest.approx(300.0)]


def test_a_pause_is_written_to_every_member_hosts_own_lock(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from sphragis.corpus import cli

    monkeypatch.setattr(cli, "unheld_grant", lambda host: None)
    _scripted_connections(monkeypatch, [_FakeResponse(502)])
    clocks = _Clocks()
    transport = cli.http_transport(
        clock=clocks.clock, sleep=clocks.sleep, wall=clocks.wall, lock_dir=tmp_path
    )
    assert transport(CHROMIUM_DAYS)[0] == 502
    deadline = clocks.wall() + 300.0
    for host in MEMBERS:
        assert float((tmp_path / f"{host}.lock").read_text()) == pytest.approx(deadline), host


def test_a_pause_for_a_host_outside_the_shared_claim_stays_its_own(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _scripted_connections(monkeypatch, [_FakeResponse(502)])
    clocks = _Clocks()
    (tmp_path / "fuchsia-review.googlesource.com.lock").write_text(f"{clocks.wall() + 600.0}\n")
    assert _wikimedia(clocks, tmp_path)(f"{WIKIMEDIA}/changes/1/comments")[0] == 502
    assert clocks.slept == []
    assert sorted(p.name for p in tmp_path.glob("*.lock")) == [
        "fuchsia-review.googlesource.com.lock",
        "gerrit.wikimedia.org.lock",
    ]
    assert float((tmp_path / "fuchsia-review.googlesource.com.lock").read_text()) == pytest.approx(
        clocks.wall() + 600.0
    )


def test_wikimedia_gets_a_second_of_silence_after_a_slow_response(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Start-to-start pacing alone would leave 0.2 s after a 1.8 s response."""
    clocks = _Clocks()

    class Slow(_FakeResponse):
        def read(self) -> bytes:
            clocks.now += 1.8
            return super().read()

    _scripted_connections(monkeypatch, [Slow(200), Slow(200)])
    transport = _wikimedia(clocks, tmp_path)
    transport(f"{WIKIMEDIA}/changes/1/comments")
    ended = clocks.now
    transport(f"{WIKIMEDIA}/changes/2/comments")
    started = ended + sum(clocks.slept)
    assert started - ended >= 1.0 - 1e-9


def test_a_5xx_does_not_hold_a_host_that_asks_for_no_pause(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sphragis.corpus import cli

    _scripted_connections(monkeypatch, [_FakeResponse(503), _FakeResponse(200)])
    slept: list[float] = []
    transport = cli.http_transport(clock=lambda: 0.0, sleep=slept.append)
    transport("https://g/x")
    transport("https://g/x")
    assert slept == []


def test_every_rest_request_identifies_the_client(monkeypatch: pytest.MonkeyPatch) -> None:
    """Wikimedia's User-Agent policy asks for a name, a version and a contact."""
    import http.client

    from sphragis.corpus import cli

    _scripted_connections(monkeypatch, [])
    sent: list[dict[str, str]] = []

    class Recording:
        def __init__(self, host: str, timeout: float | None = None) -> None:
            pass

        def request(self, method: str, path: str, headers: dict[str, str] | None = None) -> None:
            sent.append(dict(headers or {}))

        def getresponse(self) -> object:
            return _FakeResponse(200)

        def close(self) -> None:
            pass

    monkeypatch.setattr(http.client, "HTTPSConnection", Recording)
    cli.http_transport()("https://g/x")
    agent = sent[0]["User-Agent"]
    assert re.match(r"sphragis/\d+\.\d+ \(https://[^;]+; [^)]+\)", agent)


def test_a_claim_held_by_another_process_refuses_before_connecting(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Concurrency 1 is machine-wide; the lock is taken in a real second process."""

    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import fcntl, sys, time; h = open(sys.argv[1], 'a+'); "
            "fcntl.flock(h, fcntl.LOCK_EX); print('held', flush=True); time.sleep(30)",
            str(tmp_path / "gerrit.wikimedia.org.lock"),
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout is not None and holder.stdout.readline().strip() == "held"
        opened = _scripted_connections(monkeypatch, [_FakeResponse(200)])
        with pytest.raises(SystemExit, match="concurrency of 1"):
            _wikimedia(_Clocks(), tmp_path)(f"{WIKIMEDIA}/changes/?q=x")
        assert opened == []
    finally:
        holder.kill()
        holder.wait()
    assert _wikimedia(_Clocks(), tmp_path)(f"{WIKIMEDIA}/changes/?q=x")[0] == 200
    assert "gerrit.wikimedia.org" in {h for _, h in hosts._CLAIMS}


def test_two_transports_in_one_process_share_the_claim(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _scripted_connections(monkeypatch, [_FakeResponse(200), _FakeResponse(200)])
    first, second = _wikimedia(_Clocks(), tmp_path), _wikimedia(_Clocks(), tmp_path)
    assert first(f"{WIKIMEDIA}/changes/1/comments")[0] == 200
    assert second(f"{WIKIMEDIA}/changes/2/comments")[0] == 200


class _GitHubStub:
    """A GitHub API with one human PR and one agent PR on the 2nd of the month."""

    versions = {"c1": "old_name = 1\n", "c2": "new_name = 1\n"}

    def __init__(self) -> None:
        self.requests = 0

    def merged_prs(self, owner, day, *, qualifier):
        self.requests += 1
        if not day.endswith("-02"):
            return []
        pr = {"repo": "apache/x", "created_at": "2024-10-02T00:00:00Z", "base_ref": "main"}
        return [
            pr | {"number": 1, "user": {"id": 1, "login": "dev", "type": "User"}},
            pr | {"number": 2, "user": {"id": 5, "login": "dependabot[bot]", "type": "Bot"}},
        ]

    def pr_comments(self, repo, number):
        return [
            {
                "user": {"id": 2, "login": "reviewer", "type": "User"},
                "body": "Rename it.",
                "path": "src/a.py",
                "original_commit_id": "c1",
                "original_line": 1,
                "side": "RIGHT",
                "created_at": "2024-10-02T01:00:00Z",
            }
        ]

    def pr_heads(self, repo, number):
        return [
            {"sha": "c1", "committed_at": "2024-10-02T00:30:00Z"},
            {"sha": "c2", "committed_at": "2024-10-02T02:00:00Z"},
        ]

    def pr_files(self, repo, number):
        return []

    def commit_times(self, repo, shas):
        return {}

    def file_oids(self, repo, path, shas):
        return {sha: f"oid:{self.versions[sha]}" for sha in shas}

    def blob_text(self, repo, oid):
        return oid.removeprefix("oid:")

    def fork_point(self, repo, base_ref, sha):
        return "base0"

    def changed_paths(self, repo, older, newer):
        return set()


def _github(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stub: _GitHubStub, *argv: str) -> int:
    from sphragis.corpus import cli

    monkeypatch.setenv("SPHRAGIS_CORPUS_SALT", "salt")
    monkeypatch.setattr(cli, "_github_api", lambda args: stub)
    return cli.main([*argv, "--org", "apache", "--root", str(tmp_path)])


def test_a_github_fetch_resumes_a_checkpoint_a_hard_stop_left_zeros_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sphragis.corpus.github import collect_month
    from sphragis.durable import DurableLog

    checkpoint = DurableLog(tmp_path, "apache", "raw", "2024-10.partial.jsonl")
    seed: Any = _GitHubStub()
    collect_month("apache", "2024-10", seed, salt="salt", checkpoint=checkpoint)
    with checkpoint.open("ab") as handle:
        handle.write(b"\0" * 1539)

    class Counting(_GitHubStub):
        asked: list[int] = []

        def pr_comments(self, repo, number):
            self.asked.append(number)
            return super().pr_comments(repo, number)

    stub = Counting()
    assert (
        _github(tmp_path, monkeypatch, stub, "fetch", "--via", "github", "--month", "2024-10") == 0
    )
    assert stub.asked == [], "every PR came back from the repaired checkpoint"
    assert (tmp_path / "apache" / "raw" / "2024-10.ndjson.gz").is_file()


def test_a_github_month_is_fetched_and_built_through_the_gerrit_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub = _GitHubStub()
    assert (
        _github(tmp_path, monkeypatch, stub, "fetch", "--via", "github", "--month", "2024-10") == 0
    )
    record = json.loads((tmp_path / "apache" / "raw" / "2024-10.record.json").read_text())
    assert record["route"] == "github" and record["agent_authored"] == 1
    assert _github(tmp_path, monkeypatch, stub, "build") == 0
    rows = (tmp_path / "apache" / "examples" / "2024-10.jsonl").read_text().splitlines()
    (example,) = [json.loads(row) for row in rows]
    assert (example["before"], example["after"]) == ("old_name = 1", "new_name = 1")


@pytest.mark.parametrize("month", ["2025-11", "2026-09"])
def test_the_github_route_refuses_a_sealed_month_before_any_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, month: str
) -> None:
    """Mirrors the git route's guard: the seal holds whichever transport is asked."""
    stub = _GitHubStub()
    with pytest.raises(SystemExit, match="sealed test window"):
        _github(tmp_path, monkeypatch, stub, "fetch", "--via", "github", "--month", month)
    assert stub.requests == 0


def test_the_github_route_refuses_to_mix_with_another_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mirrors the REST and git routes' guard: one organization is fetched one way."""
    stub = _GitHubStub()
    assert (
        _github(tmp_path, monkeypatch, stub, "fetch", "--via", "github", "--month", "2024-10") == 0
    )
    record = tmp_path / "apache" / "raw" / "2024-10.record.json"
    record.write_text(json.dumps({**json.loads(record.read_text()), "route": "rest"}))
    with pytest.raises(SystemExit, match="already fetched via"):
        _github(tmp_path, monkeypatch, stub, "fetch", "--via", "github", "--month", "2024-11")


def test_a_finished_github_month_leaves_no_checkpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert (
        _github(
            tmp_path, monkeypatch, _GitHubStub(), "fetch", "--via", "github", "--month", "2024-10"
        )
        == 0
    )
    assert not (tmp_path / "apache" / "raw" / "2024-10.partial.jsonl").exists()


@pytest.mark.parametrize(
    ("org", "month"), [("chromium", "2024-11"), ("aosp", "2024-11"), ("fuchsia", "2024-11")]
)
def test_the_resume_script_refuses_a_host_granted_for_a_scoped_pool(org: str, month: str) -> None:
    script = Path(__file__).resolve().parents[3] / "scripts" / "resume_when_allowed.sh"
    result = subprocess.run(
        ["bash", str(script), org, month], capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 1
    assert "granted for a scoped pool" in result.stderr
