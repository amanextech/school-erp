"""Disposable closure seed script for FRONTEND-REGRESSION-REMEDIATION-001.

Seeds >20 active Platform Operators, >20 Operator Invitations, Campus & School-Campus
assignments, and populated Approval Requests across all 6 statuses into the disposable
database only. Refuses to run unless SCHOOL_ERP_DISPOSABLE == "1".
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import sys
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

if os.environ.get("SCHOOL_ERP_DISPOSABLE") != "1":
    sys.exit("Refusing to run seed-closure.py outside disposable environment.")

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.authz.context import PlatformContext
from app.approvals.models import ApprovalDecision, ApprovalRequest
from app.authz.models import OrganizationMembership, UserAccount
from app.db.config import migrator_settings
from app.db.engine import create_database_engine
from app.legal.models import PrivacyRequest, PrivacyRequestEvent
from app.organizations.models import (
    Campus,
    School,
    SchoolCampusAssignment,
)
from app.organizations.service import create_organization
from app.platform.models import (
    PlatformOperator,
    PlatformOperatorInvitation,
    PlatformOperatorInvitationRole,
    PlatformRoleAssignment,
)


def main() -> None:
    now = datetime.now(UTC).replace(tzinfo=None)
    engine = create_database_engine(migrator_settings())
    with Session(engine, expire_on_commit=False) as db:
        owner = db.scalar(select(PlatformOperator).limit(1))
        if owner is None:
            sys.exit("Bootstrapped Platform Owner not found.")
        owner_id = owner.user_id
        owner_user = db.get(UserAccount, owner_id)
        if owner_user is not None and owner_user.email_verified_at is None:
            owner_user.email_verified_at = now

        # 1. Seed 22 active Platform Operators (total >= 23 > PAGE_SIZE=20)
        for i in range(1, 23):
            email = f"seed.op.{i:02d}@synthetic.example"
            user = UserAccount(
                username=f"seed.op.{i:02d}",
                login_email=email,
                email_verified_at=now,
                first_name="Seed",
                last_name=f"Operator {i:02d}",
                account_status="ACTIVE",
            )
            db.add(user)
            db.flush()
            op = PlatformOperator(
                user_id=user.id,
                status="ACTIVE",
            )
            db.add(op)
            db.flush()
            db.add(
                PlatformRoleAssignment(
                    operator_id=op.id,
                    role_code="PLATFORM_SUPPORT",
                    status="ACTIVE",
                )
            )

        # 2. Seed 22 Platform Operator Invitations (total >= 22 > PAGE_SIZE=20)
        for i in range(1, 23):
            raw_token = secrets.token_bytes(32)
            inv = PlatformOperatorInvitation(
                invited_email=f"seed.inv.{i:02d}@synthetic.example",
                status="PENDING",
                token_hash=hashlib.sha256(raw_token).digest(),
                invited_by_user_id=owner_id,
                expires_at=now + timedelta(hours=48),
                delivery_status="DISPATCHED",
                delivery_attempts=1,
                last_delivery_attempt_at=now,
            )
            db.add(inv)
            db.flush()
            db.add(
                PlatformOperatorInvitationRole(
                    invitation_id=inv.id,
                    role_code="PLATFORM_SUPPORT",
                )
            )

        db.commit()

        # 3. Seed Trust (via service so system roles are seeded!) + 2 Schools + 2 Campuses + 6 Approvals
        trust = create_organization(
            db,
            PlatformContext(actor_user_id=owner_id, correlation_id=str(uuid.uuid4())),
            legal_name="Seed Closure Trust",
            display_name="Seed Closure Trust",
            timezone="Asia/Kolkata",
        )

        requester = UserAccount(
            username="seed.trust.req",
            login_email="seed.trust.req@synthetic.example",
            email_verified_at=now,
            first_name="Seed",
            last_name="Requester",
            account_status="ACTIVE",
        )
        approver = UserAccount(
            username="seed.trust.app",
            login_email="seed.trust.app@synthetic.example",
            email_verified_at=now,
            first_name="Seed",
            last_name="Approver",
            account_status="ACTIVE",
        )
        db.add_all([requester, approver])
        db.flush()

        db.add_all([
            OrganizationMembership(
                organization_id=trust.id,
                user_id=requester.id,
                membership_status="ACTIVE",
                joined_at=now,
            ),
            OrganizationMembership(
                organization_id=trust.id,
                user_id=approver.id,
                membership_status="ACTIVE",
                joined_at=now,
            ),
        ])

        alpha = School(
            organization_id=trust.id,
            organization_type="TRUST",
            school_code="SAS-01",
            legal_name="Seed Alpha School",
            display_name="Seed Alpha School",
            status="ACTIVE",
        )
        beta = School(
            organization_id=trust.id,
            organization_type="TRUST",
            school_code="SBS-02",
            legal_name="Seed Beta School",
            display_name="Seed Beta School",
            status="ACTIVE",
        )
        db.add_all([alpha, beta])
        db.flush()

        north = Campus(
            organization_id=trust.id,
            campus_code="CAMP-N",
            name="Seed North Campus",
            address_json={"city": "Bengaluru", "state": "Karnataka"},
            status="ACTIVE",
        )
        south = Campus(
            organization_id=trust.id,
            campus_code="CAMP-S",
            name="Seed South Campus",
            address_json={"city": "Mysuru", "state": "Karnataka"},
            status="ACTIVE",
        )
        db.add_all([north, south])
        db.flush()

        db.add_all([
            SchoolCampusAssignment(
                organization_id=trust.id,
                school_id=alpha.id,
                campus_id=north.id,
                starts_on=date.today(),
                status="ACTIVE",
            ),
            SchoolCampusAssignment(
                organization_id=trust.id,
                school_id=beta.id,
                campus_id=south.id,
                starts_on=date.today(),
                status="ACTIVE",
            ),
        ])

        statuses = [
            ("PENDING", None, now + timedelta(days=5), "Pending concession"),
            ("PENDING", None, now - timedelta(hours=2), "Overdue effective-expired request"),
            ("APPROVED", approver.id, now + timedelta(days=5), "Approved concession"),
            ("REJECTED", approver.id, now + timedelta(days=5), "Rejected concession"),
            ("CANCELLED", None, now + timedelta(days=5), "Cancelled concession"),
            ("EXPIRED", None, now - timedelta(days=1), "Explicitly expired request"),
        ]
        for st, decider_id, exp_at, reason in statuses:
            req = ApprovalRequest(
                organization_id=trust.id,
                scope_type="SCHOOL",
                school_id=alpha.id,
                request_type="FEE_CONCESSION",
                target_kind="STUDENT",
                target_id=101,
                requested_action="APPLY_CONCESSION",
                payload_json={"percent": 15},
                reason=reason,
                required_permission="organization.manage",
                requested_by_user_id=requester.id,
                status=st,
                expires_at=exp_at,
                decided_at=now if decider_id else None,
                decided_by_user_id=decider_id,
                decision_remarks="Seeded decision" if decider_id else None,
                correlation_id=str(uuid.uuid4()),
            )
            db.add(req)
            if decider_id:
                db.flush()
                db.add(
                    ApprovalDecision(
                        organization_id=trust.id,
                        approval_request_id=req.id,
                        actor_user_id=decider_id,
                        decision=st,
                        remarks="Seeded decision",
                    )
                )

        # 4. Seed 1 institutional PrivacyRequest on Seed Closure Trust for QA-P3-002
        priv_req = PrivacyRequest(
            reference="PRSEED000001",
            user_id=requester.id,
            category="CORRECTION",
            processing_context="INSTITUTIONAL",
            organization_id=trust.id,
            details="Seeded institutional privacy correction request",
            status="SUBMITTED",
            request_key=str(uuid.uuid4()),
        )
        db.add(priv_req)
        db.flush()
        db.add(
            PrivacyRequestEvent(
                request_id=priv_req.id,
                actor_type="REQUESTER",
                actor_user_id=requester.id,
                from_status=None,
                to_status="SUBMITTED",
                note=None,
                correlation_id=str(uuid.uuid4()),
            )
        )

        db.commit()

    capture_dir = os.environ.get("SCHOOL_ERP_DELIVERY_CAPTURE_DIR")
    if capture_dir:
        meta = {
            "trustId": trust.id,
            "alphaSchoolId": alpha.id,
            "betaSchoolId": beta.id,
            "northCampusId": north.id,
            "southCampusId": south.id,
        }
        Path(capture_dir, "seed-closure.json").write_text(json.dumps(meta), encoding="utf-8")
    print(f"Seeded closure fixtures: trust={trust.id} alpha={alpha.id} beta={beta.id}")


if __name__ == "__main__":
    main()
