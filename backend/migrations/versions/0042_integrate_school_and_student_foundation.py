"""Integrate the School/Trust (0036-0041) and Student Foundation (0999-0989) histories (INT-07).

A merge point only. Both chains are already activated on their own development databases and are
not changed. They touch different objects of the shared 0035 schema (the Student chain adds three
unique keys on academic_year, academic_section and curriculum_offering; the Acer chain does not
alter those tables) and seed disjoint permission codes, so no corrective DDL or data step is needed.

Before upgrading a database across this revision, the migrator needs CREATE and TRIGGER on
authorization_clock, academic_template and academic_template_version (provision-database.ps1);
0040 creates triggers.

Revision ID: 0042
Revises: 0041, 0989
Create Date: 2026-12-18
"""

revision = "0042"
down_revision = ("0041", "0989")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
