# UNFOLD desktop packages and release verification

## Current package matrix

The manually dispatched or `desktop-v*` tag workflow builds native Tauri
packages on GitHub-hosted operating systems:

| Build host | Package formats |
|---|---|
| Ubuntu 24.04 | `.deb`, AppImage |
| Windows | `.msi`, NSIS installer |
| macOS | `.dmg` |

Each job builds the local FastAPI sidecar, Rust native daemon/sandbox/PTY
binaries and offline xterm.js assets before packaging. The Linux job also
provisions the default root filesystem and executes the real-host sandbox/PTY
smoke test. Windows and macOS jobs run their corresponding host smoke paths.
Those smoke tests are not an independent security certification.

## Release manifest and verification

After Tauri creates the installer files, the workflow runs:

```sh
python scripts/desktop_release_manifest.py \
  --directory desktop/src-tauri/target/release/bundle

python scripts/verify_desktop_release.py \
  --directory desktop/src-tauri/target/release/bundle
```

The first command creates:
- `UNFOLD_DESKTOP_RELEASE.json`: versioned metadata for the UNFOLD product,
  source Git commit/ref, build OS/architecture/Python version and every
  installer file's path, size and SHA-256 digest.
- `SHA256SUMS.txt`: checksums for every installer and the release manifest.

The second command independently validates the manifest schema, source
commit, installer inventory, path safety, file sizes, file digests and exact
checksum coverage. It rejects missing or extra installer files, modified
packages, malformed metadata and symlinks. It does not execute an installer.

A user who downloads an extracted artifact folder can run the verifier with
Python 3.11 or later:

```sh
python scripts/verify_desktop_release.py --directory path/to/bundle
```

The verifier returns a non-zero exit code if an artifact or manifest differs
from the checksum contract.

## Current trust limitations

The present workflow uploads **unsigned** packages. The manifest records
`signature: null` and `signed: false`. SHA-256 detects accidental corruption
and post-build changes when the expected checksums are trusted; it does not
prove the publisher's identity when an attacker can replace both an installer
and its checksum files.

Before a public stable release, UNFOLD still needs:
- Windows Authenticode signing and timestamp validation;
- macOS Developer ID signing, hardened runtime and notarization/stapling;
- Linux package/repository signing and authenticated publication;
- signed release provenance/attestations, SBOMs and dependency/licence reports;
- clean-machine install, upgrade, rollback and uninstall tests;
- a signed, rollback-capable update channel and key-rotation/revocation policy.

No release should be called signed, notarized or production-certified until
those steps are performed and verified on the published artifacts.
