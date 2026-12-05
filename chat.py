"""
chat.py - talk to the KickOff assistant in the terminal.

Run:
    py chat.py        -> you are user 1 (Алекс)
    py chat.py 2      -> you are user 2 (Мария)
Type 'exit' to quit.

The assistant logic is in assistant.py, the AI calls are in llm.py.
"""

import sys

from assistant import stream_assistant
from database import get_connection
from guardrails import check_input, check_output
from llm import MODEL, LLMError, Usage
from rag import collect_sources, format_source

DEFAULT_USER_ID = 1  # "Алекс"

# Read typed or piped text as UTF-8, so Cyrillic input works on Windows too.
sys.stdin.reconfigure(encoding="utf-8", errors="replace")


def user_name(user_id):
    """The user's name from the database, or None if there is no such user."""
    conn = get_connection()
    row = conn.execute("SELECT name FROM users WHERE id = ?", (user_id,)).fetchone()
    conn.close()
    return row["name"] if row else None


def read_user_id():
    """The user id from the command line (`py chat.py 2`), or the default."""
    if len(sys.argv) < 2:
        return DEFAULT_USER_ID
    try:
        user_id = int(sys.argv[1])
    except ValueError:
        sys.exit(f"The user id must be a number, e.g. `py chat.py 2`, not '{sys.argv[1]}'.")
    if user_name(user_id) is None:
        sys.exit(f"There is no user with id {user_id}. Did you run `py seed.py`?")
    return user_id


def main():
    user_id = read_user_id()
    print(f"KickOff assistant (model: {MODEL}). You are {user_name(user_id)} (user {user_id}).")
    print("Type 'exit' to quit.\n")
    messages = []  # the whole conversation, so the AI remembers context

    while True:
        user_text = input("You: ").strip()
        if user_text.lower() in ("exit", "quit"):
            break
        problem = check_input(user_id, user_text)
        if problem:
            print(f"[!] {problem}\n")
            continue

        length_before = len(messages)
        messages.append({"role": "user", "content": user_text})
        usage = Usage()
        try:
            # Print every piece of the answer as soon as it arrives.
            # "KickOff:" is printed with the first piece, so the [tool] lines
            # printed while the tools run do not end up in the middle of it.
            started = False
            for piece in stream_assistant(messages, usage, user_id):
                if not started:
                    print("\nKickOff: ", end="")
                    started = True
                print(piece, end="", flush=True)
            print()
            # Output guardrail. The text is already on the screen (streaming),
            # but we replace it in the history, so the AI does not see it again.
            safe_answer, output_problem = check_output(messages[-1]["content"])
            if output_problem:
                messages[-1]["content"] = safe_answer
                print(f"[guardrail] {output_problem}. Instead: {safe_answer}")
            for source in collect_sources(messages[length_before:]):
                print(f"   [source] {format_source(source)}")
        except LLMError as error:
            # A problem we know how to explain (rate limit, timeout, wrong key...)
            print(f"\n[error] {error}")
            del messages[length_before:]  # forget this whole failed turn
        except Exception as error:
            # Anything unexpected - show it, but keep the chat running.
            print(f"\n[unexpected error] {type(error).__name__}: {error}")
            del messages[length_before:]
        print(f"   [cost] {usage.summary()}\n")


if __name__ == "__main__":
    main()
