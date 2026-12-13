# UNFOLD desktop packages and release verification

## Current package matrix

The manually dispatched or `desktop-v*` tag workflow builds native Tauri
packages on GitHub-hosted operating systems. A successful `desktop-v*` tag
build then creates a **draft GitHub prerelease** only after all three platform
jobs have uploaded their unsigned bundles and the publisher job has downloaded
and re-verified each manifest/checksum set. A manual branch dispatch builds
CI artifacts but does not create a GitHub Release. Release tags must match the
Tauri product version exactly (for example, `desktop-v0.8.0` for version
`0.8.0`).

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

## Draft prerelease downloads

After the three OS bundles pass their local checks and are downloaded again by
the publisher job, the workflow creates three uniquely named ZIPs:

- `UNFOLD-linux-desktop-vX.Y.Z.zip`
- `UNFOLD-windows-desktop-vX.Y.Z.zip`
- `UNFOLD-macos-desktop-vX.Y.Z.zip`

Each archive keeps its platform directory at the root, including the installer,
`UNFOLD_DESKTOP_RELEASE.json` and `SHA256SUMS.txt`. After extracting one ZIP,
run the verifier against that extracted platform folder, for example:

```sh
python scripts/verify_desktop_release.py --directory extracted/linux
```

The workflow creates the GitHub prerelease as a **draft**. A maintainer must
review the build and explicitly publish it; branch/manual builds do not publish
a Release. The ZIP packaging step re-verifies each platform folder and checks
that every manifest version matches the release tag before it creates any ZIP.

## Current trust limitations

The workflow uploads **unsigned** packages and, on matching release
tags, assembles them into a **draft** GitHub prerelease for human review. The
draft is not a signed public release. The manifest records `signature: null`
and `signed: false`. SHA-256 detects accidental corruption and post-build
changes when the expected checksums are trusted; it does not prove the
publisher's identity when an attacker can replace both an installer and its
checksum files.

Before a public stable release, UNFOLD still needs:
- Windows Authenticode signing and timestamp validation;
- macOS Developer ID signing, hardened runtime and notarization/stapling;
- Linux package/repository signing and authenticated publication;
- signed release provenance/attestations, SBOMs and dependency/licence reports;
- clean-machine install, upgrade, rollback and uninstall tests;
- a signed, rollback-capable update channel and key-rotation/revocation policy.

No release should be called signed, notarized or production-certified until
those steps are performed and verified on the published artifacts.
