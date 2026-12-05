"""
Tests for the shorter history and prompt caching (step 10).
No API key needed: the AI is replaced by a fake.
"""

from types import SimpleNamespace as NS

import assistant
import llm


def turn(number, with_tools=True):
    """One turn: question -> (tool call -> tool result) -> answer."""
    messages = [{"role": "user", "content": f"question {number}"}]
    if with_tools:
        call_id = f"call_{number}"
        messages += [
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": call_id, "type": "function",
                 "function": {"name": "search_free_slots", "arguments": "{}"}},
            ]},
            {"role": "tool", "tool_call_id": call_id, "content": '{"results": ["... long JSON ..."]}'},
        ]
    messages.append({"role": "assistant", "content": f"answer {number}"})
    return messages


def conversation(turns):
    messages = []
    for number in range(1, turns + 1):
        messages += turn(number)
    return messages


def test_short_conversation_is_sent_complete():
    messages = conversation(3)
    assert assistant.shorten_history(messages, keep_full_turns=3) == messages


def test_old_turns_keep_only_question_and_answer():
    messages = conversation(5)

    sent = assistant.shorten_history(messages, keep_full_turns=3)

    # Turns 1 and 2: only text. Turns 3, 4, 5: complete.
    assert sent[:4] == [
        {"role": "user", "content": "question 1"},
        {"role": "assistant", "content": "answer 1"},
        {"role": "user", "content": "question 2"},
        {"role": "assistant", "content": "answer 2"},
    ]
    assert sent[4:] == turn(3) + turn(4) + turn(5)


def test_a_tool_result_is_never_sent_without_its_tool_call():
    for turns in range(1, 8):
        for keep in range(1, 5):
            sent = assistant.shorten_history(conversation(turns), keep_full_turns=keep)
            calls_seen = set()
            for message in sent:
                for call in message.get("tool_calls") or []:
                    calls_seen.add(call["id"])
                if message["role"] == "tool":
                    assert message["tool_call_id"] in calls_seen, (turns, keep)


def test_the_stored_conversation_is_not_changed():
    messages = conversation(5)
    copy = [dict(m) for m in messages]

    assistant.shorten_history(messages, keep_full_turns=1)

    assert messages == copy  # the website still has everything (e.g. for the sources)


def test_messages_added_by_the_website_are_kept():
    # e.g. "✅ Booked: ..." added after a Confirm click (an assistant text message)
    messages = turn(1) + [{"role": "assistant", "content": "✅ Booked: Арена Младост"}] + turn(2) + turn(3)

    sent = assistant.shorten_history(messages, keep_full_turns=2)

    assert {"role": "assistant", "content": "✅ Booked: Арена Младост"} in sent


def test_system_prompt_is_first_and_the_same_clock_is_last(monkeypatch):
    """For prompt caching: the beginning of every request must be identical."""
    requests = []

    def fake_stream_model(messages, tools, usage, allow_tools=True):
        requests.append(messages)
        return {"content": "OK", "tool_calls": []}
        yield  # makes this a generator, like the real one

    monkeypatch.setattr(assistant, "stream_model", fake_stream_model)
    monkeypatch.setattr(assistant, "system_prompt", lambda: "STATIC PROMPT")
    messages = []
    for number in range(2):
        messages.append({"role": "user", "content": f"question {number}"})
        assistant.ask_assistant(messages, llm.Usage(), user_id=1)

    for request in requests:
        assert request[0] == {"role": "system", "content": "STATIC PROMPT"}
        assert request[-1]["role"] == "system" and request[-1]["content"].startswith("Today is")


def test_real_system_prompt_has_no_clock(monkeypatch):
    monkeypatch.setattr(assistant, "fields_list", lambda: "- Арена Младост")
    prompt = assistant.system_prompt()
    assert "Today is" not in prompt
    assert ":" not in prompt.split("\n")[0]  # no time like 19:42 in the first line


def test_usage_counts_cached_tokens_and_they_cost_less():
    usage = llm.Usage()
    usage.add(NS(prompt_tokens=1000, completion_tokens=0,
                 prompt_tokens_details=NS(cached_tokens=800)))

    assert usage.cached_tokens == 800
    full_price = 1000 * llm.PRICE_INPUT_PER_MILLION / 1_000_000
    assert usage.cost_usd() < full_price
    assert "800 cached" in usage.summary()


def test_usage_without_cache_details():
    usage = llm.Usage()
    usage.add(NS(prompt_tokens=100, completion_tokens=10, prompt_tokens_details=None))
    assert usage.cached_tokens == 0
