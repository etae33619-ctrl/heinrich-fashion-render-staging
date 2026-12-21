import csv
import io
import re
import secrets
import string
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.catalog.access import CatalogPrincipal, require_permission
from app.catalog.models import (
    Product, ProductVariant, StockAdjustment, StockBalance,
)
from app.checkout.models import PromoRule
from app.community.models import Banner, MerchandisingSlot, NewsletterConsent, Review
from app.community.models import ProductRequest
from app.catalog.models import CacheInvalidationEvent
from app.operations.models import (
    AuditRecord, BackupStatus, Expense, ExportJob, FinancialActivity, PurchaseCost,
    PublishedContent, SettingVersion,
)
from app.community.models import BusinessEvent

FINANCIAL_REPORTS = {"financial_activity", "purchase_costs", "expenses"}
REPORT_CATEGORIES = {
    "financial_activity", "purchase_costs", "expenses", "inventory", "stock_adjustments",
    "products", "reviews", "marketing", "newsletter_consents",
}


def require_report_scope(principal: CatalogPrincipal, category: str) -> None:
    if category not in REPORT_CATEGORIES:
        raise HTTPException(status_code=422, detail="Unknown report category")
    require_permission(principal, f"reports.{category}.read")
    if category in FINANCIAL_REPORTS:
        require_permission(principal, "finance.read")


def dashboard_metrics(session: Session, principal: CatalogPrincipal) -> dict:
    require_permission(principal, "dashboard.read")
    total_products = session.scalar(select(func.count(Product.id)).where(Product.status == "published")) or 0
    open_requests = session.scalar(select(func.count()).select_from(ProductRequest)
                                   .where(ProductRequest.status == "pending")) or 0
    threshold_row = session.scalar(select(SettingVersion).where(SettingVersion.setting_key == "low_stock_threshold")
                                   .order_by(SettingVersion.version.desc()).limit(1))
    threshold = threshold_row.value["value"] if threshold_row else 2
    low_stock = session.scalar(select(func.count(StockBalance.variant_id)).where(
        (StockBalance.quantity_on_hand - StockBalance.quantity_reserved) <= threshold
    )) or 0
    result = {"published_products": total_products, "pending_product_requests": open_requests,
              "low_stock_skus": low_stock, "as_of": datetime.now(timezone.utc).isoformat()}
    if "finance.read" in principal.permissions:
        result["finance"] = finance_metrics(session, principal)
    return result


def finance_metrics(session: Session, principal: CatalogPrincipal) -> dict:
    require_permission(principal, "finance.read")
    rows = session.execute(select(FinancialActivity.currency, func.sum(FinancialActivity.amount))
                            .group_by(FinancialActivity.currency)).all()
    return {"recorded_outflows_by_currency": {currency: str(amount) for currency, amount in rows}}


def _audit(session: Session, principal: CatalogPrincipal, action: str, entity_type: str,
           entity_id: str, before: dict | None, after: dict | None) -> None:
    session.add(AuditRecord(actor=principal.subject, action=action, entity_type=entity_type,
                            entity_id=entity_id, before_state=before, after_state=after))


def record_purchase_cost(session: Session, principal: CatalogPrincipal, data: dict) -> dict:
    require_permission(principal, "finance.manage")
    amount = Decimal(data["amount"])
    if amount < 0 or len(data["currency"]) != 3:
        raise HTTPException(status_code=422, detail="Amount or currency is invalid")
    with session.begin():
        row = PurchaseCost(supplier=data.get("supplier"), reference=data.get("reference"),
            variant_id=data.get("variant_id"), description=data["description"], quantity=data.get("quantity"),
            amount=amount, currency=data["currency"].upper(), purchased_at=data["purchased_at"], recorded_by=principal.subject)
        session.add(row)
        session.flush()
        session.add(FinancialActivity(activity_type="purchase_cost", source_id=row.id, amount=amount,
            currency=row.currency, effective_at=row.purchased_at, recorded_by=principal.subject))
        _audit(session, principal, "finance.purchase_cost.record", "purchase_cost", row.id, None,
               {"amount": str(amount), "currency": row.currency, "supplier": row.supplier})
        return {"id": row.id, "amount": str(row.amount), "currency": row.currency}


def record_expense(session: Session, principal: CatalogPrincipal, data: dict) -> dict:
    require_permission(principal, "finance.manage")
    amount = Decimal(data["amount"])
    if amount <= 0 or len(data["currency"]) != 3:
        raise HTTPException(status_code=422, detail="Amount or currency is invalid")
    with session.begin():
        row = Expense(category=data["category"], description=data["description"], amount=amount,
            currency=data["currency"].upper(), occurred_at=data["occurred_at"], recorded_by=principal.subject)
        session.add(row)
        session.flush()
        session.add(FinancialActivity(activity_type="expense", source_id=row.id, amount=amount,
            currency=row.currency, effective_at=row.occurred_at, recorded_by=principal.subject))
        _audit(session, principal, "finance.expense.record", "expense", row.id, None,
               {"amount": str(amount), "currency": row.currency, "category": row.category})
        return {"id": row.id, "amount": str(row.amount), "currency": row.currency}


def financial_activity(session: Session, principal: CatalogPrincipal, limit: int = 100) -> dict:
    require_permission(principal, "finance.read")
    rows = session.scalars(select(FinancialActivity).order_by(FinancialActivity.effective_at.desc(),
        FinancialActivity.id).limit(min(max(limit, 1), 500))).all()
    return {"items": [{"id": row.id, "type": row.activity_type, "source_id": row.source_id,
        "amount": str(row.amount), "currency": row.currency, "effective_at": row.effective_at.isoformat(),
        "recorded_by": row.recorded_by} for row in rows]}


SETTING_VALIDATORS = {
    "store_name": lambda value: isinstance(value, str) and 1 <= len(value.strip()) <= 120,
    "support_email": lambda value: isinstance(value, str) and bool(re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value)),
    "default_currency": lambda value: isinstance(value, str) and bool(re.fullmatch(r"[A-Z]{3}", value)),
    "timezone": lambda value: _valid_timezone(value),
    "low_stock_threshold": lambda value: isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 10000,
    "maintenance_mode": lambda value: isinstance(value, bool),
    "whatsapp_contact_url": lambda value: isinstance(value, str) and bool(re.fullmatch(r"https://(wa\.me/\d+|api\.whatsapp\.com/send\?phone=\d+)", value)),
}


def _valid_timezone(value) -> bool:
    if not isinstance(value, str):
        return False
    try:
        ZoneInfo(value)
        return True
    except ZoneInfoNotFoundError:
        return False


def set_versioned_setting(session: Session, principal: CatalogPrincipal, key: str, value) -> dict:
    require_permission(principal, "settings.manage")
    validator = SETTING_VALIDATORS.get(key)
    if validator is None or not validator(value):
        raise HTTPException(status_code=422, detail=f"Invalid value for setting '{key}'")
    with session.begin():
        previous = session.scalar(select(SettingVersion).where(SettingVersion.setting_key == key)
                                  .order_by(SettingVersion.version.desc()).limit(1).with_for_update())
        version = previous.version + 1 if previous else 1
        previous_value = previous.value if previous else None
        row = SettingVersion(setting_key=key, version=version, value={"value": value}, updated_by=principal.subject)
        session.add(row)
        session.flush()
        _audit(session, principal, "settings.update", "setting", row.id,
               {"key": key, "value": previous_value}, {"key": key, "value": value, "version": version})
        if key in {"store_name", "support_email", "default_currency", "whatsapp_contact_url"}:
            session.add(CacheInvalidationEvent(aggregate_type="setting", aggregate_id=row.id, reason=key))
            session.add(BusinessEvent(event_type="setting.public_changed", audience="public", payload={"key": key, "version": version}))
        return {"key": key, "value": value, "version": version}


def list_current_settings(session: Session, principal: CatalogPrincipal) -> dict:
    require_permission(principal, "settings.read")
    rows = session.scalars(select(SettingVersion).order_by(SettingVersion.setting_key, SettingVersion.version.desc())).all()
    current = {}
    for row in rows:
        current.setdefault(row.setting_key, {"value": row.value["value"], "version": row.version})
    return {"items": current}


def maintenance_status(session: Session, principal: CatalogPrincipal) -> dict:
    require_permission(principal, "maintenance.read")
    row = session.scalar(select(SettingVersion).where(SettingVersion.setting_key == "maintenance_mode")
                         .order_by(SettingVersion.version.desc()).limit(1))
    return {"enabled": bool(row.value["value"]) if row else False,
            "version": row.version if row else 0}


def save_content(session: Session, principal: CatalogPrincipal, slug: str, locale: str,
                 title: str, body: str, status: str) -> dict:
    require_permission(principal, "content.manage")
    if status not in {"draft", "published", "archived"} or locale not in {"en", "fr"}:
        raise HTTPException(status_code=422, detail="Content locale or status is invalid")
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug) or len(body) > 20000:
        raise HTTPException(status_code=422, detail="Content slug or body is invalid")
    with session.begin():
        previous = session.scalar(select(PublishedContent).where(PublishedContent.slug == slug,
            PublishedContent.locale == locale).order_by(PublishedContent.version.desc()).limit(1).with_for_update())
        row = PublishedContent(slug=slug, locale=locale, version=previous.version + 1 if previous else 1,
            title=title, body=body, status=status, updated_by=principal.subject)
        session.add(row)
        session.flush()
        _audit(session, principal, f"content.{status}", "content", row.id,
               {"version": previous.version, "status": previous.status} if previous else None,
               {"slug": slug, "locale": locale, "version": row.version, "status": row.status})
        session.add(CacheInvalidationEvent(aggregate_type="content", aggregate_id=row.id,
                                           reason=f"{slug}:{locale}:{status}"))
        return {"id": row.id, "slug": row.slug, "locale": row.locale, "version": row.version, "status": row.status}


def public_content(session: Session, slug: str, locale: str) -> dict:
    row = session.scalar(select(PublishedContent).where(PublishedContent.slug == slug,
        PublishedContent.locale == locale, PublishedContent.status == "published")
        .order_by(PublishedContent.version.desc()).limit(1))
    if row is None:
        raise HTTPException(status_code=404, detail="Content not found")
    return {"slug": row.slug, "locale": row.locale, "title": row.title,
            "body": row.body, "version": row.version}


def record_backup_status(session: Session, principal: CatalogPrincipal, provider: str,
                         status: str, reference: str | None, details: dict) -> dict:
    require_permission(principal, "infrastructure.backup.status.write")
    if status not in {"successful", "failed", "unknown"}:
        raise HTTPException(status_code=422, detail="Invalid backup status")
    with session.begin():
        row = BackupStatus(provider=provider, status=status, backup_ref=reference, details=details)
        session.add(row)
        session.flush()
        _audit(session, principal, "backup.status.record", "backup_status", row.id, None,
               {"provider": provider, "status": status, "backup_ref": reference})
        return {"id": row.id, "provider": row.provider, "status": row.status}


def read_backup_status(session: Session, principal: CatalogPrincipal) -> dict:
    require_permission(principal, "infrastructure.backup.status.read")
    row = session.scalar(select(BackupStatus).order_by(BackupStatus.checked_at.desc(), BackupStatus.id.desc()).limit(1))
    if row is None:
        return {"status": "unknown", "checked_at": None, "provider": None}
    return {"status": row.status, "checked_at": row.checked_at.isoformat(), "provider": row.provider,
            "backup_ref": row.backup_ref, "details": row.details}


def _report_data(session: Session, category: str, filters: dict) -> tuple[list[str], list[dict]]:
    since = filters.get("since")
    until = filters.get("until")
    if category == "financial_activity":
        query = select(FinancialActivity).order_by(FinancialActivity.effective_at.desc()).limit(5000)
        rows = session.scalars(query).all()
        fields = ["id", "activity_type", "source_id", "amount", "currency", "effective_at", "recorded_by"]
        data = [{"id": row.id, "activity_type": row.activity_type, "source_id": row.source_id,
                 "amount": str(row.amount), "currency": row.currency, "effective_at": row.effective_at.isoformat(), "recorded_by": row.recorded_by} for row in rows]
    elif category == "purchase_costs":
        rows = session.scalars(select(PurchaseCost).order_by(PurchaseCost.purchased_at.desc()).limit(5000)).all()
        fields = ["id", "supplier", "reference", "variant_id", "description", "quantity", "amount", "currency", "purchased_at", "recorded_by"]
        data = [{"id": row.id, "supplier": row.supplier, "reference": row.reference, "variant_id": row.variant_id,
                 "description": row.description, "quantity": row.quantity, "amount": str(row.amount), "currency": row.currency,
                 "purchased_at": row.purchased_at.isoformat(), "recorded_by": row.recorded_by} for row in rows]
    elif category == "expenses":
        rows = session.scalars(select(Expense).order_by(Expense.occurred_at.desc()).limit(5000)).all()
        fields = ["id", "category", "description", "amount", "currency", "occurred_at", "recorded_by"]
        data = [{"id": row.id, "category": row.category, "description": row.description, "amount": str(row.amount),
                 "currency": row.currency, "occurred_at": row.occurred_at.isoformat(), "recorded_by": row.recorded_by} for row in rows]
    elif category == "inventory":
        rows = session.execute(select(StockBalance, ProductVariant).join(ProductVariant, ProductVariant.id == StockBalance.variant_id).limit(5000)).all()
        fields = ["sku", "quantity_on_hand", "quantity_reserved", "available"]
        data = [{"sku": variant.sku, "quantity_on_hand": balance.quantity_on_hand,
                 "quantity_reserved": balance.quantity_reserved, "available": balance.quantity_on_hand - balance.quantity_reserved} for balance, variant in rows]
    elif category == "stock_adjustments":
        rows = session.scalars(select(StockAdjustment).order_by(StockAdjustment.created_at.desc()).limit(5000)).all()
        fields = ["id", "variant_id", "quantity_delta", "reason", "performed_by", "created_at"]
        data = [{"id": row.id, "variant_id": row.variant_id, "quantity_delta": row.quantity_delta,
                 "reason": row.reason, "performed_by": row.performed_by, "created_at": row.created_at.isoformat()} for row in rows]
    elif category == "products":
        rows = session.execute(select(Product, ProductVariant).join(ProductVariant, ProductVariant.product_id == Product.id).limit(5000)).all()
        fields = ["product_id", "slug", "name", "status", "sku", "price", "currency"]
        data = [{"product_id": product.id, "slug": product.slug, "name": product.name, "status": product.status,
                 "sku": variant.sku, "price": str(variant.price), "currency": variant.currency} for product, variant in rows]
    elif category == "reviews":
        rows = session.scalars(select(Review).order_by(Review.created_at.desc()).limit(5000)).all()
        fields = ["id", "product_id", "customer_id", "order_item_ref", "rating", "status", "created_at"]
        data = [{"id": row.id, "product_id": row.product_id, "customer_id": row.customer_id,
                 "order_item_ref": row.order_item_ref, "rating": row.rating, "status": row.status,
                 "created_at": row.created_at.isoformat()} for row in rows]
    elif category == "marketing":
        rows = session.execute(select(PromoRule.id, PromoRule.code, PromoRule.active, PromoRule.currency)).all()
        fields = ["record_type", "id", "code", "title", "locale", "active", "currency"]
        data = [{"record_type": "promotion", "id": row.id, "code": row.code, "active": row.active,
                 "currency": row.currency} for row in rows]
        banners = session.execute(select(Banner.id, Banner.title, Banner.locale, Banner.active)).all()
        data.extend({"record_type": "banner", "id": row.id, "title": row.title, "locale": row.locale,
                     "active": row.active} for row in banners)
    else:
        rows = session.scalars(select(NewsletterConsent).order_by(NewsletterConsent.email_normalized).limit(5000)).all()
        fields = ["email", "locale", "consent", "consented_at"]
        data = [{"email": row.email_normalized, "locale": row.locale, "consent": row.consent,
                 "consented_at": row.consented_at.isoformat() if row.consented_at else ""} for row in rows]
    if filters.get("currency"):
        data = [row for row in data if row.get("currency") == filters["currency"]]
    if since or until:
        time_field = next((field for field in ("effective_at", "purchased_at", "occurred_at", "created_at", "consented_at") if field in fields), None)
        if time_field:
            data = [row for row in data if row.get(time_field) and (not since or row[time_field] >= since)
                    and (not until or row[time_field] <= until)]
    return fields, data


def _csv_bytes(fields: list[str], rows: list[dict]) -> bytes:
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    safe_rows = []
    for row in rows:
        safe_rows.append({key: ("'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value)
                          for key, value in row.items()})
    writer.writerows(safe_rows)
    return out.getvalue().encode("utf-8-sig")


def _pdf_bytes(fields: list[str], rows: list[dict]) -> bytes:
    def esc(value: str) -> str:
        return value.encode("latin-1", "replace").decode("latin-1").replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    row_lines = [" | ".join(str(row.get(field, "")) for field in fields) for row in rows]
    chunks = [row_lines[index:index + 72] for index in range(0, len(row_lines), 72)] or [[]]
    objects: list[bytes] = [b"<< /Type /Catalog /Pages 2 0 R >>", b"", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    page_refs = []
    for page_number, chunk in enumerate(chunks, start=1):
        lines = ["Heinrich Fashion Report", f"Page {page_number}", " | ".join(fields), *chunk]
        commands = ["BT", "/F1 8 Tf", "40 800 Td"]
        for line in lines:
            commands.append(f"({esc(line[:180])}) Tj")
            commands.append("0 -10 Td")
        commands.append("ET")
        stream = "\n".join(commands).encode("latin-1", "replace")
        page_obj_num = len(objects) + 1
        content_obj_num = page_obj_num + 1
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 842] /Resources << /Font << /F1 3 0 R >> >> /Contents {content_obj_num} 0 R >>".encode())
        objects.append(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
        page_refs.append(f"{page_obj_num} 0 R")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(page_refs)}] /Count {len(chunks)} >>".encode()
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{index} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode())
    pdf.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode())
    return bytes(pdf)


def request_export(session: Session, principal: CatalogPrincipal, category: str,
                   file_format: str, filters: dict | None = None) -> dict:
    require_report_scope(principal, category)
    if file_format not in {"csv", "pdf"}:
        raise HTTPException(status_code=422, detail="Format must be csv or pdf")
    with session.begin():
        job = ExportJob(requested_by=principal.subject, report_category=category, file_format=file_format,
                        filters=filters or {}, permission_snapshot=sorted(principal.permissions), status="pending")
        session.add(job)
        session.flush()
        _audit(session, principal, "report.export.request", "export_job", job.id, None,
               {"category": category, "format": file_format})
        return {"job_id": job.id, "status": job.status}


def run_export_jobs(session_factory, storage_root: str | Path, limit: int = 5) -> int:
    if not 1 <= limit <= 20:
        raise ValueError("limit must be between 1 and 20")
    root = Path(storage_root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    completed = 0
    for _ in range(limit):
        with session_factory() as session, session.begin():
            now = datetime.now(timezone.utc)
            job = session.scalar(select(ExportJob).where(
                (ExportJob.status == "pending") | ((ExportJob.status == "processing") &
                                                     (ExportJob.claimed_until <= now))
            )
                .order_by(ExportJob.created_at, ExportJob.id).with_for_update(skip_locked=True).limit(1))
            if job is None:
                break
            job.status = "processing"
            job.claimed_until = now + timedelta(minutes=5)
            snapshot = (job.id, job.report_category, job.file_format, dict(job.filters))
        job_id, category, file_format, filters = snapshot
        try:
            with session_factory() as session:
                fields, rows = _report_data(session, category, filters)
            content = _csv_bytes(fields, rows) if file_format == "csv" else _pdf_bytes(fields, rows)
            file_key = secrets.token_hex(24) + (".csv" if file_format == "csv" else ".pdf")
            target = (root / file_key).resolve()
            if root not in target.parents:
                raise ValueError("Invalid export path")
            target.write_bytes(content)
            with session_factory() as session, session.begin():
                job = session.get(ExportJob, job_id)
                if job and job.status == "processing":
                    job.file_key = file_key
                    job.row_count = len(rows)
                    job.status = "ready"
                    job.claimed_until = None
                    job.completed_at = datetime.now(timezone.utc)
                    completed += 1
        except Exception as exc:
            with session_factory() as session, session.begin():
                job = session.get(ExportJob, job_id)
                if job:
                    job.status = "failed"
                    job.claimed_until = None
                    job.error = str(exc)[:500]
                    job.completed_at = datetime.now(timezone.utc)
    return completed


def export_job_status(session: Session, principal: CatalogPrincipal, job_id: str) -> dict:
    job = session.get(ExportJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Export job not found")
    require_report_scope(principal, job.report_category)
    if "reports.all.read" not in principal.permissions and job.requested_by != principal.subject:
        raise HTTPException(status_code=404, detail="Export job not found")
    return {"job_id": job.id, "category": job.report_category, "format": job.file_format,
            "status": job.status, "row_count": job.row_count, "error": job.error}


def export_download(session: Session, principal: CatalogPrincipal, job_id: str,
                    storage_root: str | Path) -> tuple[Path, str]:
    job = session.get(ExportJob, job_id)
    if job is None or job.status != "ready" or not job.file_key:
        raise HTTPException(status_code=404, detail="Export file not found")
    require_report_scope(principal, job.report_category)
    if "reports.all.read" not in principal.permissions and job.requested_by != principal.subject:
        raise HTTPException(status_code=404, detail="Export file not found")
    root = Path(storage_root).resolve()
    path = (root / job.file_key).resolve()
    if root not in path.parents or not path.is_file():
        raise HTTPException(status_code=404, detail="Export file not found")
    return path, job.file_format
