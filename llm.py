"""
llm.py - the ONLY file that talks to the AI provider (Groq).

If we change the provider later (e.g. for the demo), we change only this file.
The rest of the project just calls `call_model(...)`.

What this file adds on top of a plain API call:
1. Timeout      - we never wait forever for an answer.
2. Retry        - if Groq says "too many requests" (rate limit), the server
                  has a hiccup, or the model produced a broken tool call,
                  we wait a bit and try again (2s, 4s, ...).
3. Clear errors - instead of a crash with a long traceback, we raise
                  LLMError with a short message we can show to the user.
4. Cost         - we count the tokens of every call and calculate the price.
5. Streaming    - the answer comes word by word (stream_model), so the user
                  sees it being written instead of waiting for all of it.
"""

import os
import re
import time

import groq
from dotenv import load_dotenv

load_dotenv()

MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
TIMEOUT_SECONDS = float(os.getenv("LLM_TIMEOUT", "30"))
MAX_ATTEMPTS = 3  # 1 normal try + 2 retries

# Price in USD per 1 million tokens (Groq price list for gpt-oss-120b).
# Groq has a free tier, but we still show what a request WOULD cost.
PRICE_INPUT_PER_MILLION = 0.15
PRICE_OUTPUT_PER_MILLION = 0.60
# Input tokens Groq already had in its prompt cache cost half.
PRICE_CACHED_INPUT_PER_MILLION = 0.075

# max_retries=0: we do the retries ourselves below, so we can see and
# explain exactly what happens.
# If the key is missing we still create the client (with a fake key), so the
# app starts and the first question shows "Wrong or missing GROQ_API_KEY"
# instead of crashing at start-up.
client = groq.Groq(
    api_key=os.getenv("GROQ_API_KEY") or "missing-key",
    timeout=TIMEOUT_SECONDS,
    max_retries=0,
)


class LLMError(Exception):
    """An error with a short, user-friendly message."""


class Usage:
    """Counts tokens over one turn (one turn can call the model several times)."""

    def __init__(self):
        self.input_tokens = 0
        self.cached_tokens = 0  # the part of input_tokens Groq took from its prompt cache
        self.output_tokens = 0
        self.calls = 0

    def add(self, response_usage):
        if response_usage is None:
            return
        self.input_tokens += response_usage.prompt_tokens
        self.output_tokens += response_usage.completion_tokens
        details = getattr(response_usage, "prompt_tokens_details", None)
        self.cached_tokens += getattr(details, "cached_tokens", 0) or 0
        self.calls += 1

    def cost_usd(self):
        return (
            (self.input_tokens - self.cached_tokens) * PRICE_INPUT_PER_MILLION
            + self.cached_tokens * PRICE_CACHED_INPUT_PER_MILLION
            + self.output_tokens * PRICE_OUTPUT_PER_MILLION
        ) / 1_000_000

    def summary(self):
        return (
            f"{self.calls} AI calls, {self.input_tokens} input ({self.cached_tokens} cached) "
            f"+ {self.output_tokens} output tokens, ~${self.cost_usd():.5f}"
        )


def _wait_seconds(attempt, error):
    """How long to wait before the next try: 2s, 4s, 8s...

    If Groq tells us how long to wait (the 'retry-after' header), we use that.
    """
    response = getattr(error, "response", None)
    if response is not None:
        retry_after = response.headers.get("retry-after")
        if retry_after:
            try:
                return min(float(retry_after), 30)
            except ValueError:
                pass
    return 2 ** attempt


def _classify(error):
    """Turn a Groq error into (short message, can_retry).

    can_retry = True:  waiting and asking again can help (rate limit, timeout...).
    can_retry = False: asking again gives the same error (wrong key, wrong model...).
    """
    # Groq returns 'tool_use_failed' when the model wrote a broken tool call
    # (invalid output). Asking again usually fixes it. During streaming this
    # can arrive as a plain APIError in the middle of the stream.
    if "tool_use_failed" in str(error) + str(getattr(error, "body", "")):
        return "The AI produced an invalid tool call.", True
    if isinstance(error, groq.RateLimitError):
        # The daily limit (requests or tokens per day): waiting 30 seconds
        # does not help, so say it at once instead of retrying.
        text = str(error) + str(getattr(error, "body", ""))
        if "per day" in text:
            wait = re.search(r"try again in ((?:\d+h)?(?:\d+m)?[\d.]*\d+s)", text)
            when = f" Try again in {wait.group(1)}." if wait else " Try again later."
            return "The AI's daily limit is used up (Groq free tier)." + when, False
        return "Too many requests to the AI (rate limit).", True
    if isinstance(error, groq.APITimeoutError):
        return f"The AI did not answer in {TIMEOUT_SECONDS:.0f} seconds.", True
    if isinstance(error, groq.APIConnectionError):
        return "No connection to the AI service. Check your internet.", True
    if isinstance(error, groq.InternalServerError):
        return "The AI service has a temporary problem.", True
    if isinstance(error, groq.AuthenticationError):
        return "Wrong or missing GROQ_API_KEY in the .env file.", False
    if isinstance(error, groq.NotFoundError):
        return f"The model '{MODEL}' does not exist. Check GROQ_MODEL in .env.", False
    if isinstance(error, groq.BadRequestError):
        return f"Invalid request to the AI: {error}", False
    if isinstance(error, groq.APIStatusError):
        return f"AI service error {error.status_code}.", False
    return f"AI service error: {error}", False


def _read_stream(stream, usage, result):
    """Read the chunks of one streamed answer.

    Yields the text pieces as they arrive. At the same time it fills `result`
    with the whole message: the full text and the tool calls.

    Tool calls arrive in pieces too: the first chunk of a call has its id and
    name, the next chunks add parts of the arguments JSON. Every piece has an
    `index` that says which tool call it belongs to, so we glue the pieces
    together by index.
    """
    for chunk in stream:
        # The last chunk carries the token counts of the whole call.
        chunk_usage = getattr(chunk, "usage", None)
        if chunk_usage is None and getattr(chunk, "x_groq", None) is not None:
            chunk_usage = chunk.x_groq.usage
        if chunk_usage is not None:
            usage.add(chunk_usage)

        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta

        if delta.content:
            result["content"] += delta.content
            yield delta.content

        for piece in delta.tool_calls or []:
            call = result["tool_calls"].setdefault(
                piece.index,
                {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
            )
            if piece.id:
                call["id"] = piece.id
            if piece.function and piece.function.name:
                call["function"]["name"] += piece.function.name
            if piece.function and piece.function.arguments:
                call["function"]["arguments"] += piece.function.arguments


def stream_model(messages, tools, usage, allow_tools=True):
    """Send the conversation to the model and stream its answer.

    This is a generator: it yields the text of the answer piece by piece, as
    the AI writes it, so the user does not stare at an empty page.
    When it ends, it RETURNS the whole message as a dictionary:
        {"content": "full text", "tool_calls": [ ... ]}
    Get it with:  message = yield from stream_model(...)

    messages:    the conversation (system prompt included)
    tools:       the tool descriptions from tools.py
    usage:       a Usage object - tokens of this call are added to it
    allow_tools: False = the model must answer with text (used when the
                 tool limit is reached)

    Retries: if something fails BEFORE any text was shown, we wait and try
    again, like before. If it fails in the middle of the text, we cannot take
    back what the user already saw, so we stop with an LLMError.
    """
    for attempt in range(1, MAX_ATTEMPTS + 1):
        result = {"content": "", "tool_calls": {}}
        try:
            stream = client.chat.completions.create(
                model=MODEL,
                messages=messages,
                tools=tools,
                tool_choice="auto" if allow_tools else "none",
                stream=True,
            )
            yield from _read_stream(stream, usage, result)
            return {
                "content": result["content"],
                "tool_calls": [result["tool_calls"][i] for i in sorted(result["tool_calls"])],
            }
        except groq.GroqError as error:
            problem, can_retry = _classify(error)
            last_error = error
            text_already_shown = result["content"] != ""
            if not can_retry or text_already_shown:
                raise LLMError(problem) from error

        if attempt < MAX_ATTEMPTS:
            wait = _wait_seconds(attempt, last_error)
            print(f"   [retry] {problem} Trying again in {wait:.0f}s ({attempt}/{MAX_ATTEMPTS - 1})...")
            time.sleep(wait)

    raise LLMError(f"{problem} Please try again in a minute.") from last_error


def complete_text(messages, usage, max_tokens=400):
    """One short text answer: no tools, no streaming, no retries.

    Used for small extras (like the prompt suggestion), where waiting for
    retries is not worth it. Raises LLMError if anything goes wrong.
    """
    extra = {}
    if MODEL.startswith("openai/gpt-oss"):
        # A reasoning model: think little, so the extra call stays fast and cheap.
        extra["reasoning_effort"] = "low"
    try:
        response = client.chat.completions.create(
            model=MODEL,
            messages=messages,
            max_completion_tokens=max_tokens,
            **extra,
        )
    except groq.GroqError as error:
        raise LLMError(_classify(error)[0]) from error
    usage.add(response.usage)
    return response.choices[0].message.content or ""


def call_model(messages, tools, usage, allow_tools=True):
    """The same as stream_model, but waits for the whole message (no streaming).

    Returns the message dictionary {"content": ..., "tool_calls": [...]}.
    """
    stream = stream_model(messages, tools, usage, allow_tools)
    while True:
        try:
            next(stream)
        except StopIteration as finished:
            return finished.value
