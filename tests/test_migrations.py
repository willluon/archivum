"""Migration downgrade policy (ADR-0013): a downgrade refuses rather than
destroy canonical data. Each test runs Alembic against its own scratch
database, so the shared test database is never migrated. Skips without
PostgreSQL.
"""

import io
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from archivum.db import database_url
from archivum.identity import ROOT_ENTRY_ID, ensure_user_principal
from archivum.repository import RepositoryService


@pytest.fixture
def scratch_url(engine, monkeypatch):
    """An empty database for this test; DATABASE_URL points Alembic at it."""
    name = f"archivum_migrations_{uuid.uuid4().hex[:12]}"
    admin = create_engine(database_url(), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = make_url(database_url()).set(database=name).render_as_string(hide_password=False)
    monkeypatch.setenv("DATABASE_URL", url)
    yield url
    try:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
    finally:
        admin.dispose()


_REPO_ROOT = Path(__file__).resolve().parent.parent


def _alembic():
    cfg = Config(str(_REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(_REPO_ROOT / "migrations"))
    return cfg


def _current(url) -> str | None:
    eng = create_engine(url)
    try:
        with eng.connect() as conn:
            exists = conn.execute(text("SELECT to_regclass('alembic_version')")).scalar()
            if exists is None:
                return None
            return conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
    finally:
        eng.dispose()


def test_empty_database_round_trips(scratch_url):
    cfg = _alembic()
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    assert _current(scratch_url) is None
    command.upgrade(cfg, "head")


def test_downgrade_refuses_to_delete_single_version_documents(scratch_url, store):
    """The ADR-0013 hole: an archive with only single-version documents, no
    metadata and an idle queue passed every later guard, and 0002 then
    dropped everything. The octet-stream MIME type matters: no processor
    supports it, so no job is pending and 0006 does not refuse first."""
    cfg = _alembic()
    command.upgrade(cfg, "head")
    head = _current(scratch_url)
    eng = create_engine(scratch_url)
    try:
        actor = ensure_user_principal(eng, "migration-test")
        RepositoryService(eng, store).ingest_document(
            actor, ROOT_ENTRY_ID, io.BytesIO(b"keep me synthetic"), "keep.bin"
        )
    finally:
        eng.dispose()

    with pytest.raises(Exception, match="refusing to downgrade 0002"):
        command.downgrade(cfg, "base")

    # One transaction for the whole run: nothing was downgraded
    assert _current(scratch_url) == head
    eng = create_engine(scratch_url)
    try:
        with eng.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM documents")).scalar() == 1
    finally:
        eng.dispose()
