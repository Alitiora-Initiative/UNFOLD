# Phase 2 foundation

This phase adds shared Python primitives before the product domains are decomposed.

## Result and events

Expected domain failures use `Success[T]` and `Failure` from `app.core.result`. Failures carry an error code, safe message, severity, correlation ID and bounded details. `DomainEventBus` validates JSON payloads, enforces a listener ceiling and isolates listener errors. It is an in-process bus; events that must survive a crash require a transactional outbox in a later phase.

## Bootstrap and shutdown

`run_startup_preflight` validates known numeric environment settings, optional encryption-key length, application data-directory writability and a minimum free-space threshold. Existing Supabase and database-specific validation remains authoritative for those systems. `GracefulShutdownManager` provides ordered, idempotent cleanup stages and a total grace timeout. ASGI servers continue to own OS signal delivery; the application invokes cleanup through its lifespan finalizer.

`ProcessWatchdog` can supervise a child command with argv-only execution, bounded exponential backoff and a restart ceiling. It is available through `python scripts/run-supervised.py -- <command> <args...>`; deployment units should opt into it only after validating their host-level restart policy to avoid competing supervisors.

## Observability

`TelemetryLogger` emits structured JSON and redacts sensitive field names and common inline bearer/key assignments. `FlightRecorder` maintains a bounded ring and writes crash evidence using a temporary file, fsync and atomic rename. `SystemDoctorRunner` composes named checks into a health scorecard and can be invoked with `python scripts/system-doctor.py`.

## Runtime boundaries

The current app is Python/FastAPI. The shared core remains frontend-neutral. Existing C17/C++20, package-free .NET 10, standard-library Go and default Python/Node runner profiles remain separate Docker execution adapters. User-generated source is never executed inside the API process. Domain registration contracts live in `app/domains/registry.py`; product domains will be added incrementally after the scaffolder is verified.

## Operational limitations

A green code test does not prove that production PostgreSQL, Redis, Supabase, the dedicated Docker worker, SMTP, model provider or backup restoration is configured. Do not treat the in-process event bus as durable messaging or the browser preview as an OS sandbox.
