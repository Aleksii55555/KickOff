"""
accounts.py - sign-in, sign-up and profiles. No Streamlit here (see account_ui.py).

Two ways to sign in:
1. Email + password. The password is never stored: we store a "hash", a
   fingerprint made with PBKDF2 (in Python's standard library). It is slow on
   purpose and uses a random "salt" per user, so a stolen database does not
   reveal the passwords and two equal passwords look different.
2. Google. Google checks the password; Streamlit (st.login) gives us the
   verified email, and we find or create the user with that email.

The user_id we get here is what the rest of the program uses. The AI never
chooses it.
"""

import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta

from database import get_connection
from guardrails import RateLimiter
from mailer import send_email

LEVELS = ["beginner", "intermediate", "advanced"]
MIN_PASSWORD_CHARS = 8
MAX_NAME_CHARS = 40
PBKDF2_ITERATIONS = 200_000
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
SESSION_DAYS = 30  # how long "remember me" lasts after signing in
TIME_FORMAT = "%Y-%m-%d %H:%M"

# At most 5 sign-in tries per email per minute: guessing passwords is slow.
sign_in_limiter = RateLimiter(limit=5, seconds=60)
# At most 3 reset emails per email address per 10 minutes: no mail flooding.
reset_limiter = RateLimiter(limit=3, seconds=600)
RESET_MINUTES = 15
RESET_MAX_TRIES = 5


class AccountError(Exception):
    """A problem to show to the user, e.g. 'This email already has an account.'"""


# ------------------------------------------------------------- passwords

def hash_password(password, salt=None):
    """'secret' -> 'pbkdf2_sha256$200000$<salt>$<hash>' (all we store)."""
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt}${digest.hex()}"


def check_password(password, stored):
    """True if `password` gives the same hash. compare_digest takes the same
    time for any mismatch, so the timing does not tell how close a guess is."""
    try:
        _, iterations, salt, expected = stored.split("$")
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(iterations))
    except (AttributeError, ValueError):
        return False
    return hmac.compare_digest(digest.hex(), expected)


# A hash to check against when the email is unknown, so "no such email" takes
# as long as "wrong password" and the timing does not tell which emails exist.
_DUMMY_HASH = hash_password("not-a-real-password")


# ----------------------------------------------------------------- input

def clean_email(email):
    return (email or "").strip().lower()


def clean_name(name):
    """One line, no extra spaces, at most MAX_NAME_CHARS. (The name is shown to
    the AI, so it must not be able to carry long hidden instructions.)"""
    return " ".join((name or "").split())[:MAX_NAME_CHARS]


# --------------------------------------------------------------- sign in

def sign_up(name, email, password):
    """Create an account. Returns the new user_id or raises AccountError."""
    name, email = clean_name(name), clean_email(email)
    if not name:
        raise AccountError("Please enter your name.")
    if not EMAIL_PATTERN.match(email):
        raise AccountError("Please enter a valid email address.")
    if len(password or "") < MIN_PASSWORD_CHARS:
        raise AccountError(f"The password must have at least {MIN_PASSWORD_CHARS} characters.")
    conn = get_connection()
    try:
        if conn.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            raise AccountError("This email already has an account. Sign in instead.")
        cur = conn.execute(
            "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
            (name, email, hash_password(password)),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def sign_in(email, password):
    """The user_id for a correct email + password. Raises AccountError if not.

    The message is the same for an unknown email and a wrong password, so it
    does not tell an attacker which emails have accounts.
    """
    email = clean_email(email)
    if not sign_in_limiter.allow(email):
        wait = sign_in_limiter.wait_seconds(email)
        raise AccountError(f"Too many tries. Please wait {wait} seconds and try again.")
    conn = get_connection()
    row = conn.execute("SELECT id, password_hash FROM users WHERE email = ?", (email,)).fetchone()
    conn.close()
    # No such email, or a Google-only account: check against the dummy hash
    # anyway (and then fail), so every case takes the same time.
    has_password = row is not None and row["password_hash"] is not None
    stored = row["password_hash"] if has_password else _DUMMY_HASH
    if not check_password(password or "", stored) or not has_password:
        raise AccountError("Wrong email or password.")
    return row["id"]


def google_user(email, name, email_verified=True):
    """The user_id for a Google sign-in: the account with that email, or a new one.

    Only a VERIFIED Google email may open an existing account; otherwise anyone
    could make a Google account with someone else's address and get in.
    """
    email = clean_email(email)
    if not email or not email_verified:
        raise AccountError("Google did not confirm this email address.")
    conn = get_connection()
    try:
        row = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if row:
            return row["id"]
        cur = conn.execute(
            "INSERT INTO users (name, email) VALUES (?, ?)",
            (clean_name(name) or email.split("@")[0], email),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


# -------------------------------------------------------------- sessions
# The website keeps the token in a cookie, so a password sign-in survives
# reloading the page. Only the hash of the token is in the database.

def _token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(user_id):
    """A new random token for this user, valid for SESSION_DAYS."""
    token = secrets.token_urlsafe(32)
    now = datetime.now()
    conn = get_connection()
    conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now.strftime(TIME_FORMAT),))
    conn.execute(
        "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
        (_token_hash(token), user_id, (now + timedelta(days=SESSION_DAYS)).strftime(TIME_FORMAT)),
    )
    conn.commit()
    conn.close()
    return token


def user_for_session(token):
    """The user_id of a valid, not expired token, or None."""
    if not token:
        return None
    conn = get_connection()
    row = conn.execute(
        "SELECT user_id FROM sessions WHERE token_hash = ? AND expires_at > ?",
        (_token_hash(token), datetime.now().strftime(TIME_FORMAT)),
    ).fetchone()
    conn.close()
    return row["user_id"] if row else None


def end_session(token):
    """Sign-out: the token stops working, even if someone copied the cookie."""
    if not token:
        return
    conn = get_connection()
    conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))
    conn.commit()
    conn.close()


# -------------------------------------------------------- forgot password
# 1. request_password_reset(email): a random 6-digit code goes to that email.
# 2. reset_password(email, code, new): the right code sets the new password.
# Step 1 says the same for every email, so it does not tell which emails have
# accounts. Only the code's hash is stored, and 5 wrong codes end it.

SECONDS_FORMAT = "%Y-%m-%d %H:%M:%S"


def request_password_reset(email):
    """Send a reset code if the email has an account. Raises AccountError only
    for bad input or too many requests, never for "no such account"."""
    email = clean_email(email)
    if not EMAIL_PATTERN.match(email):
        raise AccountError("Please enter a valid email address.")
    if not reset_limiter.allow(email):
        wait = reset_limiter.wait_seconds(email)
        raise AccountError(f"Too many codes asked for. Please wait {wait} seconds and try again.")
    conn = get_connection()
    try:
        row = conn.execute("SELECT id, name FROM users WHERE email = ?", (email,)).fetchone()
        if row is None:
            return
        code = f"{secrets.randbelow(1_000_000):06d}"
        expires = (datetime.now() + timedelta(minutes=RESET_MINUTES)).strftime(SECONDS_FORMAT)
        conn.execute(
            "INSERT OR REPLACE INTO password_resets (user_id, code_hash, expires_at, tries) VALUES (?, ?, ?, 0)",
            (row["id"], _token_hash(code), expires),
        )
        conn.commit()
    finally:
        conn.close()
    try:
        send_email(email, "Your KickOff password reset code",
                   f"Hi {row['name']},\n\nYour code to reset your KickOff password is: {code}\n\n"
                   f"It works for {RESET_MINUTES} minutes. If you did not ask for it, ignore this email.\n")
    except Exception as error:  # noqa: BLE001 - a mail problem must not tell who has an account
        print(f"[email] could not send the reset code: {error}")


def reset_password(email, code, new_password):
    """Set a new password with the emailed code. Returns the user_id (so the
    page can sign the user in) or raises AccountError."""
    if len(new_password or "") < MIN_PASSWORD_CHARS:
        raise AccountError(f"The password must have at least {MIN_PASSWORD_CHARS} characters.")
    wrong = AccountError("Wrong or expired code. Ask for a new one.")
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT r.user_id, r.code_hash, r.expires_at, r.tries FROM password_resets r "
            "JOIN users u ON u.id = r.user_id WHERE u.email = ?",
            (clean_email(email),),
        ).fetchone()
        if row is None or row["expires_at"] <= datetime.now().strftime(SECONDS_FORMAT) \
                or row["tries"] >= RESET_MAX_TRIES:
            raise wrong
        if not hmac.compare_digest(_token_hash((code or "").strip()), row["code_hash"]):
            conn.execute("UPDATE password_resets SET tries = tries + 1 WHERE user_id = ?", (row["user_id"],))
            conn.commit()
            raise wrong
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?",
                     (hash_password(new_password), row["user_id"]))
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (row["user_id"],))  # sign out other devices
        conn.execute("DELETE FROM password_resets WHERE user_id = ?", (row["user_id"],))
        conn.commit()
        return row["user_id"]
    finally:
        conn.close()


# --------------------------------------------------------------- profile

def get_profile(user_id):
    """{"id", "name", "email", "level", "home_field", "has_password"} or None."""
    conn = get_connection()
    row = conn.execute(
        "SELECT id, name, email, level, home_field, password_hash IS NOT NULL AS has_password "
        "FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def field_names():
    conn = get_connection()
    names = [row["name"] for row in conn.execute("SELECT name FROM fields ORDER BY name")]
    conn.close()
    return names


def update_profile(user_id, name, level, home_field):
    """Save the editable part of the profile. level / home_field may be None."""
    name = clean_name(name)
    if not name:
        raise AccountError("Please enter your name.")
    if level not in LEVELS + [None]:
        raise AccountError("Unknown level.")
    if home_field not in field_names() + [None]:
        raise AccountError("Unknown field.")
    conn = get_connection()
    conn.execute(
        "UPDATE users SET name = ?, level = ?, home_field = ? WHERE id = ?",
        (name, level, home_field, user_id),
    )
    conn.commit()
    conn.close()


def change_password(user_id, old_password, new_password):
    """Change (or, for a Google-only account, set) the password.

    Ends all the user's sessions: a device signed in with the old password
    (maybe someone else's) must sign in again.
    """
    conn = get_connection()
    try:
        row = conn.execute("SELECT password_hash FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            raise AccountError("Unknown user.")
        if row["password_hash"] and not check_password(old_password or "", row["password_hash"]):
            raise AccountError("The current password is wrong.")
        if len(new_password or "") < MIN_PASSWORD_CHARS:
            raise AccountError(f"The password must have at least {MIN_PASSWORD_CHARS} characters.")
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(new_password), user_id))
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        conn.commit()
    finally:
        conn.close()


def profile_for_ai(user_id):
    """The profile as a short note for the AI (in the per-call system message).

    Only what helps with bookings. Empty string if nothing is set.
    """
    profile = get_profile(user_id)
    if not profile:
        return ""
    lines = [f"The user's name is {profile['name']}."]
    if profile["level"]:
        lines.append(f"Their level is {profile['level']}: use it when they create a game and do not say a level.")
    if profile["home_field"]:
        lines.append(
            f"Their home field is {profile['home_field']}: prefer it when they do not name a field "
            "(but still show other fields if it has nothing)."
        )
    return "\n".join(lines)
