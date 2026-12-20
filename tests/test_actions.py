"""
Step 5: booking a whole field with human approval.

The AI can only PROPOSE. These tests check that the server is the one that
decides: owner, expiry, double clicks, a slot taken in the meantime, prices.
"""

import json

import pytest

from actions import ActionError, confirm_action, list_pending, propose_book_field, reject_action
from bookings import search_free_slots
from tools import run_tool

ALEX, MARIA = 1, 2


def a_free_slot():
    return search_free_slots()[0]


def slot_status(db, slot_id):
    return db.execute("SELECT status FROM slots WHERE id = ?", (slot_id,)).fetchone()["status"]


def bookings_of(db, user_id):
    return db.execute(
        "SELECT * FROM bookings WHERE user_id = ? AND status = 'active'", (user_id,)
    ).fetchall()


def test_proposal_only_shows_a_card_and_changes_nothing(db):
    slot = a_free_slot()
    card = propose_book_field(ALEX, slot["slot_id"])

    assert slot_status(db, slot["slot_id"]) == "free"
    assert bookings_of(db, ALEX) == []
    assert card["details"]["Price"] == f"{slot['price']:.2f} лв."  # price from the database
    assert [c["action_id"] for c in list_pending(ALEX)] == [card["action_id"]]
    assert list_pending(MARIA) == []  # Maria does not see Alex's card


def test_confirm_books_the_slot_with_the_price_from_the_database(db):
    slot = a_free_slot()
    card = propose_book_field(ALEX, slot["slot_id"])

    result = confirm_action(card["action_id"], ALEX)

    assert result["ok"], result
    assert slot_status(db, slot["slot_id"]) == "booked"
    [booking] = bookings_of(db, ALEX)
    assert booking["slot_id"] == slot["slot_id"]
    assert booking["price"] == slot["price"]
    assert list_pending(ALEX) == []


def test_another_user_cannot_confirm_my_card(db):
    slot = a_free_slot()
    card = propose_book_field(ALEX, slot["slot_id"])

    result = confirm_action(card["action_id"], MARIA)

    assert not result["ok"]
    assert "does not exist" in result["message"]  # same answer as for a wrong id
    assert slot_status(db, slot["slot_id"]) == "free"
    assert len(list_pending(ALEX)) == 1  # Alex can still confirm it


def test_double_click_books_only_once(db):
    card = propose_book_field(ALEX, a_free_slot()["slot_id"])

    first = confirm_action(card["action_id"], ALEX)
    second = confirm_action(card["action_id"], ALEX)

    assert first["ok"] and not second["ok"]
    assert len(bookings_of(db, ALEX)) == 1


def test_expired_card_cannot_be_confirmed(db):
    slot = a_free_slot()
    card = propose_book_field(ALEX, slot["slot_id"])
    db.execute("UPDATE pending_actions SET expires_at = '2000-01-01 00:00' WHERE id = ?", (card["action_id"],))
    db.commit()

    result = confirm_action(card["action_id"], ALEX)

    assert not result["ok"] and "expired" in result["message"]
    assert slot_status(db, slot["slot_id"]) == "free"


def test_slot_taken_between_card_and_click(db):
    slot = a_free_slot()
    card = propose_book_field(ALEX, slot["slot_id"])
    # Someone else books the same slot first.
    db.execute("UPDATE slots SET status = 'booked' WHERE id = ?", (slot["slot_id"],))
    db.commit()

    result = confirm_action(card["action_id"], ALEX)

    assert not result["ok"] and "taken" in result["message"]
    assert bookings_of(db, ALEX) == []
    assert list_pending(ALEX) == []  # the failed card disappears


def test_two_cards_for_the_same_slot_only_one_wins(db):
    slot = a_free_slot()
    alex_card = propose_book_field(ALEX, slot["slot_id"])
    maria_card = propose_book_field(MARIA, slot["slot_id"])

    assert confirm_action(alex_card["action_id"], ALEX)["ok"]
    assert not confirm_action(maria_card["action_id"], MARIA)["ok"]


def test_cancel_removes_the_card(db):
    slot = a_free_slot()
    card = propose_book_field(ALEX, slot["slot_id"])

    reject_action(card["action_id"], ALEX)

    assert list_pending(ALEX) == []
    assert not confirm_action(card["action_id"], ALEX)["ok"]
    assert slot_status(db, slot["slot_id"]) == "free"


def test_cannot_propose_a_booked_slot(db):
    booked = db.execute("SELECT id FROM slots WHERE status = 'booked' LIMIT 1").fetchone()["id"]
    with pytest.raises(ActionError):
        propose_book_field(ALEX, booked)


def test_cannot_propose_a_slot_that_does_not_exist():
    with pytest.raises(ActionError):
        propose_book_field(ALEX, 999999)


def test_at_most_three_open_cards_per_user():
    slots = search_free_slots()[:4]
    cards = [propose_book_field(ALEX, s["slot_id"]) for s in slots]

    open_ids = [c["action_id"] for c in list_pending(ALEX)]
    assert len(open_ids) == 3
    assert cards[0]["action_id"] not in open_ids  # the oldest one was dropped


# --- through run_tool, exactly as the AI calls it --------------------------------

def call(name, args, user_id=ALEX):
    return json.loads(run_tool(name, json.dumps(args), user_id))


def test_tool_proposal_says_nothing_is_done_yet(db):
    slot = a_free_slot()
    result = call("propose_book_field", {"slot_id": slot["slot_id"]})

    assert result["status"] == "waiting_for_user_confirmation"
    assert slot_status(db, slot["slot_id"]) == "free"


@pytest.mark.parametrize("args", [
    {"slot_id": 1, "price": 0},          # the AI tries to set its own price
    {"slot_id": 1, "user_id": 2},        # the AI tries to act as another user
    {},                                  # slot_id missing
    {"slot_id": "the cheapest one"},     # not a number
])
def test_tool_rejects_bad_arguments(args):
    result = call("propose_book_field", args)
    assert "Invalid arguments" in result["error"]
    assert list_pending(ALEX) == []


@pytest.mark.parametrize("args", [
    {"earliest_hour": 25},
    {"date_from": "2026-02-30"},
    {"field_name": "x" * 61},
])
def test_search_rejects_impossible_values(args):
    assert "Invalid arguments" in call("search_free_slots", args)["error"]


def test_search_accepts_normal_arguments():
    result = call("search_free_slots", {"earliest_hour": "18", "date_from": None})
    assert result["results"]  # "18" as text is fine, it becomes 18


def test_broken_json_from_the_ai_gives_an_error_not_a_crash():
    assert "error" in json.loads(run_tool("search_free_slots", "{not json", ALEX))


# --- the price changed between the card and the click ----------------------------

def set_price(db, slot_id, price):
    db.execute("UPDATE fields SET price_per_hour = ? WHERE id = (SELECT field_id FROM slots WHERE id = ?)",
               (price, slot_id))
    db.commit()


def test_new_price_at_confirm_shows_a_new_card_and_books_nothing(db):
    slot = a_free_slot()
    old_card = propose_book_field(ALEX, slot["slot_id"])
    set_price(db, slot["slot_id"], slot["price"] + 30)

    result = confirm_action(old_card["action_id"], ALEX)

    assert not result["ok"]
    assert "price changed" in result["message"]
    assert slot_status(db, slot["slot_id"]) == "free"  # the old action did not run
    assert bookings_of(db, ALEX) == []
    [new_card] = list_pending(ALEX)  # the old card is gone, a new one is waiting
    assert new_card["action_id"] == result["new_card"]["action_id"] != old_card["action_id"]
    assert new_card["details"]["Price"] == f"{slot['price'] + 30:.2f} лв."

    assert confirm_action(new_card["action_id"], ALEX)["ok"]  # the user agrees to the new price
    assert bookings_of(db, ALEX)[0]["price"] == slot["price"] + 30


def test_new_price_for_joining_a_game_shows_a_new_card(db):
    from actions import propose_join_game
    card = propose_join_game(ALEX, 1)
    slot_id = db.execute("SELECT slot_id FROM games WHERE id = 1").fetchone()[0]
    set_price(db, slot_id, 180)

    result = confirm_action(card["action_id"], ALEX)

    assert not result["ok"] and "new_card" in result
    assert db.execute("SELECT joined FROM games WHERE id = 1").fetchone()[0] == 7  # nobody joined
    assert result["new_card"]["details"]["Your share"] == "15.00 лв."  # 180 / 12


def test_new_price_for_creating_a_game_shows_a_new_card(db):
    from actions import propose_create_game
    slot = a_free_slot()
    card = propose_create_game(ALEX, slot["slot_id"], "Тестов мач", "beginner", players=3)
    set_price(db, slot["slot_id"], slot["price"] * 2)

    result = confirm_action(card["action_id"], ALEX)

    assert not result["ok"] and "new_card" in result
    assert slot_status(db, slot["slot_id"]) == "free"
    assert db.execute("SELECT COUNT(*) FROM games WHERE name = 'Тестов мач'").fetchone()[0] == 0


def test_same_price_confirms_normally(db):
    slot = a_free_slot()
    card = propose_book_field(ALEX, slot["slot_id"])
    set_price(db, slot["slot_id"], slot["price"])  # "changed" to the same value

    assert confirm_action(card["action_id"], ALEX)["ok"]
