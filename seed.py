"""
seed.py - fills the database with test data so the demo is predictable.

Run it with:   py seed.py
It DELETES the old database and creates a fresh one.
Or:            py seed.py --add-winter
adds only the January/February data to the database you have.

All dates are relative to "today", so the demo always has future slots.
"""

import os
import random
from datetime import datetime, timedelta

from accounts import hash_password
from database import DB_PATH, create_tables, get_connection

TIME_FORMAT = "%Y-%m-%d %H:%M"

# name, email, level, home field. Every demo user signs in with DEMO_PASSWORD.
USERS = [
    ("Алекс", "alex@kickoff.test", "intermediate", "Арена Младост"),
    ("Мария", "maria@kickoff.test", "advanced", "Спорт Парк Лозенец"),
    ("Иван", "ivan@kickoff.test", "beginner", "Футболна база Люлин"),
    ("Георги", "georgi@kickoff.test", None, None),
]
DEMO_PASSWORD = "kickoff123"
# Hashed ONCE per run (hashing is slow on purpose, and the tests seed before
# every test). So the demo users share one salt - fine for demo data only;
# real accounts (accounts.sign_up) each get their own.
_DEMO_PASSWORD_HASH = hash_password(DEMO_PASSWORD)

# name, address, surface, capacity, price per hour (BGN)
FIELDS = [
    ("Арена Младост", "София, Младост 1, бул. Андрей Ляпчев 10", "изкуствена трева", 12, 120),
    ("Спорт Парк Лозенец", "София, Лозенец, ул. Кръстьо Сарафов 5", "изкуствена трева", 12, 100),
    ("Футболна база Люлин", "София, Люлин 5, ул. Панчо Владигеров 20", "гумена настилка", 10, 80),
]

# One more (made-up) field in every other district of Sofia, so the city's
# 24 districts have 24 fields. Their rules are in docs/<field>/ like the first
# three. A separate list with its own random numbers (see the slots below), so
# the first three fields - and the tests built on them - stay exactly the same.
MORE_FIELDS = [
    ("Кампус Арена Студентски град", "София, Студентски град, ул. Акад. Стефан Младенов 15", "изкуствена трева", 12, 90),
    ("Футболен център Средец", "София, Средец, бул. Евлоги и Христо Георгиеви 60", "изкуствена трева", 10, 140),
    ("Спорт Парк Красно село", "София, Красно село, бул. Цар Борис III 45", "изкуствена трева", 12, 110),
    ("Мини футбол Възраждане", "София, Възраждане, бул. Тодор Александров 80", "гумена настилка", 10, 70),
    ("Гол Сити Оборище", "София, Оборище, ул. Оборище 90", "паркет (закрита зала)", 10, 130),
    ("Игрище Сердика", "София, Сердика, бул. Княгиня Мария Луиза 130", "гумена настилка", 10, 75),
    ("Футболна база Подуяне", "София, Подуяне, ул. Резбарска 12", "изкуствена трева", 12, 95),
    ("Арена Слатина", "София, Слатина, бул. Шипченски проход 50", "изкуствена трева", 12, 105),
    ("Спортен комплекс Изгрев", "София, Изгрев, ул. Фредерик Жолио-Кюри 20", "паркет (закрита зала)", 10, 135),
    ("Пич Парк Триадица", "София, Триадица, ул. Бяло море 8", "изкуствена трева", 10, 115),
    ("Футболен център Бояна", "София, Бояна (район Витоша), ул. Беловодски път 30", "естествена трева", 12, 150),
    ("Арена Овча купел", "София, Овча купел, бул. Президент Линкълн 40", "изкуствена трева", 12, 100),
    ("Мини футбол Красна поляна", "София, Красна поляна, бул. Вардар 60", "гумена настилка", 10, 70),
    ("Игрище Илинден", "София, Илинден, ул. Габрово 25", "изкуствена трева", 10, 85),
    ("Спорт Парк Надежда", "София, Надежда 2, бул. Ломско шосе 120", "изкуствена трева", 12, 90),
    ("Футболна база Дружба", "София, Дружба 1 (район Искър), бул. Искърско шосе 15", "изкуствена трева", 12, 95),
    ("Игрище Нови Искър", "София, Нови Искър, кв. Курило, ул. Искърско дефиле 10", "естествена трева", 12, 60),
    ("Футболна база Ботунец", "София, Ботунец (район Кремиковци), ул. Ботевградско шосе 300", "естествена трева", 12, 65),
    ("Арена Панчарево", "София, Панчарево, ул. Самоковско шосе 30", "естествена трева", 12, 120),
    ("Спорт Парк Банкя", "София, Банкя, ул. Цар Освободител 40", "изкуствена трева", 12, 80),
    ("Мини футбол Обеля", "София, Обеля 2 (район Връбница), ул. Обелско шосе 12", "гумена настилка", 10, 70),
]


# --- January and February: mock data far ahead ---
# Slots for every day of the coming January and February, with about a third
# of them taken by other people, plus reservations and open games of the demo
# users. (month, day, hour) are wishes: if that hour is not free on that day,
# the nearest free hour is used (weekdays only have 17:00-22:00).

# user_id, field, month, day, hour - whole-field bookings
WINTER_BOOKINGS = [
    (1, "Арена Младост", 1, 10, 19),
    (1, "Арена Младост", 1, 24, 18),
    (1, "Кампус Арена Студентски град", 2, 6, 11),
    (1, "Арена Младост", 2, 14, 20),
    (2, "Спорт Парк Лозенец", 1, 16, 12),
    (2, "Гол Сити Оборище", 1, 30, 18),
    (2, "Спорт Парк Лозенец", 2, 7, 19),
    (3, "Футболна база Люлин", 1, 17, 20),
    (3, "Футболна база Люлин", 2, 21, 18),
    (4, "Футболен център Бояна", 1, 23, 14),
    (4, "Арена Панчарево", 2, 13, 16),
]

# organizer_id, field, month, day, hour, name, level, joined (organizer's group),
# then who else joined: [(user_id, seats), ...]
# The names must not mention a weekday or a time of day (the hour can move).
WINTER_GAMES = [
    (2, "Арена Слатина", 1, 9, 18, "Зимна лига - кръг 1", "intermediate", 6, [(1, 2)]),
    (3, "Мини футбол Възраждане", 1, 14, 19, "Начинаещи добре дошли", "beginner", 4, [(4, 1)]),
    (4, "Спортен комплекс Изгрев", 1, 18, 20, "Мач в залата", "intermediate", 5, [(1, 1)]),
    (1, "Арена Младост", 1, 25, 19, "Мач след работа", "intermediate", 6, [(3, 2)]),
    (2, "Спорт Парк Лозенец", 2, 1, 18, "Бърз футбол за напреднали", "advanced", 8, []),
    (3, "Спорт Парк Надежда", 2, 8, 19, "Приятелски мач в Надежда", "beginner", 3, [(4, 2)]),
    (4, "Арена Овча купел", 2, 13, 11, "Мач в Овча купел", "intermediate", 6, []),
    (1, "Пич Парк Триадица", 2, 20, 18, "Средно ниво в Триадица", "intermediate", 4, [(2, 3)]),
    (2, "Футболен център Средец", 2, 27, 20, "Последен мач на зимата", "advanced", 7, [(1, 1)]),
]


def fmt(dt):
    """datetime -> 'YYYY-MM-DD HH:MM'"""
    return dt.strftime(TIME_FORMAT)


def seed(winter=True):
    """winter=False skips January/February (the tests seed before every test,
    and the extra thousands of slots would only make them slower)."""
    # Start from an empty database every time.
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    create_tables()

    conn = get_connection()
    rnd = random.Random(42)  # fixed seed -> same "random" data every time

    # --- users ---
    for name, email, level, home_field in USERS:
        conn.execute(
            "INSERT INTO users (name, email, password_hash, level, home_field) VALUES (?, ?, ?, ?, ?)",
            (name, email, _DEMO_PASSWORD_HASH, level, home_field),
        )

    # --- fields ---
    for field in FIELDS + MORE_FIELDS:
        conn.execute(
            "INSERT INTO fields (name, address, surface, capacity, price_per_hour) "
            "VALUES (?, ?, ?, ?, ?)",
            field,
        )

    # --- slots: next 7 days, one-hour slots ---
    # Weekdays: 17:00 - 22:00, weekends: 10:00 - 22:00
    tomorrow = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    for day in range(7):
        date = tomorrow + timedelta(days=day)
        is_weekend = date.weekday() >= 5  # 5 = Saturday, 6 = Sunday
        first_hour = 10 if is_weekend else 17
        for field_id in range(1, len(FIELDS) + 1):
            for hour in range(first_hour, 22):
                start = date.replace(hour=hour)
                end = start + timedelta(hours=1)
                # About 30% of slots are already booked by someone.
                status = "booked" if rnd.random() < 0.3 else "free"
                conn.execute(
                    "INSERT INTO slots (field_id, start_time, end_time, status) VALUES (?, ?, ?, ?)",
                    (field_id, fmt(start), fmt(end), status),
                )

    # The same for MORE_FIELDS, with their own random numbers.
    more_rnd = random.Random(2024)
    for day in range(7):
        date = tomorrow + timedelta(days=day)
        first_hour = 10 if date.weekday() >= 5 else 17
        for field_id in range(len(FIELDS) + 1, len(FIELDS) + len(MORE_FIELDS) + 1):
            for hour in range(first_hour, 22):
                start = date.replace(hour=hour)
                status = "booked" if more_rnd.random() < 0.3 else "free"
                conn.execute(
                    "INSERT INTO slots (field_id, start_time, end_time, status) VALUES (?, ?, ?, ?)",
                    (field_id, fmt(start), fmt(start + timedelta(hours=1)), status),
                )

    # --- open games ---
    # (field_id, days from tomorrow, hour, organizer_id, name, level, joined)
    # The dates move with today, so the names must not mention a weekday
    # ("Петъчна игра" ended up on a Tuesday).
    games = [
        (1, 0, 19, 2, "Вечерен мач", "intermediate", 7),
        (2, 1, 20, 3, "Игра за начинаещи в Лозенец", "beginner", 10),
        (1, 2, 18, 4, "Бързо и приятелски", "advanced", 4),
        (3, 3, 19, 2, "Малък мач в Люлин", "beginner", 6),
    ]
    now = datetime.now()
    for field_id, day, hour, organizer_id, name, level, joined in games:
        start = fmt((tomorrow + timedelta(days=day)).replace(hour=hour))
        slot = conn.execute(
            "SELECT id FROM slots WHERE field_id = ? AND start_time = ?", (field_id, start)
        ).fetchone()
        capacity, price_per_hour = conn.execute(
            "SELECT capacity, price_per_hour FROM fields WHERE id = ?", (field_id,)
        ).fetchone()
        # Default deadline: 24 hours before the start.
        deadline = datetime.strptime(start, TIME_FORMAT) - timedelta(hours=24)
        # The first game has a deadline in a few minutes - useful to demo
        # automatic cancellation later (step 7).
        if day == 0:
            deadline = now + timedelta(minutes=5)

        conn.execute("UPDATE slots SET status = 'open_game' WHERE id = ?", (slot["id"],))
        cur = conn.execute(
            "INSERT INTO games (slot_id, organizer_id, name, level, capacity, joined, deadline) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (slot["id"], organizer_id, name, level, capacity, joined, fmt(deadline)),
        )
        # The organizer's booking holds all the already joined seats
        # (the organizer plus their friends).
        # Every player pays an equal share of the field price.
        conn.execute(
            "INSERT INTO bookings (user_id, slot_id, game_id, seats, price) VALUES (?, ?, ?, ?, ?)",
            (organizer_id, slot["id"], cur.lastrowid, joined, round(price_per_hour / capacity * joined, 2)),
        )

    if winter:
        seed_winter(conn, tomorrow + timedelta(days=7))

    conn.commit()
    conn.close()
    print("Database created:", DB_PATH)


def _winter_year():
    """The year of the coming January (this year's, if it is January/February now)."""
    today = datetime.now()
    return today.year if today.month <= 2 else today.year + 1


def _free_slot_near(conn, field_id, date, hour):
    """The free slot of that field and day whose hour is closest to `hour`, or None."""
    return conn.execute(
        """SELECT slots.id, slots.start_time, fields.capacity, fields.price_per_hour
           FROM slots JOIN fields ON fields.id = slots.field_id
           WHERE field_id = ? AND date(start_time) = ? AND status = 'free'
           ORDER BY ABS(CAST(strftime('%H', start_time) AS INTEGER) - ?) LIMIT 1""",
        (field_id, date.strftime("%Y-%m-%d"), hour),
    ).fetchone()


def seed_winter(conn, first_day):
    """Slots, reservations and open games for January and February.

    first_day: the first day without slots yet (the normal 7 days end before it),
    so nothing is added twice when today is close to January.
    """
    year = _winter_year()
    start = max(datetime(year, 1, 1), first_day)
    end = datetime(year, 3, 1)  # not included
    rnd = random.Random(2027)
    field_ids = [row[0] for row in conn.execute("SELECT id FROM fields ORDER BY id")]

    date = start
    while date < end:
        first_hour = 10 if date.weekday() >= 5 else 17
        for field_id in field_ids:
            for hour in range(first_hour, 22):
                slot_start = date.replace(hour=hour)
                status = "booked" if rnd.random() < 0.33 else "free"
                conn.execute(
                    "INSERT INTO slots (field_id, start_time, end_time, status) VALUES (?, ?, ?, ?)",
                    (field_id, fmt(slot_start), fmt(slot_start + timedelta(hours=1)), status),
                )
        date += timedelta(days=1)

    def field_id_of(name):
        return conn.execute("SELECT id FROM fields WHERE name = ?", (name,)).fetchone()[0]

    def wanted_date(month, day):
        wanted = datetime(year, month, day)
        return wanted if wanted >= start else None  # already in the past / in the normal week

    for user_id, field, month, day, hour in WINTER_BOOKINGS:
        date = wanted_date(month, day)
        slot = date and _free_slot_near(conn, field_id_of(field), date, hour)
        if not slot:
            continue
        conn.execute("UPDATE slots SET status = 'booked' WHERE id = ?", (slot["id"],))
        conn.execute(
            "INSERT INTO bookings (user_id, slot_id, seats, price) VALUES (?, ?, ?, ?)",
            (user_id, slot["id"], slot["capacity"], slot["price_per_hour"]),
        )

    for organizer_id, field, month, day, hour, name, level, joined, others in WINTER_GAMES:
        date = wanted_date(month, day)
        slot = date and _free_slot_near(conn, field_id_of(field), date, hour)
        if not slot:
            continue
        capacity, price = slot["capacity"], slot["price_per_hour"]
        total = joined + sum(seats for _, seats in others)
        deadline = datetime.strptime(slot["start_time"], TIME_FORMAT) - timedelta(hours=24)
        conn.execute("UPDATE slots SET status = 'open_game' WHERE id = ?", (slot["id"],))
        game_id = conn.execute(
            "INSERT INTO games (slot_id, organizer_id, name, level, capacity, joined, deadline) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (slot["id"], organizer_id, name, level, capacity, total, fmt(deadline)),
        ).lastrowid
        # Every player pays an equal share of the field price.
        for user_id, seats in [(organizer_id, joined)] + others:
            conn.execute(
                "INSERT INTO bookings (user_id, slot_id, game_id, seats, price) VALUES (?, ?, ?, ?, ?)",
                (user_id, slot["id"], game_id, seats, round(price / capacity * seats, 2)),
            )


def add_winter():
    """Add January/February to the EXISTING database (keeps users and bookings).
    Does nothing if that January already has slots."""
    create_tables()
    conn = get_connection()
    year = _winter_year()
    if conn.execute("SELECT 1 FROM slots WHERE start_time >= ? LIMIT 1", (f"{year}-01-01",)).fetchone():
        print(f"January {year} already has slots - nothing added.")
        conn.close()
        return
    last = conn.execute("SELECT MAX(start_time) FROM slots").fetchone()[0]
    first_day = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    if last:
        first_day = max(first_day, datetime.strptime(last[:10], "%Y-%m-%d") + timedelta(days=1))
    seed_winter(conn, first_day)
    conn.commit()
    conn.close()
    print(f"Added January and February {year} to", DB_PATH)


if __name__ == "__main__":
    import sys
    if "--add-winter" in sys.argv:
        add_winter()  # py seed.py --add-winter : keep everything, add Jan/Feb
    else:
        seed()
