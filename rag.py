"""
rag.py - answers questions about the rules of the fields from our documents (RAG).

RAG = Retrieval-Augmented Generation: before the AI answers, we FIND the few
parts of our documents that are about the question, and give only those to the
AI. The AI answers from them and says where the answer comes from.

How it works:
1. Documents: docs/<field>/<document>.md, in Bulgarian. The first line is
   "# <field> - <document>", every section starts with "## <section>".
2. Chunks: one section = one chunk. A section is about one topic ("Шипове и
   бутонки"), so it is a natural piece to find and to cite.
3. Embeddings: every chunk becomes a list of 1024 numbers (a vector) that
   describes its MEANING. We use the bge-m3 model through Ollama, on our own PC
   (free, understands Bulgarian, the documents never leave the computer).
4. Chroma: a small vector database in data/chroma. It stores the vectors with
   metadata (field, document, section) and finds the chunks closest in meaning
   to the question.
5. Threshold: if even the closest chunk is not similar enough, we say
   "this is not in the documents" instead of letting the AI guess.

The index is built once and rebuilt only when the documents change: we keep a
hash (fingerprint) of all document files and compare it on every search.
"""

import glob
import hashlib
import json
import os
import urllib.error
import urllib.request

from database import to_latin

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
EMBED_MODEL = os.getenv("EMBED_MODEL", "bge-m3")
EMBED_TIMEOUT_SECONDS = 60

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
DOCS_DIR = os.path.join(PROJECT_DIR, "docs")
CHROMA_DIR = os.getenv("KICKOFF_CHROMA", os.path.join(PROJECT_DIR, "data", "chroma"))
COLLECTION_NAME = "field_rules"

GENERAL = "KickOff"  # the "field" name of the general KickOff rules

# How many chunks we give to the AI, at most.
TOP_K = 4
# Cosine similarity from 0 (unrelated) to 1 (same meaning). Chunks below this
# are not about the question. Chosen by trying real questions:
# real questions score 0.57-0.72, off-topic ones 0.30-0.53.
MIN_SIMILARITY = 0.55

NOT_FOUND = "This is not in the documents of the fields."

SEARCH_RULES_TOOL = {
    "type": "function",
    "function": {
        "name": "search_rules",
        "description": "Search the official documents of the fields: internal rules, cancellation and refunds, "
        "shoes and equipment (e.g. studs), amenities (parking, showers, how to get there), and the general "
        "KickOff rules. Use it for EVERY question about rules or conditions. Answer ONLY from the returned "
        "'answer' and name the field and document. If found is false, OR the returned text does not really answer "
        "the question, say that this is not in the documents. Never add rules from your own knowledge.",
        "parameters": {
            "type": "object",
            "properties": {
                "question": {"type": "string", "description": "The user's question, in the user's words."},
                "field_name": {
                    "type": "string",
                    "description": "Optional field name or neighbourhood, if the user asks about one field, "
                    "e.g. 'Лозенец'. Leave it out to search all fields.",
                },
            },
            "required": ["question"],
        },
    },
}


class RagError(Exception):
    """The rules search cannot work right now (e.g. Ollama is not running)."""


# ---------------------------------------------------------------- documents

def read_documents(docs_dir=DOCS_DIR):
    """Split every document into sections.

    Returns a list of chunks: {"id", "field", "document", "section", "text"}.
    """
    chunks = []
    for path in sorted(glob.glob(os.path.join(docs_dir, "*", "*.md"))):
        with open(path, encoding="utf-8") as file:
            lines = file.read().splitlines()
        if not lines or not lines[0].startswith("# ") or " - " not in lines[0]:
            raise ValueError(f"{path}: the first line must be '# <field> - <document>'")
        field, document = (part.strip() for part in lines[0][2:].split(" - ", 1))

        section, body = None, []
        for line in lines[1:] + ["## "]:  # the extra "## " closes the last section
            if line.startswith("## "):
                text = "\n".join(body).strip()
                if section and text:
                    chunks.append({
                        "id": f"{os.path.relpath(path, docs_dir)}#{section}".replace("\\", "/"),
                        "field": field,
                        "document": document,
                        "section": section,
                        "text": text,
                    })
                section, body = line[3:].strip(), []
            else:
                body.append(line)
    return chunks


def documents_hash(docs_dir=DOCS_DIR):
    """A fingerprint of all documents. It changes when any file changes."""
    digest = hashlib.sha256()
    for path in sorted(glob.glob(os.path.join(docs_dir, "*", "*.md"))):
        digest.update(os.path.relpath(path, docs_dir).replace("\\", "/").encode("utf-8"))
        with open(path, "rb") as file:
            digest.update(file.read())
    return digest.hexdigest()


# --------------------------------------------------------------- embeddings

EMBED_BATCH = 64  # sections per request: hundreds at once can crash Ollama's worker


def embed(texts):
    """Turn texts into vectors with bge-m3 through Ollama's /api/embed.
    Many texts are sent in batches of EMBED_BATCH."""
    vectors = []
    for start in range(0, len(texts), EMBED_BATCH):
        vectors.extend(_embed_batch(texts[start:start + EMBED_BATCH]))
    return vectors


def _embed_batch(texts):
    request = urllib.request.Request(
        f"{OLLAMA_URL}/api/embed",
        data=json.dumps({"model": EMBED_MODEL, "input": texts}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=EMBED_TIMEOUT_SECONDS) as response:
            return json.loads(response.read())["embeddings"]
    except urllib.error.HTTPError as error:
        if error.code == 404:
            raise RagError(f"The embedding model is missing. Run: ollama pull {EMBED_MODEL}") from error
        raise RagError(f"Ollama error {error.code}.") from error
    except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
        raise RagError(
            f"The rules search is not available: Ollama is not running at {OLLAMA_URL}. Start Ollama and try again."
        ) from error


def chunk_for_embedding(chunk):
    """The text we embed. Field, document and section are part of it, so a
    question like "шипове в Лозенец" also matches on the field name."""
    return f"{chunk['field']} - {chunk['document']} - {chunk['section']}\n{chunk['text']}"


# ------------------------------------------------------------------- index

_collection = None
_collection_hash = None


def get_collection():
    """The Chroma collection for the current documents, built if needed.

    Every version of the documents gets its own collection, named after the
    hash: field_rules_<hash>. If it already exists, the index is ready. If the
    documents changed, the name is new, so we build a new collection and then
    delete the old ones. (Deleting a collection and creating it again under
    the SAME name right away is not reliable in Chroma: it failed in Docker.)
    """
    global _collection, _collection_hash
    current_hash = documents_hash()
    if _collection is not None and _collection_hash == current_hash:
        return _collection

    import chromadb  # imported here: it is slow to import and only needed for RAG

    client = chromadb.PersistentClient(
        path=CHROMA_DIR, settings=chromadb.Settings(anonymized_telemetry=False)
    )
    name = f"{COLLECTION_NAME}_{current_hash[:16]}"
    existing = {c.name if hasattr(c, "name") else c for c in client.list_collections()}

    if name in existing and client.get_collection(name, embedding_function=None).count() > 0:
        collection = client.get_collection(name, embedding_function=None)
    else:
        print("   [rag] The documents changed, building the index...")
        chunks = read_documents()
        vectors = embed([chunk_for_embedding(c) for c in chunks])  # first: Ollama may be down
        collection = client.get_or_create_collection(
            name, metadata={"hnsw:space": "cosine"}, embedding_function=None
        )
        collection.upsert(
            ids=[c["id"] for c in chunks],
            embeddings=vectors,
            documents=[c["text"] for c in chunks],
            metadatas=[{"field": c["field"], "document": c["document"], "section": c["section"]} for c in chunks],
        )
        print(f"   [rag] Index ready: {len(chunks)} sections.")
        # Clean up the indexes of older versions of the documents.
        for old_name in existing:
            if old_name.startswith(COLLECTION_NAME) and old_name != name:
                try:
                    client.delete_collection(old_name)
                except Exception:
                    pass  # only cleaning up; the new index is already working

    _collection, _collection_hash = collection, current_hash
    return collection


# ------------------------------------------------------------------ search

def match_field(field_name, known_fields):
    """'Лозенец' / 'lozenets' -> 'Спорт Парк Лозенец'. None if nothing matches.

    The same idea as the search in bookings.py: compare in lowercase Latin, so
    Cyrillic, Latin and upper/lower case all work.
    """
    if not field_name:
        return None
    wanted = to_latin(field_name).strip()
    for field in known_fields:
        if wanted and (wanted in to_latin(field) or to_latin(field) in wanted):
            return field
    return None


def search_rules(question, field_name=None):
    """Find the parts of the documents that answer the question.

    Returns {"found": bool, "answer": str, "sources": [{"field", "document", "section"}]}.
    "answer" is the text of the found sections (the AI writes the final answer
    from it). found = False -> this is not in the documents.
    """
    try:
        collection = get_collection()
        known_fields = sorted({m["field"] for m in collection.get(include=["metadatas"])["metadatas"]})

        where = None
        if field_name:
            field = match_field(field_name, [f for f in known_fields if f != GENERAL])
            if field is None:
                return {
                    "found": False,
                    "answer": f"There is no field '{field_name}'. Our fields are: "
                    + ", ".join(f for f in known_fields if f != GENERAL),
                    "sources": [],
                }
            # The field's own documents + the general KickOff rules.
            where = {"field": {"$in": [field, GENERAL]}}

        result = collection.query(
            query_embeddings=embed([question]),
            n_results=TOP_K,
            where=where,
            include=["documents", "metadatas", "distances"],
        )
    except RagError as error:
        return {"found": False, "answer": "", "sources": [], "error": str(error)}

    parts, sources = [], []
    for text, meta, distance in zip(result["documents"][0], result["metadatas"][0], result["distances"][0]):
        similarity = 1 - distance  # Chroma gives cosine DISTANCE, 0 = same meaning
        if similarity < MIN_SIMILARITY:
            continue
        source = {"field": meta["field"], "document": meta["document"], "section": meta["section"]}
        sources.append(source)
        parts.append(f"[{source['field']} / {source['document']} / {source['section']}]\n{text}")

    if not sources:
        return {"found": False, "answer": NOT_FOUND, "sources": []}
    return {"found": True, "answer": "\n\n".join(parts), "sources": sources}


def collect_sources(turn_messages):
    """The sources of all search_rules results in one turn of the conversation.

    The website shows them under the answer. They come from OUR search, not
    from the AI's text, so the AI cannot invent a source.
    """
    rules_call_ids = {
        call["id"]
        for message in turn_messages
        if message["role"] == "assistant"
        for call in message.get("tool_calls") or []
        if call["function"]["name"] == "search_rules"
    }
    sources = []
    for message in turn_messages:
        if message["role"] == "tool" and message.get("tool_call_id") in rules_call_ids:
            try:
                result = json.loads(message["content"])
            except (ValueError, TypeError):
                continue
            for source in result.get("sources") or []:
                if source not in sources:
                    sources.append(source)
    return sources


def format_source(source):
    """{"field": "Арена Младост", "document": "Обувки и екипировка", "section": "Шипове"} -> one line."""
    return f"{source['field']} · {source['document']} · {source['section']}"


if __name__ == "__main__":
    # py rag.py "Може ли с шипове?"   -> builds the index if needed and shows what it finds.
    import sys

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    question = " ".join(sys.argv[1:]) or "Може ли с шипове?"
    print(json.dumps(search_rules(question), ensure_ascii=False, indent=2))
