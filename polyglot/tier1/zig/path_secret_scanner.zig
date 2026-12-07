const std = @import("std");

const allocator = std.heap.page_allocator;
const max_file_bytes: usize = 16 * 1024 * 1024;
const o_read_only: c_int = 0;
const o_cloexec: c_int = 0x80000;

extern "c" fn realpath(path: [*:0]const u8, resolved: ?[*:0]u8) ?[*:0]u8;
extern "c" fn free(pointer: ?*anyopaque) void;
extern "c" fn open(path: [*:0]const u8, flags: c_int, ...) c_int;
extern "c" fn read(fd: c_int, buffer: [*]u8, count: usize) isize;
extern "c" fn close(fd: c_int) c_int;

pub const Finding = struct {
    offset: usize,
    kind: []const u8,
};

const TokenPattern = struct {
    prefix: []const u8,
    label: []const u8,
    minimum_suffix: usize,
    maximum_suffix: usize,
};

const token_patterns = [_]TokenPattern{
    .{ .prefix = "hf_", .label = "Hugging Face token", .minimum_suffix = 20, .maximum_suffix = 256 },
    .{ .prefix = "sk-", .label = "OpenAI-style secret", .minimum_suffix = 20, .maximum_suffix = 256 },
    .{ .prefix = "ghp_", .label = "GitHub personal token", .minimum_suffix = 20, .maximum_suffix = 256 },
    .{ .prefix = "gho_", .label = "GitHub OAuth token", .minimum_suffix = 20, .maximum_suffix = 256 },
    .{ .prefix = "ghu_", .label = "GitHub user token", .minimum_suffix = 20, .maximum_suffix = 256 },
    .{ .prefix = "ghs_", .label = "GitHub server token", .minimum_suffix = 20, .maximum_suffix = 256 },
    .{ .prefix = "ghr_", .label = "GitHub refresh token", .minimum_suffix = 20, .maximum_suffix = 256 },
};

const pem_headers = [_][]const u8{
    "-----BEGIN PRIVATE KEY-----",
    "-----BEGIN RSA PRIVATE KEY-----",
    "-----BEGIN EC PRIVATE KEY-----",
    "-----BEGIN OPENSSH PRIVATE KEY-----",
};

fn hasPrefixAt(input: []const u8, offset: usize, prefix: []const u8) bool {
    if (offset > input.len or prefix.len > input.len - offset) return false;
    return std.mem.eql(u8, input[offset .. offset + prefix.len], prefix);
}

fn tokenByte(value: u8) bool {
    return std.ascii.isAlphanumeric(value) or value == '_' or value == '-';
}

/* Bounded deterministic byte-state scanner. It does not copy or print secrets. */
pub fn findSecret(input: []const u8) ?Finding {
    for (0..input.len) |offset| {
        for (token_patterns) |pattern| {
            if (!hasPrefixAt(input, offset, pattern.prefix)) continue;
            const suffix_start = offset + pattern.prefix.len;
            var end = suffix_start;
            while (end < input.len and end - suffix_start < pattern.maximum_suffix and tokenByte(input[end])) : (end += 1) {}
            const suffix_length = end - suffix_start;
            if (suffix_length >= pattern.minimum_suffix and
                (end == input.len or !tokenByte(input[end]))) {
                return .{ .offset = offset, .kind = pattern.label };
            }
        }
        if (hasPrefixAt(input, offset, "AKIA") and offset + 20 <= input.len) {
            var valid = true;
            for (input[offset + 4 .. offset + 20]) |value| {
                if (!(std.ascii.isDigit(value) or (value >= 'A' and value <= 'Z'))) {
                    valid = false;
                    break;
                }
            }
            if (valid and (offset + 20 == input.len or !tokenByte(input[offset + 20]))) {
                return .{ .offset = offset, .kind = "AWS access-key identifier" };
            }
        }
        for (pem_headers) |header| {
            if (hasPrefixAt(input, offset, header)) {
                return .{ .offset = offset, .kind = "PEM private-key header" };
            }
        }
    }
    return null;
}

/* Rejects traversal lexically before consulting filesystem resolution. */
pub fn validateRelativePath(path: []const u8) !void {
    if (path.len == 0 or path[0] == '/' or
        std.mem.indexOfScalar(u8, path, 0) != null or
        std.mem.indexOfScalar(u8, path, '\\') != null) {
        return error.InvalidPath;
    }
    var segments = std.mem.splitScalar(u8, path, '/');
    while (segments.next()) |segment| {
        if (segment.len == 0 or std.mem.eql(u8, segment, "..")) return error.InvalidPath;
    }
}

/* Existing paths are canonicalized by libc realpath, then confined to root. */
pub fn canonicalizeExisting(root: []const u8, relative: []const u8) ![]u8 {
    try validateRelativePath(relative);
    const root_z = try allocator.dupeZ(u8, root);
    defer allocator.free(root_z);
    const root_ptr = realpath(root_z.ptr, null) orelse return error.RootNotFound;
    defer free(root_ptr);
    const canonical_root = std.mem.span(root_ptr);

    const joined = try std.fmt.allocPrint(allocator, "{s}/{s}", .{ canonical_root, relative });
    defer allocator.free(joined);
    const joined_z = try allocator.dupeZ(u8, joined);
    defer allocator.free(joined_z);
    const target_ptr = realpath(joined_z.ptr, null) orelse return error.TargetNotFound;
    defer free(target_ptr);
    const canonical_target = std.mem.span(target_ptr);

    const inside = if (std.mem.eql(u8, canonical_root, "/"))
        std.mem.startsWith(u8, canonical_target, "/")
    else
        canonical_target.len > canonical_root.len and
            std.mem.startsWith(u8, canonical_target, canonical_root) and
            canonical_target[canonical_root.len] == '/';
    if (!inside) return error.PathEscapesRoot;
    return allocator.dupe(u8, canonical_target);
}

fn readBounded(path: []const u8) ![]u8 {
    const path_z = try allocator.dupeZ(u8, path);
    defer allocator.free(path_z);
    const fd = open(path_z.ptr, o_read_only | o_cloexec);
    if (fd < 0) return error.OpenFailed;
    defer _ = close(fd);
    const contents = try allocator.alloc(u8, max_file_bytes + 1);
    errdefer allocator.free(contents);
    var used: usize = 0;
    while (used <= max_file_bytes) {
        const count = read(fd, contents.ptr + used, max_file_bytes + 1 - used);
        if (count < 0) return error.ReadFailed;
        if (count == 0) break;
        used += @intCast(count);
        if (used > max_file_bytes) return error.FileTooLarge;
    }
    return allocator.realloc(contents, used);
}

pub fn main() !void {
    var args = try std.process.argsAlloc(allocator);
    defer std.process.argsFree(allocator, args);
    if (args.len != 3) {
        std.debug.print("usage: path_secret_scanner ROOT RELATIVE_FILE\n", .{});
        std.process.exit(64);
    }
    const canonical = canonicalizeExisting(args[1], args[2]) catch |err| {
        std.debug.print("REJECT: path validation failed ({s})\n", .{@errorName(err)});
        std.process.exit(2);
    };
    defer allocator.free(canonical);
    const bytes = try readBounded(canonical);
    defer allocator.free(bytes);
    if (findSecret(bytes)) |finding| {
        std.debug.print("REJECT: {s} detected at byte offset {d}\n", .{ finding.kind, finding.offset });
        std.process.exit(2);
    }
    std.debug.print("PASS: {s} is inside the trusted root and contains no detected credential pattern\n", .{args[2]});
}

test "path traversal and platform separators are rejected" {
    try std.testing.expectError(error.InvalidPath, validateRelativePath("../secrets.env"));
    try std.testing.expectError(error.InvalidPath, validateRelativePath("src/../../outside"));
    try std.testing.expectError(error.InvalidPath, validateRelativePath("C:\\Windows\\system.ini"));
    try validateRelativePath("src/auth/token_validator.zig");
}

test "credential DFA recognizes configured token families without printing their values" {
    const hf = "hf_AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA";
    const gh = "ghp_BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB";
    const aws = "AKIA1234567890ABCDEF";
    try std.testing.expect(findSecret(hf) != null);
    try std.testing.expect(findSecret(gh) != null);
    try std.testing.expect(findSecret(aws) != null);
    try std.testing.expect(findSecret("-----BEGIN PRIVATE KEY-----") != null);
    try std.testing.expect(findSecret("hf_short") == null);
}
