"""
Fixes found by testing the website by hand. No API key needed: the AI is
replaced by a fake that answers instantly.

- Messages sent quickly were lost: a new message stopped the answer that was
  still running. Now one turn runs at a time and the message box is disabled.
- Images in chat messages loaded from any outside address.
- English questions got Bulgarian answers.
- Typing slot numbers showed which slots exist and which are taken.
- Double clicks posted "already handled", and dismissing a cancellation card
  said "Cancelled", which read as if the booking was cancelled.
- The message box did not stop at the length limit.
- A seed game called "Петъчна игра" fell on a Tuesday.
"""

import pytest
from streamlit.testing.v1 import AppTest

import assistant
import llm
import suggestions
import ui_parts
from actions import (SLOT_NOT_AVAILABLE, ActionError, confirm_action, propose_book_field,
                     propose_create_game, reject_action)
from assistant import clock_message, reply_language
from bookings import search_free_slots
from guardrails import MAX_MESSAGE_CHARS, safe_markdown

ALEX = 1


# --------------------------------------------------------------- the page

@pytest.fixture
def page(monkeypatch):
    """app.py with a fake AI. Every call to the fake is recorded in `calls`."""
    calls = []

    def fake_stream_assistant(messages, usage, user_id):
        import streamlit as st
        calls.append({"text": messages[-1]["content"], "busy": "turn" in st.session_state})
        answer = f"Answer to: {messages[-1]['content']}"
        messages.append({"role": "assistant", "content": answer})
        yield answer

    monkeypatch.setattr(assistant, "stream_assistant", fake_stream_assistant)
    monkeypatch.setattr(suggestions, "suggest_next",
                        lambda messages, usage, profile="": f"Next after: {messages[-2]['content']}")
    monkeypatch.setattr(ui_parts, "start_background_jobs", lambda: None)
    app = AppTest.from_file("../app.py", default_timeout=30)
    app.session_state["user_id"] = ALEX  # signed in (sign-in itself: test_accounts.py)
    app.run()
    assert not app.exception
    return app, calls


def chat_texts(app):
    return [m.value for m in app.markdown]


def test_every_message_gets_its_own_answer(page):
    app, calls = page
    for text in ["first", "second", "third"]:
        app.chat_input[0].set_value(text).run()
        assert not app.exception

    texts = chat_texts(app)
    for text in ["first", "second", "third"]:
        assert text in texts
        assert f"Answer to: {text}" in texts
    # The AI ran while the turn was marked busy (message box disabled) ...
    assert [c["text"] for c in calls] == ["first", "second", "third"]
    assert all(c["busy"] for c in calls)
    # ... and afterwards the box is enabled again.
    assert "turn" not in app.session_state
    assert not app.chat_input[0].proto.disabled


def test_suggestion_is_shown_in_the_empty_message_box(page):
    app, _ = page
    assert "E.g." in app.chat_input[0].proto.placeholder  # nothing to guess yet

    app.chat_input[0].set_value("first").run()
    assert app.chat_input[0].proto.placeholder.startswith("Next after: first")
    assert "Tab" in app.chat_input[0].proto.placeholder

    app.chat_input[0].set_value("second").run()  # the old guess is replaced
    assert app.chat_input[0].proto.placeholder.startswith("Next after: second")


def test_new_chat_forgets_the_suggestion(page):
    app, _ = page
    app.chat_input[0].set_value("first").run()
    app.button(key="new_chat").click().run()
    assert "E.g." in app.chat_input[0].proto.placeholder


def test_suggestion_text_is_cleaned():
    assert suggestions._clean('  "Book it for  8pm"\n') == "Book it for 8pm"
    assert suggestions._clean("„Да, запази го“") == "Да, запази го"
    assert suggestions._clean("NONE") == ""
    assert suggestions._clean("") == ""
    assert suggestions._clean("x" * 500) == ""  # went off track


def test_suggestion_error_means_no_suggestion(monkeypatch):
    def broken(request, usage):
        raise llm.LLMError("Too many requests to the AI (rate limit).")

    monkeypatch.setattr(suggestions, "complete_text", broken)
    chat = [{"role": "user", "content": "Free field on Friday?"},
            {"role": "assistant", "content": "Yes, Arena Mladost at 19:00."}]
    assert suggestions.suggest_next(chat, llm.Usage()) == ""


def test_suggestion_sees_only_the_visible_chat_in_the_users_language(monkeypatch):
    seen = {}

    def fake(request, usage):
        seen["request"] = request
        return "Запази го"

    monkeypatch.setattr(suggestions, "complete_text", fake)
    chat = [{"role": "user", "content": "Има ли игрище в петък?"},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "1"}]},
            {"role": "tool", "content": "SECRET TOOL RESULT"},
            {"role": "assistant", "content": "Да, Arena Mladost в 19:00."}]
    assert suggestions.suggest_next(chat, llm.Usage(), "Their home field is Арена Младост.") == "Запази го"
    system, transcript = seen["request"]
    assert "Bulgarian" in system["content"]
    assert "Their home field is Арена Младост." in system["content"]  # the profile goes in
    assert "Арена Младост." not in transcript["content"]  # ... as a note, not as part of the chat
    assert "SECRET TOOL RESULT" not in transcript["content"]
    assert "Arena Mladost в 19:00" in transcript["content"]


def test_message_box_stops_at_the_length_limit(page):
    app, _ = page
    assert app.chat_input[0].proto.max_chars == MAX_MESSAGE_CHARS


def test_rejected_message_is_shown_back_to_copy(page, monkeypatch):
    app, calls = page
    monkeypatch.setattr("guardrails.rate_limiter.allow", lambda user_id: False)
    app.chat_input[0].set_value("my long careful question").run()

    assert calls == []  # never reached the AI
    assert any("Too many messages." in w.value for w in app.warning)
    assert any(c.value == "my long careful question" for c in app.code)


def test_images_in_the_chat_are_not_shown(page):
    app, _ = page
    app.chat_input[0].set_value("look ![x](https://evil.example/t.png)").run()
    shown = " ".join(chat_texts(app))
    assert "![x](https://evil.example" not in shown
    assert "!\\[x](https://evil.example/t.png)" in shown


# ---------------------------------------------------------------- images

def test_safe_markdown_escapes_every_image_form():
    for text in ["![x](https://evil.example/t.png)", "![x][ref]\n\n[ref]: https://evil.example/t.png"]:
        assert "![" not in safe_markdown(text)
    assert safe_markdown("a [link](https://example.com)") == "a [link](https://example.com)"
    assert safe_markdown(None) == ""


# -------------------------------------------------------------- language

def test_reply_language_follows_the_alphabet():
    assert reply_language("Can I play with studs in Люлин?") == "English"
    assert reply_language("Може ли с шипове на Люлин?") == "Bulgarian"
    assert reply_language("Искам Arena Mladost в петък") == "Bulgarian"


def test_clock_message_names_the_language_of_the_last_user_message():
    messages = [
        {"role": "user", "content": "Има ли свободно игрище?"},
        {"role": "assistant", "content": "Да."},
        {"role": "user", "content": "And on Sunday?"},
    ]
    assert "in English" in clock_message(messages)["content"]


def test_the_prompt_forbids_showing_internal_ids():
    assert "Never show internal ids" in assistant.system_prompt()


# ------------------------------------------------------------ slot numbers

def test_taken_and_missing_slots_give_the_same_answer(db):
    taken = db.execute("SELECT id FROM slots WHERE status = 'booked' LIMIT 1").fetchone()[0]
    answers = []
    for slot_id in [taken, 999999]:
        with pytest.raises(ActionError) as error:
            propose_book_field(ALEX, slot_id)
        answers.append(str(error.value))
        with pytest.raises(ActionError) as error:
            propose_create_game(ALEX, slot_id, "Нова игра", "beginner")
        answers.append(str(error.value))
    assert set(answers) == {SLOT_NOT_AVAILABLE}


# ------------------------------------------------------------ double clicks

def test_second_confirm_is_marked_already_handled():
    card = propose_book_field(ALEX, search_free_slots()[0]["slot_id"])
    assert confirm_action(card["action_id"], ALEX)["ok"]
    second = confirm_action(card["action_id"], ALEX)
    assert second["already_handled"] and not second["ok"]


def test_reject_tells_if_it_changed_anything():
    card = propose_book_field(ALEX, search_free_slots()[0]["slot_id"])
    assert reject_action(card["action_id"], ALEX) is True
    assert reject_action(card["action_id"], ALEX) is False


# ---------------------------------------------------------------- seed data

def test_seed_game_names_do_not_mention_a_weekday(db):
    weekdays = ["понедел", "вторни", "сряд", "четвърт", "петъч", "събот", "недел"]
    names = [row[0].lower() for row in db.execute("SELECT name FROM games")]
    assert names and not [n for n in names if any(day in n for day in weekdays)]
