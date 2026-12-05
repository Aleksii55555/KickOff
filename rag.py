"""
rag.py - answers about field rules from documents (RAG).

STUB (step 0): the real search over the documents comes in step 8.
For now it always says "not in the documents", so the rest of the app
can already call it.

Contract (do not change without telling the team):
    search_rules(question, field_name=None) ->
        {"found": bool, "answer": str, "sources": [{"field", "document", "section"}]}
"""

SEARCH_RULES_TOOL = {
    "type": "function",
    "function": {
        "name": "search_rules",
        "description": "Search the fields' documents (rules, cancellation and refunds, shoes and equipment, "
        "amenities, how to get there) and the general KickOff rules. Use for any question about rules.",
        "parameters": {
            "type": "object",
            "properties": {
                "question": {"type": "string", "description": "The user's question, in their words."},
                "field_name": {"type": "string", "description": "Optional field name or neighbourhood, e.g. 'Люлин'."},
            },
            "required": ["question"],
        },
    },
}


def search_rules(question, field_name=None):
    return {"found": False, "answer": "", "sources": []}
