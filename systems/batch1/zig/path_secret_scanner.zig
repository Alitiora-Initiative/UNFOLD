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
