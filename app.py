"""
app.py - the KickOff website (a simple chat page).

Run:
    py -m streamlit run app.py
It opens in the browser at http://localhost:8501

How Streamlit works (the important part):
- The whole file runs from top to bottom EVERY time the user does something
  (sends a message, clicks a button).
- Normal variables are lost between runs. What must be remembered (the
  conversations) is kept in `st.session_state`, a dictionary that survives.
- If the user does something WHILE a run is still going, Streamlit stops that
  run and starts a new one. So while the AI is answering, the message box and
  all buttons are disabled (see "One turn at a time" below). Otherwise
  sending 3 messages quickly would lose the middle one and leave the first
  unanswered.

The parts about bookings (Confirm/Dismiss cards, the notification bell, the
background job for deadlines) are written in ui_parts.py. This file only
calls them.
"""

import json

import streamlit as st
import streamlit.components.v1 as components

from assistant import stream_assistant
from account_ui import keep_session_cookie, show_profile, show_sign_in, sign_out, signed_in_user_id
from accounts import get_profile, profile_for_ai
from database import create_tables, get_connection
from guardrails import MAX_MESSAGE_CHARS, check_input, check_output, safe_markdown
from llm import LLMError, Usage
from rag import collect_sources, format_source
from suggestions import suggest_next

from ui_parts import show_bell, show_cards, start_background_jobs
from ui_style import apply_style, brand, hero, section_label, user_card


st.set_page_config(page_title="KickOff", page_icon="⚽")
apply_style()  # the look (ui_style.py); colours and fonts: .streamlit/config.toml

ASSISTANT_AVATAR = "⚽"

# Started only once per server, safe to call on every run.
start_background_jobs()


# Adds any missing tables/columns (e.g. the sign-in columns to an older
# database), so the site works without running `py seed.py` again.
create_tables()


def has_fields():
    conn = get_connection()
    count = conn.execute("SELECT COUNT(*) FROM fields").fetchone()[0]
    conn.close()
    return count > 0


if not has_fields():
    st.error("The database is empty. Run `py seed.py` first.")
    st.stop()

# --- Who is signed in? ---
# user_id comes from the sign-in (account_ui.py), never from the AI. Everything
# below (chat, cards, bookings) uses only this user's data.
user_id = signed_in_user_id()
if user_id is None:
    show_sign_in()
    st.stop()
keep_session_cookie()  # "remember me" for password sign-in (see account_ui.py)

# --- One turn at a time ---
# When the user sends a message, submit() (below) only saves it here as the
# turn to answer. The page is then drawn again with everything disabled, and
# the AI answers. When the answer is ready, the page is drawn once more with
# everything enabled. So a new message can never stop an answer half-way.
turn = st.session_state.get("turn")  # {"user_id", "text", "start"} or None
busy = turn is not None

# --- sidebar: account, pages, notifications ---
profile = get_profile(user_id)
st.session_state.setdefault("page", "Chat")  # (sign-up sets "Profile" instead)
with st.sidebar:
    brand()
    user_card(profile)
    page = st.segmented_control(
        "Page", ["Chat", "Profile"], key="page", required=True,
        format_func=lambda p: {"Chat": "💬 Chat", "Profile": "👤 Profile"}[p],
        label_visibility="collapsed", width="stretch", disabled=busy,
    ) or "Chat"
    new_chat = st.button("New chat", key="new_chat", icon=":material/add_comment:", type="primary",
                         width="stretch", disabled=busy) if page == "Chat" else False
    show_bell(user_id)
    st.button("Sign out", key="sign_out", icon=":material/logout:", type="tertiary",
              on_click=sign_out, disabled=busy)

if page == "Profile":
    show_profile(user_id)
    st.stop()

# Every user has their own conversation, so when one person signs out and
# another signs in, the chats do not mix. {user_id: [messages]}
# The cost of each answer is kept next to it: {user_id: {message index: text}}.
# (Not inside the message: the messages are sent to the AI as they are.)
conversations = st.session_state.setdefault("conversations", {})
messages = conversations.setdefault(user_id, [])
costs = st.session_state.setdefault("costs", {}).setdefault(user_id, {})
# The guessed next message of each user (see suggestions.py): {user_id: text}
suggestions = st.session_state.setdefault("suggestions", {})
if new_chat:
    messages.clear()
    costs.clear()
    suggestions.pop(user_id, None)


def add_message(text):
    """Add a message to the current user's chat (e.g. the result of Confirm).

    It goes into the conversation as an assistant message, so it is shown on
    the page and the AI knows about it in the next turn.
    """
    messages.append({"role": "assistant", "content": text})
    suggestions.pop(user_id, None)  # the guess was made before this, so it is old now


def start_turn(user_text):
    """Check the message and, if it is OK, save it as the turn to answer.

    Used by the message box and by the quick-start buttons.
    """
    suggestions.pop(user_id, None)  # used or ignored, it is old after this message
    # Input guardrail: empty, too long, or too many messages per minute.
    # A rejected message never reaches the AI, so it costs nothing.
    problem = check_input(user_id, user_text)
    if problem:
        st.session_state.notice = ("warning", problem, user_text)
    else:
        st.session_state.turn = {"user_id": user_id, "text": user_text, "start": len(messages)}


def quick_starts():
    """Questions to start with: one click sends them. The first one uses the
    user's home field, if they set one."""
    home = profile["home_field"]
    return [
        ("🏟️", f"Any free slot at {home} this weekend?" if home
         else "We are 12, any free field on Saturday afternoon?"),
        ("👟", "I'm on my own - any open game this week?"),
        ("📋", "Show my bookings"),
        ("📄", "Can I play with studs at Lyulin?"),
    ]


# 0. An empty chat: a welcome banner and questions to start with.
if not messages and not busy:
    first_name = profile["name"].split()[0] if profile["name"].split() else ""
    hero("Sofia · instant booking",
         'Ready for kick<span class="ko-dot">off</span>?',
         f"Hi {first_name}! Tell me how many you are and when you want to play. "
         "I find the free fields and open games, and you confirm with one click.")
    section_label("Try one of these")
    with st.container(key="quickstart"):
        columns = st.columns(2)
        for number, (icon, text) in enumerate(quick_starts()):
            columns[number % 2].button(f"{icon}  {text}", key=f"quick_{number}", width="stretch",
                                       on_click=start_turn, args=(text,))


def show_sources(turn_messages):
    """Under an answer: the documents it is based on (from our rules search)."""
    sources = collect_sources(turn_messages)
    if sources:
        st.caption("📄 Sources: " + " | ".join(format_source(source) for source in sources))


# 1. Show the conversation so far (only user questions and AI answers).
#    It also contains the tool calls and tool results, which the AI needs but
#    we do not show on the page. Every text goes through safe_markdown, so no
#    message can make the browser load an image from an outside address.
turn_start = 0  # where the current turn (user question + everything after it) starts
for index, message in enumerate(messages):
    if message["role"] == "user":
        turn_start = index
    is_text = message["role"] in ("user", "assistant") and not message.get("tool_calls")
    if is_text:
        avatar = ASSISTANT_AVATAR if message["role"] == "assistant" else None
        with st.chat_message(message["role"], avatar=avatar):
            st.markdown(safe_markdown(message["content"]))
            if message["role"] == "assistant":
                show_sources(messages[turn_start:index + 1])
                if index in costs:
                    st.caption(f"💰 {costs[index]}")

# A problem with the last message (rejected by the guardrail, or an AI error).
# It is kept until shown once, because the page is drawn again after a turn.
# The user's text is shown too, so they can copy it and send it again.
notice = st.session_state.pop("notice", None)
if notice:
    kind, text, user_text = notice
    (st.warning if kind == "warning" else st.error)(text)
    if user_text:
        st.caption("Your message (you can copy it):")
        st.code(user_text, language=None, wrap_lines=True)

# 2. Cards waiting for Confirm / Dismiss (from ui_parts.py). Drawn BEFORE a
#    new turn, so a card stays on the page while the AI answers the next
#    message (disabled, so a click cannot interrupt the answer).
show_cards(user_id, add_message, disabled=busy)


def submit():
    """Runs when the user sends a message, before the page is drawn again."""
    start_turn(st.session_state.message_box)


# 3. The message box. max_chars stops typing at the limit in the browser, so a
#    long text is not typed in vain and then rejected.
#    Prompt suggestion: the guessed next message is shown as the faded
#    placeholder text, so it disappears as soon as the user types.
suggestion = "" if busy else suggestions.get(user_id, "")
st.chat_input(
    f"{suggestion}   ⇥ Tab" if suggestion else "E.g. We are 12, any free field on Friday evening?",
    key="message_box",
    max_chars=MAX_MESSAGE_CHARS,
    disabled=busy,
    on_submit=submit,
)

# Tab in the EMPTY message box puts the suggestion in it, to edit or send.
# Streamlit has no option for this, so a tiny script in an invisible frame
# listens for the key on the page. The old listener is removed first, so
# there is only ever one. Without a suggestion, Tab works as usual.
components.html(
    """<script>
    const page = window.parent;
    const suggestion = %s;
    if (page.kickoffTab) page.document.removeEventListener("keydown", page.kickoffTab, true);
    page.kickoffTab = (event) => {
        const box = event.target;
        if (event.key !== "Tab" || event.shiftKey || !suggestion) return;
        if (!box.matches || !box.matches('[data-testid="stChatInputTextArea"]') || box.value) return;
        event.preventDefault();
        // React keeps its own copy of the value: set it the way a user would.
        const setValue = Object.getOwnPropertyDescriptor(page.HTMLTextAreaElement.prototype, "value").set;
        setValue.call(box, suggestion);
        box.dispatchEvent(new Event("input", {bubbles: true}));
        box.setSelectionRange(suggestion.length, suggestion.length);
    };
    page.document.addEventListener("keydown", page.kickoffTab, true);
    </script>""" % json.dumps(suggestion).replace("</", "<\\/"),
    height=0,
)


def answer_turn(turn):
    """Show the user's message and stream the AI's answer under it."""
    # If an earlier try of this turn was stopped half-way (e.g. the browser
    # tab reconnected), forget what it left behind and start the turn again.
    del messages[turn["start"]:]
    messages.append({"role": "user", "content": turn["text"]})
    with st.chat_message("user"):
        st.markdown(safe_markdown(turn["text"]))

    usage = Usage()
    with st.chat_message("assistant", avatar=ASSISTANT_AVATAR):
        try:
            stream = stream_assistant(messages, usage, user_id)
            # Until the first words arrive (the AI may be running tools),
            # show a spinner. Then the text appears as the AI writes it.
            with st.spinner("Searching..."):
                answer = next(stream, "")
            answer_box = st.empty()
            answer_box.markdown(safe_markdown(answer))
            for piece in stream:
                answer += piece
                answer_box.markdown(safe_markdown(answer))
            # Output guardrail: if the answer is not OK, replace it in the
            # history, so it is not shown and the AI does not see it next turn.
            safe_answer, output_problem = check_output(answer)
            if output_problem:
                messages[-1]["content"] = safe_answer
                print(f"   [guardrail] {output_problem}")
            # Guess the user's next message (never fails: "" = no guess).
            suggestions[user_id] = suggest_next(messages, usage, profile_for_ai(user_id))
            costs[len(messages) - 1] = usage.summary()
        except LLMError as error:
            # A problem we know how to explain (rate limit, timeout, wrong key...)
            st.session_state.notice = ("error", str(error), turn["text"])
            del messages[turn["start"]:]  # forget this failed turn
        except Exception as error:
            st.session_state.notice = ("error", f"Unexpected error: {error}", turn["text"])
            del messages[turn["start"]:]


# 4. Answer the waiting turn, then draw the page again with everything
#    enabled (the answer is in the history now, so it is shown from there).
if busy:
    answer_turn(turn)
    del st.session_state.turn
    st.rerun()
