"""Pydantic v2 models that mirror the pipeline's existing on-disk record schemas.

The models are intentionally lenient where real data is genuinely optional or
nullable, and strict only where a contract must hold (for example, JOB records
must never carry ``content.title``). They are additive: the record factories in
``records.py`` keep emitting plain dictionaries, and nothing validates on import.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

__all__ = [
    "SourceModel",
    "StartupContent",
    "ProductContent",
    "PaperContent",
    "NewsContent",
    "JobContent",
    "StartupRecord",
    "ProductRecord",
    "PaperRecord",
    "NewsRecord",
    "JobRecord",
    "RECORD_MODELS",
    "validate_record",
    "ValidationError",
]


class SourceModel(BaseModel):
    model_config = ConfigDict(extra="allow")

    name: str | None = None
    url: str | None = None


class StartupContent(BaseModel):
    model_config = ConfigDict(extra="allow")

    entityName: str | None = None
    data: dict[str, Any] | None = None


class ProductContent(BaseModel):
    model_config = ConfigDict(extra="allow")

    productName: str | None = None
    startupName: str | None = None
    pricingModel: str | None = None


class PaperContent(BaseModel):
    model_config = ConfigDict(extra="allow")

    title: str | None = None
    authors: list[str] | None = None
    paper_url: str | None = None
    github_url: str | None = None
    github_stars: int | None = None
    published_date: str | None = None
    summary: str | None = None


class NewsContent(BaseModel):
    model_config = ConfigDict(extra="allow")

    title: str | None = None
    text: str | None = None
    published_date: str | None = None


class JobContent(BaseModel):
    # The JOB contract is fixed: exactly these four fields, and never a title.
    model_config = ConfigDict(extra="forbid")

    company: str
    date: str
    is_remote: bool
    role_family: str


class _RecordEnvelope(BaseModel):
    model_config = ConfigDict(extra="allow")

    schemaVersion: str = "1.0"
    recordType: str
    source: SourceModel | None = None
    content: dict[str, Any]
    collectedAt: str | None = None


class StartupRecord(_RecordEnvelope):
    recordType: Literal["STARTUP"]
    content: StartupContent


class ProductRecord(_RecordEnvelope):
    recordType: Literal["PRODUCT"]
    content: ProductContent


class PaperRecord(_RecordEnvelope):
    recordType: Literal["RESEARCH_PAPER"]
    content: PaperContent


class NewsRecord(_RecordEnvelope):
    recordType: Literal["NEWS"]
    content: NewsContent


class JobRecord(_RecordEnvelope):
    recordType: Literal["JOB"]
    content: JobContent


RECORD_MODELS: dict[str, type[_RecordEnvelope]] = {
    "STARTUP": StartupRecord,
    "PRODUCT": ProductRecord,
    "RESEARCH_PAPER": PaperRecord,
    "NEWS": NewsRecord,
    "JOB": JobRecord,
}


def validate_record(record: dict[str, Any]) -> dict[str, Any]:
    """Validate a single record against its type-specific model.

    Returns the normalized dictionary (extras preserved). Raises
    ``pydantic.ValidationError`` for invalid records and ``ValueError`` when the
    record type itself is unknown or missing.
    """
    record_type = record.get("recordType") if isinstance(record, dict) else None
    model = RECORD_MODELS.get(record_type)
    if model is None:
        raise ValueError(f"Unknown or missing recordType: {record_type!r}")
    return model.model_validate(record).model_dump()
