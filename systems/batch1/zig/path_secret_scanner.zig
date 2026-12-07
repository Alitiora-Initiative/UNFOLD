const std = @import("std");

const SecretPattern = struct {
    prefix: []const u8,
    label: []const u8,
    minimum: usize,
    uppercase_only: bool,
};

pub const Finding = struct {
    label: []const u8,
    start: usize,
    end: usize,
};

const patterns = [_]SecretPattern{
    .{ .prefix = "hf_", .label = "huggingface-token", .minimum = 20, .uppercase_only = false },
    .{ .prefix = "sk-", .label = "openai-secret", .minimum = 20, .uppercase_only = false },
    .{ .prefix = "AKIA", .label = "aws-access-key", .minimum = 16, .uppercase_only = true },
    .{ .prefix = "ghp_", .label = "github-token", .minimum = 20, .uppercase_only = false },
    .{ .prefix = "gho_", .label = "github-token", .minimum = 20, .uppercase_only = false },
    .{ .prefix = "ghs_", .label = "github-token", .minimum = 20, .uppercase_only = false },
    .{ .prefix = "ghr_", .label = "github-token", .minimum = 20, .uppercase_only = false },
    .{ .prefix = "github_pat_", .label = "github-fine-grained-token", .minimum = 20, .uppercase_only = false },
};

const pem_markers = [_][]const u8{
    "-----BEGIN PRIVATE KEY-----",
    "-----BEGIN RSA PRIVATE KEY-----",
    "-----BEGIN EC PRIVATE KEY-----",
    "-----BEGIN OPENSSH PRIVATE KEY-----",
};

extern "c" fn open(path: [*:0]const u8, flags: c_int, ...) c_int;
extern "c" fn openat(directory: c_int, path: [*:0]const u8, flags: c_int, ...) c_int;
extern "c" fn close(fd: c_int) c_int;
extern "c" fn __errno_location() *c_int;

const O_RDONLY: c_int = 0;
const O_NONBLOCK: c_int = 0x800;
const O_DIRECTORY: c_int = 0x10000;
const O_NOFOLLOW: c_int = 0x20000;
const O_CLOEXEC: c_int = 0x80000;
const ENOENT: c_int = 2;

fn validTokenByte(byte: u8, uppercase_only: bool) bool {
    if (byte >= '0' and byte <= '9') return true;
    if (byte >= 'A' and byte <= 'Z') return true;
    if (!uppercase_only and byte >= 'a' and byte <= 'z') return true;
    if (!uppercase_only and (byte == '_' or byte == '-')) return true;
    return false;
}

pub fn scanSecrets(allocator: std.mem.Allocator, input: []const u8) ![]Finding {
    var findings: std.ArrayList(Finding) = .empty;
    errdefer findings.deinit(allocator);
    var index: usize = 0;
    while (index < input.len) {
        var matched = false;
        for (pem_markers) |marker| {
            if (std.mem.startsWith(u8, input[index..], marker)) {
                try findings.append(allocator, .{
                    .label = "pem-private-key",
                    .start = index,
                    .end = index + marker.len,
                });
                index += marker.len;
                matched = true;
                break;
            }
        }
        if (matched) continue;

        for (patterns) |pattern| {
            if (!std.mem.startsWith(u8, input[index..], pattern.prefix)) continue;
            const suffix_start = index + pattern.prefix.len;
            var end = suffix_start;
            while (end < input.len and validTokenByte(input[end], pattern.uppercase_only)) : (end += 1) {}
            if (end - suffix_start >= pattern.minimum) {
                try findings.append(allocator, .{
                    .label = pattern.label,
                    .start = index,
                    .end = end,
                });
                index = end;
                matched = true;
                break;
            }
        }
        if (!matched) index += 1;
    }
    return findings.toOwnedSlice(allocator);
}

fn verifyNoSymlinkTraversal(
    allocator: std.mem.Allocator,
    root: []const u8,
    components: []const []const u8,
) !void {
    const root_z = try allocator.dupeZ(u8, root);
    defer allocator.free(root_z);
    var current_fd = open(root_z, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
    if (current_fd < 0) return error.InvalidRoot;

    for (components, 0..) |component, index| {
        const component_z = try allocator.dupeZ(u8, component);
        defer allocator.free(component_z);
        const final_component = index + 1 == components.len;
        const flags = if (final_component)
            O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW
        else
            O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW;
        const next_fd = openat(current_fd, component_z, flags);
        if (next_fd < 0) {
            const error_number = __errno_location().*;
            _ = close(current_fd);
            if (error_number == ENOENT) return;
            return error.PathComponentRejected;
        }
        _ = close(current_fd);
        current_fd = next_fd;
        if (final_component) {
            _ = close(current_fd);
            return;
        }
    }
    _ = close(current_fd);
}

pub fn canonicalizeWithin(
    allocator: std.mem.Allocator,
    root_path: []const u8,
    candidate: []const u8,
) ![]u8 {
    if (candidate.len == 0 or candidate[0] == '/'
        or std.mem.indexOfScalar(u8, candidate, 0) != null
        or std.mem.indexOfScalar(u8, candidate, '\\') != null)
    {
        return error.InvalidPath;
    }
    var components: std.ArrayList([]const u8) = .empty;
    defer components.deinit(allocator);
    var iterator = std.mem.splitScalar(u8, candidate, '/');
    while (iterator.next()) |component| {
        if (component.len == 0 or std.mem.eql(u8, component, ".")) continue;
        if (std.mem.eql(u8, component, "..")) return error.PathTraversal;
        if (component.len > 255) return error.PathComponentTooLong;
        try components.append(allocator, component);
    }
    if (components.items.len == 0) return error.InvalidPath;

    const root = try std.fs.cwd().realpathAlloc(allocator, root_path);
    defer allocator.free(root);
    try verifyNoSymlinkTraversal(allocator, root, components.items);
    const relative = try std.mem.join(allocator, "/", components.items);
    defer allocator.free(relative);
    return std.fs.path.join(allocator, &.{ root, relative });
}

fn runSelfTest(allocator: std.mem.Allocator) !void {
    const sample = "credential hf_ABCDEFGHIJKLMNOPQRSTUV and AKIAABCDEFGHIJKLMNOP";
    const findings = try scanSecrets(allocator, sample);
    defer allocator.free(findings);
    if (findings.len != 2) return error.SecretScannerKnownAnswerFailed;
    if (!std.mem.eql(u8, findings[0].label, "huggingface-token")) return error.SecretScannerKnownAnswerFailed;
    if (!std.mem.eql(u8, findings[1].label, "aws-access-key")) return error.SecretScannerKnownAnswerFailed;
    std.debug.print("Zig path/secret scanner known-answer checks passed\n", .{});
}

pub fn main() !void {
    const allocator = std.heap.page_allocator;
    const args = try std.process.argsAlloc(allocator);
    defer std.process.argsFree(allocator, args);
    if (args.len == 2 and std.mem.eql(u8, args[1], "--self-test")) {
        try runSelfTest(allocator);
        return;
    }
    if (args.len != 4 or !std.mem.eql(u8, args[1], "--scan")) {
        std.debug.print("usage: path-secret-scanner --scan ROOT RELATIVE_PATH\n", .{});
        std.process.exit(64);
    }
    const absolute = canonicalizeWithin(allocator, args[2], args[3]) catch |err| {
        std.debug.print("path rejected: {s}\n", .{@errorName(err)});
        std.process.exit(2);
    };
    defer allocator.free(absolute);
    var file = std.fs.openFileAbsolute(absolute, .{}) catch |err| {
        std.debug.print("file could not be opened: {s}\n", .{@errorName(err)});
        std.process.exit(2);
    };
    defer file.close();
    const contents = try file.readToEndAlloc(allocator, 1_048_576);
    defer allocator.free(contents);
    const findings = try scanSecrets(allocator, contents);
    defer allocator.free(findings);
    if (findings.len != 0) {
        for (findings) |finding| {
            std.debug.print("credential detected: {s} bytes={d}..{d}\n", .{
                finding.label, finding.start, finding.end,
            });
        }
        std.process.exit(3);
    }
    std.debug.print("source passed credential scan; bytes={d}\n", .{contents.len});
}

test "secret state machine detects provider credentials without printing values" {
    const allocator = std.testing.allocator;
    const findings = try scanSecrets(allocator,
        "hf_ABCDEFGHIJKLMNOPQRSTUV sk-12345678901234567890 AKIAABCDEFGHIJKLMNOP");
    defer allocator.free(findings);
    try std.testing.expectEqual(@as(usize, 3), findings.len);
    try std.testing.expectEqualStrings("huggingface-token", findings[0].label);
    try std.testing.expectEqualStrings("openai-secret", findings[1].label);
    try std.testing.expectEqualStrings("aws-access-key", findings[2].label);
}

test "private key armor is identified" {
    const allocator = std.testing.allocator;
    const findings = try scanSecrets(allocator, "-----BEGIN PRIVATE KEY-----\nredacted");
    defer allocator.free(findings);
    try std.testing.expectEqual(@as(usize, 1), findings.len);
    try std.testing.expectEqualStrings("pem-private-key", findings[0].label);
}

test "path traversal and absolute paths are rejected" {
    const allocator = std.testing.allocator;
    try std.testing.expectError(error.PathTraversal,
        canonicalizeWithin(allocator, "/tmp", "../etc/shadow"));
    try std.testing.expectError(error.InvalidPath,
        canonicalizeWithin(allocator, "/tmp", "/etc/shadow"));
}

test "path canonicalization removes dot and repeated separators" {
    const allocator = std.testing.allocator;
    const resolved = try canonicalizeWithin(allocator, "/tmp", "./workspace//artifact.bin");
    defer allocator.free(resolved);
    try std.testing.expect(std.mem.endsWith(u8, resolved, "/workspace/artifact.bin"));
}
