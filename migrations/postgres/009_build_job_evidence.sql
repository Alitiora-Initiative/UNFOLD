-- Bind every isolated execution to the exact immutable source and trusted runner.
ALTER TABLE build_jobs
    ADD COLUMN IF NOT EXISTS contract_version INTEGER NOT NULL DEFAULT 1;

ALTER TABLE build_jobs
    ADD COLUMN IF NOT EXISTS snapshot_digest TEXT NOT NULL DEFAULT '';

ALTER TABLE build_jobs
    ADD COLUMN IF NOT EXISTS runner_profile TEXT NOT NULL DEFAULT '';

ALTER TABLE build_jobs
    ADD COLUMN IF NOT EXISTS result_digest TEXT;

CREATE INDEX IF NOT EXISTS idx_build_jobs_snapshot_digest
    ON build_jobs(snapshot_digest);
