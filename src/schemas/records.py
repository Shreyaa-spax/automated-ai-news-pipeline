from datetime import datetime, timezone


def _utc_now_z():
    """Timezone-aware UTC timestamp preserved in the existing ``...Z`` form."""
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def startup_record(
    source_name,
    source_url,
    name,
    employee_count=None
):
    return {
        "schemaVersion": "1.0",
        "recordType": "STARTUP",
        "source": {
            "name": source_name,
            "url": source_url
        },
        "content": {
            "entityName": name,
            "data": {
                "employeeCount": employee_count
            }
        },
        "collectedAt": _utc_now_z()
    }


def product_record(
    source_name,
    source_url,
    startup_name,
    pricing_model,
    product_name=None
):
    return {
        "schemaVersion": "1.0",
        "recordType": "PRODUCT",
        "source": {
            "name": source_name,
            "url": source_url
        },
        "content": {
            "productName": product_name,
            "startupName": startup_name,
            "pricingModel": pricing_model
        },
        "collectedAt": _utc_now_z()
    }


def paper_record(
    title,
    authors,
    paper_url,
    github_url=None,
    github_stars=None,
    published_date=None,
    summary=None,
    source_name=None,
    source_url=None
):
    record = {
        "schemaVersion": "1.0",
        "recordType": "RESEARCH_PAPER"
    }

    # Only attach a source when one is genuinely supplied; never fabricate it.
    if source_name is not None or source_url is not None:
        record["source"] = {
            "name": source_name,
            "url": source_url
        }

    record["content"] = {
        "title": title,
        "authors": authors,
        "paper_url": paper_url,
        "github_url": github_url,
        "github_stars": github_stars,
        "published_date": published_date,
        "summary": summary
    }
    record["collectedAt"] = _utc_now_z()

    return record


def job_record(
    company,
    date,
    is_remote,
    role_family,
    source_name=None,
    source_url=None
):
    record = {
        "schemaVersion": "1.0",
        "recordType": "JOB"
    }

    # Only attach a source when one is genuinely supplied; never fabricate it.
    if source_name is not None or source_url is not None:
        record["source"] = {
            "name": source_name,
            "url": source_url
        }

    record["content"] = {
        "company": company,
        "date": date,
        "is_remote": is_remote,
        "role_family": role_family
    }
    record["collectedAt"] = _utc_now_z()

    return record
