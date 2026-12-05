"""
notifications.py - messages to users, shown under the 🔔 bell on the website.

Who gets a notification:
- everyone in a game, when it is confirmed (full) or cancelled (deadline passed,
  or the organizer cancelled it)            -> scheduler.py / actions.py
- the organizer, when someone joins or leaves their game -> actions.py

notify() and notify_game_players() take an open connection, so the
notification is saved in the SAME transaction as the change itself:
either both are saved, or neither.
"""

from datetime import datetime

from database import get_connection


def notify(conn, user_id, text, game_id=None):
    conn.execute(
        "INSERT INTO notifications (user_id, game_id, text, created_at) VALUES (?, ?, ?, ?)",
        (user_id, game_id, text, datetime.now().strftime("%Y-%m-%d %H:%M")),
    )


def game_players(conn, game_id):
    """Ids of all users with an active booking in the game (organizer included)."""
    rows = conn.execute(
        "SELECT DISTINCT user_id FROM bookings WHERE game_id = ? AND status = 'active'", (game_id,)
    ).fetchall()
    return [row["user_id"] for row in rows]


def notify_game_players(conn, game_id, text, except_user=None, players=None):
    """Notify everyone in the game.

    players: pass the list if you got it BEFORE cancelling the bookings
             (after cancelling, nobody is "active" in the game any more).
    """
    for user_id in players if players is not None else game_players(conn, game_id):
        if user_id != except_user:
            notify(conn, user_id, text, game_id)


def user_name(conn, user_id):
    row = conn.execute("SELECT name FROM users WHERE id = ?", (user_id,)).fetchone()
    return row["name"] if row else "Someone"


# --- reading (for the website) ----------------------------------------------------

def get_notifications(user_id, limit=20):
    """The newest notifications of this user."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT id, text, created_at, is_read FROM notifications WHERE user_id = ? "
        "ORDER BY id DESC LIMIT ?",
        (user_id, limit),
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def unread_count(user_id):
    conn = get_connection()
    count = conn.execute(
        "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND is_read = 0", (user_id,)
    ).fetchone()[0]
    conn.close()
    return count


def mark_all_read(user_id):
    conn = get_connection()
    with conn:
        conn.execute("UPDATE notifications SET is_read = 1 WHERE user_id = ? AND is_read = 0", (user_id,))
    conn.close()
