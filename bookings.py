"""
bookings.py - functions that READ data about fields, slots and games.

The AI calls these functions as "tools".
They only read - they never change anything in the database.
(Changes are in actions.py and always need the user's Confirm.)

Every function returns a list of plain dictionaries, because that is easy
to turn into JSON and send to the AI.
"""

from datetime import datetime, timedelta

from database import get_connection, to_latin
from game_names import clean_for_ai

TIME_FORMAT = "%Y-%m-%d %H:%M"
MAX_RESULTS = 10


def _to_dicts(rows):
    """Turn database rows into dictionaries and add the day name.

    The AI is bad at working out the weekday from a date, so we add it
    ourselves: '2026-11-27 19:00' -> 'Friday'.
    """
    result = []
    for row in rows:
        item = dict(row)
        # Game names are written by users and go to the AI -> clean them (step 11).
        for key in ("name", "game_name"):
            if key in item:
                item[key] = clean_for_ai(item[key])
        start = datetime.strptime(item["start_time"], TIME_FORMAT)
        item["day"] = start.strftime("%A")
        result.append(item)
    return result


def _default_dates(date_from, date_to):
    """If no dates are given, search from today for the next 7 days."""
    today = datetime.now().strftime("%Y-%m-%d")
    if date_from is None:
        date_from = today
    if date_to is None:
        start = datetime.strptime(date_from, "%Y-%m-%d")
        date_to = (start + timedelta(days=7)).strftime("%Y-%m-%d")
    return date_from, date_to


def search_free_slots(date_from=None, date_to=None, earliest_hour=0, latest_hour=23, field_name=None,
                      players=None, limit=MAX_RESULTS):
    """Find free slots to book a WHOLE field.

    date_from, date_to: 'YYYY-MM-DD' (both included). Optional.
    earliest_hour, latest_hour: only slots that START between these hours.
    field_name: optional, part of the field's name OR address,
                e.g. 'Mladost', 'Младост' or 'люлин'.
    players: optional, how many people will play. Fields that are too small
             are not shown (12 players do not fit on a field for 10).
    """
    date_from, date_to = _default_dates(date_from, date_to)
    now = datetime.now().strftime(TIME_FORMAT)

    sql = """
        SELECT slots.id AS slot_id, fields.name AS field, fields.address,
               slots.start_time, slots.end_time, fields.price_per_hour AS price,
               fields.capacity
        FROM slots
        JOIN fields ON fields.id = slots.field_id
        WHERE slots.status = 'free'
          AND slots.start_time > ?                      -- not in the past
          AND date(slots.start_time) BETWEEN ? AND ?
          AND CAST(strftime('%H', slots.start_time) AS INTEGER) BETWEEN ? AND ?
    """
    params = [now, date_from, date_to, earliest_hour, latest_hour]

    if field_name:
        # Compare both sides in the same simple form (Latin, lowercase), so
        # 'Люлин', 'люлин' and 'Lyulin' all match 'Футболна база Люлин'.
        # TO_LATIN is our Python function, registered in database.py.
        search = f"%{to_latin(field_name)}%"
        sql += " AND (TO_LATIN(fields.name) LIKE ? OR TO_LATIN(fields.address) LIKE ?)"
        params += [search, search]

    if players:
        sql += " AND fields.capacity >= ?"
        params.append(players)

    sql += " ORDER BY slots.start_time LIMIT ?"
    params.append(limit)

    conn = get_connection()
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return _to_dicts(rows)


def search_open_games(players=1, date_from=None, date_to=None, earliest_hour=0, latest_hour=23,
                      limit=MAX_RESULTS):
    """Find open games that still have room for `players` people."""
    date_from, date_to = _default_dates(date_from, date_to)
    now = datetime.now().strftime(TIME_FORMAT)

    sql = """
        SELECT games.id AS game_id, games.name, games.level, fields.name AS field,
               slots.start_time, slots.end_time,
               games.joined, games.capacity,
               games.capacity - games.joined AS free_places,
               games.deadline,
               ROUND(fields.price_per_hour * 1.0 / games.capacity, 2) AS price_per_player
        FROM games
        JOIN slots ON slots.id = games.slot_id
        JOIN fields ON fields.id = slots.field_id
        WHERE games.status = 'open'
          AND games.deadline > ?                        -- still collecting players
          AND games.capacity - games.joined >= ?        -- enough room for the group
          AND date(slots.start_time) BETWEEN ? AND ?
          AND CAST(strftime('%H', slots.start_time) AS INTEGER) BETWEEN ? AND ?
        ORDER BY slots.start_time
        LIMIT ?
    """
    params = [now, players, date_from, date_to, earliest_hour, latest_hour, limit]

    conn = get_connection()
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return _to_dicts(rows)


def get_my_bookings(user_id):
    """All active bookings of one user (whole fields and places in open games)."""
    sql = """
        SELECT bookings.id AS booking_id, fields.name AS field,
               slots.start_time, slots.end_time, bookings.seats, bookings.price,
               games.id AS game_id, games.name AS game_name, games.joined, games.capacity,
               games.status AS game_status, games.deadline,
               games.organizer_id = bookings.user_id AS i_am_organizer
        FROM bookings
        JOIN slots ON slots.id = bookings.slot_id
        JOIN fields ON fields.id = slots.field_id
        LEFT JOIN games ON games.id = bookings.game_id
        WHERE bookings.user_id = ? AND bookings.status = 'active'
        ORDER BY slots.start_time
    """
    conn = get_connection()
    rows = conn.execute(sql, (user_id,)).fetchall()
    conn.close()
    return _to_dicts(rows)


# ---------------------------------------------------------------------------
# Alternatives (step 10): when nothing matches, the CODE looks for the closest
# options, so the AI does not have to guess and spend more tool calls.
# ---------------------------------------------------------------------------

MAX_ALTERNATIVES = 5
WIDER_HOURS = 3   # look up to 3 hours earlier / later
WIDER_DAYS = 2    # look up to 2 days earlier / later
CANDIDATES = 300  # how many rows to compare at most


def _wider_search(date_from, date_to, earliest_hour, latest_hour):
    """The same request, but a few hours and days wider (never before today)."""
    date_from, date_to = _default_dates(date_from, date_to)
    today = datetime.now().date()
    start = max(datetime.strptime(date_from, "%Y-%m-%d").date() - timedelta(days=WIDER_DAYS), today)
    end = datetime.strptime(date_to, "%Y-%m-%d").date() + timedelta(days=WIDER_DAYS)
    return {
        "date_from": start.isoformat(),
        "date_to": end.isoformat(),
        "earliest_hour": max(earliest_hour - WIDER_HOURS, 0),
        "latest_hour": min(latest_hour + WIDER_HOURS, 23),
    }


def _distance(item, date_from, date_to, earliest_hour, latest_hour, field_name=None):
    """How far an option is from what the user asked for. 0 = exactly it.

    Returns (score, reasons). Another hour is the smallest change, another
    field is bigger, another day is the biggest - that is how people usually
    decide ("same evening, one hour later" beats "on another day").
    """
    date_from, date_to = _default_dates(date_from, date_to)
    start = datetime.strptime(item["start_time"], TIME_FORMAT)
    reasons = []

    hour_diff = max(earliest_hour - start.hour, start.hour - latest_hour, 0)
    if hour_diff:
        reasons.append(f"{hour_diff} hour(s) {'earlier' if start.hour < earliest_hour else 'later'}")

    day = start.date()
    first = datetime.strptime(date_from, "%Y-%m-%d").date()
    last = datetime.strptime(date_to, "%Y-%m-%d").date()
    day_diff = (first - day).days if day < first else (day - last).days if day > last else 0
    if day_diff:
        reasons.append(f"{day_diff} day(s) {'earlier' if day < first else 'later'}")

    field_diff = 0
    if field_name:
        wanted = to_latin(field_name)
        if wanted not in to_latin(item.get("field")) and wanted not in to_latin(item.get("address")):
            field_diff = 1
            reasons.append("another field")

    return hour_diff + 2 * field_diff + 3 * day_diff, reasons


def _closest(candidates, request, field_name=None):
    scored = []
    for item in candidates:
        score, reasons = _distance(item, field_name=field_name, **request)
        if score > 0:
            scored.append((score, item["start_time"], {**item, "why_alternative": ", ".join(reasons)}))
    scored.sort(key=lambda entry: (entry[0], entry[1]))
    return [item for _, _, item in scored[:MAX_ALTERNATIVES]]


def largest_field_capacity():
    conn = get_connection()
    capacity = conn.execute("SELECT MAX(capacity) FROM fields").fetchone()[0]
    conn.close()
    return capacity or 0


def find_free_slots(date_from=None, date_to=None, earliest_hour=0, latest_hour=23, field_name=None,
                    players=None):
    """search_free_slots for the AI: if nothing matches, add the closest alternatives."""
    if players and players > largest_field_capacity():
        return {"results": [], "alternatives": [],
                "note": f"No field is big enough for {players} players: the biggest takes "
                        f"{largest_field_capacity()}. Suggest splitting into two games."}

    results = search_free_slots(date_from, date_to, earliest_hour, latest_hour, field_name, players)
    if results:
        return {"results": results}

    request = {"date_from": date_from, "date_to": date_to,
               "earliest_hour": earliest_hour, "latest_hour": latest_hour}
    # Wider hours and days, and ALL fields (another field is also an alternative).
    # Alternatives must fit the group too: a smaller field is never an alternative.
    candidates = search_free_slots(**_wider_search(**request), players=players, limit=CANDIDATES)
    alternatives = _closest(candidates, request, field_name)
    return {
        "results": [],
        "alternatives": alternatives,
        "note": "Nothing matches exactly. Offer the closest alternatives (see why_alternative)."
        if alternatives else "Nothing free near this time. Ask the user for another day or time.",
    }


CREATE_GAME_HINT = ("The user can also create a new open game that others can join: "
                    "find a free slot with search_free_slots and use propose_create_game.")


def find_open_games(players=1, date_from=None, date_to=None, earliest_hour=0, latest_hour=23):
    """search_open_games for the AI: if nothing matches, add alternatives and a hint."""
    results = search_open_games(players, date_from, date_to, earliest_hour, latest_hour)
    if results:
        return {"results": results}

    request = {"date_from": date_from, "date_to": date_to,
               "earliest_hour": earliest_hour, "latest_hour": latest_hour}
    candidates = search_open_games(players, **_wider_search(**request), limit=CANDIDATES)
    alternatives = _closest(candidates, request)
    note = "No open game matches exactly. " + (
        "Offer the closest alternatives (see why_alternative). " if alternatives else "")
    return {"results": [], "alternatives": alternatives, "note": note + CREATE_GAME_HINT}
