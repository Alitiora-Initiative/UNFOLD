use rusqlite::{params, Connection, OptionalExtension, TransactionBehavior};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::{
    fs::{self, File, OpenOptions},
    io::{self, Read, Write},
    path::{Component, Path, PathBuf},
    sync::{atomic::{AtomicU64, Ordering}, Mutex},
    time::{SystemTime, UNIX_EPOCH},
};

static SNAPSHOT_SEQUENCE: AtomicU64 = AtomicU64::new(1);
const MAX_FILE_BYTES: u64 = 64 * 1024 * 1024;
const MAX_SNAPSHOT_BYTES: u64 = 1024 * 1024 * 1024;
const MAX_SNAPSHOT_FILES: usize = 100_000;

#[derive(Clone, Debug, Serialize, Deserialize, Eq, PartialEq)]
pub struct SnapshotInfo {
    pub id: String,
    pub root_sha256: String,
    pub parent_id: Option<String>,
    pub created_at_ms: i64,
    pub file_count: u64,
    pub total_bytes: u64,
}

#[derive(Clone)]
struct FileRecord {
    path: String,
    digest: [u8; 32],
    bytes: Vec<u8>,
    mode: u32,
}

pub struct SnapshotStore {
    connection: Mutex<Connection>,
}

impl SnapshotStore {
    pub fn open(path: impl AsRef<Path>) -> rusqlite::Result<Self> {
        if let Some(parent) = path.as_ref().parent().filter(|parent| !parent.as_os_str().is_empty()) {
            fs::create_dir_all(parent).map_err(|error| rusqlite::Error::ToSqlConversionFailure(Box::new(error)))?;
        }
        let connection = Connection::open(path)?;
        connection.busy_timeout(std::time::Duration::from_secs(10))?;
        connection.execute_batch(
            "PRAGMA journal_mode=WAL;
             PRAGMA synchronous=FULL;
             PRAGMA foreign_keys=ON;
             PRAGMA trusted_schema=OFF;
             CREATE TABLE IF NOT EXISTS snapshot_blobs(
                 sha256 BLOB PRIMARY KEY CHECK(length(sha256)=32),
                 data BLOB NOT NULL
             ) WITHOUT ROWID;
             CREATE TABLE IF NOT EXISTS snapshots(
                 id TEXT PRIMARY KEY,
                 root_sha256 BLOB NOT NULL CHECK(length(root_sha256)=32),
                 parent_id TEXT REFERENCES snapshots(id),
                 created_at_ms INTEGER NOT NULL,
                 file_count INTEGER NOT NULL CHECK(file_count>=0),
                 total_bytes INTEGER NOT NULL CHECK(total_bytes>=0)
             ) WITHOUT ROWID;
             CREATE TABLE IF NOT EXISTS snapshot_files(
                 snapshot_id TEXT NOT NULL REFERENCES snapshots(id),
                 path TEXT NOT NULL,
                 blob_sha256 BLOB NOT NULL REFERENCES snapshot_blobs(sha256),
                 mode INTEGER NOT NULL,
                 size INTEGER NOT NULL CHECK(size>=0),
                 PRIMARY KEY(snapshot_id,path)
             ) WITHOUT ROWID;
             CREATE INDEX IF NOT EXISTS snapshot_files_blob_idx ON snapshot_files(blob_sha256);
             CREATE TRIGGER IF NOT EXISTS snapshots_immutable_update
                 BEFORE UPDATE ON snapshots BEGIN SELECT RAISE(ABORT,'snapshots are immutable'); END;
             CREATE TRIGGER IF NOT EXISTS snapshots_immutable_delete
                 BEFORE DELETE ON snapshots BEGIN SELECT RAISE(ABORT,'snapshots are immutable'); END;
             CREATE TRIGGER IF NOT EXISTS snapshot_files_immutable_update
                 BEFORE UPDATE ON snapshot_files BEGIN SELECT RAISE(ABORT,'snapshot files are immutable'); END;
             CREATE TRIGGER IF NOT EXISTS snapshot_files_immutable_delete
                 BEFORE DELETE ON snapshot_files BEGIN SELECT RAISE(ABORT,'snapshot files are immutable'); END;
             CREATE TRIGGER IF NOT EXISTS snapshot_blobs_immutable_update
                 BEFORE UPDATE ON snapshot_blobs BEGIN SELECT RAISE(ABORT,'snapshot blobs are immutable'); END;
             CREATE TRIGGER IF NOT EXISTS snapshot_blobs_immutable_delete
                 BEFORE DELETE ON snapshot_blobs BEGIN SELECT RAISE(ABORT,'snapshot blobs are immutable'); END;"
        )?;
        Ok(Self { connection: Mutex::new(connection) })
    }

    pub fn create_snapshot(&self, directory: impl AsRef<Path>, parent_id: Option<&str>) -> io::Result<SnapshotInfo> {
        let root = canonical_directory(directory.as_ref())?;
        let mut files = Vec::new();
        collect_files(&root, &root, &mut files)?;
        files.sort_by(|left, right| left.path.cmp(&right.path));
        if files.len() > MAX_SNAPSHOT_FILES {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "snapshot exceeds the file-count limit"));
        }
        let total_bytes = files.iter().try_fold(0u64, |total, file| {
            total.checked_add(file.bytes.len() as u64)
                .ok_or_else(|| io::Error::new(io::ErrorKind::InvalidData, "snapshot byte count overflow"))
        })?;
        if total_bytes > MAX_SNAPSHOT_BYTES {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "snapshot exceeds the 1 GiB size limit"));
        }

        let leaves: Vec<([u8; 32], String, u32, u64)> = files.iter()
            .map(|file| (file.digest, file.path.clone(), file.mode, file.bytes.len() as u64))
            .collect();
        let root_hash = merkle_root(&leaves);
        let created_at_ms = SystemTime::now().duration_since(UNIX_EPOCH)
            .map_err(|error| io::Error::new(io::ErrorKind::InvalidData, error))?
            .as_millis()
            .try_into()
            .map_err(|_| io::Error::new(io::ErrorKind::InvalidData, "snapshot timestamp overflow"))?;
        let sequence = SNAPSHOT_SEQUENCE.fetch_add(1, Ordering::Relaxed);
        let id = format!("{}-{created_at_ms:x}-{:x}", hex(&root_hash), sequence);

        let mut connection = self.connection.lock()
            .map_err(|_| io::Error::other("snapshot database lock is poisoned"))?;
        let transaction = connection.transaction_with_behavior(TransactionBehavior::Immediate)
            .map_err(sqlite_to_io)?;
        if let Some(parent) = parent_id {
            let exists: bool = transaction.query_row(
                "SELECT EXISTS(SELECT 1 FROM snapshots WHERE id=?1)", [parent], |row| row.get(0)
            ).map_err(sqlite_to_io)?;
            if !exists {
                return Err(io::Error::new(io::ErrorKind::NotFound, "parent snapshot does not exist"));
            }
        }
        transaction.execute(
            "INSERT INTO snapshots(id,root_sha256,parent_id,created_at_ms,file_count,total_bytes) VALUES(?1,?2,?3,?4,?5,?6)",
            params![id, root_hash.as_slice(), parent_id, created_at_ms, files.len() as u64, total_bytes],
        ).map_err(sqlite_to_io)?;
        for file in &files {
            transaction.execute(
                "INSERT OR IGNORE INTO snapshot_blobs(sha256,data) VALUES(?1,?2)",
                params![file.digest.as_slice(), file.bytes],
            ).map_err(sqlite_to_io)?;
            let stored: Vec<u8> = transaction.query_row(
                "SELECT data FROM snapshot_blobs WHERE sha256=?1", [file.digest.as_slice()], |row| row.get(0)
            ).map_err(sqlite_to_io)?;
            if stored != file.bytes {
                return Err(io::Error::new(io::ErrorKind::InvalidData, "SHA-256 content-address collision detected"));
            }
            transaction.execute(
                "INSERT INTO snapshot_files(snapshot_id,path,blob_sha256,mode,size) VALUES(?1,?2,?3,?4,?5)",
                params![id, file.path, file.digest.as_slice(), file.mode, file.bytes.len() as u64],
            ).map_err(sqlite_to_io)?;
        }
        transaction.commit().map_err(sqlite_to_io)?;
        Ok(SnapshotInfo {
            id,
            root_sha256: hex(&root_hash),
            parent_id: parent_id.map(str::to_owned),
            created_at_ms,
            file_count: files.len() as u64,
            total_bytes,
        })
    }

    pub fn get_snapshot(&self, snapshot_id: &str) -> io::Result<SnapshotInfo> {
        let connection = self.connection.lock()
            .map_err(|_| io::Error::other("snapshot database lock is poisoned"))?;
        let row = connection.query_row(
            "SELECT id,root_sha256,parent_id,created_at_ms,file_count,total_bytes FROM snapshots WHERE id=?1",
            [snapshot_id],
            |row| {
                let hash: Vec<u8> = row.get(1)?;
                Ok((row.get::<_,String>(0)?, hash, row.get::<_,Option<String>>(2)?, row.get::<_,i64>(3)?, row.get::<_,u64>(4)?, row.get::<_,u64>(5)?))
            },
        ).optional().map_err(sqlite_to_io)?
            .ok_or_else(|| io::Error::new(io::ErrorKind::NotFound, "snapshot does not exist"))?;
        let root: [u8; 32] = row.1.try_into()
            .map_err(|_| io::Error::new(io::ErrorKind::InvalidData, "stored Merkle root has an invalid size"))?;
        Ok(SnapshotInfo {
            id: row.0, root_sha256: hex(&root), parent_id: row.2,
            created_at_ms: row.3, file_count: row.4, total_bytes: row.5,
        })
    }

    pub fn restore_snapshot(&self, snapshot_id: &str, destination: impl AsRef<Path>) -> io::Result<SnapshotInfo> {
        let info = self.get_snapshot(snapshot_id)?;
        let records = self.load_records(snapshot_id)?;
        let leaves: Vec<([u8; 32], String, u32, u64)> = records.iter()
            .map(|record| (record.digest, record.path.clone(), record.mode, record.bytes.len() as u64))
            .collect();
        if hex(&merkle_root(&leaves)) != info.root_sha256 {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "snapshot Merkle root verification failed"));
        }
        atomic_restore(&records, destination.as_ref())?;
        Ok(info)
    }

    fn load_records(&self, snapshot_id: &str) -> io::Result<Vec<FileRecord>> {
        let connection = self.connection.lock()
            .map_err(|_| io::Error::other("snapshot database lock is poisoned"))?;
        let mut statement = connection.prepare(
            "SELECT f.path,f.blob_sha256,b.data,f.mode,f.size FROM snapshot_files f
             JOIN snapshot_blobs b ON b.sha256=f.blob_sha256
             WHERE f.snapshot_id=?1 ORDER BY f.path"
        ).map_err(sqlite_to_io)?;
        let rows = statement.query_map([snapshot_id], |row| {
            let digest: Vec<u8> = row.get(1)?;
            Ok((row.get::<_,String>(0)?, digest, row.get::<_,Vec<u8>>(2)?, row.get::<_,u32>(3)?, row.get::<_,u64>(4)?))
        }).map_err(sqlite_to_io)?;
        let mut records = Vec::new();
        for row in rows {
            let (path, digest, bytes, mode, stored_size) = row.map_err(sqlite_to_io)?;
            let digest: [u8; 32] = digest.try_into()
                .map_err(|_| io::Error::new(io::ErrorKind::InvalidData, "stored blob digest has an invalid size"))?;
            if bytes.len() as u64 != stored_size {
                return Err(io::Error::new(io::ErrorKind::InvalidData, "snapshot blob size does not match its immutable file record"));
            }
            if Sha256::digest(&bytes).as_slice() != digest {
                return Err(io::Error::new(io::ErrorKind::InvalidData, "snapshot blob SHA-256 verification failed"));
            }
            validate_relative_path(Path::new(&path))?;
            records.push(FileRecord { path, digest, bytes, mode });
        }
        Ok(records)
    }
}

fn sqlite_to_io(error: rusqlite::Error) -> io::Error {
    io::Error::new(io::ErrorKind::Other, error)
}

fn canonical_directory(path: &Path) -> io::Result<PathBuf> {
    let metadata = fs::symlink_metadata(path)?;
    if metadata.file_type().is_symlink() || !metadata.is_dir() {
        return Err(io::Error::new(io::ErrorKind::InvalidInput, "snapshot root must be a real directory, not a symlink"));
    }
    fs::canonicalize(path)
}

fn collect_files(root: &Path, current: &Path, output: &mut Vec<FileRecord>) -> io::Result<()> {
    for entry in fs::read_dir(current)? {
        let entry = entry?;
        let entry_path = entry.path();
        let metadata = fs::symlink_metadata(&entry_path)?;
        let file_type = metadata.file_type();
        if file_type.is_symlink() {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "snapshot refuses symbolic links"));
        }
        if file_type.is_dir() {
            collect_files(root, &entry_path, output)?;
            continue;
        }
        if !file_type.is_file() {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "snapshot refuses sockets, devices and special files"));
        }
        if metadata.len() > MAX_FILE_BYTES {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "snapshot file exceeds the 64 MiB per-file limit"));
        }
        let relative = entry_path.strip_prefix(root)
            .map_err(|_| io::Error::new(io::ErrorKind::InvalidData, "file escaped the snapshot root"))?;
        validate_relative_path(relative)?;
        let path = relative.to_str()
            .ok_or_else(|| io::Error::new(io::ErrorKind::InvalidData, "snapshot path is not valid UTF-8"))?
            .replace(std::path::MAIN_SEPARATOR, "/");
        let mut file = File::open(&entry_path)?;
        let before = file.metadata()?;
        let mut bytes = Vec::with_capacity(before.len() as usize);
        file.take(MAX_FILE_BYTES + 1).read_to_end(&mut bytes)?;
        let after = fs::metadata(&entry_path)?;
        if before.len() != after.len() || before.modified().ok() != after.modified().ok() || bytes.len() as u64 != after.len() {
            return Err(io::Error::new(io::ErrorKind::WouldBlock, "file changed during snapshot capture; retry after writes stop"));
        }
        let mode = file_mode(&after);
        let digest: [u8; 32] = Sha256::digest(&bytes).into();
        output.push(FileRecord { path, digest, bytes, mode });
        if output.len() > MAX_SNAPSHOT_FILES {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "snapshot exceeds the file-count limit"));
        }
    }
    Ok(())
}

fn validate_relative_path(path: &Path) -> io::Result<()> {
    if path.as_os_str().is_empty() || path.is_absolute() {
        return Err(io::Error::new(io::ErrorKind::InvalidInput, "snapshot path must be relative"));
    }
    for component in path.components() {
        match component {
            Component::Normal(value) if !value.is_empty() => {}
            _ => return Err(io::Error::new(io::ErrorKind::InvalidInput, "snapshot path contains an unsafe component")),
        }
    }
    if path.to_str().is_none() {
        return Err(io::Error::new(io::ErrorKind::InvalidInput, "snapshot path must be UTF-8"));
    }
    Ok(())
}

#[cfg(unix)]
fn file_mode(metadata: &fs::Metadata) -> u32 {
    use std::os::unix::fs::PermissionsExt;
    metadata.permissions().mode() & 0o777
}

#[cfg(not(unix))]
fn file_mode(_metadata: &fs::Metadata) -> u32 {
    0o600
}

fn merkle_root(files: &[([u8; 32], String, u32, u64)]) -> [u8; 32] {
    if files.is_empty() {
        return Sha256::digest(b"UNFOLD-SNAPSHOT-EMPTY-v1").into();
    }
    let mut level: Vec<[u8; 32]> = files.iter().map(|(blob_hash, path, mode, size)| {
        let path_bytes = path.as_bytes();
        let mut hash = Sha256::new();
        hash.update([0x00]);
        hash.update((path_bytes.len() as u64).to_be_bytes());
        hash.update(path_bytes);
        hash.update(mode.to_be_bytes());
        hash.update(size.to_be_bytes());
        hash.update(blob_hash);
        hash.finalize().into()
    }).collect();
    while level.len() > 1 {
        let mut next = Vec::with_capacity((level.len() + 1) / 2);
        for pair in level.chunks(2) {
            let right = pair.get(1).unwrap_or(&pair[0]);
            let mut hash = Sha256::new();
            hash.update([0x01]);
            hash.update(pair[0]);
            hash.update(right);
            next.push(hash.finalize().into());
        }
        level = next;
    }
    level[0]
}

fn hex(bytes: &[u8]) -> String {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    let mut output = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        output.push(DIGITS[(byte >> 4) as usize] as char);
        output.push(DIGITS[(byte & 0x0f) as usize] as char);
    }
    output
}

fn atomic_restore(records: &[FileRecord], destination: &Path) -> io::Result<()> {
    let parent = destination.parent().filter(|path| !path.as_os_str().is_empty()).unwrap_or(Path::new("."));
    fs::create_dir_all(parent)?;
    let parent = fs::canonicalize(parent)?;
    let name = destination.file_name()
        .ok_or_else(|| io::Error::new(io::ErrorKind::InvalidInput, "restore destination has no final path component"))?;
    let target = parent.join(name);
    match fs::symlink_metadata(&target) {
        Ok(metadata) if metadata.file_type().is_symlink() || !metadata.is_dir() => {
            return Err(io::Error::new(io::ErrorKind::InvalidInput, "restore target must be a real directory"));
        }
        Ok(_) => {}
        Err(error) if error.kind() == io::ErrorKind::NotFound => {}
        Err(error) => return Err(error),
    }
    let sequence = SNAPSHOT_SEQUENCE.fetch_add(1, Ordering::Relaxed);
    let staging = parent.join(format!(".unfold-restore-{}-{sequence}", std::process::id()));
    let backup = parent.join(format!(".unfold-backup-{}-{sequence}", std::process::id()));
    fs::create_dir(&staging)?;
    let result = write_staging_tree(records, &staging);
    if let Err(error) = result {
        let _ = fs::remove_dir_all(&staging);
        return Err(error);
    }
    if target.exists() {
        fs::rename(&target, &backup)?;
    }
    if let Err(error) = fs::rename(&staging, &target) {
        if backup.exists() {
            let _ = fs::rename(&backup, &target);
        }
        let _ = fs::remove_dir_all(&staging);
        return Err(error);
    }
    if backup.exists() {
        fs::remove_dir_all(&backup)?;
    }
    sync_directory(&parent)?;
    Ok(())
}

#[cfg(unix)]
fn sync_directory(path: &Path) -> io::Result<()> {
    File::open(path)?.sync_all()
}

#[cfg(windows)]
fn sync_directory(_path: &Path) -> io::Result<()> {
    Ok(())
}

#[cfg(not(any(unix, windows)))]
fn sync_directory(_path: &Path) -> io::Result<()> {
    Ok(())
}

fn write_staging_tree(records: &[FileRecord], staging: &Path) -> io::Result<()> {
    for record in records {
        let relative = Path::new(&record.path);
        validate_relative_path(relative)?;
        let target = staging.join(relative);
        let parent = target.parent().ok_or_else(|| io::Error::new(io::ErrorKind::InvalidData, "snapshot file has no parent"))?;
        fs::create_dir_all(parent)?;
        let mut file = OpenOptions::new().write(true).create_new(true).open(&target)?;
        file.write_all(&record.bytes)?;
        file.sync_all()?;
        set_file_mode(&target, record.mode)?;
    }
    sync_directory(staging)?;
    Ok(())
}

#[cfg(unix)]
fn set_file_mode(path: &Path, mode: u32) -> io::Result<()> {
    use std::os::unix::fs::PermissionsExt;
    fs::set_permissions(path, fs::Permissions::from_mode(mode))
}

#[cfg(not(unix))]
fn set_file_mode(_path: &Path, _mode: u32) -> io::Result<()> {
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{SystemTime, UNIX_EPOCH};

    fn temp_path(label: &str) -> PathBuf {
        let stamp = SystemTime::now().duration_since(UNIX_EPOCH).expect("clock").as_nanos();
        std::env::temp_dir().join(format!("unfold-{label}-{}-{stamp}", std::process::id()))
    }

    #[test]
    fn merkle_root_is_ordered_and_domain_separated() {
        let first: [u8; 32] = Sha256::digest(b"one").into();
        let second: [u8; 32] = Sha256::digest(b"two").into();
        assert_ne!(merkle_root(&[(first, "a".into(), 0o644, 3), (second, "b".into(), 0o600, 3)]),
                   merkle_root(&[(second, "b".into(), 0o600, 3), (first, "a".into(), 0o644, 3)]));
        assert_ne!(merkle_root(&[(first, "a".into(), 0o644, 3)]),
                   merkle_root(&[(first, "a".into(), 0o755, 3)]));
        assert_ne!(merkle_root(&[]), first);
    }

    #[test]
    fn snapshot_restore_is_content_verified_and_append_only() {
        let base = temp_path("snapshot-test");
        let source = base.join("source");
        let target = base.join("target");
        fs::create_dir_all(&source).expect("source dir");
        fs::create_dir_all(&target).expect("target dir");
        fs::write(source.join("main.rs"), b"fn main() { 1 }").expect("write source");
        fs::write(target.join("obsolete.txt"), b"remove me").expect("write target");
        let store = SnapshotStore::open(base.join("history.sqlite3")).expect("open store");
        let snapshot = store.create_snapshot(&source, None).expect("create snapshot");
        fs::write(source.join("main.rs"), b"modified").expect("modify source");
        store.restore_snapshot(&snapshot.id, &target).expect("restore");
        assert_eq!(fs::read(target.join("main.rs")).expect("restored source"), b"fn main() { 1 }");
        assert!(!target.join("obsolete.txt").exists());
        let connection = store.connection.lock().expect("database lock");
        let update = connection.execute("UPDATE snapshots SET total_bytes=0 WHERE id=?1", [&snapshot.id]);
        assert!(update.is_err());
        drop(connection);
        fs::remove_dir_all(base).expect("cleanup");
    }

    #[cfg(unix)]
    #[test]
    fn snapshot_refuses_symbolic_links() {
        use std::os::unix::fs::symlink;
        let base = temp_path("symlink-test");
        fs::create_dir_all(&base).expect("base");
        fs::write(base.join("secret"), b"secret").expect("secret");
        symlink(base.join("secret"), base.join("linked")).expect("symlink");
        let store = SnapshotStore::open(base.join("history.sqlite3")).expect("store");
        assert!(store.create_snapshot(&base, None).is_err());
        fs::remove_dir_all(base).expect("cleanup");
    }
}
