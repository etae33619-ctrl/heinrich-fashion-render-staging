from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.catalog.access import CatalogPrincipal
from app.catalog.models import CacheInvalidationEvent, Product, ProductVariant
from app.operations.models import AuditRecord, Expense, ExportJob, FinancialActivity, PurchaseCost
from app.operations.service import (
    _pdf_bytes, dashboard_metrics, export_download, export_job_status, finance_metrics,
    list_current_settings, maintenance_status, public_content, read_backup_status,
    record_backup_status, record_expense, record_purchase_cost, request_export,
    run_export_jobs, save_content, set_versioned_setting,
)
from app.db.session import SessionLocal


@pytest.fixture()
def ops_records():
    with SessionLocal.begin() as session:
        product = Product(slug="ops-coat", name="Operations Coat", status="published")
        variant = ProductVariant(product=product, sku="OPS-COAT-S", price=Decimal("40"), currency="XAF")
        session.add(product)
        session.flush()
        return {"product": product.id, "variant": variant.id}


def test_dashboard_and_finance_metrics_are_permission_scoped(ops_records):
    staff = CatalogPrincipal("staff", frozenset({"dashboard.read"}))
    finance = CatalogPrincipal("finance", frozenset({"dashboard.read", "finance.read", "finance.manage"}), True)
    with SessionLocal() as session:
        assert dashboard_metrics(session, staff)["published_products"] == 1
    with SessionLocal() as session:
        record_purchase_cost(session, finance, {"description": "Stock received", "variant_id": ops_records["variant"],
            "quantity": 2, "amount": Decimal("80"), "currency": "xaf", "purchased_at": datetime.now(timezone.utc)})
    with SessionLocal() as session:
        record_expense(session, finance, {"category": "shipping", "description": "Inbound freight",
            "amount": Decimal("12"), "currency": "XAF", "occurred_at": datetime.now(timezone.utc)})
    with SessionLocal() as session:
        metrics = dashboard_metrics(session, finance)
        assert metrics["finance"]["recorded_outflows_by_currency"]["XAF"] == "92.00"
        assert finance_metrics(session, finance)["recorded_outflows_by_currency"]["XAF"] == "92.00"
    with SessionLocal() as session, pytest.raises(HTTPException) as denied:
        finance_metrics(session, staff)
    assert denied.value.status_code == 403
    with SessionLocal() as session:
        assert session.query(FinancialActivity).count() == 2
        assert session.query(AuditRecord).filter(AuditRecord.action.like("finance.%")).count() == 2


def test_versioned_settings_field_validation_and_maintenance_audit():
    principal = CatalogPrincipal("owner", frozenset({"settings.manage", "settings.read", "maintenance.read"}))
    with SessionLocal() as session:
        first = set_versioned_setting(session, principal, "maintenance_mode", True)
    with SessionLocal() as session:
        second = set_versioned_setting(session, principal, "maintenance_mode", False)
    assert first["version"] == 1 and second["version"] == 2
    with SessionLocal() as session:
        assert maintenance_status(session, principal) == {"enabled": False, "version": 2}
        assert list_current_settings(session, principal)["items"]["maintenance_mode"]["version"] == 2
    with SessionLocal() as session, pytest.raises(HTTPException) as invalid:
        set_versioned_setting(session, principal, "default_currency", "usd")
    assert invalid.value.status_code == 422
    with SessionLocal() as session:
        assert session.query(AuditRecord).filter_by(action="settings.update").count() == 2


def test_content_versioning_publication_and_cache_invalidation():
    editor = CatalogPrincipal("editor", frozenset({"content.manage"}))
    with SessionLocal() as session:
        draft = save_content(session, editor, "returns", "en", "Returns", "Draft body", "draft")
    with SessionLocal() as session, pytest.raises(HTTPException) as hidden:
        public_content(session, "returns", "en")
    assert hidden.value.status_code == 404
    with SessionLocal() as session:
        live = save_content(session, editor, "returns", "en", "Returns", "Published body", "published")
    with SessionLocal() as session:
        assert public_content(session, "returns", "en")["body"] == "Published body"
        assert session.query(CacheInvalidationEvent).filter_by(aggregate_type="content").count() == 2
        assert session.query(AuditRecord).filter_by(entity_type="content").count() == 2
    assert draft["version"] == 1 and live["version"] == 2


def test_reports_require_staff_and_finance_scopes_and_download_is_owner_scoped(ops_records, tmp_path):
    finance = CatalogPrincipal("fin-user", frozenset({"finance.read", "reports.purchase_costs.read",
        "reports.financial_activity.read", "finance.manage"}), True)
    no_finance = CatalogPrincipal("other", frozenset({"reports.financial_activity.read"}))
    with SessionLocal() as session, pytest.raises(HTTPException) as denied:
        request_export(session, no_finance, "financial_activity", "csv")
    assert denied.value.status_code == 403
    with SessionLocal() as session:
        record_purchase_cost(session, finance, {"description": "Bulk purchase", "variant_id": ops_records["variant"],
            "amount": Decimal("40.00"), "currency": "XAF", "purchased_at": datetime.now(timezone.utc)})
    with SessionLocal() as session:
        created = request_export(session, finance, "purchase_costs", "csv", {"currency": "XAF"})
        pdf = request_export(session, finance, "purchase_costs", "pdf")
    assert created["status"] == "pending"
    assert run_export_jobs(SessionLocal, tmp_path, limit=2) == 2
    with SessionLocal() as session:
        assert export_job_status(session, finance, created["job_id"])["status"] == "ready"
        path, fmt = export_download(session, finance, created["job_id"], tmp_path)
        assert fmt == "csv" and path.read_bytes().startswith(b"\xef\xbb\xbf")
    foreign_finance = CatalogPrincipal("foreign", frozenset({"finance.read", "reports.purchase_costs.read"}), True)
    with SessionLocal() as session, pytest.raises(HTTPException) as private:
        export_download(session, foreign_finance, created["job_id"], tmp_path)
    assert private.value.status_code == 404
    with SessionLocal() as session:
        pdf_path, fmt = export_download(session, finance, pdf["job_id"], tmp_path)
        assert fmt == "pdf" and pdf_path.read_bytes().startswith(b"%PDF-1.4")


def test_pdf_export_paginates_all_rows():
    content = _pdf_bytes(["value"], [{"value": str(index)} for index in range(150)])
    assert content.startswith(b"%PDF-1.4")
    assert content.count(b"/Type /Page ") == 3
    assert b"(149) Tj" in content


def test_backup_status_is_scoped_and_audited():
    reader = CatalogPrincipal("reader", frozenset({"infrastructure.backup.status.read"}))
    writer = CatalogPrincipal("backup-agent", frozenset({"infrastructure.backup.status.write"}))
    with SessionLocal() as session:
        assert read_backup_status(session, reader)["status"] == "unknown"
    with SessionLocal() as session:
        record_backup_status(session, writer, "unconfigured-host", "successful", "backup-1", {"verified": True})
    with SessionLocal() as session:
        assert read_backup_status(session, reader)["backup_ref"] == "backup-1"
        assert session.query(AuditRecord).filter_by(action="backup.status.record").count() == 1
    with SessionLocal() as session, pytest.raises(HTTPException) as denied:
        read_backup_status(session, CatalogPrincipal("staff", frozenset()))
    assert denied.value.status_code == 403
