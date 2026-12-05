"""
Tests for streaming (step 6). They use a FAKE Groq client, so they run
without an API key and without internet.
"""

from types import SimpleNamespace as NS

import groq
import pytest

import assistant
import llm


def text_chunk(text):
    return NS(choices=[NS(delta=NS(content=text, tool_calls=None))], usage=None, x_groq=None)


def tool_chunk(index, call_id=None, name=None, arguments=None):
    piece = NS(index=index, id=call_id, function=NS(name=name, arguments=arguments))
    return NS(choices=[NS(delta=NS(content=None, tool_calls=[piece]))], usage=None, x_groq=None)


def usage_chunk(prompt_tokens, completion_tokens):
    """The last chunk: no text, only the token counts (Groq puts them in x_groq)."""
    usage = NS(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens)
    return NS(choices=[], usage=None, x_groq=NS(usage=usage))


class FakeClient:
    """Plays back prepared answers. An answer is a list of chunks, or an
    exception to raise instead. An exception INSIDE the list is raised in the
    middle of the stream."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.requests = []
        self.chat = NS(completions=NS(create=self.create))

    def create(self, **request):
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return self.play(answer)

    @staticmethod
    def play(chunks):
        for chunk in chunks:
            if isinstance(chunk, Exception):
                raise chunk
            yield chunk


def rate_limit_error():
    request = NS(method="POST", url="https://api.groq.com")
    response = NS(status_code=429, headers={"retry-after": "0"}, request=request)
    error = groq.RateLimitError.__new__(groq.RateLimitError)
    Exception.__init__(error, "rate limit")
    error.response = response
    error.status_code = 429
    error.body = None
    return error


@pytest.fixture
def fake(monkeypatch):
    def install(*answers):
        client = FakeClient(answers)
        monkeypatch.setattr(llm, "client", client)
        monkeypatch.setattr(llm.time, "sleep", lambda seconds: None)
        return client
    return install


def run(generator):
    """Collect what a generator yields AND what it returns."""
    pieces = []
    while True:
        try:
            pieces.append(next(generator))
        except StopIteration as finished:
            return pieces, finished.value


def test_text_comes_in_pieces_and_usage_is_counted(fake):
    fake([text_chunk("Здра"), text_chunk("вей!"), usage_chunk(100, 5)])
    usage = llm.Usage()

    pieces, message = run(llm.stream_model([], [], usage))

    assert pieces == ["Здра", "вей!"]
    assert message == {"content": "Здравей!", "tool_calls": []}
    assert (usage.input_tokens, usage.output_tokens, usage.calls) == (100, 5, 1)


def test_tool_call_pieces_are_glued_together(fake):
    fake([
        tool_chunk(0, call_id="call_1", name="search_free_slots", arguments='{"date_from": '),
        tool_chunk(0, arguments='"2026-12-06"}'),
        tool_chunk(1, call_id="call_2", name="get_my_bookings", arguments="{}"),
        usage_chunk(50, 20),
    ])

    pieces, message = run(llm.stream_model([], [], llm.Usage()))

    assert pieces == []
    assert message["tool_calls"] == [
        {"id": "call_1", "type": "function",
         "function": {"name": "search_free_slots", "arguments": '{"date_from": "2026-12-06"}'}},
        {"id": "call_2", "type": "function",
         "function": {"name": "get_my_bookings", "arguments": "{}"}},
    ]


def test_retry_when_it_fails_before_any_text(fake):
    client = fake(rate_limit_error(), [text_chunk("OK"), usage_chunk(10, 1)])

    pieces, message = run(llm.stream_model([], [], llm.Usage()))

    assert pieces == ["OK"]
    assert len(client.requests) == 2  # the first one failed, the second worked


def test_no_retry_when_text_was_already_shown(fake):
    client = fake([text_chunk("Половин"), rate_limit_error()], [text_chunk("never")])

    with pytest.raises(llm.LLMError):
        run(llm.stream_model([], [], llm.Usage()))
    assert len(client.requests) == 1


def test_assistant_runs_tools_then_streams_the_answer(fake, monkeypatch):
    fake(
        [tool_chunk(0, call_id="call_1", name="get_my_bookings", arguments="{}"), usage_chunk(100, 10)],
        [text_chunk("Нямаш "), text_chunk("резервации."), usage_chunk(150, 5)],
    )
    monkeypatch.setattr(assistant, "system_prompt", lambda: "test prompt")
    tool_calls = []

    def fake_run_tool(name, arguments, user_id):
        tool_calls.append((name, arguments, user_id))
        return '{"bookings": []}'

    monkeypatch.setattr(assistant, "run_tool", fake_run_tool)
    messages = [{"role": "user", "content": "Моите резервации?"}]
    usage = llm.Usage()

    answer = assistant.ask_assistant(messages, usage, user_id=2)

    assert answer == "Нямаш резервации."
    assert tool_calls == [("get_my_bookings", "{}", 2)]  # user id from the program
    assert [m["role"] for m in messages] == ["user", "assistant", "tool", "assistant"]
    assert messages[2]["tool_call_id"] == "call_1"
    assert usage.calls == 2 and usage.input_tokens == 250


def test_empty_answer_gets_a_fallback_text(fake, monkeypatch):
    fake([usage_chunk(10, 0)])
    monkeypatch.setattr(assistant, "system_prompt", lambda: "test prompt")

    answer = assistant.ask_assistant([{"role": "user", "content": "?"}], llm.Usage(), user_id=1)

    assert answer == assistant.NO_ANSWER
