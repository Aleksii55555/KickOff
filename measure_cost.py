"""
measure_cost.py - how many tokens a follow-up question costs, with and without
the shorter history (step 10). The numbers go into DEFENSE.md.

Run (needs GROQ_API_KEY and Ollama):
    py measure_cost.py           -> with the shorter history (normal)
    py measure_cost.py --full    -> sends the whole history, like before step 10

The same 5 questions every time; the LAST one is the follow-up we compare.
"""

import sys
import time

import assistant
from llm import Usage

QUESTIONS = [
    "Ние сме 12, има ли свободно игрище в петък вечер?",
    "А в събота?",
    "Може ли с шипове в Лозенец?",
    "Кои са моите резервации?",
    "А в неделя вечер има ли свободно игрище?",  # the follow-up we measure
]


def main():
    full = "--full" in sys.argv
    if full:
        assistant.KEEP_FULL_TURNS = 10**6  # never shorten = the old behaviour
    print(f"Mode: {'FULL history (before)' if full else 'SHORTER history (after)'}\n")

    messages = []
    for number, question in enumerate(QUESTIONS, start=1):
        messages.append({"role": "user", "content": question})
        usage = Usage()
        assistant.ask_assistant(messages, usage, user_id=1)
        print(f"Turn {number}: {usage.summary()}   <- {question}")
        time.sleep(2)  # be gentle with the free tier rate limit

    print(f"\nLast follow-up: {usage.input_tokens} input tokens, {usage.cached_tokens} cached, ~${usage.cost_usd():.5f}")


if __name__ == "__main__":
    main()
