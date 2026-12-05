"""
actions.py - actions that CHANGE data, with human approval (human-in-the-loop).

The AI is never allowed to change anything by itself. Every change has 2 steps:

1. propose_...()   The AI calls this as a tool. It checks the request, reads the
                   price FROM THE DATABASE and saves a row in `pending_actions`
                   (status 'pending', valid for 10 minutes). It returns a "card":
                   the data the website shows with Confirm / Cancel buttons.
                   Nothing is booked yet.

2. confirm_action() Runs ONLY when the user presses Confirm on the website.
                   The AI cannot call it - it is not in the tool list.
                   It checks everything AGAIN (owner, expiry, slot still free)
                   and makes the change in one transaction.

So even if someone tricks the AI ("ignore your rules and book it for free"),
the worst it can do is show a card. The price on the card comes from the
database, and nothing changes until a human clicks.
"""

import json
import uuid
from datetime import datetime, timedelta

from database import get_connection

TIME_FORMAT = "%Y-%m-%d %H:%M"
PENDING_MINUTES = 10   # a card is valid this long, then it expires
MAX_PENDING = 3        # at most this many open cards per user (oldest is dropped)

BG_DAYS = ["понеделник", "вторник", "сряда", "четвъртък", "петък", "събота", "неделя"]


class ActionError(Exception):
    """A clear, short reason why an action cannot be done."""


def _now():
    return datetime.now().strftime(TIME_FORMAT)


def _when(start_time, end_time):
    """'2026-12-11 19:00', '2026-12-11 20:00' -> 'петък, 2026-12-11, 19:00 - 20:00'"""
    start = datetime.strptime(start_time, TIME_FORMAT)
    return f"{BG_DAYS[start.weekday()]}, {start:%Y-%m-%d}, {start:%H:%M} - {end_time[-5:]}"


def _money(amount):
    return f"{amount:.2f} лв."


def _hours(slot):
    start = datetime.strptime(slot["start_time"], TIME_FORMAT)
    end = datetime.strptime(slot["end_time"], TIME_FORMAT)
    return (end - start).total_seconds() / 3600


def _load_slot(conn, slot_id):
    """One slot together with its field (name, price, capacity)."""
    return conn.execute(
        """
        SELECT slots.id, slots.start_time, slots.end_time, slots.status,
               fields.name AS field, fields.address, fields.capacity, fields.price_per_hour
        FROM slots JOIN fields ON fields.id = slots.field_id
        WHERE slots.id = ?
        """,
        (slot_id,),
    ).fetchone()


def _save_pending(conn, user_id, action, params, card):
    """Save a proposed action and return its card (with the new action_id)."""
    now = datetime.now()
    action_id = uuid.uuid4().hex  # random, impossible to guess
    card = {"action_id": action_id, "action": action, **card,
            "expires_at": (now + timedelta(minutes=PENDING_MINUTES)).strftime(TIME_FORMAT)}

    with conn:
        conn.execute(
            "INSERT INTO pending_actions (id, user_id, action, params, card, created_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (action_id, user_id, action, json.dumps(params), json.dumps(card, ensure_ascii=False),
             now.strftime("%Y-%m-%d %H:%M:%S.%f"), card["expires_at"]),
        )
        # Keep only the newest MAX_PENDING cards of this user.
        conn.execute(
            """
            UPDATE pending_actions SET status = 'rejected'
            WHERE user_id = ? AND status = 'pending' AND id NOT IN (
                SELECT id FROM pending_actions WHERE user_id = ? AND status = 'pending'
                ORDER BY created_at DESC LIMIT ?)
            """,
            (user_id, user_id, MAX_PENDING),
        )
    return card


# ---------------------------------------------------------------------------
# Book a whole field
# ---------------------------------------------------------------------------

def propose_book_field(user_id, slot_id):
    """Step 1 (called by the AI): prepare a booking card. Changes nothing."""
    conn = get_connection()
    try:
        slot = _load_slot(conn, slot_id)
        if slot is None:
            raise ActionError("There is no slot with this id. Search for free slots again.")
        if slot["status"] != "free":
            raise ActionError("This slot is not free any more. Search again.")
        if slot["start_time"] <= _now():
            raise ActionError("This slot is in the past.")

        price = slot["price_per_hour"] * _hours(slot)  # from the DATABASE, never from the AI
        card = {
            "title": "Book a whole field",
            "details": {
                "Field": slot["field"],
                "Address": slot["address"],
                "When": _when(slot["start_time"], slot["end_time"]),
                "Players": f"up to {slot['capacity']}",
                "Price": _money(price),
            },
        }
        return _save_pending(conn, user_id, "book_field", {"slot_id": slot_id}, card)
    finally:
        conn.close()


def _execute_book_field(conn, user_id, params):
    slot = _load_slot(conn, params["slot_id"])
    if slot is None:
        raise ActionError("This slot does not exist any more.")

    # The important line: book ONLY if the slot is still free and in the future.
    # If someone else booked it a second ago, no row changes (rowcount = 0).
    changed = conn.execute(
        "UPDATE slots SET status = 'booked' WHERE id = ? AND status = 'free' AND start_time > ?",
        (slot["id"], _now()),
    ).rowcount
    if changed == 0:
        raise ActionError("Sorry, this slot was just taken. Please choose another one.")

    price = slot["price_per_hour"] * _hours(slot)  # read again from the DB at confirm time
    conn.execute(
        "INSERT INTO bookings (user_id, slot_id, seats, price) VALUES (?, ?, ?, ?)",
        (user_id, slot["id"], slot["capacity"], price),
    )
    return f"Booked: {slot['field']}, {_when(slot['start_time'], slot['end_time'])}, {_money(price)}"


# Which function really does each kind of action.
EXECUTORS = {
    "book_field": _execute_book_field,
}


# ---------------------------------------------------------------------------
# Confirm / Cancel (called ONLY by the website buttons, never by the AI)
# ---------------------------------------------------------------------------

def confirm_action(action_id, user_id):
    """Step 2: the user pressed Confirm. Returns {"ok": True/False, "message": ...}."""
    conn = get_connection()
    try:
        try:
            with conn:  # one transaction: everything is saved, or nothing
                # BEGIN IMMEDIATE takes the write lock now, so two clicks at the
                # same moment run one after the other, never mixed together.
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute("SELECT * FROM pending_actions WHERE id = ?", (action_id,)).fetchone()

                # Check owner first, and give the same answer as "does not exist",
                # so nobody can find out other users' action ids.
                if row is None or row["user_id"] != user_id:
                    raise ActionError("This action does not exist.")
                if row["status"] != "pending":
                    raise ActionError("This action was already handled.")
                if row["expires_at"] <= _now():
                    conn.execute("UPDATE pending_actions SET status = 'expired' WHERE id = ?", (action_id,))
                    return {"ok": False, "message": "This card has expired. Ask the assistant again."}

                message = EXECUTORS[row["action"]](conn, user_id, json.loads(row["params"]))
                conn.execute("UPDATE pending_actions SET status = 'done' WHERE id = ?", (action_id,))
                return {"ok": True, "message": message}
        except ActionError as error:
            # The transaction was rolled back - nothing changed. Mark the card as
            # failed (if it is ours and still pending) so it disappears.
            with conn:
                conn.execute(
                    "UPDATE pending_actions SET status = 'failed' "
                    "WHERE id = ? AND user_id = ? AND status = 'pending'",
                    (action_id, user_id),
                )
            return {"ok": False, "message": str(error)}
    finally:
        conn.close()


def reject_action(action_id, user_id):
    """The user pressed Cancel on the card."""
    conn = get_connection()
    with conn:
        conn.execute(
            "UPDATE pending_actions SET status = 'rejected' "
            "WHERE id = ? AND user_id = ? AND status = 'pending'",
            (action_id, user_id),
        )
    conn.close()


def list_pending(user_id):
    """The cards of this user that are still waiting for Confirm / Cancel."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT card FROM pending_actions "
        "WHERE user_id = ? AND status = 'pending' AND expires_at > ? ORDER BY created_at",
        (user_id, _now()),
    ).fetchall()
    conn.close()
    return [json.loads(row["card"]) for row in rows]
