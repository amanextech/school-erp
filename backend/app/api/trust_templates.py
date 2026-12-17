"""REST endpoints for TRUST-018 (Trust-owned academic templates and their adoption)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.academics import trust_templates as tt
from app.api.dependencies import (
    bind_workspace_context_header,
    require_authenticated_session,
    require_csrf,
    require_session_token,
)
from app.api.trust_template_schemas import (
    LIFECYCLE,
    AdoptionPlanOut,
    AdoptionRecordListOut,
    AdoptionRecordOut,
    AdoptionRequestIn,
    AdoptionResultOut,
    ProductTemplateListOut,
    ProductTemplateOut,
    PublishedTemplateListOut,
    PublishedTemplateOut,
    TemplateVersionDetailOut,
    TemplateVersionSummaryOut,
    TrustTemplateCreateIn,
    TrustTemplateDetailOut,
    TrustTemplateDraftUpdateIn,
    TrustTemplateListOut,
    TrustTemplateNewDraftIn,
    TrustTemplateOut,
    TrustTemplatePublishIn,
    TrustTemplateRetireIn,
    TrustTemplateUpdateIn,
)
from app.authn.models import AuthSession
from app.authz.context import AuthContext
from app.db.session import get_session
from app.db.transaction import service_transaction
from app.organizations._guards import require_active_tenant_user

_DEPENDENCIES = [Depends(require_session_token), Depends(require_csrf), Depends(bind_workspace_context_header)]
router = APIRouter(prefix="/organizations/{organization_id}/trust-templates", tags=["trust-templates"], dependencies=_DEPENDENCIES)
school_router = APIRouter(
    prefix="/organizations/{organization_id}/schools/{school_id}/trust-templates",
    tags=["trust-templates"], dependencies=_DEPENDENCIES,
)


def _ctx(session: Session, auth: AuthSession, organization_id: int, action: str) -> AuthContext:
    return require_active_tenant_user(
        session, auth.user_id, organization_id, action_code=action,
        platform_message="Platform operators use a support grant, not Trust template administration.",
        correlation_id=str(uuid.uuid4()),
    )


def _summary(v) -> TemplateVersionSummaryOut:
    return TemplateVersionSummaryOut(
        id=v.id, version_number=v.version_number, version_label=v.version_label, lifecycle=LIFECYCLE[v.status],
        origin_kind=v.origin_kind, origin_version_id=v.origin_version_id, change_note=v.change_note,
        published_at=v.published_at, published_by_user_id=v.published_by_user_id,
        created_by_user_id=v.created_by_user_id, row_version=v.row_version,
    )


def _detail(v, errors: list[str]) -> TemplateVersionDetailOut:
    return TemplateVersionDetailOut(
        **_summary(v).model_dump(), structure=v.structure_json, disclaimer=v.disclaimer, validation_errors=errors
    )


def _template_out(t, extra: dict[str, Any] | None = None) -> TrustTemplateOut:
    extra = extra or {}
    return TrustTemplateOut(
        id=t.id, organization_id=t.organization_id, template_code=t.template_code, name=t.name,
        description=t.description, board_id=t.board_id, status="ACTIVE" if t.status == "ACTIVE" else "RETIRED",
        retired_at=t.retired_at, created_by_user_id=t.created_by_user_id, row_version=t.row_version,
        latest_version_number=extra.get("latest_version_number"),
        latest_published_version_id=extra.get("latest_published_version_id"),
        latest_published_version_number=extra.get("latest_published_version_number"),
        has_draft=extra.get("has_draft", False),
    )


def _record(item: dict[str, Any]) -> AdoptionRecordOut:
    c, v, t = item["config"], item["version"], item["template"]
    return AdoptionRecordOut(
        config_id=c.id, school_id=c.school_id, config_code=c.config_code, config_version_number=c.version_number,
        config_status=c.status, template_id=t.id, template_code=t.template_code, template_name=t.name,
        template_origin="TRUST" if t.organization_id is not None else "PRODUCT", template_version_id=v.id,
        template_version_number=v.version_number, adopted_by_user_id=c.created_by_user_id, adopted_at=c.created_at,
        outcome=item["outcome"],
    )


# ── Trust-level management ───────────────────────────────────────────────────────────────────


@router.get("/product-templates", response_model=ProductTemplateListOut)
def list_product_templates(
    organization_id: int, auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ProductTemplateListOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_template.view")
    with service_transaction(session):
        rows = tt.list_product_templates(session, ctx)
        return ProductTemplateListOut(items=[
            ProductTemplateOut(template_id=r["template"].id, template_code=r["template"].template_code,
                               name=r["template"].name, board_id=r["template"].board_id,
                               version_id=r["version"].id if r["version"] else None,
                               version_number=r["version"].version_number if r["version"] else None)
            for r in rows])


@router.get("/adoptions", response_model=AdoptionRecordListOut)
def list_adoptions(
    organization_id: int, school_id: int | None = Query(default=None, ge=1), template_id: int | None = Query(default=None, ge=1),
    template_version_id: int | None = Query(default=None, ge=1), limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0), auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AdoptionRecordListOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_template.view")
    with service_transaction(session):
        tt._authorize(session, ctx, "trust_template.view")
        items, total = tt.list_adoptions(session, organization_id, school_id=school_id, template_id=template_id,
                                         template_version_id=template_version_id, limit=limit, offset=offset)
        return AdoptionRecordListOut(items=[_record(i) for i in items], total=total, limit=limit, offset=offset)


@router.get("", response_model=TrustTemplateListOut)
def list_templates(
    organization_id: int, status_filter: str = Query(default="ALL", alias="status", max_length=10),
    q: str | None = Query(default=None, max_length=100), board_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=20, ge=1, le=100), offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> TrustTemplateListOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_template.view")
    with service_transaction(session):
        items, total = tt.list_templates(session, ctx, organization_id, status=status_filter, q=q,
                                         board_id=board_id, limit=limit, offset=offset)
        return TrustTemplateListOut(items=[_template_out(i["template"], i) for i in items], total=total,
                                    limit=limit, offset=offset)


@router.post("", response_model=TrustTemplateDetailOut, status_code=status.HTTP_201_CREATED)
def create_template(
    organization_id: int, payload: TrustTemplateCreateIn, auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> TrustTemplateDetailOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_template.manage")
    with service_transaction(session):
        tmpl, ver, extra = tt.create_template(session, ctx, organization_id, **payload.model_dump())
        return TrustTemplateDetailOut(template=_template_out(tmpl, {"latest_version_number": 1, "has_draft": True}),
                                      versions=[_summary(ver)], excluded=extra.get("excluded"),
                                      validation_errors=extra.get("validation_errors", []))


@router.get("/{template_id}", response_model=TrustTemplateDetailOut)
def get_template(
    organization_id: int, template_id: int, auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> TrustTemplateDetailOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_template.view")
    with service_transaction(session):
        data = tt.get_template(session, ctx, organization_id, template_id)
        return TrustTemplateDetailOut(template=_template_out(data["template"]),
                                      versions=[_summary(v) for v in data["versions"]])


@router.patch("/{template_id}", response_model=TrustTemplateOut)
def update_template(
    organization_id: int, template_id: int, payload: TrustTemplateUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> TrustTemplateOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_template.manage")
    fields = set(payload.model_fields_set) - {"expected_row_version"}
    with service_transaction(session):
        row = tt.update_template(session, ctx, organization_id, template_id,
                                 expected_row_version=payload.expected_row_version,
                                 changes={f: getattr(payload, f) for f in fields})
        return _template_out(row)


@router.get("/{template_id}/versions/{version_id}", response_model=TemplateVersionDetailOut)
def get_version(
    organization_id: int, template_id: int, version_id: int, auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> TemplateVersionDetailOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_template.view")
    with service_transaction(session):
        _t, ver, errors = tt.get_version(session, ctx, organization_id, template_id, version_id)
        return _detail(ver, errors)


@router.patch("/{template_id}/versions/{version_id}", response_model=TemplateVersionDetailOut)
def update_draft(
    organization_id: int, template_id: int, version_id: int, payload: TrustTemplateDraftUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> TemplateVersionDetailOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_template.manage")
    fields = set(payload.model_fields_set) - {"expected_row_version"}
    with service_transaction(session):
        ver = tt.update_draft(session, ctx, organization_id, template_id, version_id,
                              expected_row_version=payload.expected_row_version, structure=payload.structure,
                              version_label=payload.version_label, change_note=payload.change_note,
                              fields=fields)
        _clean, errors = tt.check_structure(ver.structure_json)
        return _detail(ver, errors)


@router.post("/{template_id}/versions", response_model=TemplateVersionDetailOut, status_code=status.HTTP_201_CREATED)
def new_draft(
    organization_id: int, template_id: int, payload: TrustTemplateNewDraftIn,
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> TemplateVersionDetailOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_template.manage")
    with service_transaction(session):
        ver = tt.new_draft_version(session, ctx, organization_id, template_id, from_version_id=payload.from_version_id,
                                   version_label=payload.version_label, change_note=payload.change_note)
        _clean, errors = tt.check_structure(ver.structure_json)
        return _detail(ver, errors)


@router.post("/{template_id}/versions/{version_id}/publish", response_model=TemplateVersionDetailOut)
def publish_version(
    organization_id: int, template_id: int, version_id: int, payload: TrustTemplatePublishIn,
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> TemplateVersionDetailOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_template.manage")
    with service_transaction(session):
        ver = tt.publish_version(session, ctx, organization_id, template_id, version_id,
                                 expected_row_version=payload.expected_row_version)
        return _detail(ver, [])


@router.post("/{template_id}/retire", response_model=TrustTemplateOut)
def retire_template(
    organization_id: int, template_id: int, payload: TrustTemplateRetireIn,
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> TrustTemplateOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_template.manage")
    with service_transaction(session):
        row = tt.retire_template(session, ctx, organization_id, template_id,
                                 expected_row_version=payload.expected_row_version, reason=payload.reason)
        return _template_out(row)


# ── School-level adoption (School workspace; academic.view / academic.manage) ────────────────


@school_router.get("", response_model=PublishedTemplateListOut)
def list_published(
    organization_id: int, school_id: int, limit: int = Query(default=20, ge=1, le=100), offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> PublishedTemplateListOut:
    from app.academics.service import _require_school

    ctx = _ctx(session, auth_session, organization_id, "academic.template.trust_list")
    with service_transaction(session):
        _require_school(session, ctx, school_id, "academic.view")
        items, total = tt.list_published_for_school(session, organization_id, limit=limit, offset=offset)
        return PublishedTemplateListOut(items=[
            PublishedTemplateOut(template_id=i["template"].id, template_code=i["template"].template_code,
                                 name=i["template"].name, description=i["template"].description,
                                 version_id=i["version"].id if i["version"] else None,
                                 version_number=i["version"].version_number if i["version"] else None,
                                 version_label=i["version"].version_label if i["version"] else None)
            for i in items], total=total, limit=limit, offset=offset)


@school_router.post("/preview", response_model=AdoptionPlanOut)
def preview(
    organization_id: int, school_id: int, payload: AdoptionRequestIn,
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> AdoptionPlanOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.template.adopt_preview")
    return AdoptionPlanOut(**tt.preview_adoption(
        session, ctx, organization_id, school_id, template_version_id=payload.template_version_id,
        config_code=payload.config_code, effective_from=payload.effective_from,
        effective_to=payload.effective_to, activate=payload.activate))


@school_router.post("/adopt", response_model=AdoptionResultOut, status_code=status.HTTP_201_CREATED)
def adopt(
    organization_id: int, school_id: int, payload: AdoptionRequestIn,
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> AdoptionResultOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.template.adopt")
    cfg, summary = tt.adopt_template(
        session, ctx, auth_session.user_id, organization_id, school_id, template_version_id=payload.template_version_id,
        config_code=payload.config_code, name=payload.name, effective_from=payload.effective_from,
        effective_to=payload.effective_to, activate=payload.activate)
    return AdoptionResultOut(
        config_id=cfg.id, config_code=cfg.config_code, version_number=cfg.version_number, status=cfg.status,
        source_template_version_id=cfg.source_template_version_id,
        created=summary["created"], reused=summary["reused"])


@school_router.get("/adoptions", response_model=AdoptionRecordListOut)
def list_school_adoptions(
    organization_id: int, school_id: int, limit: int = Query(default=20, ge=1, le=100), offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> AdoptionRecordListOut:
    from app.academics.service import _require_school

    ctx = _ctx(session, auth_session, organization_id, "academic.template.adoptions")
    with service_transaction(session):
        _require_school(session, ctx, school_id, "academic.view")
        items, total = tt.list_school_adoptions(session, organization_id, school_id, limit=limit, offset=offset)
        return AdoptionRecordListOut(items=[_record(i) for i in items], total=total, limit=limit, offset=offset)
