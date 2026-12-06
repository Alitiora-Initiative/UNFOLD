# Declarative mechanic evaluation

UNFOLD now has a deterministic evaluator for the first declarative system-mechanic profile.

## Current behaviour

- Accepts a strict event envelope: `event_id`, a known lifecycle `trigger`, and a bounded scalar `payload`.
- Evaluates the already-validated condition operators using type-sensitive equality and finite numeric comparisons.
- Produces bounded action-intent records for the three approved action types: `notify_owner`, `tag_project` and `create_followup`.
- Evaluates only published mechanics installed by the supplied owner when called through `evaluate_installed_mechanics`.
- Does not execute actions, send messages, mutate projects, or perform network requests.

## Deliberate release boundary

The evaluator is not a background event dispatcher. Intents are marked `pending_review`; they are not delivered or applied. This is intentional. Before side effects are enabled, implement and test:

1. A durable event inbox with unique event IDs and transactional enqueue.
2. An idempotency key on each (event, extension version, action index).
3. An owner-scoped durable intent/outbox table and retry/dead-letter policy.
4. Per-action capability checks, owner consent, rate limits and audit history.
5. Cancellation/disable controls and retention limits.
6. PostgreSQL concurrency tests and failure-injection tests.

Do not connect event sources directly to side effects until those controls exist. External event data is untrusted and must be validated at the boundary.

## API integration

The evaluator is a service-layer building block, not a public endpoint. `evaluate_and_persist(owner_id, event)` evaluates only the supplied owner's published mechanics and stores the validated event plus all generated intents in one PostgreSQL transaction. The caller must supply a trusted application event; the API does not automatically trigger it for every project mutation yet. Duplicate owner/event IDs are ignored.
