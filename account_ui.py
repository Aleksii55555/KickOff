"""
account_ui.py - the sign-in page and the Profile page of the website.

The logic (passwords, the database) is in accounts.py; this file only draws.

Google sign-in uses Streamlit's built-in st.login. It is shown only when
.streamlit/secrets.toml has an [auth.google] section (see
.streamlit/secrets.toml.example). Without it, email + password still works.

Signed in with a password, the browser gets a "remember me" cookie
(SESSION_COOKIE) with a random token, so reloading the page keeps the user
signed in for SESSION_DAYS. Streamlit can read cookies (st.context.cookies)
but not set them, so a tiny script in an invisible frame sets it. Google
sign-in has its own cookie (from st.login).
"""

import json
from datetime import datetime

import streamlit as st
import streamlit.components.v1 as components

from accounts import (LEVELS, MAX_NAME_CHARS, MIN_PASSWORD_CHARS, SESSION_DAYS, AccountError,
                      RESET_MINUTES, change_password, create_session, end_session, field_names,
                      get_profile, google_user, request_password_reset, reset_password, sign_in,
                      sign_up, update_profile, user_for_session)
from bookings import get_my_bookings
from ui_style import empty, esc, initial, profile_chips, row, section_label

# Everything in st.session_state that belongs to the signed-in user.
USER_STATE = ["user_id", "session_token", "conversations", "costs", "suggestions", "notice", "turn", "page"]
SESSION_COOKIE = "kickoff_session"


def google_configured():
    """True if secrets.toml has an [auth.google] section with a real client id
    (not the placeholder from the example), so the button never leads to an error."""
    try:
        client_id = st.secrets["auth"]["google"]["client_id"]
    except Exception:  # no secrets.toml, or no [auth.google] in it
        return False
    return client_id.endswith(".apps.googleusercontent.com") and not client_id.lower().startswith(("paste", "your-"))


def signed_in_user_id():
    """The user_id of whoever is signed in, or None."""
    if google_configured() and st.user.is_logged_in:
        try:
            return google_user(st.user.get("email"), st.user.get("name"),
                               st.user.get("email_verified", True))
        except AccountError as error:
            st.error(str(error))
            st.button("Sign out", on_click=st.logout)
            st.stop()
    if st.session_state.get("user_id") is None and not st.session_state.get("signed_out"):
        # A reload: the page is new, but the browser still has the cookie.
        token = read_session_cookie()
        user_id = user_for_session(token)
        if user_id is not None:
            st.session_state.user_id = user_id
            st.session_state.session_token = token
    user_id = st.session_state.get("user_id")
    if user_id is not None and get_profile(user_id) is None:
        sign_out()  # the user is gone, e.g. after `py seed.py` with fewer users
        return None
    return user_id


def read_session_cookie():
    """The token from the browser's cookie, or None. (Tests replace this.)

    Note: st.context.cookies are the cookies the browser sent when the page
    was OPENED; they do not change until the next reload.
    """
    return st.context.cookies.get(SESSION_COOKIE)


def _start_session(user_id):
    """Signed in with a password: remember the user (see keep_session_cookie)."""
    st.session_state.user_id = user_id
    st.session_state.session_token = create_session(user_id)
    st.session_state.pop("signed_out", None)


def _cookie_script(token):
    """Set (token) or delete (None) the cookie in the page around the frame.

    SameSite=Strict: the browser does not send it with requests from other
    sites. Secure (only over https) when the site runs on https.
    """
    if token:
        cookie = f"{SESSION_COOKIE}={token}; Max-Age={SESSION_DAYS * 24 * 3600}; Path=/; SameSite=Strict"
    else:
        cookie = f"{SESSION_COOKIE}=; Max-Age=0; Path=/; SameSite=Strict"
    components.html(
        """<script>
        const page = window.parent;
        page.document.cookie = %s + (page.location.protocol === "https:" ? "; Secure" : "");
        </script>""" % json.dumps(cookie),
        height=0,
    )


def keep_session_cookie():
    """Call on every page of a signed-in user. Drawn on every run (not just
    once), because a frame removed by the next run may not have run yet."""
    token = st.session_state.get("session_token")
    if token:
        _cookie_script(token)


def sign_out():
    end_session(st.session_state.get("session_token"))  # the old cookie stops working
    for key in USER_STATE:
        st.session_state.pop(key, None)
    # Do not sign in again from the cookie the page was opened with
    # (st.context.cookies still has it until the next reload).
    st.session_state.signed_out = True
    if google_configured() and st.user.is_logged_in:
        st.logout()


# ---------------------------------------------------------------- sign in

DEMO_USERS = [("Alex", "alex@kickoff.test"), ("Maria", "maria@kickoff.test"),
              ("Ivan", "ivan@kickoff.test"), ("Georgi", "georgi@kickoff.test")]
DEMO_PASSWORD = "kickoff123"  # the same as in seed.py


def _fill_demo(email):
    """A demo button: put the account into the sign-in form (runs before the form is drawn)."""
    st.session_state.sign_in_email = email
    st.session_state.sign_in_password = DEMO_PASSWORD


def _sign_in_hero():
    fields = len(field_names())
    features = [
        ("🏟️", "Whole fields", "for your team, at real prices"),
        ("👥", "Open games", "to join when you are on your own"),
        ("📄", "Field rules", "answered from the official documents"),
    ]
    items = "".join(
        f'<li><span class="ko-feature-icon">{icon}</span>'
        f'<span><b>{title}</b><br><span class="ko-feature-text">{text}</span></span></li>'
        for icon, title, text in features
    )
    st.html(
        '<div class="ko-hero ko-auth-hero">'
        '<div class="ko-pitch-box"></div><div class="ko-pitch-spot"></div>'
        '<div class="ko-brand"><span class="ko-brand-ball">⚽</span>Kick<span class="ko-dot">Off</span></div>'
        '<div class="ko-eyebrow">Football fields · Sofia</div>'
        '<div class="ko-hero-title">Book your next game<br>in one <span class="ko-dot">message.</span></div>'
        '<p>Tell the assistant how many you are and when. It finds free fields and open games; '
        'you confirm with one click.</p>'
        f'<ul class="ko-features">{items}</ul>'
        '<div class="ko-stats">'
        f'<div><b>{fields}</b><span>fields</span></div>'
        '<div><b>1</b><span>message</span></div>'
        '<div><b>0</b><span>phone calls</span></div>'
        '</div></div>'
    )


def show_sign_in():
    """The page for visitors who are not signed in."""
    _cookie_script(None)  # signed out: the browser forgets the token
    st.html("<style>.block-container { max-width: 1080px; padding-top: 4rem; }</style>")

    # One card: the pitch on the left, the form on the right (ui_style.py makes
    # both halves the same height, and the form area a fixed minimum height,
    # so switching tabs does not change the card's size).
    with st.container(key="auth_shell"):
        left, right = st.columns([1.1, 1], gap=None)
        with left:
            _sign_in_hero()
        with right, st.container(key="auth_card"):
            _sign_in_forms()


def _start_reset():
    st.session_state.reset_step = "email"
    st.session_state.reset_email = st.session_state.get("sign_in_email", "")


def _stop_reset():
    for key in ("reset_step", "reset_sent_to"):
        st.session_state.pop(key, None)


def _reset_forms():
    """Forgot password: step 1 asks for the email, step 2 for the code + new password."""
    st.html('<div class="ko-auth-head"><div class="ko-auth-title">Reset your password</div>'
            '<div class="ko-auth-sub">We email you a 6-digit code. Enter it with a new password.</div></div>')

    if st.session_state.reset_step == "email":
        with st.form("reset_email_form", border=False):
            email = st.text_input("Email", key="reset_email", placeholder="you@example.com",
                                  icon=":material/mail:")
            if st.form_submit_button("Send code", type="primary", width="stretch"):
                try:
                    request_password_reset(email)
                    st.session_state.reset_sent_to = email.strip()
                    st.session_state.reset_step = "code"
                    st.rerun()
                except AccountError as error:
                    st.error(str(error))
    else:
        st.info(f"If **{st.session_state.reset_sent_to}** has an account, a code is on its way. "
                f"It works for {RESET_MINUTES} minutes.", icon=":material/mark_email_read:")
        with st.form("reset_code_form", border=False):
            code = st.text_input("Code from the email", key="reset_code", max_chars=6,
                                 placeholder="123456", icon=":material/pin:")
            new = st.text_input("New password", type="password", key="reset_new_password",
                                placeholder=f"At least {MIN_PASSWORD_CHARS} characters",
                                icon=":material/lock:")
            if st.form_submit_button("Set new password", type="primary", width="stretch"):
                try:
                    user_id = reset_password(st.session_state.reset_sent_to, code, new)
                    _stop_reset()
                    _start_session(user_id)
                    st.rerun()
                except AccountError as error:
                    st.error(str(error))
        st.button("Send a new code", key="reset_again", type="tertiary",
                  on_click=lambda: st.session_state.update(reset_step="email"))

    st.button("Back to sign in", key="reset_back", type="tertiary", icon=":material/arrow_back:",
              on_click=_stop_reset)


def _sign_in_forms():
    if st.session_state.get("reset_step"):
        _reset_forms()
        return
    st.html('<div class="ko-auth-head"><div class="ko-auth-title">Welcome to the pitch</div>'
            '<div class="ko-auth-sub">Sign in or create a free account to start booking.</div></div>')
    if google_configured():
        st.button("Continue with Google", icon=":material/account_circle:", width="stretch",
                  on_click=st.login, args=("google",))
        st.html('<div class="ko-or">or with email</div>')

    sign_in_tab, sign_up_tab = st.tabs(["Sign in", "Create account"])

    with sign_in_tab:
        with st.form("sign_in_form", border=False):
            email = st.text_input("Email", key="sign_in_email", placeholder="you@example.com",
                                  icon=":material/mail:")
            password = st.text_input("Password", type="password", key="sign_in_password",
                                     placeholder="Your password", icon=":material/lock:")
            if st.form_submit_button("Sign in", type="primary", width="stretch"):
                try:
                    _start_session(sign_in(email, password))
                    st.rerun()
                except AccountError as error:
                    st.error(str(error))
        st.button("Forgot password?", key="forgot_password", type="tertiary", on_click=_start_reset)

        st.html('<div class="ko-or">or try a demo player</div>')
        with st.container(key="demo_users", horizontal=True, gap="small"):
            for name, email in DEMO_USERS:
                st.button(name, key=f"demo_{name.lower()}", on_click=_fill_demo, args=(email,),
                          help=f"Fill in {email} (after `py seed.py`)")

    with sign_up_tab, st.form("sign_up_form", border=False):
        name = st.text_input("Name", max_chars=MAX_NAME_CHARS, key="sign_up_name",
                             placeholder="What the team calls you", icon=":material/person:")
        email = st.text_input("Email", key="sign_up_email", placeholder="you@example.com",
                              icon=":material/mail:")
        password = st.text_input("Password", type="password", key="sign_up_password",
                                 placeholder=f"At least {MIN_PASSWORD_CHARS} characters",
                                 icon=":material/lock:")
        if st.form_submit_button("Create account", type="primary", width="stretch"):
            try:
                _start_session(sign_up(name, email, password))
                st.session_state.page = "Profile"  # first stop: set level and home field
                st.rerun()
            except AccountError as error:
                st.error(str(error))


# ---------------------------------------------------------------- profile

def _when(item):
    """'2026-12-25 18:00' + '2026-12-25 19:00' -> 'Fri 25 Dec · 18:00–19:00'"""
    try:
        day = datetime.strptime(item["start_time"], "%Y-%m-%d %H:%M").strftime("%a %d %b")
    except (TypeError, ValueError):
        day = item["start_time"][:10]
    return f"{day} · {item['start_time'][-5:]}–{item['end_time'][-5:]}"


def show_profile(user_id):
    profile = get_profile(user_id)
    bookings = get_my_bookings(user_id)
    fields_booked = [b for b in bookings if b["game_id"] is None]
    games = [b for b in bookings if b["game_id"] is not None]

    # Player card
    st.html(
        f'<div class="ko-hero"><div class="ko-profile-head">'
        f'<div class="ko-avatar ko-big">{initial(profile["name"])}</div><div>'
        f'<div class="ko-eyebrow">Player profile</div>'
        f'<div class="ko-hero-title">{esc(profile["name"])}</div>'
        f'<div class="ko-user-mail">{esc(profile["email"] or "")}</div>'
        f'{profile_chips(profile)}</div></div></div>'
    )
    if st.session_state.pop("profile_saved", False):
        st.toast("Profile saved", icon="✅")

    stats = st.columns(3)
    stats[0].metric("Field bookings", len(fields_booked))
    stats[1].metric("Open games", len(games))
    stats[2].metric("Organizing", sum(1 for g in games if g["i_am_organizer"]))

    section_label("Your details")
    with st.form("profile_form"):
        left, right = st.columns(2)
        name = left.text_input("Name", profile["name"], max_chars=MAX_NAME_CHARS)
        right.text_input("Email", profile["email"] or "", disabled=True)
        levels = [None] + LEVELS
        level = left.selectbox("Level", levels, index=levels.index(profile["level"]),
                               format_func=lambda v: "Not set" if v is None else v.capitalize())
        fields = [None] + field_names()
        home = profile["home_field"] if profile["home_field"] in fields else None
        home_field = right.selectbox("Home field", fields, index=fields.index(home),
                                     format_func=lambda v: "Not set" if v is None else v)
        st.caption("The assistant uses your level and home field when you don't name them.")
        if st.form_submit_button("Save profile", type="primary"):
            try:
                update_profile(user_id, name, level, home_field)
                st.session_state.profile_saved = True
                st.rerun()  # so the sidebar shows the new name too
            except AccountError as error:
                st.error(str(error))

    title = "Change password" if profile["has_password"] else "Set a password (to sign in without Google)"
    with st.expander(title, icon=":material/lock:"), st.form("password_form", clear_on_submit=True, border=False):
        old = st.text_input("Current password", type="password") if profile["has_password"] else ""
        new = st.text_input(f"New password (at least {MIN_PASSWORD_CHARS} characters)", type="password")
        if st.form_submit_button("Save password"):
            try:
                change_password(user_id, old, new)  # this also signs out every other device
                if st.session_state.get("session_token"):
                    st.session_state.session_token = create_session(user_id)  # ... but not this one
                st.success("Password saved. Other devices were signed out.")
            except AccountError as error:
                st.error(str(error))

    section_label("My bookings")
    if not fields_booked:
        empty("No field bookings yet. Ask the assistant to find a free field.")
    for booking in fields_booked:
        row("🏟️", booking["field"], _when(booking), [(f"{booking['price']:.2f} лв.", "")])

    section_label("My games")
    if not games:
        empty("You have not organized or joined any open games.")
    for game in games:
        role = ("Organizer", "") if game["i_am_organizer"] else (f"{game['seats']} seat(s)", "muted")
        status = {
            "open": (f"{game['joined']}/{game['capacity']} players", "ok"),
            "confirmed": ("Confirmed", "ok"),
            "cancelled": ("Cancelled", "bad"),
        }.get(game["game_status"], (game["game_status"], "muted"))
        meta = f"{game['field']} · {_when(game)}"
        if game["game_status"] == "open":
            meta += f" · fills by {game['deadline'][-5:]} on {game['deadline'][:10]}"
        row("⚽", game["game_name"], meta, [role, status])
    if bookings:
        st.caption("To cancel something, ask the assistant in the chat.")
