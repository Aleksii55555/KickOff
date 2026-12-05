"""
Step 5: the Confirm / Cancel card on a real Streamlit page (no AI needed).

AppTest runs a small page with show_cards() and clicks the buttons,
like a user in the browser would.
"""

from streamlit.testing.v1 import AppTest

from actions import propose_book_field
from bookings import search_free_slots


def page():
    # Runs inside Streamlit, so it imports what it needs itself.
    import streamlit as st

    from ui_parts import show_cards

    st.session_state.setdefault("chat", [])
    show_cards(1, st.session_state.chat.append)
    for text in st.session_state.chat:
        st.write(text)


def open_page():
    app = AppTest.from_function(page)
    app.run()
    assert not app.exception
    return app


def test_card_shows_the_real_price_and_confirm_books(db):
    slot = search_free_slots()[0]
    propose_book_field(1, slot["slot_id"])

    app = open_page()
    assert any(f"{slot['price']:.2f} лв." in m.value for m in app.markdown)

    app.button[0].click().run()  # "Confirm"

    assert "Booked" in app.session_state.chat[0]
    status = db.execute("SELECT status FROM slots WHERE id = ?", (slot["slot_id"],)).fetchone()[0]
    assert status == "booked"
    assert len(app.button) == 0  # the card is gone


def test_cancel_books_nothing(db):
    slot = search_free_slots()[0]
    propose_book_field(1, slot["slot_id"])

    app = open_page()
    app.button[1].click().run()  # "Cancel"

    assert "Nothing was changed" in app.session_state.chat[0]
    status = db.execute("SELECT status FROM slots WHERE id = ?", (slot["slot_id"],)).fetchone()[0]
    assert status == "free"
