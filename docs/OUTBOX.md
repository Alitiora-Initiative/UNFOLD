# Durable event inbox and action outbox

## What is implemented

- A validated `DomainEvent` can be persisted with all derived action intents in one PostgreSQL transaction.
- Event identity is unique per owner. Replayed event IDs are ignored without duplicating action intents.
- Each action intent has a stable idempotency key derived from the extension ID, extension version and action position.
- Outbox records are scoped to the authenticated owner and can be listed with a bounded result limit.
- An owner can approve, reject or cancel a pending intent. Every decision records the owner, timestamp and bounded note.
- The implementation fails closed when the shared PostgreSQL backend is not configured.

## Safety boundary

Approval is a recorded decision, **not execution**. This phase does not send notifications, mutate projects, run extension code, contact external services or claim delivery. The status fields for processing, retry and dead-letter are reserved for a separately reviewed dispatcher.

A future dispatcher must add lease-based claims, bounded retries, dead-letter inspection, cancellation races, per-action authorization, delivery receipts, audit retention and failure-injection/concurrency tests before any side effect is enabled.

## Deployment

Apply the checked-in PostgreSQL migration with the normal UNFOLD migration runner. The migration enables RLS and revokes direct client-role access. Application queries must continue to include the verified owner ID; RLS does not replace application authorization.
