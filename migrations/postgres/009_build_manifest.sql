-- Deterministic project/source and trusted-runner identity captured at queue time.
-- Existing queued/running jobs retain their immutable source snapshots; legacy
-- rows use an empty manifest and are not retroactively represented as locked.
ALTER TABLE build_jobs
    ADD COLUMN IF NOT EXISTS build_manifest_json TEXT NOT NULL DEFAULT '{}';

ALTER TABLE build_jobs
    ADD COLUMN IF NOT EXISTS build_manifest_sha256 TEXT;

ALTER TABLE build_jobs
    ADD COLUMN IF NOT EXISTS runner_profile TEXT;

ALTER TABLE build_jobs
    ADD COLUMN IF NOT EXISTS runner_image_reference TEXT;
