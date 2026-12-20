"""
ui_parts.py - parts of the website that belong to the bookings backend:
confirmation cards, the notifications bell and the background job.

app.py calls these functions, so the backend can grow without changing app.py.

- show_cards            -> step 5
- show_bell             -> step 9
- start_background_jobs -> step 9
"""

import threading

import streamlit as st

from actions import confirm_action, list_pending, reject_action
from guardrails import safe_markdown
from notifications import get_notifications, mark_all_read, unread_count
from scheduler import run_forever

BELL_REFRESH_SECONDS = 30


def show_cards(user_id, on_result, disabled=False):
    """Draw this user's pending cards with Confirm / Dismiss.

    The cards are read from the DATABASE, not from the AI's text, so what the
    user sees is exactly what the server will do (and the price is the real one).

    After a click we call on_result(text), e.g. on_result("✅ Booked: ..."),
    so app.py adds the text to the chat and the AI knows about it.

    disabled=True while the AI is answering: the cards stay visible, but a
    click cannot interrupt the answer.
    """

    # Button callbacks run BEFORE the page is drawn again, so the message
    # from on_result is already in the chat when the page appears.
    def confirm(action_id):
        result = confirm_action(action_id, user_id)
        if result.get("already_handled"):
            return  # a double click: the first click already posted the result
        on_result(("✅ " if result["ok"] else "❌ ") + result["message"])

    def dismiss(action_id, title):
        # "Dismissed", not "Cancelled": on a "Cancel a booking" card the word
        # "Cancelled" would read as if the booking was cancelled.
        if reject_action(action_id, user_id):
            on_result(f"✖ Dismissed the card \"{title}\". Nothing was changed.")

    for card in list_pending(user_id):
        action_id = card["action_id"]
        with st.container(border=True, key=f"card_{action_id}"):  # key: styled in ui_style.py
            st.markdown(f"**{safe_markdown(card['title'])}**")
            for label, value in card["details"].items():
                st.markdown(safe_markdown(f"{label}: **{value}**"))
            st.caption(f"Valid until {card['expires_at'][-5:]}")
            left, right = st.columns(2)
            left.button("✅ Confirm", key=f"confirm_{action_id}", type="primary", disabled=disabled,
                        on_click=confirm, args=(action_id,), width="stretch")
            right.button("✖ Dismiss", key=f"dismiss_{action_id}", disabled=disabled,
                         on_click=dismiss, args=(action_id, card["title"]), width="stretch")


def show_bell(user_id):
    """Draw 🔔 with the number of unread notifications and the list (sidebar)."""
    _bell(user_id)


# A "fragment" is a part of the page that Streamlit redraws on its own every
# 30 seconds, without the user clicking anything. So when the background job
# cancels a game, the bell updates by itself.
@st.fragment(run_every=BELL_REFRESH_SECONDS)
def _bell(user_id):
    count = unread_count(user_id)
    items = get_notifications(user_id)

    # A small pop-up for notifications that arrived while the page was open.
    seen_key = f"bell_last_seen_{user_id}"
    newest = items[0]["id"] if items else 0
    if seen_key in st.session_state:
        for item in reversed(items):
            if item["id"] > st.session_state[seen_key] and not item["is_read"]:
                st.toast(safe_markdown(item["text"]), icon="🔔")
    st.session_state[seen_key] = newest

    title = f"🔔 Notifications ({count} new)" if count else "🔔 Notifications"
    with st.expander(title, expanded=count > 0):
        if not items:
            st.caption("No notifications yet.")
        for item in items:
            marker = "🆕 " if not item["is_read"] else ""
            st.markdown(safe_markdown(f"{marker}{item['text']}"))
            st.caption(item["created_at"])
        if count:
            st.button("Mark all as read", key=f"read_all_{user_id}",
                      on_click=mark_all_read, args=(user_id,))


@st.cache_resource
def _deadline_thread():
    """st.cache_resource runs this only ONCE per server, not on every rerun,
    so there is always exactly one background thread."""
    thread = threading.Thread(target=run_forever, name="kickoff-deadlines", daemon=True)
    thread.start()
    return thread


def start_background_jobs():
    """Start the every-minute deadline job once per server. Safe on every rerun."""
    _deadline_thread()
