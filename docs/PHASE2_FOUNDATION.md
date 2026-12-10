# Phase 2 foundation

This phase adds shared Python primitives before product-domain decomposition.

## Result and events

Expected domain failures use \`Success[T]\` and \`Failure\` from \`app.core.result\`. Failures carry an error code, safe message, severity, correlation ID and bounded details. \`DomainEventBus\` validates positive integer schema versions, bounded correlation IDs and string-keyed JSON payloads with a 16-level nesting ceiling and 64 KiB encoded-size ceiling. Exact-name and wildcard listeners are bounded, unsubscribeable and isolated from handler failures. Recorder snapshots deep-copy nested metadata so diagnostic consumers cannot mutate stored history. The bus is in-process; crash-critical side effects use the PostgreSQL transactional outbox and remain review-gated rather than being executed directly from an event handler.

## Bootstrap and shutdown

\`run_startup_preflight\` validates known numeric environment settings, optional encryption-key length, application data-directory writability and free disk space. Existing Supabase and database-specific validators remain authoritative for those services. \`GracefulShutdownManager\` provides ordered, idempotent cleanup stages and a total grace timeout. ASGI servers own OS signal delivery; the application invokes cleanup from its lifespan finalizer.

\`ProcessWatchdog\` supervises a child process with argv-only execution, bounded exponential backoff and a restart ceiling. Optional heartbeat monitoring is available for local HTTP services; health URLs are restricted to localhost or loopback IPs, request timeouts are bounded, and redirects are not followed. A sequence of failed probes terminates the child and writes a forensic crash report. Example:

\`\`\`bash
python scripts/run-supervised.py --health-url http://127.0.0.1:8000/api/health --heartbeat-interval 5 --heartbeat-failures 3 -- uvicorn app.main:app --host 127.0.0.1 --port 8000
\`\`\`

Validate host restart policy before enabling it to avoid competing supervisors.

## Observability

\`TelemetryLogger\` emits structured JSON and redacts sensitive field names and common inline bearer/key assignments. \`FlightRecorder\` maintains a bounded ring and writes crash evidence using a temporary file, fsync and atomic rename. \`SystemDoctorRunner\` composes named checks into a health scorecard; invoke it with \`python scripts/system-doctor.py\`.

## Domain dependency and registration

\`validate_dependency_graph\` parses domain source before registration. Cross-domain imports must target another domain's \`index.py\` public barrel; repository/internal imports and cross-domain relative imports are rejected. A topological sort registers dependencies before dependants and rejects missing domains or cycles. Each domain's \`register_domain\` hook wires migrations, commands, event listeners and health checks.

## Runtime boundaries

The current app is Python/FastAPI. The shared core remains frontend-neutral. Existing C17/C++20, package-free .NET 10, standard-library Go 1.27 and default Python/Node runner profiles remain separate Docker execution adapters. Generated source is never executed inside the API process.

A green CI run does not prove that production PostgreSQL, Redis, Supabase, the dedicated Docker worker, SMTP, model provider or backup restoration is configured. Do not treat the in-process event bus as durable messaging or the browser preview as an OS sandbox.
