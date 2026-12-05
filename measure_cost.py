"""
measure_cost.py - how many tokens a follow-up question costs, with and without
the shorter history (step 10). The numbers go into DEFENSE.md.

Run (needs GROQ_API_KEY and Ollama):
    py measure_cost.py

A fair A/B test: the AI answers differently every time, so two separate
conversations cannot be compared. Instead we build ONE conversation (4
questions), make two identical copies of it, and send the SAME follow-up
question on each copy:
    A - the whole history is sent (like before step 10)
    B - the shorter history is sent (step 10)
The only difference between A and B is the history shortening.

Groq's free tier allows only 8,000 tokens per minute, so we pause between
the calls.
"""

import copy
import time

import assistant
from llm import Usage

QUESTIONS = [
    "Ние сме 12, има ли свободно игрище в петък вечер?",
    "А в събота?",
    "Може ли с шипове в Лозенец?",
    "Кои са моите резервации?",
]
# A day that was NOT searched before, so both A and B must search (a fair comparison).
FOLLOW_UP = "А в понеделник вечер има ли свободно игрище?"
PAUSE_SECONDS = 60  # one minute = a fresh tokens-per-minute budget


def ask(messages, question):
    messages.append({"role": "user", "content": question})
    usage = Usage()
    assistant.ask_assistant(messages, usage, user_id=1)
    return usage


def main():
    print("Building the conversation...\n")
    messages = []
    for number, question in enumerate(QUESTIONS, start=1):
        usage = ask(messages, question)
        print(f"Turn {number}: {usage.summary()}   <- {question}")
        print(f"   (pause {PAUSE_SECONDS}s for the rate limit)")
        time.sleep(PAUSE_SECONDS)

    full_copy, short_copy = copy.deepcopy(messages), copy.deepcopy(messages)

    print(f"\nA - whole history: {FOLLOW_UP}")
    assistant.KEEP_FULL_TURNS = 10**6  # never shorten = the old behaviour
    usage_full = ask(full_copy, FOLLOW_UP)
    print(f"   {usage_full.summary()}")
    print(f"   (pause {PAUSE_SECONDS}s for the rate limit)")
    time.sleep(PAUSE_SECONDS)

    print(f"\nB - shorter history: {FOLLOW_UP}")
    assistant.KEEP_FULL_TURNS = 2
    usage_short = ask(short_copy, FOLLOW_UP)
    print(f"   {usage_short.summary()}")

    saved = 1 - usage_short.input_tokens / usage_full.input_tokens
    print("\n| | Input tokens | Cached | AI calls | Cost |")
    print("|---|---|---|---|---|")
    for name, usage in (("A - whole history", usage_full), ("B - shorter history", usage_short)):
        print(f"| {name} | {usage.input_tokens} | {usage.cached_tokens} | {usage.calls} | ${usage.cost_usd():.5f} |")
    print(f"\nInput tokens saved: {saved:.0%}")


if __name__ == "__main__":
    main()
