-- Community extension packages are declarative and versioned. Published packages
-- are reviewed. No package is imported or executed as arbitrary server-side code.
CREATE TABLE IF NOT EXISTS extension_packages (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    slug TEXT NOT NULL,
    name TEXT NOT NULL,
    summary TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('command', 'formula', 'template', 'mechanic')),
    version TEXT NOT NULL,
    manifest_json TEXT NOT NULL,
    digest TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('draft', 'submitted', 'published', 'rejected')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    submitted_at TEXT,
    reviewed_at TEXT,
    reviewer_id TEXT,
    review_note TEXT,
    UNIQUE(owner_id, slug, version)
);

CREATE INDEX IF NOT EXISTS idx_extension_packages_public
ON extension_packages(status, kind, updated_at DESC);

CREATE INDEX IF NOT EXISTS idx_extension_packages_owner
ON extension_packages(owner_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS extension_installs (
    owner_id TEXT NOT NULL,
    package_id TEXT NOT NULL REFERENCES extension_packages(id) ON DELETE CASCADE,
    installed_at TEXT NOT NULL,
    PRIMARY KEY (owner_id, package_id)
);

CREATE INDEX IF NOT EXISTS idx_extension_installs_package
ON extension_installs(package_id, owner_id);

ALTER TABLE extension_packages ENABLE ROW LEVEL SECURITY;
ALTER TABLE extension_installs ENABLE ROW LEVEL SECURITY;
