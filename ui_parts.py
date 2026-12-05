"""
ui_parts.py - parts of the website that belong to the bookings backend:
confirmation cards, the notifications bell and the background job.

app.py calls these functions, so the backend can grow without changing app.py.

STUBS (step 0): they do nothing yet.
- show_cards            -> step 5
- show_bell             -> step 9
- start_background_jobs -> step 9
"""


def show_cards(user_id, on_result):
    """Draw this user's pending cards with Confirm / Cancel.

    After a click, call on_result(text), e.g. on_result("✅ Booked: ..."),
    so app.py adds the text to the chat and the AI knows about it.
    """


def show_bell(user_id):
    """Draw 🔔 with the number of unread notifications and the list (sidebar)."""


def start_background_jobs():
    """Start the every-minute deadline job once per server. Safe on every rerun."""
