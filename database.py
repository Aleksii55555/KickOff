"""
database.py - everything about the SQLite database.

We use Python's built-in `sqlite3` module, so nothing extra to install.
The whole database is ONE file: data/kickoff.db

Dates and times are stored as text in the format "YYYY-MM-DD HH:MM",
for example "2026-11-27 19:00". Text in this format sorts correctly,
so we can compare times with < and > directly in SQL.
"""

import os
import sqlite3

# The tests set KICKOFF_DB to a temporary file, so they never touch the real data.
DB_PATH = os.getenv("KICKOFF_DB") or os.path.join(os.path.dirname(__file__), "data", "kickoff.db")

# Official Bulgarian transliteration (the law from 2009): Cyrillic -> Latin.
BG_TO_LATIN = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ж": "zh",
    "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n",
    "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f",
    "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sht", "ъ": "a", "ь": "y",
    "ю": "yu", "я": "ya",
}


def to_latin(text):
    """'Люлин' -> 'lyulin', 'Lyulin' -> 'lyulin'. Used only for COMPARING text.

    Names are stored and shown in Bulgarian. But SQLite's LIKE ignores
    upper/lower case only for Latin letters ('люлин' would not match 'Люлин'),
    so for searching we turn both sides into lowercase Latin.
    """
    if text is None:
        return ""
    return "".join(BG_TO_LATIN.get(letter, letter) for letter in text.lower())


def get_connection():
    """Open a connection to the database.

    row_factory = sqlite3.Row lets us read columns by name: row["name"]
    instead of by position: row[1].
    """
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    # timeout=10: if another connection is writing at this moment (e.g. the
    # background job), wait up to 10 seconds instead of failing at once.
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    # Make our Python function to_latin() usable inside SQL as TO_LATIN(...)
    conn.create_function("TO_LATIN", 1, to_latin)
    return conn


# All tables of the project. Some of them (pending_actions, notifications)
# are used in later steps, but it is simpler to create everything at once.
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id             INTEGER PRIMARY KEY,
    name           TEXT NOT NULL,
    email          TEXT,               -- lowercase; unique (see the index below)
    password_hash  TEXT,               -- NULL = signs in only with Google
    level          TEXT,               -- 'beginner' / 'intermediate' / 'advanced' or NULL
    home_field     TEXT                -- name of the field closest to the user, or NULL
);

-- "Remember me" for email + password sign-in: the browser keeps a random
-- token in a cookie; we keep only its SHA-256 hash, so a copy of the database
-- cannot be used to sign in.
CREATE TABLE IF NOT EXISTS sessions (
    token_hash  TEXT PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id),
    expires_at  TEXT NOT NULL           -- 'YYYY-MM-DD HH:MM'
);

-- "Forgot password": a 6-digit code sent by email. Only its hash is kept;
-- it works for RESET_MINUTES and for at most RESET_MAX_TRIES wrong guesses.
CREATE TABLE IF NOT EXISTS password_resets (
    user_id     INTEGER PRIMARY KEY REFERENCES users(id),   -- one code per user
    code_hash   TEXT NOT NULL,
    expires_at  TEXT NOT NULL,          -- 'YYYY-MM-DD HH:MM:SS'
    tries       INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS fields (
    id              INTEGER PRIMARY KEY,
    name            TEXT NOT NULL,
    address         TEXT NOT NULL,
    surface         TEXT NOT NULL,      -- e.g. 'artificial grass'
    capacity        INTEGER NOT NULL,   -- players for a full game, e.g. 12
    price_per_hour  REAL NOT NULL       -- in BGN
);

-- One row = one hour on one field.
CREATE TABLE IF NOT EXISTS slots (
    id          INTEGER PRIMARY KEY,
    field_id    INTEGER NOT NULL REFERENCES fields(id),
    start_time  TEXT NOT NULL,          -- 'YYYY-MM-DD HH:MM'
    end_time    TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'free'   -- 'free' / 'booked' / 'open_game'
);

-- An open game: people join until it is full (e.g. 12/12).
CREATE TABLE IF NOT EXISTS games (
    id            INTEGER PRIMARY KEY,
    slot_id       INTEGER NOT NULL REFERENCES slots(id),
    organizer_id  INTEGER NOT NULL REFERENCES users(id),
    name          TEXT NOT NULL,        -- short name, max 40 chars
    level         TEXT NOT NULL,        -- 'beginner' / 'intermediate' / 'advanced'
    capacity      INTEGER NOT NULL,
    joined        INTEGER NOT NULL,     -- how many players have joined
    deadline      TEXT NOT NULL,        -- if not full by then -> cancelled
    status        TEXT NOT NULL DEFAULT 'open'  -- 'open' / 'confirmed' / 'cancelled'
);

-- Who booked what. Either a whole slot (game_id is NULL) or seats in a game.
CREATE TABLE IF NOT EXISTS bookings (
    id        INTEGER PRIMARY KEY,
    user_id   INTEGER NOT NULL REFERENCES users(id),
    slot_id   INTEGER NOT NULL REFERENCES slots(id),
    game_id   INTEGER REFERENCES games(id),
    seats     INTEGER NOT NULL,
    price     REAL NOT NULL DEFAULT 0,          -- BGN, always taken from the database
    status    TEXT NOT NULL DEFAULT 'active'   -- 'active' / 'cancelled'
);

-- Actions the AI has PROPOSED, waiting for the user to press "Confirm".
CREATE TABLE IF NOT EXISTS pending_actions (
    id          TEXT PRIMARY KEY,       -- random id
    user_id     INTEGER NOT NULL REFERENCES users(id),
    action      TEXT NOT NULL,          -- e.g. 'book_field'
    params      TEXT NOT NULL,          -- JSON text, e.g. {"slot_id": 5}
    card        TEXT NOT NULL,          -- JSON text: what the website shows on the card
    created_at  TEXT NOT NULL,
    expires_at  TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending'  -- 'pending' / 'done' / 'rejected' / 'expired' / 'failed'
);

CREATE TABLE IF NOT EXISTS notifications (
    id          INTEGER PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id),
    game_id     INTEGER REFERENCES games(id),
    text        TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    is_read     INTEGER NOT NULL DEFAULT 0
);
"""


# Columns added to `users` for sign-in and profiles. A database made before
# them does not have them: create_tables adds them, so it keeps working
# without `py seed.py`.
USER_COLUMNS = {"email": "TEXT", "password_hash": "TEXT", "level": "TEXT", "home_field": "TEXT"}


def create_tables():
    """Create the missing tables and columns. Safe to call on every start."""
    conn = get_connection()
    conn.executescript(SCHEMA)
    existing = {row["name"] for row in conn.execute("PRAGMA table_info(users)")}
    for column, column_type in USER_COLUMNS.items():
        if column not in existing:
            conn.execute(f"ALTER TABLE users ADD COLUMN {column} {column_type}")
    # One account per email (several NULLs are allowed: old users without email).
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_email ON users(email)")
    conn.commit()
    conn.close()
