#!/usr/bin/env bash
set -euo pipefail

ROOTFS_BASE="${UNFOLD_ROOTFS_DIR:-/var/lib/unfold-core/rootfs}"
if [[ "$ROOTFS_BASE" != /* || "$ROOTFS_BASE" == "/" ]]; then
    printf '%s\n' "UNFOLD_ROOTFS_DIR must be an absolute non-root directory." >&2
    exit 64
fi
if [[ "$EUID" -ne 0 ]]; then
    printf '%s\n' "Run this provisioning script as root so extracted root filesystems keep trusted ownership." >&2
    exit 77
fi
if ! command -v docker >/dev/null 2>&1; then
    printf '%s\n' "Docker CLI is required to export the reviewed Build & Verify images." >&2
    exit 69
fi

mkdir -p "$ROOTFS_BASE"
if [[ -L "$ROOTFS_BASE" || ! -d "$ROOTFS_BASE" ]]; then
    printf '%s\n' "Root filesystem destination must be a real directory, not a symlink." >&2
    exit 64
fi
ROOTFS_BASE="$(realpath -e "$ROOTFS_BASE")"

cleanup_container=""
cleanup_stage=""
cleanup_archive=""
cleanup() {
    status=$?
    trap - EXIT INT TERM
    if [[ -n "$cleanup_container" ]]; then
        docker rm -f "$cleanup_container" >/dev/null 2>&1 || true
    fi
    if [[ -n "$cleanup_archive" ]]; then
        rm -f -- "$cleanup_archive"
    fi
    if [[ -n "$cleanup_stage" && -d "$cleanup_stage" ]]; then
        rm -rf -- "$cleanup_stage"
    fi
    exit "$status"
}
trap cleanup EXIT INT TERM

provision_profile() {
    profile="$1"
    dockerfile="$2"
    image="$3"
    executable="$4"

    printf 'Building trusted runner image for %s...\n' "$profile"
    docker build --pull --file "$dockerfile" --tag "$image" .

    cleanup_container="unfold-rootfs-export-${profile}-$$"
    cleanup_stage="$(mktemp -d "$ROOTFS_BASE/.${profile}.stage.XXXXXX")"
    cleanup_archive="$ROOTFS_BASE/.${profile}.export.$$.tar"

    docker create --name "$cleanup_container" "$image" >/dev/null
    docker export "$cleanup_container" --output "$cleanup_archive"
    docker rm "$cleanup_container" >/dev/null
    cleanup_container=""

    tar --extract --file "$cleanup_archive" --directory "$cleanup_stage" --numeric-owner
    rm -f -- "$cleanup_archive"
    cleanup_archive=""

    # mktemp creates the stage with mode 0700. The sandbox drops to a dedicated
    # UID before exec, so the rootfs mount point itself must be traversable.
    chmod 0755 "$cleanup_stage"

    for directory in workspace tmp build-tmp sandbox-tmp .oldroot dev; do
        install -d -m 0755 "$cleanup_stage/$directory"
    done
    if [[ -L "$cleanup_stage/dev/pts" || ( -e "$cleanup_stage/dev/pts" && ! -d "$cleanup_stage/dev/pts" ) ]]; then
        printf 'Rootfs /dev/pts must be a real directory.\n' >&2
        return 1
    fi
    install -d -m 0755 "$cleanup_stage/dev/pts"
    for device in null zero random urandom; do
        device_path="$cleanup_stage/dev/$device"
        if [[ -L "$device_path" ]]; then
            printf 'Rootfs device placeholder /dev/%s must not be a symlink.\n' "$device" >&2
            return 1
        fi
        if [[ ! -e "$device_path" ]]; then
            : > "$device_path"
        fi
    done
    tty_path="$cleanup_stage/dev/tty"
    if [[ -e "$tty_path" || -L "$tty_path" ]]; then
        if [[ ! -c "$tty_path" || "$(stat -c '%t:%T' "$tty_path")" != "5:0" ]]; then
            rm -f -- "$tty_path"
        fi
    fi
    if [[ ! -c "$tty_path" ]]; then
        mknod -m 0666 "$tty_path" c 5 0
    fi
    ptmx_path="$cleanup_stage/dev/ptmx"
    if [[ -e "$ptmx_path" || -L "$ptmx_path" ]]; then
        if [[ -d "$ptmx_path" && ! -L "$ptmx_path" ]]; then
            printf 'Rootfs /dev/ptmx must not be a directory.\n' >&2
            return 1
        fi
        rm -f -- "$ptmx_path"
    fi
    ln -s "pts/ptmx" "$ptmx_path"

    if [[ ! -f "$cleanup_stage/opt/unfold-runner.py" ]]; then
        printf 'Runner entrypoint is missing from %s image.\n' "$profile" >&2
        return 1
    fi
    if [[ ! -x "$cleanup_stage$executable" ]]; then
        printf 'Required interpreter %s is missing from %s image.\n' "$executable" "$profile" >&2
        return 1
    fi

    target="$ROOTFS_BASE/$profile"
    previous="$ROOTFS_BASE/.${profile}.previous.$$"
    if [[ -e "$target" ]]; then
        if [[ -L "$target" || ! -d "$target" ]]; then
            printf 'Existing rootfs target %s is not a real directory.\n' "$target" >&2
            return 1
        fi
        mv -- "$target" "$previous"
    fi
    if ! mv -- "$cleanup_stage" "$target"; then
        if [[ -d "$previous" ]]; then
            mv -- "$previous" "$target"
        fi
        return 1
    fi
    cleanup_stage=""
    if [[ -d "$previous" ]]; then
        rm -rf -- "$previous"
    fi

    printf 'Installed %s rootfs at %s\n' "$profile" "$target"
    printf 'UNFOLD_SANDBOX_ROOTFS_%s=%s\n' "$(printf '%s' "$profile" | tr '[:lower:]' '[:upper:]')" "$target"
}

requested_profiles=("$@")
if [[ "${#requested_profiles[@]}" -eq 0 ]]; then
    requested_profiles=(default native go dotnet rust typescript solidity)
fi

for profile in "${requested_profiles[@]}"; do
    case "$profile" in
        default) provision_profile default Dockerfile.build-runner unfold-build-runner:1 /usr/local/bin/python ;;
        native) provision_profile native Dockerfile.build-runner-native unfold-build-runner-native:1 /usr/bin/python3 ;;
        go) provision_profile go Dockerfile.build-runner-go unfold-build-runner-go:1 /usr/bin/python3 ;;
        dotnet) provision_profile dotnet Dockerfile.build-runner-dotnet unfold-build-runner-dotnet:1 /usr/bin/python3 ;;
        rust) provision_profile rust Dockerfile.build-runner-rust unfold-build-runner-rust:1 /usr/bin/python3 ;;
        typescript) provision_profile typescript Dockerfile.build-runner-typescript unfold-build-runner-typescript:1 /usr/bin/python3 ;;
        solidity) provision_profile solidity Dockerfile.build-runner-solidity unfold-build-runner-solidity:1 /usr/bin/python3 ;;
        *) printf 'Unsupported runner profile: %s\n' "$profile" >&2; exit 64 ;;
    esac
done

printf '%s\n' "Rootfs provisioning complete. Configure the printed UNFOLD_SANDBOX_ROOTFS_* variables on unfold-core-daemon."
