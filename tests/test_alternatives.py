"""
Step 10: when nothing matches, the code (not the AI) finds the closest options.

The tests make the situation exact: they book everything at the wanted time,
so we know which alternative must come first.
"""

import json
from datetime import datetime, timedelta

from bookings import find_free_slots, find_open_games
from tools import run_tool

DAY = (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%d")


def book_all(db, where, params=()):
    db.execute(f"UPDATE slots SET status = 'booked' WHERE status = 'free' AND {where}", params)
    db.commit()


def free(db, field_id, day, hour):
    db.execute(
        "UPDATE slots SET status = 'free' WHERE field_id = ? AND start_time = ? AND status = 'booked'",
        (field_id, f"{day} {hour:02d}:00"),
    )
    db.commit()


def test_exact_match_has_no_alternatives():
    result = find_free_slots(date_from=DAY, date_to=DAY)
    assert result["results"] and "alternatives" not in result


def test_no_slot_at_19_but_one_at_20(db):
    # On DAY everything is booked, except Арена Младост (field 1) at 20:00.
    book_all(db, "date(start_time) = ?", (DAY,))
    free(db, 1, DAY, 20)

    result = find_free_slots(date_from=DAY, date_to=DAY, earliest_hour=19, latest_hour=19)

    assert result["results"] == []
    first = result["alternatives"][0]
    assert first["start_time"] == f"{DAY} 20:00"
    assert first["why_alternative"] == "1 hour(s) later"
    assert "alternatives" in result["note"]


def test_another_hour_comes_before_another_day(db):
    book_all(db, "date(start_time) = ?", (DAY,))
    free(db, 1, DAY, 21)  # same day, 2 hours later
    # the next day at 19:00 is free on some field (seed data), but it is "further away"

    result = find_free_slots(date_from=DAY, date_to=DAY, earliest_hour=19, latest_hour=19)

    assert result["alternatives"][0]["start_time"] == f"{DAY} 21:00"
    assert any("day(s)" in a["why_alternative"] for a in result["alternatives"])


def test_another_field_when_the_wanted_field_is_full(db):
    # Люлин (field 3) is fully booked on DAY, the other fields are not.
    book_all(db, "field_id = 3 AND date(start_time) = ?", (DAY,))
    free(db, 1, DAY, 19)

    result = find_free_slots(date_from=DAY, date_to=DAY, earliest_hour=19, latest_hour=19, field_name="Люлин")

    alternatives = result["alternatives"]
    assert alternatives
    same_time_other_field = [a for a in alternatives if a["start_time"] == f"{DAY} 19:00"]
    assert same_time_other_field and same_time_other_field[0]["why_alternative"] == "another field"


def test_alternatives_are_never_in_the_past(db):
    book_all(db, "1 = 1")  # everything booked
    today = datetime.now().strftime("%Y-%m-%d")
    db.execute("UPDATE slots SET status = 'free' WHERE id = (SELECT MIN(id) FROM slots)")
    db.commit()

    result = find_free_slots(date_from=today, date_to=today)

    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    assert all(a["start_time"] > now for a in result["alternatives"])


def test_nothing_near_says_so(db):
    book_all(db, "1 = 1")
    result = find_free_slots(date_from=DAY, date_to=DAY)
    assert result == {"results": [], "alternatives": [],
                      "note": "Nothing free near this time. Ask the user for another day or time."}


def test_at_most_five_alternatives(db):
    book_all(db, "date(start_time) = ? AND CAST(strftime('%H', start_time) AS INTEGER) = 19", (DAY,))
    result = find_free_slots(date_from=DAY, date_to=DAY, earliest_hour=19, latest_hour=19)
    assert 0 < len(result["alternatives"]) <= 5


# --- open games ---------------------------------------------------------------------

def test_open_game_on_another_day_and_create_hint():
    # Game 3 (Арена Младост, 4/12) is in 3 days at 18:00. Ask for the day before it.
    game_day = (datetime.now() + timedelta(days=3)).strftime("%Y-%m-%d")
    day_before = (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%d")

    result = find_open_games(players=5, date_from=day_before, date_to=day_before, earliest_hour=18, latest_hour=18)

    assert result["results"] == []
    games = [(a["game_id"], a["start_time"][:10]) for a in result["alternatives"]]
    assert (3, game_day) in games
    assert "propose_create_game" in result["note"]


def test_no_open_game_for_a_big_group_suggests_creating_one():
    result = find_open_games(players=11)
    assert result["results"] == [] and result["alternatives"] == []
    assert "propose_create_game" in result["note"]


def test_the_ai_gets_alternatives_through_the_tool(db):
    book_all(db, "date(start_time) = ?", (DAY,))
    free(db, 1, DAY, 20)
    args = {"date_from": DAY, "date_to": DAY, "earliest_hour": 19, "latest_hour": 19}

    result = json.loads(run_tool("search_free_slots", json.dumps(args), 1))

    assert result["alternatives"][0]["start_time"] == f"{DAY} 20:00"
