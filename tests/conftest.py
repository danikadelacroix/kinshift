"""Test fixtures.

The tests run against a real Postgres, because the things under test (row
locks, SKIP LOCKED, row-level security) do not exist in a fake. Each test run
starts its own throwaway server in a temporary directory, so it needs nothing
set up beforehand and touches no other database.
"""

import os
import shutil
import socket
import subprocess
import sys
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest

from kinshift import tenants
from kinshift.db import Database

ROOT = Path(__file__).resolve().parent.parent
START = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)

# The owner's key lives in `.env` on the laptop, and `Settings()` reads that
# file. A value in the environment wins over the file, so these four empty ones
# mean no test can reach a model, or spend money, whatever the file holds. A
# test that wants a model passes its own values to `Settings(...)`.
for _name in ("API_KEY", "MODEL", "WRITER_MODEL", "BASE_URL"):
    os.environ[f"KINSHIFT_LLM_{_name}"] = ""


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="session")
def database_urls(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, str]]:
    for tool in ("initdb", "pg_ctl", "psql"):
        if shutil.which(tool) is None:
            pytest.exit(f"{tool} not found. Install PostgreSQL 16 to run the tests.")

    data = tmp_path_factory.mktemp("pg")
    port = _free_port()
    # Postgres refuses to start if the shell's locale is unset or invalid.
    pg_env = {**os.environ, "LC_ALL": "C"}
    subprocess.run(
        ["initdb", "-D", str(data), "-U", "postgres", "--auth=trust", "-E", "UTF8", "--no-locale"],
        check=True, capture_output=True, env=pg_env,
    )
    subprocess.run(
        ["pg_ctl", "-D", str(data), "-l", str(data / "server.log"), "-w",
         "-o", f"-p {port} -c listen_addresses=localhost -c unix_socket_directories=''",
         "start"],
        check=True, capture_output=True, env=pg_env,
    )
    try:
        subprocess.run(
            ["psql", "-h", "localhost", "-p", str(port), "-U", "postgres", "-d", "postgres",
             "-q", "-v", "ON_ERROR_STOP=1",
             "-c", "CREATE ROLE kinshift_owner LOGIN",
             "-c", "CREATE ROLE kinshift_app LOGIN",
             "-c", "CREATE DATABASE kinshift OWNER kinshift_owner"],
            check=True, capture_output=True,
        )
        urls = {
            "app": f"postgresql+asyncpg://kinshift_app@localhost:{port}/kinshift",
            "owner": f"postgresql+asyncpg://kinshift_owner@localhost:{port}/kinshift",
        }
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            check=True, capture_output=True, cwd=ROOT,
            env={**os.environ, "KINSHIFT_MIGRATIONS_URL": urls["owner"]},
        )
        yield urls
    finally:
        subprocess.run(["pg_ctl", "-D", str(data), "-m", "immediate", "stop"],
                       check=False, capture_output=True)


@pytest.fixture
async def db(database_urls: dict[str, str]) -> AsyncIterator[Database]:
    """Connects as the app role, exactly as the real application does."""
    database = Database(database_urls["app"], pooled=False)
    yield database
    await database.dispose()


@pytest.fixture
async def tenant(db: Database) -> AsyncIterator[UUID]:
    """A tenant whose clock stands still at START until a test moves it."""
    async with db.transaction() as conn:
        tenant_id = await tenants.create(
            conn, name="Test agency", kind="test", clock_mode="manual", manual_now=START,
            settings={"debounce_seconds": 5},
        )
    yield tenant_id
    async with db.transaction() as conn:
        await tenants.delete(conn, tenant_id)
