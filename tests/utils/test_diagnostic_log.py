import asyncio
import json
import os
import stat
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Barrier, Event
from uuid import uuid4

import pytest


pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[2]
BOOT_DIR = Path("/tmp")
LOG_NAME = "agentaid.jsonl"


def run_scenario(scenario, tmp_path):
    # run_path lets the child execute these same AST-checked scenarios. With -c
    # and cwd at the repo root, imports don't depend on tests being a package.
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import runpy, sys; from pathlib import Path; "
            "sys.path.insert(0, str(Path.cwd())); "
            "runpy.run_path(sys.argv[1])[sys.argv[2]](Path(sys.argv[3]))",
            str(Path(__file__).resolve()),
            scenario.__name__,
            str(tmp_path),
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def boot_files():
    files = {}
    for path in BOOT_DIR.glob("agentaid-*.jsonl"):
        try:
            entry = path.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISREG(entry.st_mode) and entry.st_uid == os.getuid():
            files[path] = (entry.st_dev, entry.st_ino)
    return files


def has_marker(path, identity, marker):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return False
    with os.fdopen(fd, "rb") as stream:
        entry = os.fstat(stream.fileno())
        return (
            stat.S_ISREG(entry.st_mode)
            and (entry.st_dev, entry.st_ino) == identity
            and any(marker.encode() in line for line in stream)
        )


@contextmanager
def bootstrap_log():
    before = boot_files()
    from agentaid import Log
    from agentaid.utils import DiagnosticLog, Log as UtilsLog

    assert Log is UtilsLog
    assert isinstance(Log, DiagnosticLog)
    # Snapshot immediately after import, before any public logging call.
    candidates = {path: identity for path, identity in boot_files().items() if path not in before}
    marker = f"test.bootstrap.{uuid4().hex}"
    try:
        Log.info(marker)
        owned = [path for path, identity in candidates.items() if has_marker(path, identity, marker)]
        assert len(owned) == 1
        yield Log, owned[0], marker
    finally:
        # A filename or a before/after diff alone does not establish ownership.
        for path, identity in candidates.items():
            if has_marker(path, identity, marker) and boot_files().get(path) == identity:
                path.unlink(missing_ok=True)


def configure(log, directory, *, level="INFO", max_bytes=1024 * 1024, backup_count=2, sink=None):
    log.configure(directory, level=level, max_bytes=max_bytes, backup_count=backup_count, sink=sink)
    return directory / LOG_NAME


def records(path):
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert rows and all(isinstance(row, dict) for row in rows)
    return rows


def actions(path):
    return Counter(row["action"] for row in records(path))


def record_counts(rows):
    return Counter(json.dumps(row, sort_keys=True) for row in rows)


def test_config_failure_is_logged_during_fresh_process_boot(tmp_path):
    run_scenario(boot_config_failure, tmp_path)


def boot_config_failure(tmp_path):
    with bootstrap_log() as (log, boot_path, marker):
        from agentaid.domain import DomainConfig
        from agentaid.utils import InvalidConfigError

        config = DomainConfig("", tmp_path, "localhost:8710")
        with pytest.raises(InvalidConfigError) as failure:
            try:
                config.validate()
            except InvalidConfigError as error:
                raise log.error(error)

        assert failure.value.details == {"field": "domain_id"}
        assert stat.S_IMODE(boot_path.stat().st_mode) == 0o600
        rows = records(boot_path)
        assert sum(row["action"] == marker for row in rows) == 1
        failures = [row for row in rows if row["level"] == "ERROR"]
        assert len(failures) == 1
        assert failures[0]["details"]["field"] == "domain_id"


def test_concurrent_relocation_merges_and_failed_destination_can_be_retried(tmp_path):
    run_scenario(relocate_log, tmp_path)


def concurrent_move(log, destination, prefix):
    workers = 4
    before_move = Barrier(workers + 1, timeout=5)
    after_move = Event()

    def write(worker):
        log.info(f"{prefix}.{worker}.before")
        before_move.wait()
        for index in range(32):
            log.info(f"{prefix}.{worker}.{index}")
        assert after_move.wait(timeout=5)
        log.info(f"{prefix}.{worker}.after")

    with ThreadPoolExecutor(max_workers=workers) as pool:
        writers = [pool.submit(write, worker) for worker in range(workers)]
        try:
            before_move.wait()
            target = configure(log, destination)
        finally:
            after_move.set()
        for writer in writers:
            writer.result(timeout=5)

    expected = Counter(
        f"{prefix}.{worker}.{stage}"
        for worker in range(workers)
        for stage in ("before", *range(32), "after")
    )
    moved = Counter({key: n for key, n in actions(target).items() if key.startswith(prefix + ".")})
    assert moved == expected
    return target


def relocate_log(tmp_path):
    with bootstrap_log() as (log, boot_path, marker):
        from agentaid.utils import InvalidConfigError

        first_dir = tmp_path / "first"
        first_dir.mkdir()
        seed = {**next(row for row in records(boot_path) if row["action"] == marker), "action": "existing"}
        (first_dir / LOG_NAME).write_text(json.dumps(seed) + "\n", encoding="utf-8")

        first = concurrent_move(log, first_dir, "first-move")
        assert not boot_path.exists()
        before_failure = records(first)
        assert before_failure.count(seed) == 1
        assert sum(row["action"] == marker for row in before_failure) == 1

        # A regular log file cannot replace this occupied path, even as root.
        destination = tmp_path / "second"
        blocker = destination / LOG_NAME
        blocker.mkdir(parents=True)
        sentinel = blocker / "keep"
        sentinel.write_bytes(b"existing destination content")
        with pytest.raises(InvalidConfigError):
            configure(log, destination)

        log.info("old-stream-after-failure")
        after_failure = records(first)
        assert sum(row["action"] == "old-stream-after-failure" for row in after_failure) == 1
        assert not (record_counts(before_failure) - record_counts(after_failure))
        assert sentinel.read_bytes() == b"existing destination content"

        sentinel.unlink()
        blocker.rmdir()
        second = concurrent_move(log, destination, "retry-move")
        log.info("new-stream-after-retry")
        recovered = records(second)
        assert sum(row["action"] == "new-stream-after-retry" for row in recovered) == 1
        recovered_counts = record_counts(recovered)
        assert all(recovered_counts[row] == count for row, count in record_counts(after_failure).items())
        if first.exists():
            assert "new-stream-after-retry" not in actions(first)


def test_task_scopes_isolate_context_and_restore_it_on_cancel(tmp_path):
    run_scenario(scope_interleaving, tmp_path)


def scope_interleaving(tmp_path):
    with bootstrap_log() as (log, _, marker):
        path = configure(log, tmp_path / "logs")

        async def exercise():
            ready = asyncio.Event()
            peer_logged = asyncio.Event()
            waiting = asyncio.Event()
            resume_peer = asyncio.Event()

            async def cancelled_worker():
                try:
                    with log.scope(domain_id="work", component="queue", event_id="work-1"):
                        log.info("work.before")
                        ready.set()
                        await peer_logged.wait()
                        with log.scope(domain_id="visiting"):
                            log.info("visit.before")
                            with log.scope(event_id="visit-2"):
                                log.info("visit.nested")
                            log.info("visit.restored")
                        log.info("work.restored")
                        with log.scope(component="waiting", event_id="work-2"):
                            log.info("work.waiting")
                            waiting.set()
                            await asyncio.Event().wait()
                except asyncio.CancelledError:
                    log.info("work.after-cancel")
                    raise

            async def peer():
                await ready.wait()
                with log.scope(domain_id="personal", component="scheduler", event_id="personal-1"):
                    log.info("peer.inside")
                    peer_logged.set()
                    await resume_peer.wait()
                    log.info("peer.after-cancel")

            with log.scope(domain_id="parent", component="router", event_id="parent-1"):
                task = asyncio.create_task(cancelled_worker())
                peer_task = asyncio.create_task(peer())
                await waiting.wait()
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
                resume_peer.set()
                await peer_task
                log.info("parent.after-cancel")
            log.info("outside")

        asyncio.run(asyncio.wait_for(exercise(), timeout=5))
        actual = {
            row["action"]: tuple(row.get(key) for key in ("domain_id", "component", "event_id"))
            for row in records(path)
            if row["action"] != marker
        }
        assert actual == {
            "work.before": ("work", "queue", "work-1"),
            "peer.inside": ("personal", "scheduler", "personal-1"),
            "visit.before": ("visiting", "queue", None),
            "visit.nested": ("visiting", "queue", "visit-2"),
            "visit.restored": ("visiting", "queue", None),
            "work.restored": ("work", "queue", "work-1"),
            "work.waiting": ("work", "waiting", "work-2"),
            "work.after-cancel": ("parent", "router", "parent-1"),
            "peer.after-cancel": ("personal", "scheduler", "personal-1"),
            "parent.after-cancel": ("parent", "router", "parent-1"),
            "outside": (None, None, None),
        }


def test_sink_is_isolated_from_files_exceptions_and_nested_logging(tmp_path):
    run_scenario(sink_isolation, tmp_path)


def sink_isolation(tmp_path):
    with bootstrap_log() as (log, _, _), ThreadPoolExecutor(max_workers=1) as pool:
        from agentaid.utils import ConflictError

        delivered = []
        completed_in_callback = []

        def sink(record):
            action = record["action"]
            delivered.append(action)
            if action == "sink.mutate":
                record["action"] = "mutated-in-sink"
                record["details"]["count"] = 999
            elif action == "sink.raises":
                raise RuntimeError("callback failed")
            elif action == "sink.outer":
                log.info("sink.nested")
            elif action == "sink.thread-check":
                pool.submit(log.info, "sink.other-thread").result(timeout=3)
                completed_in_callback.append(action)

        path = configure(log, tmp_path / "logs", sink=sink)
        details = {"count": 3}
        log.info("sink.mutate", details=details)
        error = ConflictError("test conflict", details={"attempt": 1})
        with pytest.raises(ConflictError) as caught:
            raise log.error(error, action="sink.raises")
        log.info("sink.outer")
        log.info("sink.thread-check")
        log.info("sink.after")

        assert caught.value is error
        assert details == {"count": 3}
        assert completed_in_callback == ["sink.thread-check"]
        assert set(delivered).issuperset({"sink.mutate", "sink.raises", "sink.outer", "sink.after"})
        assert "sink.nested" not in delivered
        rows = {row["action"]: row for row in records(path)}
        assert rows["sink.mutate"]["details"]["count"] == 3
        assert rows["sink.raises"]["level"] == "ERROR"
        assert rows["sink.raises"]["details"]["attempt"] == 1
        assert "sink.after" in rows and "sink.other-thread" in rows
        assert "mutated-in-sink" not in rows


def test_raising_logged_errors_preserves_the_chain_and_deduplicates_by_instance(tmp_path):
    run_scenario(logged_error_chain, tmp_path)


def logged_error_chain(tmp_path):
    with bootstrap_log() as (log, _, _):
        from agentaid.utils import (
            ConnectionTimeoutError,
            PermissionDeniedError,
            SecurityError,
            TransportError,
        )

        path = configure(log, tmp_path / "logs")
        timeout = ConnectionTimeoutError("test timeout", details={"attempt": 1}, retryable=True)
        cause = TimeoutError("test cause")

        def connect():
            try:
                raise cause
            except TimeoutError as original:
                raise log.error(timeout, action="connect.failed") from original

        def forward():
            try:
                connect()
            except TransportError as error:
                assert error is timeout
                raise log.error(error, action="forward.failed")

        with pytest.raises(ConnectionTimeoutError) as caught:
            forward()
        assert caught.value is timeout
        assert caught.value.__cause__ is cause
        assert caught.value.retryable is True

        new_timeout = ConnectionTimeoutError("test timeout", details={"attempt": 1}, retryable=True)
        with pytest.raises(TransportError) as new_caught:
            raise log.error(new_timeout, action="connect.failed")
        assert new_caught.value is new_timeout

        denied = PermissionDeniedError("test permission denial", details={"field": "access"})
        with pytest.raises(SecurityError) as denied_caught:
            try:
                raise log.error(denied, action="access.denied")
            except PermissionDeniedError as concrete:
                assert concrete is denied
                raise
        assert denied_caught.value is denied

        errors = [row for row in records(path) if row["level"] == "ERROR"]
        assert Counter(row["action"] for row in errors) == {"connect.failed": 2, "access.denied": 1}
        attempts = sorted(row["details"]["attempt"] for row in errors if row["action"] == "connect.failed")
        assert attempts == [1, 1]
        denial = next(row for row in errors if row["action"] == "access.denied")
        assert denial["details"]["field"] == "access"


@pytest.mark.parametrize("level", ["INFO", "DEBUG"])
def test_log_levels_and_sensitive_fields_in_file_and_sink(tmp_path, level):
    (tmp_path / level).mkdir()
    run_scenario(filtered_info, tmp_path / level)


SENSITIVE_DETAILS = {
    "private_key": "test-private-key-sentinel",
    "conversation": "test-conversation-sentinel",
    "raw_packet": "test-raw-packet-sentinel",
}


def filtered_info(tmp_path):
    with bootstrap_log() as (log, _, _):
        from agentaid.utils import ValidationError

        delivered = []
        level = tmp_path.name
        path = configure(log, tmp_path / "logs", level=level, sink=delivered.append)
        log.debug("structured.debug", details={"duration_ms": 7})
        log.info("structured.visible", details={"port": 8710, **SENSITIVE_DETAILS})
        log.warn(ValidationError("test warning", details={"field": "listen_endpoint"}))

        file_rows = records(path)
        for rows in (file_rows, delivered):
            by_action = {row["action"]: row for row in rows}
            visible = by_action["structured.visible"]
            assert visible["level"] == "INFO"
            assert visible["details"]["port"] == 8710
            assert ("structured.debug" in by_action) == (level == "DEBUG")
            if level == "DEBUG":
                assert by_action["structured.debug"]["details"]["duration_ms"] == 7
            warnings = [row for row in rows if row["level"] in {"WARN", "WARNING"}]
            assert len(warnings) == 1
            assert warnings[0]["details"]["field"] == "listen_endpoint"
            encoded = json.dumps(rows)
            assert all(secret not in encoded for secret in SENSITIVE_DETAILS.values())


def test_invalid_log_options_report_the_field_and_preserve_active_configuration(tmp_path):
    run_scenario(reject_invalid_options, tmp_path)


def reject_invalid_options(tmp_path):
    with bootstrap_log() as (log, _, _):
        from agentaid.utils import InvalidConfigError

        active_sink = []
        rejected_sink = []
        active = configure(log, tmp_path / "active", level="DEBUG", sink=active_sink.append)
        rejected = tmp_path / "replacement"
        log.debug("config.before")

        invalid = {"level": "not-a-level", "max_bytes": -1, "backup_count": -1}
        for field, value in invalid.items():
            options = {"level": "INFO", "max_bytes": 600, "backup_count": 1, field: value}
            with pytest.raises(InvalidConfigError) as failure:
                log.configure(rejected, sink=rejected_sink.append, **options)
            assert failure.value.details["field"] == field
            log.debug(f"config.after.{field}")

        for count in range(16):
            log.debug("config.still-active", details={"count": count})
        expected = Counter(["config.before", *(f"config.after.{field}" for field in invalid)])
        expected["config.still-active"] = 16
        for rows in (records(active), active_sink):
            assert Counter(row["action"] for row in rows if row["level"] == "DEBUG") == expected
        assert not rejected_sink


def test_rotation_keeps_recent_records_within_backup_limit(tmp_path):
    run_scenario(rotate_log, tmp_path)


def rotate_log(tmp_path):
    with bootstrap_log() as (log, _, _):
        directory = tmp_path / "logs"
        path = configure(log, directory, max_bytes=600, backup_count=2)
        for count in range(48):
            log.info("rotation.record", details={"count": count})

        backups = [item for item in directory.iterdir() if item.is_file() and item != path]
        assert 1 <= len(backups) <= 2
        for logfile in (path, *backups):
            assert stat.S_IMODE(logfile.stat().st_mode) == 0o600
        current = records(path)
        assert current[-1]["action"] == "rotation.record"
        assert current[-1]["details"]["count"] == 47
        retained = current + [row for backup in backups for row in records(backup)]
        retained_counts = [
            row["details"]["count"] for row in retained if row["action"] == "rotation.record"
        ]
        assert len(retained_counts) == len(set(retained_counts))
        assert sorted(retained_counts) == list(range(min(retained_counts), 48))
