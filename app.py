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
  all buttons are disabled (see "One turn at a time" below). Before this,
  sending 3 messages quickly lost the middle one and left the first unanswered.

The parts about bookings (Confirm/Dismiss cards, the notification bell, the
background job for deadlines) are written in ui_parts.py. This file only
calls them.
"""

import streamlit as st

from assistant import stream_assistant
from database import get_connection
from guardrails import MAX_MESSAGE_CHARS, check_input, check_output, safe_markdown
from llm import LLMError, Usage
from rag import collect_sources, format_source

from ui_parts import show_bell, show_cards, start_background_jobs


st.set_page_config(page_title="KickOff", page_icon="⚽")

# Started only once per server, safe to call on every run.
start_background_jobs()


def load_users():
    """All users from the database as {id: name}."""
    conn = get_connection()
    rows = conn.execute("SELECT id, name FROM users ORDER BY id").fetchall()
    conn.close()
    return {row["id"]: row["name"] for row in rows}


users = load_users()
if not users:
    st.error("The database is empty. Run `py seed.py` first.")
    st.stop()

# --- One turn at a time ---
# When the user sends a message, submit() (below) only saves it here as the
# turn to answer. The page is then drawn again with everything disabled, and
# the AI answers. When the answer is ready, the page is drawn once more with
# everything enabled. So a new message can never stop an answer half-way.
turn = st.session_state.get("turn")  # {"user_id", "text", "start"} or None
busy = turn is not None

# --- sidebar: who am I? ---
# There is no login in this prototype. The switcher shows that every user
# sees only their own data: user_id is chosen HERE, by our program, and is
# never something the AI can choose.
with st.sidebar:
    user_id = st.selectbox(
        "👤 You are",
        options=list(users),
        format_func=lambda uid: users[uid],
        disabled=busy,
    )
    if busy:
        user_id = turn["user_id"]  # the turn belongs to the user who sent it
    show_bell(user_id)
    new_chat = st.button("New chat", disabled=busy)

# Every user has their own conversation, so switching from Мария to Иван
# does not mix their chats. {user_id: [messages]}
# The cost of each answer is kept next to it: {user_id: {message index: text}}.
# (Not inside the message: the messages are sent to the AI as they are.)
conversations = st.session_state.setdefault("conversations", {})
messages = conversations.setdefault(user_id, [])
costs = st.session_state.setdefault("costs", {}).setdefault(user_id, {})
if new_chat:
    messages.clear()
    costs.clear()


def add_message(text):
    """Add a message to the current user's chat (e.g. the result of Confirm).

    It goes into the conversation as an assistant message, so it is shown on
    the page and the AI knows about it in the next turn.
    """
    messages.append({"role": "assistant", "content": text})


st.title("⚽ KickOff")
st.caption(f"AI assistant for booking football fields · you are **{users[user_id]}**")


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
        with st.chat_message(message["role"]):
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
    user_text = st.session_state.message_box
    # Input guardrail: empty, too long, or too many messages per minute.
    # A rejected message never reaches the AI, so it costs nothing.
    problem = check_input(user_id, user_text)
    if problem:
        st.session_state.notice = ("warning", problem, user_text)
    else:
        st.session_state.turn = {"user_id": user_id, "text": user_text, "start": len(messages)}


# 3. The message box. max_chars stops typing at the limit in the browser, so a
#    long text is not typed in vain and then rejected.
st.chat_input(
    "E.g. We are 12, any free field on Friday evening?",
    key="message_box",
    max_chars=MAX_MESSAGE_CHARS,
    disabled=busy,
    on_submit=submit,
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
    with st.chat_message("assistant"):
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
