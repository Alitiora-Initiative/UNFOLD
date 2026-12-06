import asyncio
import json
import sys
from app.bootstrap.graceful_shutdown import GracefulShutdownManager, ShutdownStage
from app.bootstrap.preflight import run_startup_preflight
from app.bootstrap.process_watchdog import ProcessWatchdog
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
    bus = DomainEventBus(); received = []
    bus.subscribe("project.saved", lambda event: received.append(event.payload["version"]))
    def broken(_event): raise ValueError("listener fault")
    bus.subscribe("project.saved", broken)
    event = DomainEvent.create("project.saved", "project-1", {"version": 2})
    assert isinstance(event, Success)
    assert isinstance(bus.publish(event.value), Failure)
    assert received == [2]


def test_domain_event_payload_is_immutable_and_bounded():
    event = DomainEvent.create("project.saved", "project-1", {"nested": {"key": "value"}})
    assert isinstance(event, Success)
    try:
        event.value.payload["nested"]["key"] = "changed"
        assert False, "event payload must be immutable"
    except TypeError:
        pass
    assert isinstance(DomainEvent.create("project.saved", "project-1", {"bad": object()}), Failure)


def test_shutdown_runs_hooks_in_order_and_is_idempotent():
    async def scenario():
        observed = []; manager = GracefulShutdownManager()
        manager.register("database", lambda: observed.append("database"), stage=ShutdownStage.CLOSE_CONNECTIONS)
        manager.register("flush", lambda: observed.append("flush"), stage=ShutdownStage.FLUSH_TELEMETRY)
        manager.register("stop", lambda: observed.append("stop"), stage=ShutdownStage.STOP_ACCEPTING)
        first = await manager.shutdown(); second = await manager.shutdown()
        assert isinstance(first, Success) and isinstance(second, Success)
        assert observed == ["stop", "flush", "database"]
    asyncio.run(scenario())


def test_shutdown_continues_after_a_failed_hook():
    async def scenario():
        observed = []; manager = GracefulShutdownManager()
        def broken(): raise OSError("controlled failure")
        manager.register("broken", broken); manager.register("later", lambda: observed.append("later"))
        assert isinstance(await manager.shutdown(), Failure)
        assert observed == ["later"]
    asyncio.run(scenario())


def test_preflight_rejects_invalid_environment_values(monkeypatch, tmp_path):
    monkeypatch.setenv("APP_ENV", "test"); monkeypatch.setenv("PORT", "not-a-port")
    result = run_startup_preflight(tmp_path)
    assert isinstance(result, Failure) and result.error.code == "STARTUP_PREFLIGHT_FAILED"


def test_preflight_checks_writable_directory(monkeypatch, tmp_path):
    monkeypatch.setenv("APP_ENV", "test"); monkeypatch.delenv("PORT", raising=False)
    result = run_startup_preflight(tmp_path, minimum_free_bytes=0)
    assert isinstance(result, Success) and result.value.data_directory == str(tmp_path.resolve())


def test_flight_recorder_is_bounded_and_writes_report(tmp_path):
    recorder = FlightRecorder(capacity=10)
    for index in range(30): recorder.record("test", "unit", "record", metadata={"index": index})
    assert len(recorder.snapshot()) == 10
    written = recorder.dump_crash_report("unit-test", "controlled crash", directory=tmp_path)
    assert isinstance(written, Success)
    report = json.loads(open(written.value, encoding="utf-8").read())
    assert len(report["flight_recorder"]) == 10


def test_redaction_masks_structured_and_free_text_secrets():
    assert redact_value({"api_key": "private", "safe": "visible"}) == {"api_key": "[REDACTED]", "safe": "visible"}
    assert "[REDACTED]" in redact_text("Bearer abcdefghijklmnop")
    assert "private" not in str(redact_value({"password": "private"}))


def test_system_doctor_reports_score_and_isolates_errors():
    doctor = SystemDoctorRunner()
    doctor.register("healthy", lambda: True)
    doctor.register("unhealthy", lambda: failure("CHECK_FAILED", "unavailable"))
    report = doctor.run()
    assert report.score == 50 and report.healthy is False


def test_watchdog_runs_an_explicit_command_without_restarts():
    exit_code = ProcessWatchdog(max_restarts=0).run([sys.executable, "-c", "print('watchdog-ok')"])
    assert exit_code == 0
