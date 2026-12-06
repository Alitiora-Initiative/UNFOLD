# Phase 2 foundation

This phase adds shared Python primitives before product-domain decomposition.

## Result and events

Expected domain failures use `Success[T]` and `Failure` from `app.core.result`. Failures carry an error code, safe message, severity, correlation ID and bounded details. `DomainEventBus` validates JSON payloads, limits listeners and isolates listener errors. It is an in-process bus; crash-critical side effects require a transactional outbox in a later phase.

## Bootstrap and shutdown

`run_startup_preflight` validates known numeric environment settings, optional encryption-key length, application data-directory writability and free disk space. Existing Supabase and database-specific validators remain authoritative for those services. `GracefulShutdownManager` provides ordered, idempotent cleanup stages and a total grace timeout. ASGI servers own OS signal delivery; the application invokes cleanup from its lifespan finalizer.

`ProcessWatchdog` supervises a child process with argv-only execution, bounded exponential backoff and a restart ceiling. Invoke it with `python scripts/run-supervised.py -- <command> <args...>`. Validate host restart policy before enabling it to avoid competing supervisors.

## Observability

`TelemetryLogger` emits structured JSON and redacts sensitive field names and common inline bearer/key assignments. `FlightRecorder` maintains a bounded ring and writes crash evidence using a temporary file, fsync and atomic rename. `SystemDoctorRunner` composes named checks into a health scorecard; invoke it with `python scripts/system-doctor.py`.

## Runtime boundaries

The current app is Python/FastAPI. The shared core remains frontend-neutral. Existing C17/C++20, package-free .NET 10, standard-library Go 1.27 and default Python/Node runner profiles remain separate Docker execution adapters. Generated source is never executed inside the API process. Domain registration contracts live in `app/domains/registry.py`.

A green CI run does not prove that production PostgreSQL, Redis, Supabase, the dedicated Docker worker, SMTP, model provider or backup restoration is configured. Do not treat the in-process event bus as durable messaging or the browser preview as an OS sandbox.
