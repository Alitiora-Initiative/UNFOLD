"""Validated code-project output. Generated files are downloadable, never executed."""
from pathlib import PurePosixPath
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


ALLOWED_SUFFIXES = {
    ".py", ".js", ".jsx", ".ts", ".tsx", ".html", ".css", ".json",
    ".md", ".toml", ".yaml", ".yml", ".sql", ".txt", ".sh",
    ".gitignore", ".example",
}
BLOCKED_PARTS = {".git", "node_modules", "__pycache__", ".venv", "venv"}


class ProjectFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, max_length=180)
    content: str = Field(max_length=50000)

    @field_validator("path")
    @classmethod
    def validate_path(cls, value: str) -> str:
        if "\\" in value or value.startswith("/") or "\x00" in value:
            raise ValueError("File paths must be relative POSIX paths.")
        path = PurePosixPath(value)
        if any(part in {"", ".", ".."} for part in path.parts):
            raise ValueError("File path contains an unsafe segment.")
        if any(part in BLOCKED_PARTS for part in path.parts):
            raise ValueError("Generated project cannot include dependency or environment folders.")
        if any(part.startswith(".env") and part != ".env.example" for part in path.parts):
            raise ValueError("Generated project cannot contain environment secret files.")
        if path.suffix.lower() not in ALLOWED_SUFFIXES and path.name not in {"Dockerfile", ".gitignore"}:
            raise ValueError("Unsupported generated file type.")
        if path.suffix.lower() in {".pem", ".key", ".p12"}:
            raise ValueError("Generated project cannot contain private-key files.")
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
        if sum(len(file.content.encode("utf-8")) for file in self.files) > 220000:
            raise ValueError("Generated project exceeds the 220 KB source limit.")
        return self


class CodeProjectRequest(BaseModel):
    prompt: str = Field(min_length=8, max_length=5000)
    stack: str = Field(default="Vanilla HTML, CSS and JavaScript", max_length=100)
