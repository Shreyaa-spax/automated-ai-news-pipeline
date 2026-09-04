import json
import re
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Optional, Tuple
from pydantic import BaseModel, Field, field_validator, model_validator, ValidationError

from utils.url_utils import is_valid_url, classify_url_type

ALLOWED_CATEGORIES = {
    "tech_media", "business_media", "company_newsroom", "research_org",
    "industry_news", "model_release", "product_launch", "research",
    "funding", "acquisition", "partnership", "regulation", "investment",
    "company_announcement"
}

GENERIC_NAV_TITLES = {
    "home", "news", "blog", "articles", "about us", "contact us",
    "search", "tag", "category", "index", "privacy", "terms",
    "help", "support", "faq", "sitemap", "google deepmind", "facebook (ai at meta)",
    "databricks", "microsoft", "pricing", "products"
}

class NewsModel(BaseModel):
    id: str = Field(..., description="Unique MD5 hash article ID")
    slug: str = Field(..., description="URL-safe slug")
    title: str = Field(..., description="Article title")
    dek: str = Field(..., description="Short subtitle or summary dek")
    aiSummary: str = Field(..., description="Factual AI summary")
    articleUrl: str = Field(..., description="Valid HTTP/HTTPS article URL")
    publisherId: Optional[str] = Field(default="", description="Publisher CUID or empty string")
    category: str = Field(..., description="Project controlled category")
    filterTags: List[str] = Field(..., description="Array of filter tag strings")
    topics: List[str] = Field(..., description="Array of topic strings")
    publishedAt: datetime = Field(..., description="Timezone-aware UTC publication datetime")
    upvotes: int = Field(default=0, ge=0)
    downvotes: int = Field(default=0, ge=0)
    createdAt: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updatedAt: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    # Optional metadata audit fields
    source_name: Optional[str] = None
    publisher_name: Optional[str] = None
    relevance_score: Optional[float] = None
    importance_score: Optional[float] = None
    source_quality_score: Optional[float] = None
    final_score: Optional[float] = None
    freshness_tier: Optional[str] = None
    selection_reason: Optional[str] = None

    @field_validator("id")
    @classmethod
    def validate_id(cls, v: str) -> str:
        if not v or not isinstance(v, str) or len(v.strip()) < 5:
            raise ValueError("id must be a non-empty string")
        return v.strip()

    @field_validator("slug")
    @classmethod
    def validate_slug(cls, v: str) -> str:
        if not v or not isinstance(v, str) or not re.match(r"^[a-z0-9-]+$", v.strip()):
            raise ValueError(f"slug must be a non-empty URL-safe string: '{v}'")
        return v.strip()

    @field_validator("title")
    @classmethod
    def validate_title(cls, v: str) -> str:
        clean = str(v or "").strip()
        if not clean or len(clean) < 10:
            raise ValueError(f"title too short ({len(clean)} chars)")
        if clean.lower() in GENERIC_NAV_TITLES:
            raise ValueError(f"title is generic navigation page name: '{clean}'")
        return clean

    @field_validator("dek")
    @classmethod
    def validate_dek(cls, v: str) -> str:
        clean = str(v or "").strip()
        if not clean or len(clean) < 15:
            raise ValueError(f"dek too short ({len(clean)} chars)")
        return clean

    @field_validator("aiSummary")
    @classmethod
    def validate_ai_summary(cls, v: str) -> str:
        clean = str(v or "").strip()
        if not clean or len(clean) < 20:
            raise ValueError(f"aiSummary too short or fallback ({len(clean)} chars)")
        return clean

    @field_validator("articleUrl")
    @classmethod
    def validate_article_url(cls, v: str) -> str:
        clean = str(v or "").strip()
        if not clean or not is_valid_url(clean):
            raise ValueError(f"articleUrl must be a valid HTTP/HTTPS URL: '{clean}'")
        url_type, is_art = classify_url_type(clean)
        if not is_art:
            raise ValueError(f"articleUrl is not an article (classified as '{url_type}'): '{clean}'")
        return clean

    @field_validator("category")
    @classmethod
    def validate_category(cls, v: str) -> str:
        clean = str(v or "").strip().lower()
        if clean not in ALLOWED_CATEGORIES:
            raise ValueError(f"category '{clean}' not in controlled set: {ALLOWED_CATEGORIES}")
        return clean

    @field_validator("filterTags", "topics", mode="before")
    @classmethod
    def validate_list_of_strings(cls, v: Any, info) -> List[str]:
        field_name = info.field_name
        if isinstance(v, str):
            if v.strip().startswith("[") and v.strip().endswith("]"):
                raise ValueError(f"{field_name} must be a real list of strings, not stringified JSON: '{v}'")
            raise ValueError(f"{field_name} must be a list of strings, got single string: '{v}'")
        if not isinstance(v, list):
            raise ValueError(f"{field_name} must be a list of strings, got {type(v).__name__}")
        for item in v:
            if not isinstance(item, str):
                raise ValueError(f"All elements in {field_name} must be strings, got {type(item).__name__}")
        return [str(item).strip() for item in v if str(item).strip()]

    @field_validator("publishedAt", "createdAt", "updatedAt", mode="before")
    @classmethod
    def validate_datetime(cls, v: Any) -> datetime:
        if isinstance(v, datetime):
            if v.tzinfo is None:
                return v.replace(tzinfo=timezone.utc)
            return v.astimezone(timezone.utc)
        if isinstance(v, str):
            clean_str = v.strip()
            for fmt in ["%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d %H:%M:%S"]:
                try:
                    dt = datetime.strptime(clean_str, fmt)
                    if dt.tzinfo is None:
                        return dt.replace(tzinfo=timezone.utc)
                    return dt.astimezone(timezone.utc)
                except Exception:
                    pass
            try:
                dt = datetime.fromisoformat(clean_str.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    return dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(timezone.utc)
            except Exception:
                pass
        raise ValueError(f"Invalid timezone-aware datetime format: '{v}'")

    @model_validator(mode="after")
    def validate_business_rules(self) -> "NewsModel":
        # 1. publishedAt must NOT be in the future
        now_utc = datetime.now(timezone.utc)
        if self.publishedAt > now_utc + timedelta(minutes=5):
            raise ValueError(f"publishedAt cannot be in the future ({self.publishedAt.isoformat()} > {now_utc.isoformat()})")

        # 2. aiSummary MUST NOT equal dek
        if self.aiSummary.strip().lower() == self.dek.strip().lower():
            raise ValueError("aiSummary must not be identical to dek")

        return self


def validate_news_record(record: Dict[str, Any], check_publisher_db: bool = False) -> Tuple[bool, Optional[NewsModel], List[Dict[str, Any]]]:
    """Validates a single candidate story record against Pydantic schema and business rules."""
    errors: List[Dict[str, Any]] = []
    rec_id = str(record.get("id") or "UNKNOWN")
    url = str(record.get("articleUrl") or "UNKNOWN")

    # Step 6: Publisher ID Validation
    pid = str(record.get("publisherId") or "").strip()
    publisher_valid = True
    if check_publisher_db and not pid:
        publisher_valid = False
        errors.append({
            "field": "publisherId",
            "value": pid,
            "error_type": "missing_publisher_id",
            "message": "publisherId is required for production database insertion",
            "record_id": rec_id,
            "article_url": url
        })

    try:
        validated_model = NewsModel(**record)
        if check_publisher_db and not publisher_valid:
            return False, validated_model, errors
        return True, validated_model, []
    except ValidationError as ve:
        for err in ve.errors():
            loc = ".".join(str(l) for l in err.get("loc", []))
            msg = err.get("msg", "Validation error")
            etype = err.get("type", "value_error")
            errors.append({
                "field": loc,
                "value": str(record.get(loc) if loc in record else "N/A"),
                "error_type": etype,
                "message": msg,
                "record_id": rec_id,
                "article_url": url
            })
        return False, None, errors
    except Exception as e:
        errors.append({
            "field": "unknown",
            "value": "N/A",
            "error_type": "exception",
            "message": str(e),
            "record_id": rec_id,
            "article_url": url
        })
        return False, None, errors


def validate_news_batch(records: List[Dict[str, Any]], check_publisher_db: bool = False) -> Dict[str, Any]:
    """Validates a batch of final news records, returning valid items and structured rejection logs."""
    valid_models: List[NewsModel] = []
    valid_records: List[Dict[str, Any]] = []
    rejected_records: List[Dict[str, Any]] = []

    for rec in records:
        is_valid, model, errs = validate_news_record(rec, check_publisher_db=check_publisher_db)
        if is_valid and model:
            valid_models.append(model)
            # Dump back to dict preserving ISO strings
            d = model.model_dump()
            d["publishedAt"] = model.publishedAt.strftime("%Y-%m-%dT%H:%M:%SZ")
            d["createdAt"] = model.createdAt.strftime("%Y-%m-%dT%H:%M:%SZ")
            d["updatedAt"] = model.updatedAt.strftime("%Y-%m-%dT%H:%M:%SZ")
            # Preserve audit fields
            for extra in ["source_name", "publisher_name", "relevance_score", "importance_score", "source_quality_score", "final_score", "freshness_tier", "selection_reason"]:
                if extra in rec:
                    d[extra] = rec[extra]
            valid_records.append(d)
        else:
            rejected_records.append({
                "id": rec.get("id"),
                "title": rec.get("title"),
                "articleUrl": rec.get("articleUrl"),
                "failed_fields": [e["field"] for e in errs],
                "validation_errors": errs
            })

    return {
        "total_final_candidates": len(records),
        "pydantic_valid_count": len(valid_records),
        "pydantic_invalid_count": len(rejected_records),
        "valid_records": valid_records,
        "valid_models": valid_models,
        "rejected_records": rejected_records
    }
