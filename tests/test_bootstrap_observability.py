import asyncio
import json
import sys

import pytest

from app.bootstrap.graceful_shutdown import GracefulShutdownManager, ShutdownStage
from app.bootstrap.preflight import run_startup_preflight
from app.bootstrap.process_watchdog import ProcessWatchdog, local_http_health_check
from app.core.domain_event_bus import DomainEvent, DomainEventBus
from app.core.result import Failure, Success, bind_result, failure, map_result, success
from app.observability.flight_recorder import FlightRecorder
from app.observability.system_doctor import SystemDoctorRunner
from app.observability.telemetry_logger import redact_text, redact_value


def test_result_discriminants_and_combinators():
    assert map_result(success(4), lambda value: value * 2) == Success(8)
    failed = failure("EXPECTED", "Expected failure")
    assert isinstance(bind_result(failed, lambda _value: success(1)), Failure)
    assert isinstance(map_result(success(1), lambda _value: 1 / 0), Failure)


def test_event_bus_fans_out_and_isolates_listener_failure():
    bus = DomainEventBus()
    received = []
    bus.subscribe("project.saved", lambda event: received.append(event.payload["version"]))

    def broken(_event):
        raise ValueError("listener fault")

    bus.subscribe("project.saved", broken)
    event = DomainEvent.create("project.saved", "project-1", {"version": 2})
    assert isinstance(event, Success) and isinstance(bus.publish(event.value), Failure)
    assert received == [2]



def test_event_bus_wildcard_listener_receives_events_and_can_unsubscribe():
    bus = DomainEventBus()
    received = []
    unsubscribe = bus.subscribe("*", lambda event: received.append(event.name))

    first = DomainEvent.create("project.saved", "project-1", {"version": 1})
    second = DomainEvent.create("build.completed", "job-1", {"status": "succeeded"})
    assert isinstance(first, Success) and isinstance(second, Success)
    assert isinstance(bus.publish(first.value), Success)
    assert isinstance(bus.publish(second.value), Success)
    unsubscribe()

    third = DomainEvent.create("project.deleted", "project-1", {})
    assert isinstance(third, Success) and isinstance(bus.publish(third.value), Success)
    assert received == ["project.saved", "build.completed"]

def test_event_payload_is_immutable_and_bounded():
    event = DomainEvent.create("project.saved", "project-1", {"nested": {"key": "value"}})
    assert isinstance(event, Success)
    try:
        event.value.payload["nested"]["key"] = "changed"
        assert False, "payload must be immutable"
    except TypeError:
        pass
    assert isinstance(DomainEvent.create("project.saved", "project-1", {"bad": object()}), Failure)



@pytest.mark.parametrize(
    ("overrides", "error_code"),
    [
        ({"schema_version": True}, "INVALID_EVENT_VERSION"),
        ({"schema_version": "1"}, "INVALID_EVENT_VERSION"),
        ({"schema_version": 0}, "INVALID_EVENT_VERSION"),
        ({"correlation_id": "x" * 129}, "INVALID_CORRELATION_ID"),
        ({"correlation_id": "bad" + chr(10) + "id"}, "INVALID_CORRELATION_ID"),
    ],
)
def test_domain_event_rejects_invalid_version_and_identifiers(overrides, error_code):
    result = DomainEvent.create(
        "project.saved",
        "project-1",
        {"version": 1},
        **overrides,
    )
    assert isinstance(result, Failure)
    assert result.error.code == error_code


def test_domain_event_rejects_control_characters_in_aggregate_id():
    result = DomainEvent.create(
        "project.saved",
        "project" + chr(0) + "id",
        {"version": 1},
    )
    assert isinstance(result, Failure)
    assert result.error.code == "INVALID_AGGREGATE_ID"


@pytest.mark.parametrize(
    "payload",
    [
        ["not", "an", "object"],
        {1: "numeric key"},
        {"value": float("nan")},
        {"level": {"nested": {"too": {"deep": {"value": "x"}}}}},
    ],
)
def test_domain_event_rejects_non_json_or_deep_payloads(payload):
    value = payload
    if payload == {"level": {"nested": {"too": {"deep": {"value": "x"}}}}}:
        value = {"level": "x"}
        for _ in range(17):
            value = {"nested": value}
    result = DomainEvent.create("project.saved", "project-1", value)
    assert isinstance(result, Failure)
    assert result.error.code == "INVALID_EVENT_PAYLOAD"

def test_shutdown_runs_hooks_in_order_and_is_idempotent():
    async def scenario():
        observed = []
        manager = GracefulShutdownManager()
        manager.register("database", lambda: observed.append("database"), stage=ShutdownStage.CLOSE_CONNECTIONS)
        manager.register("flush", lambda: observed.append("flush"), stage=ShutdownStage.FLUSH_TELEMETRY)
        manager.register("stop", lambda: observed.append("stop"), stage=ShutdownStage.STOP_ACCEPTING)
        assert isinstance(await manager.shutdown(), Success)
        assert isinstance(await manager.shutdown(), Success)
        assert observed == ["stop", "flush", "database"]

    asyncio.run(scenario())


def test_shutdown_continues_after_failed_hook():
    async def scenario():
        observed = []
        manager = GracefulShutdownManager()

        def broken():
            raise OSError("controlled failure")

        manager.register("broken", broken)
        manager.register("later", lambda: observed.append("later"))
        assert isinstance(await manager.shutdown(), Failure) and observed == ["later"]

    asyncio.run(scenario())


def test_preflight_rejects_invalid_environment_values(monkeypatch, tmp_path):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("PORT", "not-a-port")
    result = run_startup_preflight(tmp_path)
    assert isinstance(result, Failure) and result.error.code == "STARTUP_PREFLIGHT_FAILED"


def test_preflight_confirms_writable_directory(monkeypatch, tmp_path):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.delenv("PORT", raising=False)
    result = run_startup_preflight(tmp_path, minimum_free_bytes=0)
    assert isinstance(result, Success) and result.value.data_directory == str(tmp_path.resolve())


def test_flight_recorder_is_bounded_and_persists_report(tmp_path):
    recorder = FlightRecorder(capacity=10)
    for index in range(30):
        recorder.record("test", "unit", "record", metadata={"index": index})
    assert len(recorder.snapshot()) == 10
    report = recorder.dump_crash_report("unit-test", "controlled crash", directory=tmp_path)
    assert isinstance(report, Success)
    with open(report.value, encoding="utf-8") as stream:
        saved = json.load(stream)
    assert len(saved["flight_recorder"]) == 10



def test_flight_recorder_snapshot_cannot_mutate_nested_history():
    recorder = FlightRecorder(capacity=10)
    recorder.record(
        "test",
        "unit",
        "immutable snapshot",
        metadata={"nested": {"value": "original"}, "items": [{"id": 1}]},
    )

    snapshot = recorder.snapshot()
    snapshot[0]["metadata"]["nested"]["value"] = "modified"
    snapshot[0]["metadata"]["items"][0]["id"] = 99

    stored = recorder.snapshot()[0]["metadata"]
    assert stored["nested"]["value"] == "original"
    assert stored["items"][0]["id"] == 1

def test_redaction_covers_structured_and_inline_secret_values():
    assert redact_value({"api_key": "private", "safe": "visible"}) == {"api_key": "[REDACTED]", "safe": "visible"}
    assert "[REDACTED]" in redact_text("Bearer abcdefghijklmnop")
    assert "private" not in str(redact_value({"password": "private"}))


def test_system_doctor_reports_health_score_and_isolates_failures():
    doctor = SystemDoctorRunner()
    doctor.register("healthy", lambda: True)
    doctor.register("unhealthy", lambda: failure("CHECK_FAILED", "unavailable"))
    report = doctor.run()
    assert report.score == 50 and not report.healthy


def test_watchdog_runs_explicit_command_without_restarts():
    assert ProcessWatchdog(max_restarts=0).run([sys.executable, "-c", "print('watchdog-ok')"]) == 0


def test_health_check_url_rejects_remote_hosts():
    assert callable(local_http_health_check("http://127.0.0.1:8000/api/health"))
    assert callable(local_http_health_check("http://localhost:8000/api/health"))
    with pytest.raises(ValueError):
        local_http_health_check("https://example.com/health")
    with pytest.raises(ValueError):
        local_http_health_check("http://user:secret@127.0.0.1/health")


def test_watchdog_writes_forensic_report_after_lost_heartbeat(tmp_path, monkeypatch):
    monkeypatch.setenv("UNFOLD_CRASH_DIR", str(tmp_path))
    watchdog = ProcessWatchdog(
        max_restarts=0,
        heartbeat_check=lambda: False,
        heartbeat_interval_seconds=0.2,
        max_missed_heartbeats=1,
        startup_grace_seconds=0,
        shutdown_grace_seconds=1,
    )
    exit_code = watchdog.run([sys.executable, "-c", "import time; time.sleep(30)"])
    assert exit_code != 0
    reports = list(tmp_path.glob("*.json"))
    assert len(reports) == 1
    with open(reports[0], encoding="utf-8") as stream:
        assert json.load(stream)["fault_kind"] == "child_heartbeat_lost"

def test_preflight_accepts_explicit_desktop_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("APP_ENV", "desktop")
    monkeypatch.setenv("UNFOLD_DESKTOP_MODE", "1")
    monkeypatch.setenv("UNFOLD_DESKTOP_PORT", "43127")
    monkeypatch.delenv("PORT", raising=False)
    result = run_startup_preflight(tmp_path, minimum_free_bytes=0)
    assert isinstance(result, Success)


def test_preflight_rejects_unconfigured_desktop_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("APP_ENV", "desktop")
    monkeypatch.delenv("UNFOLD_DESKTOP_MODE", raising=False)
    monkeypatch.delenv("UNFOLD_DESKTOP_PORT", raising=False)
    result = run_startup_preflight(tmp_path, minimum_free_bytes=0)
    assert isinstance(result, Failure) and result.error.code == "STARTUP_PREFLIGHT_FAILED"
