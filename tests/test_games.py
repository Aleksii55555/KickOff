"""
Step 7: open games - join, create, cancel - and the last free place.

Seed games (see seed.py):
    1  Арена Младост,      tomorrow 19:00,  organizer Мария (2),  7/12, deadline in 5 minutes
    2  Спорт Парк Лозенец, day after, 20:00, organizer Иван (3),  10/12
    3  Арена Младост,      in 3 days 18:00,  organizer Георги (4), 4/12
    4  Футболна база Люлин, in 4 days 19:00, organizer Мария (2),  6/10
"""

import json
import threading
from datetime import datetime, timedelta

import pytest

from actions import (
    ActionError,
    confirm_action,
    propose_book_field,
    propose_cancel_booking,
    propose_create_game,
    propose_join_game,
)
from bookings import get_my_bookings, search_free_slots, search_open_games
from tools import run_tool

ALEX, MARIA, IVAN, GEORGI = 1, 2, 3, 4


def do(propose, user_id, *args, **kwargs):
    """Propose + press Confirm, like the user would."""
    card = propose(user_id, *args, **kwargs)
    return confirm_action(card["action_id"], user_id)


def game(db, game_id):
    return db.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()


def booking_id(db, user_id, game_id):
    return db.execute(
        "SELECT id FROM bookings WHERE user_id = ? AND game_id = ? AND status = 'active'", (user_id, game_id)
    ).fetchone()["id"]


# --- join -----------------------------------------------------------------------

def test_join_a_7_of_12_game_makes_it_8_of_12(db):
    card = propose_join_game(ALEX, 1)
    assert card["details"]["Players"] == "7/12 → 8/12"
    assert game(db, 1)["joined"] == 7  # the card alone changes nothing

    result = confirm_action(card["action_id"], ALEX)

    assert result["ok"], result
    assert game(db, 1)["joined"] == 8
    [mine] = get_my_bookings(ALEX)
    assert mine["game_id"] == 1 and mine["seats"] == 1
    assert mine["price"] == 10.0  # 120 лв. / 12 players


def test_join_with_friends_pays_for_all_of_them(db):
    assert do(propose_join_game, ALEX, 3, players=3)["ok"]
    assert game(db, 3)["joined"] == 7
    assert get_my_bookings(ALEX)[0]["price"] == 30.0


def test_cannot_join_the_same_game_twice():
    assert do(propose_join_game, ALEX, 3)["ok"]
    with pytest.raises(ActionError, match="already in this game"):
        propose_join_game(ALEX, 3)


def test_organizer_is_already_in_their_game():
    with pytest.raises(ActionError, match="already in this game"):
        propose_join_game(MARIA, 1)


def test_not_enough_places_for_the_group():
    with pytest.raises(ActionError, match="only 2 left"):
        propose_join_game(ALEX, 2, players=3)


def test_cannot_join_after_the_deadline(db):
    db.execute("UPDATE games SET deadline = '2000-01-01 00:00' WHERE id = 3")
    db.commit()
    with pytest.raises(ActionError, match="not open"):
        propose_join_game(ALEX, 3)


def test_places_taken_between_card_and_click(db):
    alex_card = propose_join_game(ALEX, 2, players=2)  # 10/12, 2 free
    assert do(propose_join_game, GEORGI, 2, players=2)["ok"]  # Georgi is faster: 12/12

    result = confirm_action(alex_card["action_id"], ALEX)

    assert not result["ok"]
    assert game(db, 2)["joined"] == 12
    assert get_my_bookings(ALEX) == []


def test_last_free_place_two_people_at_the_same_moment(db):
    """Two users press Confirm at the same moment for the last place: exactly one gets it."""
    db.execute("UPDATE games SET joined = 11 WHERE id = 2")
    db.commit()
    cards = {ALEX: propose_join_game(ALEX, 2), GEORGI: propose_join_game(GEORGI, 2)}

    results = {}
    start_together = threading.Barrier(2)

    def press_confirm(user_id):
        start_together.wait()
        results[user_id] = confirm_action(cards[user_id]["action_id"], user_id)

    threads = [threading.Thread(target=press_confirm, args=(uid,)) for uid in cards]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(r["ok"] for r in results.values()) == [False, True]
    assert game(db, 2)["joined"] == 12  # never 13
    new_bookings = db.execute(
        "SELECT COUNT(*) FROM bookings WHERE game_id = 2 AND user_id IN (?, ?)", (ALEX, GEORGI)
    ).fetchone()[0]
    assert new_bookings == 1


# --- create ---------------------------------------------------------------------

def test_create_an_open_game_others_can_join(db):
    slot = search_free_slots()[0]
    card = propose_create_game(ALEX, slot["slot_id"], "Неделен мач", "beginner", players=3)
    assert card["details"]["Players"] == "3/" + str(slot_capacity(db, slot["slot_id"]))

    assert confirm_action(card["action_id"], ALEX)["ok"]

    new = db.execute("SELECT * FROM games WHERE organizer_id = ? AND name = 'Неделен мач'", (ALEX,)).fetchone()
    assert new["joined"] == 3 and new["status"] == "open"
    assert db.execute("SELECT status FROM slots WHERE id = ?", (slot["slot_id"],)).fetchone()[0] == "open_game"
    assert get_my_bookings(ALEX)[0]["i_am_organizer"] == 1
    assert new["id"] in [g["game_id"] for g in search_open_games(date_from=slot["start_time"][:10])]
    assert do(propose_join_game, MARIA, new["id"])["ok"]


def slot_capacity(db, slot_id):
    return db.execute(
        "SELECT capacity FROM fields JOIN slots ON slots.field_id = fields.id WHERE slots.id = ?", (slot_id,)
    ).fetchone()[0]


def test_deadline_is_24_hours_before_the_start():
    slot = search_free_slots(date_from=(datetime.now() + timedelta(days=4)).strftime("%Y-%m-%d"))[0]
    card = propose_create_game(ALEX, slot["slot_id"], "Мач", "advanced")
    start = datetime.strptime(slot["start_time"], "%Y-%m-%d %H:%M")
    assert card["details"]["Must be full by"] == (start - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M")


def test_full_team_should_book_the_whole_field_instead():
    slot = search_free_slots()[0]
    with pytest.raises(ActionError, match="whole field"):
        propose_create_game(ALEX, slot["slot_id"], "Мач", "beginner", players=12)


def test_cannot_create_a_game_that_starts_too_soon(db):
    soon = datetime.now() + timedelta(hours=1)
    slot_id = db.execute(
        "INSERT INTO slots (field_id, start_time, end_time) VALUES (1, ?, ?)",
        (soon.strftime("%Y-%m-%d %H:%M"), (soon + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M")),
    ).lastrowid
    db.commit()
    with pytest.raises(ActionError, match="too soon"):
        propose_create_game(ALEX, slot_id, "Мач", "beginner")


def test_slot_booked_before_the_game_is_confirmed():
    slot = search_free_slots()[0]
    game_card = propose_create_game(ALEX, slot["slot_id"], "Мач", "beginner")
    assert do(propose_book_field, MARIA, slot["slot_id"])["ok"]

    assert not confirm_action(game_card["action_id"], ALEX)["ok"]


# --- cancel ---------------------------------------------------------------------

def test_cancel_a_whole_field_frees_the_slot(db):
    slot = search_free_slots()[0]
    assert do(propose_book_field, ALEX, slot["slot_id"])["ok"]
    my_booking = get_my_bookings(ALEX)[0]["booking_id"]

    assert do(propose_cancel_booking, ALEX, my_booking)["ok"]

    assert db.execute("SELECT status FROM slots WHERE id = ?", (slot["slot_id"],)).fetchone()[0] == "free"
    assert get_my_bookings(ALEX) == []


def test_a_player_leaves_and_frees_their_places(db):
    assert do(propose_join_game, ALEX, 3, players=2)["ok"]
    assert game(db, 3)["joined"] == 6

    assert do(propose_cancel_booking, ALEX, booking_id(db, ALEX, 3))["ok"]

    assert game(db, 3)["joined"] == 4
    assert game(db, 3)["status"] == "open"


def test_organizer_cancels_the_game_for_everyone(db):
    assert do(propose_join_game, ALEX, 3)["ok"]
    card = propose_cancel_booking(GEORGI, booking_id(db, GEORGI, 3))
    assert "whole game is cancelled" in card["details"]["Warning"]

    assert confirm_action(card["action_id"], GEORGI)["ok"]

    assert game(db, 3)["status"] == "cancelled"
    assert get_my_bookings(ALEX) == []  # Alex's place is cancelled too
    slot_id = game(db, 3)["slot_id"]
    assert db.execute("SELECT status FROM slots WHERE id = ?", (slot_id,)).fetchone()[0] == "free"


def test_cannot_cancel_someone_elses_booking(db):
    marias = booking_id(db, MARIA, 1)
    with pytest.raises(ActionError, match="no booking with this id"):
        propose_cancel_booking(ALEX, marias)


def test_cannot_cancel_twice(db):
    assert do(propose_join_game, ALEX, 3)["ok"]
    mine = booking_id(db, ALEX, 3)
    first = propose_cancel_booking(ALEX, mine)
    second = propose_cancel_booking(ALEX, mine)  # two cards for the same booking

    assert confirm_action(first["action_id"], ALEX)["ok"]
    assert not confirm_action(second["action_id"], ALEX)["ok"]
    assert game(db, 3)["joined"] == 4  # not 3


# --- through run_tool, as the AI calls it -------------------------------------------

def call(name, args, user_id=ALEX):
    return json.loads(run_tool(name, json.dumps(args), user_id))


def test_ai_join_shows_a_card():
    result = call("propose_join_game", {"game_id": 3, "players": 2})
    assert result["status"] == "waiting_for_user_confirmation"


@pytest.mark.parametrize("args", [
    {"slot_id": 1, "name": "Мач", "level": "pro"},           # not one of the levels
    {"slot_id": 1, "name": "x" * 41, "level": "beginner"},   # name too long
    {"slot_id": 1, "name": "", "level": "beginner"},         # empty name
    {"slot_id": 1, "level": "beginner"},                     # no name
])
def test_ai_create_game_bad_arguments(args):
    assert "Invalid arguments" in call("propose_create_game", args)["error"]


def test_ai_cancel_of_someone_elses_booking_is_an_error(db):
    result = call("propose_cancel_booking", {"booking_id": booking_id(db, MARIA, 1)})
    assert "no booking" in result["error"]
