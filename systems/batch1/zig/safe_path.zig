const std = @import("std");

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


pub fn closeFile(fd: c_int) void {
    _ = close(fd);
}

pub fn openExistingWithin(
    allocator: std.mem.Allocator,
    root_path: []const u8,
    candidate: []const u8,
) !c_int {
    if (candidate.len == 0 or candidate[0] == '/'
        or std.mem.indexOfScalar(u8, candidate, 0) != null
        or std.mem.indexOfScalar(u8, candidate, '\\\\') != null)
    {
        return error.InvalidPath;
    }
    const root = try std.fs.cwd().realpathAlloc(allocator, root_path);
    defer allocator.free(root);
    const root_z = try allocator.dupeZ(u8, root);
    defer allocator.free(root_z);
    var current_fd = open(root_z, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
    if (current_fd < 0) return error.InvalidRoot;
    var iterator = std.mem.splitScalar(u8, candidate, '/');
    var components: std.ArrayList([]const u8) = .empty;
    defer components.deinit(allocator);
    while (iterator.next()) |component| {
        if (component.len == 0 or std.mem.eql(u8, component, ".")) continue;
        if (std.mem.eql(u8, component, "..")) {
            _ = close(current_fd);
            return error.PathTraversal;
        }
        if (component.len > 255) {
            _ = close(current_fd);
            return error.PathComponentTooLong;
        }
        try components.append(allocator, component);
    }
    if (components.items.len == 0) {
        _ = close(current_fd);
        return error.InvalidPath;
    }
    for (components.items, 0..) |component, index| {
        const component_z = allocator.dupeZ(u8, component) catch |err| {
            _ = close(current_fd);
            return err;
        };
        defer allocator.free(component_z);
        const is_final = index + 1 == components.items.len;
        const flags = if (is_final)
            O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW
        else
            O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW;
        const next_fd = openat(current_fd, component_z, flags);
        if (next_fd < 0) {
            _ = close(current_fd);
            return error.PathComponentRejected;
        }
        _ = close(current_fd);
        current_fd = next_fd;
    }
    return current_fd;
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
