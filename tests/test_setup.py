"""Checks that the test setup works: temporary database, seed data, tools."""

import json

import database
import seed
from tools import TOOLS, run_tool


def test_tests_use_a_temporary_database():
    assert "kickoff-test-" in database.DB_PATH


def test_seed_data_is_there(db):
    assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 4
    assert db.execute("SELECT COUNT(*) FROM fields").fetchone()[0] == 24


def test_every_sofia_district_has_a_field(db):
    districts = ["Средец", "Красно село", "Възраждане", "Оборище", "Сердика", "Подуяне", "Слатина",
                 "Изгрев", "Лозенец", "Триадица", "Красна поляна", "Илинден", "Надежда", "Искър",
                 "Младост", "Студентски", "Витоша", "Овча купел", "Люлин", "Връбница", "Нови Искър",
                 "Кремиковци", "Панчарево", "Банкя"]
    places = " ".join(row[0] + " " + row[1] for row in db.execute("SELECT name, address FROM fields"))
    assert [d for d in districts if d not in places] == []


def test_every_tool_has_a_name():
    names = [tool["function"]["name"] for tool in TOOLS]
    assert "search_rules" in names


def test_unknown_tool_gives_an_error_not_a_crash():
    assert "error" in json.loads(run_tool("delete_everything", "{}", user_id=1))


def test_winter_data_for_january_and_february():
    seed.seed(winter=True)  # before opening the database: Windows cannot delete an open file
    db = database.get_connection()
    year = seed._winter_year()
    months = db.execute(
        "SELECT DISTINCT strftime('%m', start_time) FROM slots WHERE strftime('%Y', start_time) = ?",
        (str(year),),
    ).fetchall()
    assert {"01", "02"} <= {row[0] for row in months}
    # Every reservation is on a slot that is really taken, and no game is overfull.
    assert db.execute(
        "SELECT COUNT(*) FROM bookings JOIN slots ON slots.id = bookings.slot_id WHERE slots.status = 'free'"
    ).fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM games WHERE joined > capacity").fetchone()[0] == 0
    for game_id, joined in db.execute("SELECT id, joined FROM games").fetchall():
        seats = db.execute("SELECT SUM(seats) FROM bookings WHERE game_id = ?", (game_id,)).fetchone()[0]
        assert seats == joined
    # The demo users have reservations and games in the winter.
    winter = db.execute(
        "SELECT COUNT(*) FROM bookings JOIN slots ON slots.id = bookings.slot_id WHERE start_time >= ?",
        (f"{year}-01-01",),
    ).fetchone()[0]
    assert winter >= 20
    db.close()
