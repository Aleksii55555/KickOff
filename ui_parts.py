"""
ui_parts.py - parts of the website that belong to the bookings backend:
confirmation cards, the notifications bell and the background job.

app.py calls these functions, so the backend can grow without changing app.py.

- show_cards            -> step 5
- show_bell             -> step 9 (stub for now)
- start_background_jobs -> step 9 (stub for now)
"""

import streamlit as st

from actions import confirm_action, list_pending, reject_action


def show_cards(user_id, on_result):
    """Draw this user's pending cards with Confirm / Cancel.

    The cards are read from the DATABASE, not from the AI's text, so what the
    user sees is exactly what the server will do (and the price is the real one).

    After a click we call on_result(text), e.g. on_result("✅ Booked: ..."),
    so app.py adds the text to the chat and the AI knows about it.
    """

    # Button callbacks run BEFORE the page is drawn again, so the message
    # from on_result is already in the chat when the page appears.
    def confirm(action_id):
        result = confirm_action(action_id, user_id)
        on_result(("✅ " if result["ok"] else "❌ ") + result["message"])

    def cancel(action_id):
        reject_action(action_id, user_id)
        on_result("Cancelled. Nothing was changed.")

    for card in list_pending(user_id):
        action_id = card["action_id"]
        with st.container(border=True):
            st.markdown(f"**{card['title']}**")
            for label, value in card["details"].items():
                st.markdown(f"{label}: **{value}**")
            st.caption(f"Valid until {card['expires_at'][-5:]}")
            left, right = st.columns(2)
            left.button("✅ Confirm", key=f"confirm_{action_id}", type="primary",
                        on_click=confirm, args=(action_id,), width="stretch")
            right.button("✖ Cancel", key=f"cancel_{action_id}",
                         on_click=cancel, args=(action_id,), width="stretch")


def show_bell(user_id):
    """Draw 🔔 with the number of unread notifications and the list (sidebar)."""


def start_background_jobs():
    """Start the every-minute deadline job once per server. Safe on every rerun."""
