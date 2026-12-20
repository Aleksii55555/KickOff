"""
suggestions.py - prompt suggestions: guess the user's next message.

After every answer we ask the AI for the message the user will most likely
send next. app.py shows it as faded text in the empty message box. Tab puts
it into the box (to edit or send). Typing anything else hides it.

The suggestion is only a convenience, so it must never break a turn: any
problem (AI error, odd answer) just means there is no suggestion.
"""

from assistant import reply_language
from guardrails import MAX_MESSAGE_CHARS
from llm import LLMError, complete_text

# Only the last few messages: enough to guess the next step, and cheap.
RECENT_MESSAGES = 6
MAX_SUGGESTION_CHARS = min(150, MAX_MESSAGE_CHARS)

INSTRUCTIONS = """You predict what the USER of a football-field booking chat will type next.
Below is the end of their chat with the assistant. Write the single most likely
next message from the user: short (under 15 words), natural, a concrete next
step (e.g. confirming, choosing one of the offered options, asking a follow-up).
Bookings are confirmed or dismissed ONLY with the buttons on a card, never by a
message, so never suggest "confirm", "yes", "dismiss" or "cancel it" in reply to a card.
Write it in {language}, as the user would type it.
If the user's profile is given, use it to make the guess fit them (e.g. their home
field when choosing between fields, their level when creating a game), but never
mention the profile itself.
Reply with ONLY that message: no quotes, no explanation.
If there is no obvious next message, reply with exactly: NONE"""


def _transcript(messages):
    """The visible chat (user questions and AI answers) as plain text."""
    lines = []
    for message in messages:
        is_text = message["role"] in ("user", "assistant") and not message.get("tool_calls")
        if is_text and message.get("content"):
            who = "User" if message["role"] == "user" else "Assistant"
            lines.append(f"{who}: {message['content']}")
    return "\n\n".join(lines[-RECENT_MESSAGES:])


def _clean(text):
    """One line, no quotes, not too long. Empty string = no suggestion."""
    text = " ".join((text or "").split()).strip().strip('"\'“”„«»').strip()
    if not text or text.upper().startswith("NONE"):
        return ""
    if len(text) > MAX_SUGGESTION_CHARS:
        return ""  # a long answer is not a suggestion, it went off track
    return text


def suggest_next(messages, usage, profile=""):
    """The user's likely next message, or "" if there is no good guess.

    profile: the same note about the user the assistant gets
             (accounts.profile_for_ai), e.g. their level and home field.

    The tokens of the call are added to `usage`, so the cost shown under the
    answer stays honest.
    """
    transcript = _transcript(messages)
    if not transcript:
        return ""
    last_user = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
    request = [
        {"role": "system", "content": INSTRUCTIONS.format(language=reply_language(last_user))
         + (f"\n\nThe user's profile (not from the chat):\n{profile}" if profile else "")},
        {"role": "user", "content": transcript},
    ]
    try:
        return _clean(complete_text(request, usage))
    except LLMError as error:
        print(f"   [suggestion] skipped: {error}")
        return ""
