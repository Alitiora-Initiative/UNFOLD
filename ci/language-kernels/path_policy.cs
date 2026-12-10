using System;
using System.Text.RegularExpressions;

internal static class PathPolicy {
    private static readonly Regex Segment = new Regex("^[A-Za-z0-9._-]+$", RegexOptions.CultureInvariant);
    private static readonly Regex Secret = new Regex("^(secret|password|id_rsa)$", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);

    private static bool Accept(string path, out string rule) {
        if (path.Length == 0) { rule = "empty"; return false; }
        if (path.Length > 180) { rule = "longer than 180 characters"; return false; }
        if (path.IndexOf('\0') >= 0) { rule = "NUL byte"; return false; }
        if (path.StartsWith("/") || path.StartsWith("\\") || path.StartsWith("~")) { rule = "absolute or home path"; return false; }
        if (path.IndexOf('\\') >= 0 || path.IndexOf(':') >= 0) { rule = "drive letter, colon, or backslash"; return false; }
        if (path.Contains("//")) { rule = "empty segment"; return false; }
        string[] segments = path.Split('/');
        foreach (string segment in segments) {
            if (segment.Length == 0) { rule = "empty segment"; return false; }
            if (segment == "." || segment == "..") { rule = "dot segment"; return false; }
            if (!Segment.IsMatch(segment)) { rule = "character outside the allowed set"; return false; }
            if (Secret.IsMatch(segment) || segment == ".env" || segment.EndsWith(".env") || segment.EndsWith(".pem") || segment.EndsWith(".key")) {
                rule = "credential-like name";
                return false;
            }
        }
        rule = "relative-posix";
        return true;
    }

    private static int Main(string[] args) {
        if (args.Length != 1) return 2;
        string rule;
        bool accept = Accept(args[0], out rule);
        Console.WriteLine(accept ? "accept " + rule : "reject " + rule);
        return accept ? 0 : 1;
    }
}
