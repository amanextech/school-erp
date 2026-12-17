"""Alembic environment. Runs with the migration identity only."""

from logging.config import fileConfig

from alembic import context

from app.db.base import Base
from app.db.config import migrator_settings
from app.db.engine import create_database_engine
from app.db.safety import validate_migration_target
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
from app.legal import models as _legal_models  # noqa: F401
from app.organizations import models as _organization_models  # noqa: F401
from app.platform import models as _platform_models  # noqa: F401
from app.policies import models as _policy_models  # noqa: F401
from app.governance import models as _governance_models  # noqa: F401
from app.legal_entity import models as _legal_entity_models  # noqa: F401
from app.documents import models as _document_models  # noqa: F401
from app.branding import models as _branding_models  # noqa: F401
from app.numbering import models as _numbering_models  # noqa: F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def include_name(name: str | None, type_: str, parent_names: dict) -> bool:
    # _t_ tables are disposable test objects, not part of the schema.
    return not (type_ == "table" and name is not None and name.startswith("_t_"))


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
    validate_migration_target(settings, env=env)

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
