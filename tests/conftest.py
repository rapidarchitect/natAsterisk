import os

import pytest

# Force sqlite before app modules cache settings/engine for local unit tests.
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///./test_natasterisk.db")
os.environ.setdefault("SESSION_SECRET", "test-secret")


@pytest.fixture
def anyio_backend():
    return "asyncio"
