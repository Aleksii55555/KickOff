"""
Bug fix: a group of 12 was offered Футболна база Люлин, which takes only 10.

search_free_slots now has `players`: fields that are too small are left out,
also from the alternatives.
Fields: Арена Младост 12, Спорт Парк Лозенец 12, Футболна база Люлин 10.
"""

import json
from datetime import datetime, timedelta

from bookings import find_free_slots, search_free_slots
from tools import run_tool

LYULIN = "Футболна база Люлин"
DAY = (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%d")


def fields_in(results):
    return {r["field"] for r in results}


def test_without_players_all_fields_are_shown():
    assert LYULIN in fields_in(search_free_slots(limit=200))


def test_12_players_never_get_a_field_for_10():
    results = search_free_slots(players=12, limit=200)
    assert results and LYULIN not in fields_in(results)
    assert all(r["capacity"] >= 12 for r in results)


def test_10_players_can_play_on_every_field():
    assert LYULIN in fields_in(search_free_slots(players=10, limit=200))


def test_alternatives_also_fit_the_group(db):
    # On DAY only Люлин is free -> for 12 players nothing fits that day,
    # and Люлин must NOT appear as an "alternative".
    db.execute("UPDATE slots SET status = 'booked' WHERE status = 'free' AND field_id != 3 AND date(start_time) = ?",
               (DAY,))
    db.commit()

    result = find_free_slots(date_from=DAY, date_to=DAY, players=12)

    assert result["results"] == []
    assert result["alternatives"] and LYULIN not in fields_in(result["alternatives"])


def test_asking_for_lyulin_with_12_players_offers_another_field():
    result = find_free_slots(date_from=DAY, date_to=DAY, field_name="Люлин", players=12)

    assert result["results"] == []
    assert result["alternatives"]
    assert all("another field" in a["why_alternative"] for a in result["alternatives"])


def test_too_many_players_for_any_field():
    result = find_free_slots(players=20)
    assert result["results"] == [] and result["alternatives"] == []
    assert "biggest takes 12" in result["note"]


def test_the_ai_can_pass_players():
    result = json.loads(run_tool("search_free_slots", json.dumps({"players": 12}), 1))
    assert result["results"] and LYULIN not in fields_in(result["results"])


def test_impossible_number_of_players_is_rejected():
    result = json.loads(run_tool("search_free_slots", json.dumps({"players": 0}), 1))
    assert "Invalid arguments" in result["error"]
