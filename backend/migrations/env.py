"""Alembic environment. Runs with the migration identity only."""

from logging.config import fileConfig

from alembic import context

from app.db.base import Base
from app.db.config import EnvironmentClass, environment_class, migrator_settings
from app.db.engine import create_database_engine
from app.db.migration_graph import HeadState, analyze_heads
from app.db.safety import UnsafeTargetError, validate_migration_target
# Importing the model modules registers their tables.
from app.academics import models as _academic_models  # noqa: F401
from app.academics import extended_models as _academic_extended_models  # noqa: F401
from app.academics import planning_models as _academic_planning_models  # noqa: F401
from app.academics import rollover_models as _academic_rollover_models  # noqa: F401
from app.bulk_data import models as _bulk_data_models  # noqa: F401
from app.facilities import models as _facility_models  # noqa: F401
from app.approvals import models as _approval_models  # noqa: F401
from app.audit import models as _audit_models  # noqa: F401
from app.authn import models as _authn_models  # noqa: F401
from app.authz import models as _authz_models  # noqa: F401
from app.entitlements import models as _entitlement_models  # noqa: F401
from app.legal import models as _legal_models  # noqa: F401
from app.organizations import models as _organization_models  # noqa: F401
from app.platform import models as _platform_models  # noqa: F401
from app.policies import models as _policy_models  # noqa: F401
from app.governance import models as _governance_models  # noqa: F401
from app.legal_entity import models as _legal_entity_models  # noqa: F401
from app.documents import models as _document_models  # noqa: F401
from app.branding import models as _branding_models  # noqa: F401
from app.numbering import models as _numbering_models  # noqa: F401

# STUDENT FOUNDATION (ASUS workstream; keep this block together for integration)
from app.students import models as _student_models  # noqa: F401
from app.teaching import models as _teaching_models  # noqa: F401
from app.students import register_models as _student_register_models  # noqa: F401
from app.students import enrollment_models as _student_enrollment_models  # noqa: F401
from app.students import academic_ops_models as _student_academic_ops_models  # noqa: F401
from app.students import relationship_models as _student_relationship_models  # noqa: F401
from app.students import lifecycle_models as _student_lifecycle_models  # noqa: F401
from app.students import governance_models as _student_governance_models  # noqa: F401
from app.students import regulatory_models as _student_regulatory_models  # noqa: F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def include_name(name: str | None, type_: str, parent_names: dict) -> bool:
    # _t_ tables are disposable test objects, not part of the schema.
    return not (type_ == "table" and name is not None and name.startswith("_t_"))


def _refuse_ambiguous_persistent_graph(env) -> None:
    """Persistent and staging/UAT databases only migrate from one unambiguous history (PAR-003, UAT-AD-003).

    Parallel workstream heads are legitimate on a development branch and are rehearsed on
    disposable databases, but they are never applied to a persistent or staging database until
    a reviewed merge revision has integrated them.
    """
    if environment_class(env) is EnvironmentClass.DISPOSABLE_VERIFICATION:
        return
    analysis = analyze_heads(context.script)
    if analysis.state is not HeadState.SINGLE:
        raise UnsafeTargetError(
            "Refusing to migrate a persistent or staging database from an ambiguous or invalid "
            f"migration graph. {analysis.describe()}"
        )


def run_offline() -> None:
    context.configure(
        dialect_name="mariadb", target_metadata=Base.metadata, literal_binds=True
    )
    with context.begin_transaction():
        context.run_migrations()


def run_online() -> None:
    # Tests pass settings explicitly; the command line uses the environment.
    settings = config.attributes.get("settings") or migrator_settings()
    env = config.attributes.get("env")
    approval = validate_migration_target(settings, env=env)
    _refuse_ambiguous_persistent_graph(env)
    if approval is not None:
        head = analyze_heads(context.script).heads[0]
        if approval.target_revision != head:
            raise UnsafeTargetError(
                f"Refusing to migrate staging database: approval manifest target_revision "
                f"{approval.target_revision!r} does not match single Alembic head {head!r}."
            )

    engine = create_database_engine(settings, pooled=False)
    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=Base.metadata,
                compare_type=True,
                include_name=include_name,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_offline()
else:
    run_online()
