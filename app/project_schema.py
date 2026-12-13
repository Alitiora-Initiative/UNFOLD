"""Validated source project output. Paths and contents are checked before ZIP export."""
import re
import unicodedata
from pathlib import PurePosixPath

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


ALLOWED_SUFFIXES = {
    ".py", ".js", ".jsx", ".ts", ".tsx", ".html", ".css", ".json",
    ".md", ".toml", ".yaml", ".yml", ".sql", ".txt", ".sh",
    ".gitignore", ".example", ".c", ".h", ".hpp", ".hh", ".hxx",
    ".cpp", ".cc", ".cxx", ".cmake", ".cs", ".csproj", ".sln",
    ".slnx", ".props", ".targets", ".mk", ".go", ".mod", ".sum", ".rs", ".sol",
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
            or any(char in '<>:"|?*' for char in value)
            or unicodedata.normalize("NFC", value) != value
        ):
            raise ValueError("File paths must be relative, normalized, cross-platform safe POSIX paths.")
        raw_parts = value.split("/")
        if any(part in {"", ".", ".."} for part in raw_parts):
            raise ValueError("File path contains an unsafe segment.")
        path = PurePosixPath(value)
        if path.is_absolute() or any(part in BLOCKED_PARTS for part in path.parts):
            raise ValueError("Generated project cannot include system or dependency folders.")
        if any(part.endswith((" ", ".")) for part in path.parts):
            raise ValueError("Project path segments cannot end with a dot or space.")
        if any(part.lower().startswith(".env") and part.lower() != ".env.example" for part in path.parts):
            raise ValueError("Generated project cannot contain environment secret files.")
        reserved_names = WINDOWS_RESERVED | {"CONIN$", "CONOUT$", "CLOCK$"}
        if any(part.split(".")[0].upper() in reserved_names for part in path.parts):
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
        portable_paths = [unicodedata.normalize("NFC", path).casefold() for path in paths]
        if len(portable_paths) != len(set(portable_paths)):
            raise ValueError("Generated file paths must not collide on case-insensitive filesystems.")
        portable_path_set = set(portable_paths)
        for portable_path in portable_paths:
            parts = portable_path.split("/")
            if any("/".join(parts[:index]) in portable_path_set for index in range(1, len(parts))):
                raise ValueError("A project file path cannot also be a directory prefix of another file.")
        total_bytes = sum(len(file.content.encode("utf-8")) for file in self.files)
        if total_bytes > 220000:
            raise ValueError("Generated project exceeds the 220 KB source limit.")
        return self


class CodeProjectRequest(BaseModel):
    prompt: str = Field(min_length=8, max_length=5000)
    stack: str = Field(default="Vanilla HTML, CSS and JavaScript", max_length=100)


class CodeProjectRefineRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=1500)
