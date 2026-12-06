-- Cover the Build & Verify foreign-key lookup by project.
CREATE INDEX IF NOT EXISTS idx_build_jobs_project_id
ON build_jobs(project_id);
