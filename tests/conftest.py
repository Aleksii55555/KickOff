"""
Shared test setup.

The tests NEVER touch the real database: before anything is imported we point
KICKOFF_DB to a temporary file, and every test starts from fresh seed data.

Run all tests:   py -m pytest
"""

import os
import tempfile

os.environ["KICKOFF_DB"] = os.path.join(tempfile.mkdtemp(prefix="kickoff-test-"), "test.db")

import pytest  # noqa: E402

import seed  # noqa: E402
from database import get_connection  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db():
    """A new database with the normal test data before every test."""
    seed.seed()
    yield


@pytest.fixture
def db():
    """A connection for checking what is really in the database."""
    conn = get_connection()
    yield conn
    conn.close()
