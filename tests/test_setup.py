"""Checks that the test setup works: temporary database, seed data, tools."""

import json

import database
from tools import TOOLS, run_tool


def test_tests_use_a_temporary_database():
    assert "kickoff-test-" in database.DB_PATH


def test_seed_data_is_there(db):
    assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 4
    assert db.execute("SELECT COUNT(*) FROM fields").fetchone()[0] == 3


def test_every_tool_has_a_name():
    names = [tool["function"]["name"] for tool in TOOLS]
    assert "search_rules" in names


def test_unknown_tool_gives_an_error_not_a_crash():
    assert "error" in json.loads(run_tool("delete_everything", "{}", user_id=1))
