"""
tools.py - the "tools" the AI is allowed to use.

Three parts:
1. TOOLS     - a description of every tool in JSON Schema format.
               The AI reads this to know which tools exist and what
               arguments they take.
2. *Args     - Pydantic models. They CHECK the arguments the AI sends
               (types, ranges, no extra arguments) before we run anything.
               The AI's output is never trusted blindly.
3. run_tool  - when the AI asks for a tool, this function validates the
               arguments and calls the real Python function.

Important: user_id is NOT an argument the AI can choose. It comes from
our program (the logged-in user), so the AI can never look at or change
someone else's bookings. extra="forbid" means that if the AI tries to send
user_id (or a price) anyway, the call is rejected.
"""

import json
from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from actions import (
    ActionError,
    propose_book_field,
    propose_cancel_booking,
    propose_create_game,
    propose_join_game,
)
from bookings import find_free_slots, find_open_games, get_my_bookings
from game_names import validate_game_name
from rag import SEARCH_RULES_TOOL, search_rules

# ---------------------------------------------------------------------------
# 1. Tool descriptions for the AI
# ---------------------------------------------------------------------------

# Arguments that several tools share.
DATE_AND_HOUR_ARGS = {
    "date_from": {"type": "string", "description": "First day to search, format YYYY-MM-DD."},
    "date_to": {"type": "string", "description": "Last day to search (included), format YYYY-MM-DD."},
    "earliest_hour": {"type": "integer", "description": "Earliest start hour, 0-23. E.g. 18 for 'evening'."},
    "latest_hour": {"type": "integer", "description": "Latest start hour, 0-23."},
}

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_free_slots",
            "description": "Find free one-hour slots to book a WHOLE field. "
            "Use when the user already has enough players for a full game. "
            "If nothing matches, the result has 'alternatives' (other hours, days or fields) - offer them.",
            "parameters": {
                "type": "object",
                "properties": {
                    **DATE_AND_HOUR_ARGS,
                    "field_name": {"type": "string", "description": "Optional field name or neighbourhood, Cyrillic or Latin, e.g. 'Mladost' or 'Люлин'."},
                    "players": {"type": "integer", "description": "How many people will play. Always pass it when the user "
                                "says how many they are: fields that are too small are left out."},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_open_games",
            "description": "Find open games where other people are playing and there are free places. "
            "Use when the user is alone or a small group. "
            "If nothing matches, the result has 'alternatives' - offer them, or offer to create a new game.",
            "parameters": {
                "type": "object",
                "properties": {
                    **DATE_AND_HOUR_ARGS,
                    "players": {"type": "integer", "description": "How many people want to join together. Default 1."},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_my_bookings",
            "description": "Show the current user's active bookings and joined games.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_book_field",
            "description": "Prepare a booking of a WHOLE field for one free slot. This does NOT book: "
            "the user sees a card with the price and Confirm / Cancel, and only the user can confirm. "
            "Call it only when the user clearly wants one specific slot from search_free_slots. "
            "After it, tell the user to check the card and press Confirm.",
            "parameters": {
                "type": "object",
                "properties": {
                    "slot_id": {"type": "integer", "description": "slot_id from search_free_slots."},
                },
                "required": ["slot_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_join_game",
            "description": "Prepare joining an open game for the user (and their friends). This does NOT join: "
            "the user sees a card with Confirm / Cancel. Use a game_id from search_open_games.",
            "parameters": {
                "type": "object",
                "properties": {
                    "game_id": {"type": "integer", "description": "game_id from search_open_games."},
                    "players": {"type": "integer", "description": "How many people join together, including the user. Default 1."},
                },
                "required": ["game_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_create_game",
            "description": "Prepare a NEW open game on a free slot, so other people can join. "
            "Offer it when no open game fits a small group. This does NOT create it: the user sees a card "
            "with Confirm / Cancel. Use a slot_id from search_free_slots. Ask the user for a short name and level.",
            "parameters": {
                "type": "object",
                "properties": {
                    "slot_id": {"type": "integer", "description": "slot_id from search_free_slots."},
                    "name": {"type": "string", "description": "Short name of the game, max 40 characters: "
                             "letters, digits, spaces and . , ! - only."},
                    "level": {"type": "string", "enum": ["beginner", "intermediate", "advanced"]},
                    "players": {"type": "integer", "description": "How many people the user already has, including themselves. Default 1."},
                },
                "required": ["slot_id", "name", "level"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_cancel_booking",
            "description": "Prepare cancelling one of the user's bookings (a whole field or places in a game). "
            "This does NOT cancel: the user sees a card with Confirm / Cancel. "
            "Use a booking_id from get_my_bookings. If the user is the organizer, the whole game is cancelled.",
            "parameters": {
                "type": "object",
                "properties": {
                    "booking_id": {"type": "integer", "description": "booking_id from get_my_bookings."},
                },
                "required": ["booking_id"],
            },
        },
    },
    SEARCH_RULES_TOOL,  # written in rag.py
]

# ---------------------------------------------------------------------------
# 2. Argument checks (Pydantic)
# ---------------------------------------------------------------------------


class StrictArgs(BaseModel):
    # Unknown arguments (e.g. "user_id", "price") are an error, not ignored.
    model_config = ConfigDict(extra="forbid")


class SearchFreeSlotsArgs(StrictArgs):
    date_from: Optional[date] = None   # "2026-02-30" is rejected - not a real date
    date_to: Optional[date] = None
    earliest_hour: int = Field(0, ge=0, le=23)
    latest_hour: int = Field(23, ge=0, le=23)
    field_name: Optional[str] = Field(None, max_length=60)
    players: Optional[int] = Field(None, ge=1, le=50)


class SearchOpenGamesArgs(StrictArgs):
    date_from: Optional[date] = None
    date_to: Optional[date] = None
    earliest_hour: int = Field(0, ge=0, le=23)
    latest_hour: int = Field(23, ge=0, le=23)
    players: int = Field(1, ge=1, le=12)


class NoArgs(StrictArgs):
    pass


class ProposeBookFieldArgs(StrictArgs):
    slot_id: int = Field(ge=1)


class ProposeJoinGameArgs(StrictArgs):
    game_id: int = Field(ge=1)
    players: int = Field(1, ge=1, le=12)


class ProposeCreateGameArgs(StrictArgs):
    slot_id: int = Field(ge=1)
    name: str = Field(min_length=1, max_length=40)
    level: Literal["beginner", "intermediate", "advanced"]
    players: int = Field(1, ge=1, le=12)

    @field_validator("name")
    @classmethod
    def safe_name(cls, name):
        # max 40 characters, allowed symbols only, no links, no words for the AI (game_names.py)
        return validate_game_name(name)


class ProposeCancelBookingArgs(StrictArgs):
    booking_id: int = Field(ge=1)


class SearchRulesArgs(StrictArgs):
    question: str = Field(min_length=1, max_length=500)
    field_name: Optional[str] = Field(None, max_length=60)


# ---------------------------------------------------------------------------
# 3. Running a tool
# ---------------------------------------------------------------------------

def _proposal(card):
    """What the AI sees after a propose_... tool: a card is waiting, nothing is done."""
    return {
        "status": "waiting_for_user_confirmation",
        "note": "Nothing is done yet. Tell the user to check the card and press Confirm.",
        "card": card,
    }


# tool name -> (argument model, function that runs it with (args, user_id))
HANDLERS = {
    # find_... = search + closest alternatives when nothing matches (step 10)
    "search_free_slots": (SearchFreeSlotsArgs, lambda a, uid: find_free_slots(**a)),
    "search_open_games": (SearchOpenGamesArgs, lambda a, uid: find_open_games(**a)),
    # user_id comes from the program, NOT from the AI:
    "get_my_bookings": (NoArgs, lambda a, uid: get_my_bookings(uid)),
    "propose_book_field": (ProposeBookFieldArgs, lambda a, uid: _proposal(propose_book_field(uid, a["slot_id"]))),
    "propose_join_game": (ProposeJoinGameArgs, lambda a, uid: _proposal(propose_join_game(uid, **a))),
    "propose_create_game": (ProposeCreateGameArgs, lambda a, uid: _proposal(propose_create_game(uid, **a))),
    "propose_cancel_booking": (ProposeCancelBookingArgs, lambda a, uid: _proposal(propose_cancel_booking(uid, **a))),
    "search_rules": (SearchRulesArgs, lambda a, uid: search_rules(**a)),
}


def _short_errors(error):
    """Pydantic's error list -> short text the AI can understand and fix."""
    return "; ".join(
        f"{'.'.join(str(part) for part in e['loc']) or 'arguments'}: {e['msg']}" for e in error.errors()
    )


def run_tool(name, arguments_json, user_id):
    """Run the tool the AI asked for and return the result as JSON text.

    If something goes wrong (bad arguments, unknown tool, action not
    possible) we return an error message as JSON instead of crashing -
    the AI can read it and try again or explain it to the user.
    """
    try:
        if name not in HANDLERS:
            result = {"error": f"Unknown tool: {name}"}
        else:
            model, handler = HANDLERS[name]
            args = model.model_validate(json.loads(arguments_json or "{}"))
            # mode="json" turns dates back into 'YYYY-MM-DD' text for our functions
            result = handler(args.model_dump(mode="json"), user_id)

    except json.JSONDecodeError:
        result = {"error": "The arguments are not valid JSON."}
    except ValidationError as error:
        result = {"error": f"Invalid arguments: {_short_errors(error)}"}
    except ActionError as error:
        result = {"error": str(error)}
    except Exception as error:
        result = {"error": f"The tool failed: {error}"}

    return json.dumps(result, ensure_ascii=False)
