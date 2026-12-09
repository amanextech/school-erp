"""Transaction behaviour through the real FastAPI dependency."""

from collections.abc import Iterator

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import session as db_session
from app.db.config import DatabaseSettings

pytestmark = pytest.mark.integration


@pytest.fixture
def client(
    monkeypatch: pytest.MonkeyPatch,
    app_test_settings: DatabaseSettings,
    app_engine: Engine,
    scratch_table: str,
) -> Iterator[TestClient]:
    monkeypatch.setenv("SCHOOL_ERP_DB_NAME", app_test_settings.database)
    db_session.dispose_engine()
    api = FastAPI()
    insert = text(f"INSERT INTO {scratch_table} (id) VALUES (:id)")
    seen: list[Session] = []

    @api.post("/{mode}/{row_id}")
    def write(mode: str, row_id: int, session: Session = Depends(db_session.get_session)) -> int:
        seen.append(session)
        session.execute(insert, {"id": row_id})
        if mode == "commit":
            session.commit()
        elif mode == "rollback":
            session.rollback()
        elif mode == "raise":
            raise RuntimeError("service failure")
        elif mode == "duplicate":
            session.execute(insert, {"id": row_id})
        return len({id(item) for item in seen})

    with TestClient(api, raise_server_exceptions=False) as test_client:
        yield test_client
    db_session.dispose_engine()


def _ids(engine: Engine, table: str) -> list[int]:
    with engine.connect() as connection:
        return list(connection.scalars(text(f"SELECT id FROM {table} ORDER BY id")))


def test_only_explicit_commits_persist(
    client: TestClient, app_engine: Engine, scratch_table: str
) -> None:
    assert client.post("/commit/1").status_code == 200
    assert client.post("/rollback/2").status_code == 200
    assert client.post("/forgot-to-commit/3").status_code == 200
    assert client.post("/raise/4").status_code == 500
    assert _ids(app_engine, scratch_table) == [1]


def test_failed_statement_leaves_nothing_behind_and_pool_recovers(
    client: TestClient, app_engine: Engine, scratch_table: str
) -> None:
    response = client.post("/duplicate/5")
    assert response.status_code == 500
    assert _ids(app_engine, scratch_table) == []
    assert client.post("/commit/5").status_code == 200
    assert _ids(app_engine, scratch_table) == [5]


def test_sessions_are_per_request_and_connections_are_released(client: TestClient) -> None:
    client.post("/commit/6")
    client.post("/raise/7")
    assert client.post("/commit/8").json() == 3  # three requests, three distinct sessions
    assert db_session.get_engine().pool.checkedout() == 0


def test_context_manager_transaction_rolls_back_on_error(
    client: TestClient, app_engine: Engine, scratch_table: str
) -> None:
    with db_session.get_session_factory()() as session:
        with pytest.raises(IntegrityError):
            with session.begin():
                for _ in range(2):
                    session.execute(text(f"INSERT INTO {scratch_table} (id) VALUES (9)"))
    assert _ids(app_engine, scratch_table) == []
