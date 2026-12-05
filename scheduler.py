"""
scheduler.py - the background job for open-game deadlines.

Every minute check_games():
1. Full games (e.g. 12/12)          -> 'confirmed', everyone gets a notification.
2. Deadline passed and not full     -> 'cancelled', the slot is free again,
                                       all bookings are cancelled, everyone is notified.
3. Old confirmation cards           -> 'expired'.

The website starts it automatically (ui_parts.start_background_jobs).
It can also run on its own:
    py scheduler.py

Running it twice at the same time is safe: every change is a conditional
UPDATE (e.g. "... WHERE status = 'open'"), so a game is cancelled or
confirmed only once, and only one notification is sent.
"""

import time
from datetime import datetime

from database import get_connection
from notifications import game_players, notify_game_players

TIME_FORMAT = "%Y-%m-%d %H:%M"
CHECK_EVERY_SECONDS = 60


def _game_label(game):
    return f"'{game['name']}' ({game['field']}, {game['start_time']})"


def check_games(now=None):
    """One check. Returns how many games were confirmed / cancelled and cards expired."""
    now = now or datetime.now().strftime(TIME_FORMAT)
    summary = {"confirmed": 0, "cancelled": 0, "expired_cards": 0}

    conn = get_connection()
    try:
        with conn:  # one transaction
            conn.execute("BEGIN IMMEDIATE")
            open_games = conn.execute(
                """
                SELECT games.*, slots.start_time, fields.name AS field
                FROM games
                JOIN slots ON slots.id = games.slot_id
                JOIN fields ON fields.id = slots.field_id
                WHERE games.status = 'open'
                """
            ).fetchall()

            for game in open_games:
                # 1. Full -> confirmed. Checked FIRST, so a game that became full
                #    just before the deadline is never cancelled.
                if game["joined"] >= game["capacity"]:
                    changed = conn.execute(
                        "UPDATE games SET status = 'confirmed' WHERE id = ? AND status = 'open'",
                        (game["id"],),
                    ).rowcount
                    if changed:
                        summary["confirmed"] += 1
                        notify_game_players(
                            conn, game["id"],
                            f"✅ The game {_game_label(game)} is confirmed: "
                            f"{game['joined']}/{game['capacity']} players. See you on the field!",
                        )

                # 2. Deadline passed and not full -> cancelled.
                elif game["deadline"] <= now:
                    players = game_players(conn, game["id"])  # before the bookings are cancelled
                    changed = conn.execute(
                        "UPDATE games SET status = 'cancelled' "
                        "WHERE id = ? AND status = 'open' AND joined < capacity",
                        (game["id"],),
                    ).rowcount
                    if changed:
                        summary["cancelled"] += 1
                        conn.execute(
                            "UPDATE bookings SET status = 'cancelled' WHERE game_id = ? AND status = 'active'",
                            (game["id"],),
                        )
                        conn.execute("UPDATE slots SET status = 'free' WHERE id = ?", (game["slot_id"],))
                        notify_game_players(
                            conn, game["id"],
                            f"❌ The game {_game_label(game)} is cancelled: only "
                            f"{game['joined']}/{game['capacity']} players by the deadline. You pay nothing.",
                            players=players,
                        )

            # 3. Cards nobody confirmed in time.
            summary["expired_cards"] = conn.execute(
                "UPDATE pending_actions SET status = 'expired' WHERE status = 'pending' AND expires_at <= ?",
                (now,),
            ).rowcount
    finally:
        conn.close()
    return summary


def run_forever(every_seconds=CHECK_EVERY_SECONDS):
    """Check every minute until the program stops. An error never stops the loop."""
    while True:
        try:
            summary = check_games()
            if summary["confirmed"] or summary["cancelled"]:
                print(f"   [deadlines] {summary}")
        except Exception as error:
            print(f"   [deadlines] check failed: {error}")
        time.sleep(every_seconds)


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows terminal + Cyrillic
    print(f"Checking open games every {CHECK_EVERY_SECONDS} seconds. Ctrl+C to stop.")
    run_forever()
