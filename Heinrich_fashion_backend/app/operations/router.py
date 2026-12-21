from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.catalog.access import CatalogPrincipal, require_permission
from app.core.config import get_settings
from app.db.session import get_db_session
from app.operations.models import AuditRecord
from app.operations.service import (
    dashboard_metrics, export_download, export_job_status, financial_activity,
    finance_metrics, list_current_settings, maintenance_status, public_content,
    read_backup_status, record_expense, record_purchase_cost, request_export,
    save_content, set_versioned_setting,
)
from app.staff.auth import active_principal

router = APIRouter(tags=["operations-finance"])
ReportCategory = Literal["financial_activity", "purchase_costs", "expenses", "inventory", "stock_adjustments", "products", "reviews", "marketing", "newsletter_consents"]


class PurchaseCostInput(BaseModel):
    supplier: str | None = Field(default=None, max_length=180)
    reference: str | None = Field(default=None, max_length=160)
    variant_id: str | None = Field(default=None, max_length=36)
    description: str = Field(min_length=2, max_length=500)
    quantity: int | None = Field(default=None, gt=0)
    amount: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    currency: str = Field(min_length=3, max_length=3, pattern="^[A-Za-z]{3}$")
    purchased_at: datetime


class ExpenseInput(BaseModel):
    category: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=2, max_length=500)
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    currency: str = Field(min_length=3, max_length=3, pattern="^[A-Za-z]{3}$")
    occurred_at: datetime


class SettingInput(BaseModel):
    value: Any


class ContentInput(BaseModel):
    locale: Literal["en", "fr"]
    title: str = Field(min_length=1, max_length=240)
    body: str = Field(max_length=20_000)
    status: Literal["draft", "published", "archived"] = "draft"


class ExportInput(BaseModel):
    category: ReportCategory
    file_format: Literal["csv", "pdf"]
    since: datetime | None = None
    until: datetime | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3, pattern="^[A-Za-z]{3}$")


def principal_from_request(request: Request) -> CatalogPrincipal:
    return active_principal(request)


@router.get("/staff/dashboard/metrics")
def dashboard(request: Request, session: Session = Depends(get_db_session)):
    return dashboard_metrics(session, principal_from_request(request))


@router.get("/staff/finance/metrics")
def dashboard_finance(request: Request, session: Session = Depends(get_db_session)):
    principal = principal_from_request(request)
    require_permission(principal, "dashboard.read")
    return finance_metrics(session, principal)


@router.post("/staff/finance/purchase-costs", status_code=201)
def purchase_cost(body: PurchaseCostInput, request: Request, session: Session = Depends(get_db_session)):
    return record_purchase_cost(session, principal_from_request(request), body.model_dump())


@router.post("/staff/finance/expenses", status_code=201)
def expense(body: ExpenseInput, request: Request, session: Session = Depends(get_db_session)):
    return record_expense(session, principal_from_request(request), body.model_dump())


@router.get("/staff/finance/activities")
def activities(request: Request, limit: int = 100, session: Session = Depends(get_db_session)):
    return financial_activity(session, principal_from_request(request), limit)


@router.get("/staff/settings")
def settings_list(request: Request, session: Session = Depends(get_db_session)):
    return list_current_settings(session, principal_from_request(request))


@router.put("/staff/settings/{key}")
def settings_update(key: str, body: SettingInput, request: Request, session: Session = Depends(get_db_session)):
    return set_versioned_setting(session, principal_from_request(request), key, body.value)


@router.get("/staff/maintenance")
def maintenance_read(request: Request, session: Session = Depends(get_db_session)):
    return maintenance_status(session, principal_from_request(request))


@router.put("/staff/maintenance")
def maintenance_write(body: SettingInput, request: Request, session: Session = Depends(get_db_session)):
    if not isinstance(body.value, bool):
        raise HTTPException(status_code=422, detail="Maintenance mode must be a boolean")
    return set_versioned_setting(session, principal_from_request(request), "maintenance_mode", body.value)


@router.get("/staff/audit-records")
def audit_records(request: Request, after: str | None = None, session: Session = Depends(get_db_session)):
    principal = principal_from_request(request)
    require_permission(principal, "audit.read")
    query = select(AuditRecord).order_by(AuditRecord.created_at.desc(), AuditRecord.id).limit(200)
    if after:
        query = query.where(AuditRecord.id < after)
    rows = session.scalars(query).all()
    return {"items": [{"id": row.id, "actor": row.actor, "action": row.action,
        "entity_type": row.entity_type, "entity_id": row.entity_id, "before": row.before_state,
        "after": row.after_state, "created_at": row.created_at.isoformat()} for row in rows]}


@router.post("/staff/content/{slug}/versions", status_code=201)
def content_save(slug: str, body: ContentInput, request: Request, session: Session = Depends(get_db_session)):
    return save_content(session, principal_from_request(request), slug, body.locale, body.title, body.body, body.status)


@router.get("/content/{slug}")
def content_read(slug: str, response: Response, locale: str = "en", session: Session = Depends(get_db_session)):
    response.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300"
    return public_content(session, slug, locale)


@router.post("/staff/reports", status_code=202)
def export_create(body: ExportInput, request: Request, session: Session = Depends(get_db_session)):
    filters = {"since": body.since.isoformat() if body.since else None,
               "until": body.until.isoformat() if body.until else None,
               "currency": body.currency.upper() if body.currency else None}
    return request_export(session, principal_from_request(request), body.category, body.file_format, filters)


@router.get("/staff/reports/{job_id}")
def export_status(job_id: str, request: Request, session: Session = Depends(get_db_session)):
    return export_job_status(session, principal_from_request(request), job_id)


@router.get("/staff/reports/{job_id}/download")
def export_file(job_id: str, request: Request, session: Session = Depends(get_db_session)):
    path, file_format = export_download(session, principal_from_request(request), job_id,
                                        get_settings().export_storage_dir)
    media = "text/csv" if file_format == "csv" else "application/pdf"
    return FileResponse(path, media_type=media, filename=f"heinrich-{job_id}.{file_format}")


@router.get("/staff/infrastructure/backup-status")
def backup_status(request: Request, session: Session = Depends(get_db_session)):
    return read_backup_status(session, principal_from_request(request))
