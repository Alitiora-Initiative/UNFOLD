"""Strict, declarative schema for generated mini-apps."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


BlockKind = Literal[
    "heading",
    "paragraph",
    "metric",
    "list",
    "checklist",
    "table",
    "callout",
    "input",
]


class AppBlock(BaseModel):
    """One allow-listed visual block."""

    model_config = ConfigDict(extra="forbid")

    kind: BlockKind
    title: str | None = Field(default=None, max_length=120)
    text: str | None = Field(default=None, max_length=1600)
    label: str | None = Field(default=None, max_length=100)
    value: str | int | float | None = None
    detail: str | None = Field(default=None, max_length=240)
    items: list[str] = Field(default_factory=list, max_length=16)
    columns: list[str] = Field(default_factory=list, max_length=8)
    rows: list[list[str]] = Field(default_factory=list, max_length=20)
    placeholder: str | None = Field(default=None, max_length=160)

    @model_validator(mode="after")
    def validate_block_shape(self) -> "AppBlock":
        if self.kind in {"heading", "paragraph", "callout"} and not (self.text or self.title):
            raise ValueError(f"{self.kind} block needs text or title")
        if self.kind == "metric" and not self.label:
            raise ValueError("metric block needs a label")
        if self.kind in {"list", "checklist"} and not self.items:
            raise ValueError(f"{self.kind} block needs at least one item")
        if self.kind == "table":
            if not self.columns:
                raise ValueError("table block needs columns")
            if any(len(row) != len(self.columns) for row in self.rows):
                raise ValueError("each table row must match the column count")
        if self.kind == "input" and not self.label:
            raise ValueError("input block needs a label")
        return self


SourceType = Literal["txt", "md", "csv", "json", "pdf", "docx", "xlsx", "image"]


class SourceSegment(BaseModel):
    """A bounded locator into the exact source bytes used for materialization."""

    model_config = ConfigDict(extra="forbid")

    locator: str = Field(min_length=1, max_length=180)
    start: int = Field(ge=0, le=12_000)
    end: int = Field(ge=0, le=12_000)

    @field_validator("locator")
    @classmethod
    def validate_locator(cls, value: str) -> str:
        if any(ord(char) < 32 for char in value):
            raise ValueError("Source locators cannot contain control characters.")
        return value

    @model_validator(mode="after")
    def validate_range(self) -> "SourceSegment":
        if self.end < self.start:
            raise ValueError("Source locator end cannot precede its start.")
        return self


class SourceProvenance(BaseModel):
    """Server-derived, immutable identity and location evidence for one upload."""

    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=180)
    source_type: SourceType
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    byte_length: int = Field(default=0, ge=0, le=5 * 1024 * 1024)
    extracted_characters: int = Field(default=0, ge=0, le=12_000)
    truncated: bool = False
    segments: list[SourceSegment] = Field(default_factory=list, max_length=128)

    @field_validator("filename")
    @classmethod
    def validate_filename(cls, value: str) -> str:
        if "/" in value or "\\" in value or any(ord(char) < 32 for char in value):
            raise ValueError("Source provenance must store a filename, not a path.")
        return value

    @model_validator(mode="after")
    def validate_segments(self) -> "SourceProvenance":
        if any(segment.end > self.extracted_characters for segment in self.segments):
            raise ValueError("Source locator range exceeds the extracted text length.")
        return self


class AppDocument(BaseModel):
    """An application description understood by the safe renderer."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=80)
    summary: str = Field(min_length=1, max_length=240)
    category: str = Field(default="Custom tool", max_length=48)
    blocks: list[AppBlock] = Field(min_length=1, max_length=24)
    source_provenance: SourceProvenance | None = None

    @field_validator("source_provenance", mode="before")
    @classmethod
    def normalize_legacy_empty_provenance(cls, value):
        # Earlier versions stored {} for a workspace that had no uploaded source.
        return None if value == {} else value


class RefineRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=1200)
