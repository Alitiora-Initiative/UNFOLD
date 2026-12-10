"""Validated source project output. Paths and contents are checked before ZIP export."""
import re
from pathlib import PurePosixPath

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


# Accepted source-file formats for materialization and immutable versioning.
# This is not a promise that Build & Verify has a compiler for each extension.
# The isolated runner independently rejects every language without a reviewed analyzer.
ALLOWED_SUFFIXES = {
    # Existing structured workspace and common systems formats.
    ".py", ".js", ".jsx", ".ts", ".tsx", ".html", ".css", ".json",
    ".md", ".toml", ".yaml", ".yml", ".sql", ".txt", ".sh",
    ".gitignore", ".example", ".c", ".h", ".hpp", ".hh", ".hxx",
    ".cpp", ".cc", ".cxx", ".cmake", ".cs", ".csproj", ".sln",
    ".slnx", ".props", ".targets", ".mk", ".go", ".mod", ".sum", ".rs", ".sol",
    # Systems, native, safety-critical and low-level languages.
    ".zig", ".asm", ".s", ".adb", ".ads", ".d", ".nim", ".odin",
    ".v", ".carbon", ".mojo", ".c3", ".ha", ".fth", ".forth", ".4th",
    ".f", ".for", ".f90", ".f95", ".f03", ".f08", ".pas", ".pp",
    ".dpr", ".dpk", ".dproj", ".dfm", ".obn", ".ob",
    # Distributed, functional, JVM and server-side languages.
    ".erl", ".hrl", ".ex", ".exs", ".gleam", ".pony", ".cr",
    ".scala", ".sc", ".java", ".kt", ".kts", ".clj", ".cljs",
    ".cljc", ".edn", ".bal", ".occ", ".chpl", ".x10", ".b",
    ".fs", ".fsi", ".fsx", ".vb", ".vbproj", ".groovy", ".gradle",
    ".rb", ".ceylon", ".fan", ".gs", ".gst", ".swift", ".m",
    ".mm", ".vala", ".hx", ".dart",
    # Proof, logic, schema and language-tooling sources.
    ".hs", ".lhs", ".ml", ".mli", ".sml", ".sig", ".re", ".rei",
    ".res", ".resi", ".elm", ".purs", ".idr", ".agda", ".lean",
    ".rkt", ".scm", ".ss", ".lisp", ".lsp", ".cl", ".el", ".pl",
    ".int", ".dl",
    # Numerical, analytics, telemetry and statistical languages.
    ".jl", ".r", ".mlx", ".wl", ".wls", ".sas", ".sps", ".stan",
    ".ijs", ".apl", ".dyalog", ".q",
    # Operations, scripting, database, graph, contract and hardware languages.
    ".zsh", ".ps1", ".psm1", ".psd1", ".pm", ".raku", ".rakumod",
    ".p6", ".php", ".lua", ".luau", ".tcl", ".awk", ".sed",
    ".pgsql", ".psql", ".tsql", ".pls", ".pkb", ".pks", ".plsql",
    ".cypher", ".cql", ".rq", ".sparql", ".vy", ".sv", ".vh", ".svh",
}
BLOCKED_PARTS = {
    ".git", "node_modules", "__pycache__", ".venv", "venv",
    ".idea", ".vscode", ".ssh", ".aws", ".cargo",
}
WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {
    f"{prefix}{number}" for prefix in ("COM", "LPT") for number in range(1, 10)
}
SECRET_PATTERNS = (
    re.compile(r"\bhf_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
)


class ProjectFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, max_length=180)
    content: str = Field(max_length=50000)

    @field_validator("path")
    @classmethod
    def validate_path(cls, value: str) -> str:
        if (
            "\\" in value
            or value.startswith("/")
            or "\x00" in value
            or any(re.match(r"^[A-Za-z]:", part) for part in value.split("/"))
            or any(ord(char) < 32 for char in value)
        ):
            raise ValueError("File paths must be relative, safe POSIX paths.")
        raw_parts = value.split("/")
        if any(part in {"", ".", ".."} for part in raw_parts):
            raise ValueError("File path contains an unsafe segment.")
        path = PurePosixPath(value)
        if path.is_absolute() or any(part in BLOCKED_PARTS for part in path.parts):
            raise ValueError("Generated project cannot include system or dependency folders.")
        if any(part.lower().startswith(".env") and part.lower() != ".env.example" for part in path.parts):
            raise ValueError("Generated project cannot contain environment secret files.")
        if any(part.split(".")[0].upper() in WINDOWS_RESERVED for part in path.parts):
            raise ValueError("Generated project contains a reserved file name.")
        if path.suffix.lower() not in ALLOWED_SUFFIXES and path.name not in {"Dockerfile", ".gitignore", "Makefile", "makefile", "GNUmakefile", "Cargo.lock"}:
            raise ValueError("Unsupported generated file type.")
        if path.suffix.lower() in {".pem", ".key", ".p12", ".pfx"}:
            raise ValueError("Generated project cannot contain private-key files.")
        return value

    @field_validator("content")
    @classmethod
    def reject_obvious_credentials(cls, value: str) -> str:
        if any(pattern.search(value) for pattern in SECRET_PATTERNS):
            raise ValueError("Generated source appears to contain a credential. Use environment variables instead.")
        return value


class CodeProjectDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    summary: str = Field(min_length=1, max_length=300)
    stack: str = Field(default="Web application", max_length=80)
    files: list[ProjectFile] = Field(min_length=1, max_length=24)

    @model_validator(mode="after")
    def validate_files(self) -> "CodeProjectDocument":
        paths = [file.path for file in self.files]
        if len(paths) != len(set(paths)):
            raise ValueError("Generated file paths must be unique.")
        total_bytes = sum(len(file.content.encode("utf-8")) for file in self.files)
        if total_bytes > 220000:
            raise ValueError("Generated project exceeds the 220 KB source limit.")
        return self


class CodeProjectRequest(BaseModel):
    prompt: str = Field(min_length=8, max_length=5000)
    stack: str = Field(default="Vanilla HTML, CSS and JavaScript", max_length=100)


class CodeProjectRefineRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=1500)
