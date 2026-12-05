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

The parts about bookings (Confirm/Cancel cards, the notification bell, the
background job for deadlines) are written in ui_parts.py. This file only
calls them.
"""

import itertools

import streamlit as st

from assistant import stream_assistant
from database import get_connection
from guardrails import check_input, check_output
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

# --- sidebar: who am I? ---
# There is no login in this prototype. The switcher shows that every user
# sees only their own data: user_id is chosen HERE, by our program, and is
# never something the AI can choose.
with st.sidebar:
    user_id = st.selectbox(
        "👤 You are",
        options=list(users),
        format_func=lambda uid: users[uid],
    )
    show_bell(user_id)
    new_chat = st.button("New chat")

# Every user has their own conversation, so switching from Мария to Иван
# does not mix their chats. {user_id: [messages]}
if "conversations" not in st.session_state:
    st.session_state.conversations = {}
messages = st.session_state.conversations.setdefault(user_id, [])
if new_chat:
    messages.clear()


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
#    we do not show on the page.
turn_start = 0  # where the current turn (user question + everything after it) starts
for index, message in enumerate(messages):
    if message["role"] == "user":
        turn_start = index
    is_text = message["role"] in ("user", "assistant") and not message.get("tool_calls")
    if is_text:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])
            if message["role"] == "assistant":
                show_sources(messages[turn_start:index + 1])

# 2. Wait for a new message from the user.
user_text = st.chat_input("E.g. We are 12, any free field on Friday evening?")

# Input guardrail: too long, empty, or too many messages per minute.
# A rejected message never reaches the AI, so it costs nothing.
problem = check_input(user_id, user_text) if user_text else None
if problem:
    st.warning(problem)
elif user_text:
    with st.chat_message("user"):
        st.markdown(user_text)

    length_before = len(messages)
    messages.append({"role": "user", "content": user_text})
    usage = Usage()

    with st.chat_message("assistant"):
        try:
            stream = stream_assistant(messages, usage, user_id)
            # Until the first words arrive (the AI may be running tools),
            # show a spinner. Then the text appears as the AI writes it.
            with st.spinner("Searching..."):
                first_piece = next(stream, "")
            answer_box = st.empty()
            answer = answer_box.write_stream(itertools.chain([first_piece], stream))
            # Output guardrail: if the answer is not OK, replace it on the page
            # AND in the history, so the AI does not see it in the next turn.
            safe_answer, output_problem = check_output(answer if isinstance(answer, str) else "")
            if output_problem:
                answer_box.markdown(safe_answer)
                messages[-1]["content"] = safe_answer
                print(f"   [guardrail] {output_problem}")
            show_sources(messages[length_before:])
        except LLMError as error:
            # A problem we know how to explain (rate limit, timeout, wrong key...)
            st.error(str(error))
            del messages[length_before:]  # forget this failed turn
        except Exception as error:
            st.error(f"Unexpected error: {error}")
            del messages[length_before:]

    # Cost of this answer, small and grey under the chat.
    st.caption(f"💰 {usage.summary()}")

# 3. Cards waiting for Confirm / Cancel (from ui_parts.py).
show_cards(user_id, add_message)
