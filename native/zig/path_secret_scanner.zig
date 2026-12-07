const std = @import("std");
const Allocator = std.mem.Allocator;

const markers = [_][]const u8{
    "hf_", "sk-", "AKIA",
    "-----BEGIN PRIVATE KEY-----",
    "-----BEGIN RSA PRIVATE KEY-----",
    "-----BEGIN EC PRIVATE KEY-----",
    "-----BEGIN OPENSSH PRIVATE KEY-----",
    "-----BEGIN ENCRYPTED PRIVATE KEY-----",
};
const max_file_bytes = 64 * 1024 * 1024;

fn withinRoot(root: []const u8, candidate: []const u8) bool {
    if (std.mem.eql(u8, root, "/")) return std.mem.startsWith(u8, candidate, "/");
    if (std.mem.eql(u8, root, candidate)) return true;
    return std.mem.startsWith(u8, candidate, root) and
        candidate.len > root.len and candidate[root.len] == '/';
}

fn normalizeRelative(allocator: Allocator, input: []const u8) ![]u8 {
    if (input.len == 0 or input[0] == '/' or input[0] == '\\' or
        std.mem.indexOfScalar(u8, input, 0) != null or std.fs.path.isAbsolute(input) or
        input.len > 4096 or (input.len >= 2 and input[1] == ':')) {
        return error.InvalidRelativePath;
    }
    const output = try allocator.dupe(u8, input);
    errdefer allocator.free(output);
    for (output) |*byte| {
        if (byte.* == '\\') byte.* = '/';
    }
    var start: usize = 0;
    var index: usize = 0;
    while (index <= output.len) : (index += 1) {
        if (index == output.len or output[index] == '/') {
            const component = output[start..index];
            if (component.len == 0 or std.mem.eql(u8, component, ".")) return error.NonCanonicalPath;
            if (std.mem.eql(u8, component, "..")) return error.PathTraversal;
            start = index + 1;
        } else if (output[index] == ':') {
            return error.InvalidRelativePath;
        }
    }
    return output;
}

fn tokenByte(byte: u8, kind: usize) bool {
    return switch (kind) {
        0, 1 => std.ascii.isAlphanumeric(byte) or byte == '_' or byte == '-',
        2 => std.ascii.isUpper(byte) or std.ascii.isDigit(byte),
        else => false,
    };
}

fn tokenLength(data: []const u8, start: usize, kind: usize) usize {
    var end = start;
    while (end < data.len and tokenByte(data[end], kind)) : (end += 1) {}
    return end - start;
}

fn scanCredentials(data: []const u8, findings: *usize) void {
    var failure: [markers.len][64]usize = undefined;
    for (markers, 0..) |pattern, pattern_index| {
        var prefix: usize = 0;
        failure[pattern_index][0] = 0;
        var cursor: usize = 1;
        while (cursor < pattern.len) : (cursor += 1) {
            while (prefix > 0 and pattern[cursor] != pattern[prefix]) {
                prefix = failure[pattern_index][prefix - 1];
            }
            if (pattern[cursor] == pattern[prefix]) prefix += 1;
            failure[pattern_index][cursor] = prefix;
        }
    }
    var states = [_]usize{0} ** markers.len;
    for (data, 0..) |byte, offset| {
        for (markers, 0..) |pattern, pattern_index| {
            var state = states[pattern_index];
            while (state > 0 and byte != pattern[state]) {
                state = failure[pattern_index][state - 1];
            }
            if (byte == pattern[state]) state += 1;
            if (state == pattern.len) {
                const start = offset + 1;
                if (pattern_index >= 3) {
                    findings.* += 1;
                    std.debug.print("PEM private-key header at byte {d}\n", .{offset + 1 - pattern.len});
                } else {
                    const length = tokenLength(data, start, pattern_index);
                    const minimum: usize = if (pattern_index == 2) 16 else 20;
                    if (length >= minimum) {
                        findings.* += 1;
                        const label = if (pattern_index == 0) "Hugging Face token"
                            else if (pattern_index == 1) "OpenAI token" else "AWS access key ID";
                        std.debug.print("{s} candidate at byte {d}\n", .{label, offset + 1 - pattern.len});
                    }
                }
                state = failure[pattern_index][state - 1];
            }
            states[pattern_index] = state;
        }
    }
}

fn openConfinedFile(root_dir: std.fs.Dir, relative: []const u8) !std.fs.File {
    var components = std.mem.splitScalar(u8, relative, '/');
    var component = components.next() orelse return error.InvalidRelativePath;
    var parent_fd = root_dir.fd;
    var owned_parent: ?std.posix.fd_t = null;
    errdefer if (owned_parent) |fd| std.posix.close(fd);

    while (true) {
        if (components.next()) |next_component| {
            const next_fd = try std.posix.openat(parent_fd, component, .{
                .ACCMODE = .RDONLY, .CLOEXEC = true, .DIRECTORY = true, .NOFOLLOW = true,
            }, 0);
            if (owned_parent) |previous_fd| std.posix.close(previous_fd);
            owned_parent = next_fd;
            parent_fd = next_fd;
            component = next_component;
        } else {
            const file_fd = try std.posix.openat(parent_fd, component, .{
                .ACCMODE = .RDONLY, .CLOEXEC = true, .NOFOLLOW = true, .NONBLOCK = true,
            }, 0);
            if (owned_parent) |previous_fd| std.posix.close(previous_fd);
            return .{ .handle = file_fd };
        }
    }
}

fn scanPath(allocator: Allocator, root: []const u8, relative: []const u8) !void {
    const normalized = try normalizeRelative(allocator, relative);
    const root_dir = try std.fs.openDirAbsolute(root, .{ .no_follow = true });
    defer root_dir.close();
    const file = try openConfinedFile(root_dir, normalized);
    defer file.close();
    const file_stat = try file.stat();
    if (file_stat.kind != .file) return error.NotRegularFile;
    const contents = try file.readToEndAlloc(allocator, max_file_bytes);
    var findings: usize = 0;
    scanCredentials(contents, &findings);
    if (findings == 0) {
        std.debug.print("clean: {s}\n", .{relative});
    } else {
        std.debug.print("blocked: {d} credential candidate(s) in {s}\n", .{findings, relative});
        return error.CredentialsDetected;
    }
}

pub fn main() !void {
    var arena = std.heap.ArenaAllocator.init(std.heap.page_allocator);
    defer arena.deinit();
    const allocator = arena.allocator();
    const args = try std.process.argsAlloc(allocator);
    if (args.len != 3) {
        std.debug.print("usage: path-secret-scanner ROOT RELATIVE_FILE\n", .{});
        return error.InvalidArguments;
    }
    const root = try std.fs.cwd().realpathAlloc(allocator, args[1]);
    try scanPath(allocator, root, args[2]);
}

test "path confinement respects component boundaries" {
    try std.testing.expect(withinRoot("/srv/work", "/srv/work/project/file.rs"));
    try std.testing.expect(!withinRoot("/srv/work", "/srv/work-escape/file.rs"));
}

test "lexical parent traversal is rejected" {
    const allocator = std.testing.allocator;
    try std.testing.expectError(error.PathTraversal, normalizeRelative(allocator, "project/../secrets.env"));
}

test "empty and dot path components are rejected" {
    const allocator = std.testing.allocator;
    try std.testing.expectError(error.NonCanonicalPath, normalizeRelative(allocator, "project//source.rs"));
    try std.testing.expectError(error.NonCanonicalPath, normalizeRelative(allocator, "project/source.rs/"));
    try std.testing.expectError(error.NonCanonicalPath, normalizeRelative(allocator, "project/./source.rs"));
}

test "credential DFA detects key prefixes and private key headers" {
    const sample = "hf_ABCDEFGHIJKLMNOPQRSTUVWXYZ1234 sk-proj-abcdefghijklmnopqrstuvwxyz AKIAABCDEFGHIJKLMNOP -----BEGIN PRIVATE KEY----- -----BEGIN ENCRYPTED PRIVATE KEY-----";
    var findings: usize = 0;
    scanCredentials(sample, &findings);
    try std.testing.expectEqual(@as(usize, 5), findings);
}
