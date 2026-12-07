const std = @import("std");
const path = @import("../safe_path.zig");
const scanner = @import("../path_secret_scanner.zig");

extern "c" fn read(fd: c_int, buffer: [*]u8, count: usize) isize;
extern "c" fn __errno_location() *c_int;

const EINTR: c_int = 4;
const MAX_SOURCE_BYTES: usize = 1_048_576;

fn scanSourceFile(allocator: std.mem.Allocator, root: []const u8, relative: []const u8) !void {
    const fd = try path.openExistingWithin(allocator, root, relative);
    defer path.closeFile(fd);
    var contents: std.ArrayList(u8) = .empty;
    defer contents.deinit(allocator);
    var buffer: [8192]u8 = undefined;
    while (true) {
        const count = read(fd, buffer[0..].ptr, buffer.len);
        if (count == 0) break;
        if (count < 0) {
            if (__errno_location().* == EINTR) continue;
            return error.SourceReadFailed;
        }
        const amount: usize = @intCast(count);
        if (contents.items.len > MAX_SOURCE_BYTES -| amount) return error.SourceTooLarge;
        try contents.appendSlice(allocator, buffer[0..amount]);
    }
    const findings = try scanner.scanSecrets(allocator, contents.items);
    defer allocator.free(findings);
    if (findings.len != 0) {
        for (findings) |finding| {
            std.debug.print("credential detected: {s} bytes={d}..{d}\\n", .{
                finding.label, finding.start, finding.end,
            });
        }
        return error.CredentialDetected;
    }
    std.debug.print("source passed credential scan; bytes={d}\\n", .{contents.items.len});
}

fn runSelfTest(allocator: std.mem.Allocator) !void {
    const sample = "credential hf_ABCDEFGHIJKLMNOPQRSTUV and AKIAABCDEFGHIJKLMNOP";
    const findings = try scanner.scanSecrets(allocator, sample);
    defer allocator.free(findings);
    if (findings.len != 2) return error.SecretScannerKnownAnswerFailed;
    if (!std.mem.eql(u8, findings[0].label, "huggingface-token")) return error.SecretScannerKnownAnswerFailed;
    if (!std.mem.eql(u8, findings[1].label, "aws-access-key")) return error.SecretScannerKnownAnswerFailed;
    std.debug.print("Zig path/secret scanner known-answer checks passed\\n", .{});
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
        std.debug.print("usage: path-secret-scanner --scan ROOT RELATIVE_PATH\\n", .{});
        std.process.exit(64);
    }
    scanSourceFile(allocator, args[2], args[3]) catch |err| {
        std.debug.print("scan rejected: {s}\\n", .{@errorName(err)});
        std.process.exit(if (err == error.CredentialDetected) 3 else 2);
    };
}

test "Zig root test invokes the credential scanner" {
    const allocator = std.testing.allocator;
    const findings = try scanner.scanSecrets(allocator, "hf_ABCDEFGHIJKLMNOPQRSTUV");
    defer allocator.free(findings);
    try std.testing.expectEqual(@as(usize, 1), findings.len);
}

test "Zig root test rejects path traversal before any open" {
    const allocator = std.testing.allocator;
    try std.testing.expectError(error.PathTraversal,
        path.openExistingWithin(allocator, "/tmp", "../etc/passwd"));
}
