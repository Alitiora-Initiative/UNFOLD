-- Immutable Build & Verify result evidence.
-- The source snapshot remains the authoritative build input. Evidence records
-- identify the selected execution profile and, for Docker, the resolved local
-- image ID so a mutable image tag is not the only provenance reference.
ALTER TABLE build_jobs
    ADD COLUMN IF NOT EXISTS evidence_json TEXT NOT NULL DEFAULT '{}';
