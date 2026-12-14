---
name: veenakshara-database
description: MariaDB, SQLAlchemy, Alembic, database security and data integrity.
---
# Database Standards
- Follow existing MariaDB architecture and migration conventions.
- Preserve tenant isolation and least-privilege grants.
- Use parameterized queries and explicit transaction boundaries.
- Review indexes, constraints and query performance.
- Qualify migrations using disposable databases.
- Never modify the persistent database without approval.
- Preserve verified backups and recovery procedures.