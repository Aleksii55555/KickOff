"""
Tests for the rules search (step 8).

The first group runs everywhere. The second group needs Ollama with bge-m3
(`ollama pull bge-m3`) and is skipped when Ollama is not running.
"""

import json
import urllib.request

import pytest

import rag
from seed import FIELDS, MORE_FIELDS

SEED_FIELD_NAMES = [field[0] for field in FIELDS + MORE_FIELDS]


# ------------------------------------------------ without Ollama

def test_documents_use_the_field_names_from_seed():
    fields = {chunk["field"] for chunk in rag.read_documents()}
    assert fields == set(SEED_FIELD_NAMES) | {rag.GENERAL}


def test_every_field_has_the_five_documents():
    chunks = rag.read_documents()
    for field in SEED_FIELD_NAMES:
        documents = {c["document"] for c in chunks if c["field"] == field}
        assert len(documents) == 5, (field, documents)


def test_document_is_split_by_section(tmp_path):
    (tmp_path / "test-field").mkdir()
    (tmp_path / "test-field" / "doc.md").write_text(
        "# Тест Игрище - Правила\n\n## Първи\nТекст едно.\n\n## Втори\nТекст\nдве.\n", encoding="utf-8"
    )
    chunks = rag.read_documents(str(tmp_path))
    assert [(c["field"], c["document"], c["section"], c["text"]) for c in chunks] == [
        ("Тест Игрище", "Правила", "Първи", "Текст едно."),
        ("Тест Игрище", "Правила", "Втори", "Текст\nдве."),
    ]


def test_hash_changes_when_a_document_changes(tmp_path):
    (tmp_path / "f").mkdir()
    doc = tmp_path / "f" / "doc.md"
    doc.write_text("# A - B\n## C\nстар текст", encoding="utf-8")
    before = rag.documents_hash(str(tmp_path))
    assert rag.documents_hash(str(tmp_path)) == before  # same files -> same hash
    doc.write_text("# A - B\n## C\nнов текст", encoding="utf-8")
    assert rag.documents_hash(str(tmp_path)) != before


@pytest.mark.parametrize("name, expected", [
    ("Лозенец", "Спорт Парк Лозенец"),
    ("lozenets", "Спорт Парк Лозенец"),
    ("ЛЮЛИН", "Футболна база Люлин"),
    ("Арена Младост", "Арена Младост"),
    ("Надежда", "Спорт Парк Надежда"),
    ("studentski grad", "Кампус Арена Студентски град"),
    ("Нови Искър", "Игрище Нови Искър"),
    ("Бояна", "Футболен център Бояна"),
    ("Драгалевци", None),
    ("", None),
])
def test_match_field(name, expected):
    assert rag.match_field(name, SEED_FIELD_NAMES) == expected


def test_sources_come_only_from_search_rules_results():
    turn = [
        {"role": "user", "content": "Може ли с шипове?"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "a", "type": "function", "function": {"name": "search_rules", "arguments": "{}"}},
            {"id": "b", "type": "function", "function": {"name": "get_my_bookings", "arguments": "{}"}},
        ]},
        {"role": "tool", "tool_call_id": "a", "content": json.dumps({"found": True, "answer": "...", "sources": [
            {"field": "Спорт Парк Лозенец", "document": "Обувки и екипировка", "section": "Шипове и бутонки"},
        ]})},
        # A different tool that happens to return "sources" must be ignored.
        {"role": "tool", "tool_call_id": "b", "content": json.dumps({"sources": [{"field": "fake"}]})},
        {"role": "assistant", "content": "В Лозенец може."},
    ]
    assert rag.collect_sources(turn) == [
        {"field": "Спорт Парк Лозенец", "document": "Обувки и екипировка", "section": "Шипове и бутонки"},
    ]


def test_ollama_not_running_gives_a_clear_message_not_a_crash(monkeypatch, tmp_path):
    monkeypatch.setattr(rag, "OLLAMA_URL", "http://127.0.0.1:9")  # nothing listens there
    monkeypatch.setattr(rag, "CHROMA_DIR", str(tmp_path / "chroma"))
    monkeypatch.setattr(rag, "_collection", None)

    result = rag.search_rules("Може ли с шипове?")

    assert result["found"] is False
    assert "Ollama is not running" in result["error"]


# ------------------------------------------------ with Ollama

def ollama_has_model():
    try:
        with urllib.request.urlopen(f"{rag.OLLAMA_URL}/api/tags", timeout=2) as response:
            models = [m["name"] for m in json.loads(response.read())["models"]]
        return any(name.startswith(rag.EMBED_MODEL) for name in models)
    except Exception:
        return False


needs_ollama = pytest.mark.skipif(
    not ollama_has_model(), reason=f"Ollama with {rag.EMBED_MODEL} is not running"
)


@pytest.fixture(scope="module")
def index(tmp_path_factory):
    """A fresh index in a temporary folder, built once for these tests."""
    patch = pytest.MonkeyPatch()
    patch.setattr(rag, "CHROMA_DIR", str(tmp_path_factory.mktemp("chroma")))
    patch.setattr(rag, "_collection", None)
    rag.get_collection()
    yield
    patch.undo()
    rag._collection = None


@needs_ollama
def test_studs_question_finds_the_shoe_rules(index):
    result = rag.search_rules("Може ли с шипове?")

    assert result["found"] is True
    assert {"field": "Спорт Парк Лозенец", "document": "Обувки и екипировка",
            "section": "Шипове и бутонки"} in result["sources"]
    assert "Шипове са разрешени" in result["answer"]


@needs_ollama
def test_field_filter_returns_only_that_field_and_general_rules(index):
    result = rag.search_rules("Може ли с шипове?", field_name="Люлин")

    assert result["found"] is True
    assert {s["field"] for s in result["sources"]} <= {"Футболна база Люлин", rag.GENERAL}
    assert result["sources"][0]["section"] == "Шипове и бутонки"


@needs_ollama
@pytest.mark.parametrize("question", [
    "Каква е столицата на Франция?",
    "Кой е треньорът на отбора?",
    "Предлагат ли масаж?",
])
def test_question_not_in_the_documents(index, question):
    result = rag.search_rules(question)

    assert result == {"found": False, "answer": rag.NOT_FOUND, "sources": []}


@needs_ollama
def test_unknown_field_is_reported(index):
    result = rag.search_rules("Има ли паркинг?", field_name="Драгалевци")

    assert result["found"] is False
    assert "Драгалевци" in result["answer"]
