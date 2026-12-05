"""
Step 9: deadlines and notifications.

check_games() takes `now` as an argument, so the tests can "jump" into the
future instead of waiting for a real deadline.
"""

from datetime import datetime, timedelta

from streamlit.testing.v1 import AppTest

from actions import confirm_action, propose_book_field, propose_cancel_booking, propose_join_game
from bookings import search_free_slots, search_open_games
from notifications import get_notifications, mark_all_read, unread_count
from scheduler import check_games

ALEX, MARIA, IVAN, GEORGI = 1, 2, 3, 4


def do(propose, user_id, *args, **kwargs):
    card = propose(user_id, *args, **kwargs)
    return confirm_action(card["action_id"], user_id)


def in_minutes(minutes):
    return (datetime.now() + timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M")


def status(db, game_id):
    return db.execute("SELECT status FROM games WHERE id = ?", (game_id,)).fetchone()["status"]


def texts(user_id):
    return [n["text"] for n in get_notifications(user_id)]


# --- the background check -----------------------------------------------------------

def test_nothing_happens_before_the_deadline(db):
    assert check_games() == {"confirmed": 0, "cancelled": 0, "expired_cards": 0}
    assert status(db, 1) == "open"


def test_game_not_full_by_the_deadline_is_cancelled_and_everyone_is_notified(db):
    # Game 1 (Мария, 7/12) has its deadline in 5 minutes. Alex joins, then time passes.
    assert do(propose_join_game, ALEX, 1)["ok"]
    slot_id = db.execute("SELECT slot_id FROM games WHERE id = 1").fetchone()[0]

    summary = check_games(now=in_minutes(6))

    assert summary["cancelled"] == 1
    assert status(db, 1) == "cancelled"
    assert db.execute("SELECT status FROM slots WHERE id = ?", (slot_id,)).fetchone()[0] == "free"
    assert db.execute(
        "SELECT COUNT(*) FROM bookings WHERE game_id = 1 AND status = 'active'"
    ).fetchone()[0] == 0
    assert any("cancelled" in t for t in texts(MARIA))
    assert any("cancelled" in t for t in texts(ALEX))
    assert texts(IVAN) == []  # not in this game
    assert 1 not in [g["game_id"] for g in search_open_games()]
    start = db.execute("SELECT start_time FROM slots WHERE id = ?", (slot_id,)).fetchone()[0]
    again_free = search_free_slots(date_from=start[:10], date_to=start[:10],
                                   earliest_hour=19, latest_hour=19, field_name="Младост")
    assert slot_id in [s["slot_id"] for s in again_free]  # others can book it now


def test_full_game_is_confirmed_and_everyone_is_notified(db):
    assert do(propose_join_game, ALEX, 2, players=2)["ok"]  # Иван's game: 10/12 -> 12/12

    assert check_games()["confirmed"] == 1

    assert status(db, 2) == "confirmed"
    assert any("confirmed" in t for t in texts(ALEX))
    assert any("confirmed" in t for t in texts(IVAN))


def test_full_game_after_the_deadline_is_confirmed_not_cancelled(db):
    db.execute("UPDATE games SET joined = capacity WHERE id = 1")
    db.commit()

    summary = check_games(now=in_minutes(6))

    assert summary == {"confirmed": 1, "cancelled": 0, "expired_cards": 0}
    assert status(db, 1) == "confirmed"


def test_running_twice_does_not_send_notifications_twice():
    check_games(now=in_minutes(6))
    check_games(now=in_minutes(7))
    assert len([t for t in texts(MARIA) if "cancelled" in t]) == 1


def test_old_cards_expire(db):
    card = propose_book_field(ALEX, search_free_slots()[0]["slot_id"])

    assert check_games(now=in_minutes(11))["expired_cards"] == 1

    row = db.execute("SELECT status FROM pending_actions WHERE id = ?", (card["action_id"],)).fetchone()
    assert row["status"] == "expired"


def test_cannot_join_a_cancelled_game():
    check_games(now=in_minutes(6))
    card_result = None
    try:
        card_result = propose_join_game(ALEX, 1)
    except Exception as error:
        assert "not open" in str(error)
    assert card_result is None


# --- notifications from actions --------------------------------------------------------

def test_organizer_is_told_when_someone_joins_and_leaves(db):
    assert do(propose_join_game, ALEX, 3, players=2)["ok"]
    assert any("Алекс joined" in t and "6/12" in t for t in texts(GEORGI))

    booking = db.execute(
        "SELECT id FROM bookings WHERE user_id = ? AND game_id = 3 AND status = 'active'", (ALEX,)
    ).fetchone()["id"]
    assert do(propose_cancel_booking, ALEX, booking)["ok"]
    assert any("Алекс left" in t for t in texts(GEORGI))
    assert texts(ALEX) == []  # Alex did it himself, no notification for him


def test_players_are_told_when_the_organizer_cancels(db):
    assert do(propose_join_game, ALEX, 3)["ok"]
    organizer_booking = db.execute(
        "SELECT id FROM bookings WHERE user_id = ? AND game_id = 3", (GEORGI,)
    ).fetchone()["id"]

    assert do(propose_cancel_booking, GEORGI, organizer_booking)["ok"]

    assert any("organizer cancelled" in t for t in texts(ALEX))
    assert not any("organizer cancelled" in t for t in texts(GEORGI))


def test_unread_count_and_mark_all_read():
    check_games(now=in_minutes(6))
    assert unread_count(MARIA) == 1
    assert unread_count(ALEX) == 0

    mark_all_read(MARIA)

    assert unread_count(MARIA) == 0
    assert len(get_notifications(MARIA)) == 1  # still in the list, just read


# --- the bell on a real Streamlit page ---------------------------------------------------

def bell_page():
    import streamlit as st

    from ui_parts import show_bell

    with st.sidebar:
        show_bell(2)


def test_bell_shows_new_notifications():
    check_games(now=in_minutes(6))

    app = AppTest.from_function(bell_page)
    app.run()

    assert not app.exception
    assert "(1 new)" in app.sidebar.expander[0].label
    assert any("cancelled" in m.value for m in app.sidebar.markdown)

    app.sidebar.button[0].click().run()  # "Mark all as read"
    assert unread_count(MARIA) == 0
