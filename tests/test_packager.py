import html
import json
import os
import sqlite3
import tempfile
import zipfile

import genanki
import pytest

from book2anki.models import (
    ACTIVE_TAG, COMMAND_TAG, IDIOM_TAG, PASSIVE_TAG, Card, is_cloze, is_typed,
)
from book2anki.packager import (
    CARD_MODEL,
    CLOZE_MODEL,
    TYPED_CLOZE_MODEL,
    TYPED_MODEL,
    VOCAB_MODEL,
    VOCAB_PRODUCTION_MODEL,
    _gap_context,
    _model_tag,
    _split_etymology,
    _read_cards_from_apkg,
    _slugify,
    _slugify_for_filename,
    _stable_id,
    chapter_filename,
    load_existing_chapters,
    package_cards,
    package_practice,
    package_practice_chapter,
    package_single_chapter,
    package_vocab,
)


def _note_tags(path: str) -> list[list[str]]:
    with zipfile.ZipFile(path, "r") as zf:
        db_name = next(n for n in zf.namelist() if n.startswith("collection.anki2"))
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
            tmp.write(zf.read(db_name))
            tmp_path = tmp.name
    try:
        conn = sqlite3.connect(tmp_path)
        rows = conn.execute("SELECT tags FROM notes").fetchall()
        conn.close()
    finally:
        os.unlink(tmp_path)
    return [tags.strip().split() for (tags,) in rows]


def _deck_names(path: str) -> list[str]:
    with zipfile.ZipFile(path, "r") as zf:
        db_name = next(n for n in zf.namelist() if n.startswith("collection.anki2"))
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
            tmp.write(zf.read(db_name))
            tmp_path = tmp.name
    try:
        conn = sqlite3.connect(tmp_path)
        row = conn.execute("SELECT decks FROM col").fetchone()
        conn.close()
    finally:
        os.unlink(tmp_path)
    decks = json.loads(row[0])
    return [
        deck["name"]
        for deck in decks.values()
        if deck["name"] != "Default"
    ]


def test_stable_id_deterministic():
    assert _stable_id("hello") == _stable_id("hello")


def test_stable_id_different_inputs():
    assert _stable_id("hello") != _stable_id("world")


def test_slugify_basic():
    assert _slugify("Hello World") == "hello-world"


def test_slugify_special_chars():
    assert _slugify("Chapter 1: The Beginning!") == "chapter-1-the-beginning"


def test_model_tag_preserves_exact_model_version():
    assert _model_tag("gpt-5.5") == "model::gpt-5.5"
    assert _model_tag("cli:claude-opus-4-8") == "model::cli::claude-opus-4-8"


def test_slugify_cyrillic():
    result = _slugify("Глава первая")
    assert "глава" in result
    assert "первая" in result


def test_slugify_for_filename_strips_number_prefix():
    assert _slugify_for_filename("1. Trade-Offs") == "trade-offs"
    assert _slugify_for_filename("12. Advanced Topics") == "advanced-topics"


def test_slugify_for_filename_strips_chapter_prefix():
    assert _slugify_for_filename("Chapter 3: Testing") == "testing"


def test_slugify_for_filename_strips_russian_prefix():
    result = _slugify_for_filename("Глава 5. Название")
    assert "название" in result


def test_chapter_filename():
    assert chapter_filename("1. Trade-Offs", 0) == "01 - trade-offs"
    assert chapter_filename("Testing", 9) == "10 - testing"


def test_roundtrip_apkg():
    """Write cards to .apkg, read them back, verify they match."""
    cards = [
        Card(question="What is X?", answer="X is Y.", chapter_title="Ch 1", book_title="Test Book"),
        Card(question="Why Z?", answer="Because W.", chapter_title="Ch 1", book_title="Test Book"),
    ]
    with tempfile.TemporaryDirectory() as tmpdir:
        path = package_single_chapter(
            cards, "Test Book", 0, tmpdir, model_version="gpt-5.5",
        )
        assert os.path.exists(path)
        loaded = _read_cards_from_apkg(path)
        assert len(loaded) == 2
        assert loaded[0].question == "What is X?"
        assert loaded[1].answer == "Because W."
        assert loaded[0].book_title == "Test Book"
        assert "model::gpt-5.5" in loaded[0].tags
        assert all("model::gpt-5.5" in tags for tags in _note_tags(path))


def test_package_preserves_existing_model_tag():
    cards = [
        Card(
            question="Q",
            answer="A",
            chapter_title="Ch",
            book_title="Book",
            tags=["book::book", "model::cli::claude-opus-4-8"],
        ),
    ]
    with tempfile.TemporaryDirectory() as tmpdir:
        path = package_single_chapter(
            cards, "Book", 0, tmpdir, model_version="gpt-5.5",
        )
        tags = _note_tags(path)[0]
        assert "model::cli::claude-opus-4-8" in tags
        assert "model::gpt-5.5" not in tags


def test_load_existing_chapters():
    cards_ch1 = [
        Card(question="Q1", answer="A1", chapter_title="Chapter 1", book_title="Book"),
    ]
    cards_ch2 = [
        Card(question="Q2", answer="A2", chapter_title="Chapter 2", book_title="Book"),
    ]
    with tempfile.TemporaryDirectory() as tmpdir:
        package_single_chapter(cards_ch1, "Book", 0, tmpdir)
        package_single_chapter(cards_ch2, "Book", 1, tmpdir)
        existing = load_existing_chapters(tmpdir)
        assert 0 in existing
        assert 1 in existing
        assert len(existing[0]) == 1
        assert existing[0][0].question == "Q1"


def test_package_cards_preserves_original_chapter_numbers_and_order():
    cards = [
        Card(question="Q6", answer="A6", chapter_title="Six", book_title="Book"),
        Card(question="Q5", answer="A5", chapter_title="Five", book_title="Book"),
    ]
    with tempfile.TemporaryDirectory() as tmpdir:
        out = os.path.join(tmpdir, "combined.apkg")
        package_cards(
            cards,
            "Book",
            out,
            chapter_order={"Five": 4, "Six": 5},
        )

        assert _deck_names(out) == [
            "Book::05 - Five",
            "Book::06 - Six",
        ]


def test_package_practice_preserves_original_chapter_numbers_and_order():
    cards = [
        Card(question="Q6", answer="A6", chapter_title="Six", book_title="Book"),
        Card(question="Q5", answer="A5", chapter_title="Five", book_title="Book"),
    ]
    with tempfile.TemporaryDirectory() as tmpdir:
        out = os.path.join(tmpdir, "practice.apkg")
        package_practice(
            cards,
            "Practice | Book",
            out,
            chapter_order={"Five": 4, "Six": 5},
        )

        assert _deck_names(out) == [
            "Practice | Book::05 - Five",
            "Practice | Book::06 - Six",
        ]


def test_package_practice_subdecks_match_per_chapter_filenames():
    """The combined deck and the per-chapter file must agree on the number."""
    cards = [Card(question="Q", answer="A", chapter_title="Five", book_title="Book")]
    with tempfile.TemporaryDirectory() as tmpdir:
        combined = os.path.join(tmpdir, "practice.apkg")
        package_practice(
            cards, "Practice | Book", combined, chapter_order={"Five": 4},
        )
        chapter_path = package_practice_chapter(
            cards, "Practice | Book", 4, os.path.join(tmpdir, "chapters"),
        )

        assert _deck_names(combined) == ["Practice | Book::05 - Five"]
        assert _deck_names(chapter_path) == ["Practice | Book::05 - Five"]
        assert os.path.basename(chapter_path).startswith("05 - ")


def test_package_practice_falls_back_to_first_appearance_order():
    cards = [
        Card(question="Q1", answer="A1", chapter_title="Alpha", book_title="Book"),
        Card(question="Q2", answer="A2", chapter_title="Beta", book_title="Book"),
    ]
    with tempfile.TemporaryDirectory() as tmpdir:
        out = os.path.join(tmpdir, "practice.apkg")
        package_practice(cards, "Practice | Book", out)

        assert _deck_names(out) == [
            "Practice | Book::01 - Alpha",
            "Practice | Book::02 - Beta",
        ]


def _note_types(path: str) -> list[tuple[str, int]]:
    """(note type name, Anki model type) per note; model type 1 means cloze."""
    with zipfile.ZipFile(path, "r") as zf:
        db_name = next(n for n in zf.namelist() if n.startswith("collection.anki2"))
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
            tmp.write(zf.read(db_name))
            tmp_path = tmp.name
    try:
        conn = sqlite3.connect(tmp_path)
        models = json.loads(conn.execute("SELECT models FROM col").fetchone()[0])
        rows = conn.execute("SELECT mid FROM notes ORDER BY id").fetchall()
        conn.close()
    finally:
        os.unlink(tmp_path)
    return [(models[str(mid)]["name"], models[str(mid)]["type"]) for (mid,) in rows]


def _card_count(path: str) -> int:
    with zipfile.ZipFile(path, "r") as zf:
        db_name = next(n for n in zf.namelist() if n.startswith("collection.anki2"))
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
            tmp.write(zf.read(db_name))
            tmp_path = tmp.name
    try:
        conn = sqlite3.connect(tmp_path)
        n = conn.execute("SELECT count(*) FROM cards").fetchone()[0]
        conn.close()
    finally:
        os.unlink(tmp_path)
    return int(n)


def _mixed_cards() -> list[Card]:
    return [
        Card(question="What is tardive dysphoria?", answer="A drug-induced state.",
             chapter_title="Ch", book_title="Book"),
        Card(question="The result is {{c1::tardive dysphoria}}.", answer="Gloss",
             chapter_title="Ch", book_title="Book"),
    ]


def test_cloze_cards_use_the_cloze_note_type():
    with tempfile.TemporaryDirectory() as tmpdir:
        out = os.path.join(tmpdir, "mixed.apkg")
        package_cards(_mixed_cards(), "Book", out)

        assert _note_types(out) == [
            ("book2anki Basic", 0),
            ("book2anki Cloze", 1),
        ]
        # One deletion per note, so one Anki card per note.
        assert _card_count(out) == 2


def test_cloze_deletion_survives_field_escaping():
    cards = [Card(question="A <b>bold</b> claim & {{c1::the term}} here.",
                  answer="g", chapter_title="Ch", book_title="Book")]
    with tempfile.TemporaryDirectory() as tmpdir:
        out = os.path.join(tmpdir, "cloze.apkg")
        package_cards(cards, "Book", out)

        text = _read_cards_from_apkg(out)[0].question
        assert "{{c1::the term}}" in text
        assert "<b>bold</b>" in text
        assert "&amp;" in text


def test_mixed_deck_round_trips_through_resume():
    """Resume reads chapters back from disk; the note type must not be lost."""
    with tempfile.TemporaryDirectory() as tmpdir:
        chapters_dir = os.path.join(tmpdir, "chapters")
        package_single_chapter(_mixed_cards(), "Book", 0, chapters_dir)

        resumed = load_existing_chapters(chapters_dir)[0]
        assert [is_cloze(c) for c in resumed] == [False, True]

        # And again, so a twice-resumed run still packages the right note types.
        out = os.path.join(tmpdir, "again.apkg")
        package_cards(resumed, "Book", out)
        assert _note_types(out) == [
            ("book2anki Basic", 0),
            ("book2anki Cloze", 1),
        ]


def test_cloze_note_type_matches_basic_field_layout():
    """Same fields in the same order, so _read_cards_from_apkg needs no branch."""
    assert (
        [f["name"] for f in CLOZE_MODEL.fields]
        == [f["name"] for f in CARD_MODEL.fields]
    )


def _command_card(answer: str = "git log --oneline -3") -> Card:
    return Card(question="(git) Show the last 3 commits, one line each", answer=answer,
                chapter_title="Ch", book_title="Book", tags=[COMMAND_TAG])


def test_command_cards_use_the_command_note_type():
    with tempfile.TemporaryDirectory() as tmpdir:
        out = os.path.join(tmpdir, "commands.apkg")
        package_cards([*_mixed_cards(), _command_card()], "Book", out)

        assert _note_types(out) == [
            ("book2anki Basic", 0),
            ("book2anki Cloze", 1),
            ("book2anki Typed", 0),
        ]


def test_command_card_asks_for_the_answer_to_be_typed():
    template = TYPED_MODEL.templates[0]
    assert "{{type:Answer}}" in template["qfmt"]
    assert "{{type:Answer}}" in template["afmt"]
    # FrontSide would repeat the input box on the back.
    assert "{{FrontSide}}" not in template["afmt"]


def test_a_command_is_stored_as_text_even_where_it_looks_like_a_tag():
    """Anki decodes entities before comparing, so the typed line must match."""
    cards = [_command_card('echo "<b>hi</b>" > out.txt && cat out.txt')]
    with tempfile.TemporaryDirectory() as tmpdir:
        out = os.path.join(tmpdir, "commands.apkg")
        package_cards(cards, "Book", out)

        stored = _read_cards_from_apkg(out)[0].answer
        assert "<b>" not in stored
        assert html.unescape(stored) == 'echo "<b>hi</b>" > out.txt && cat out.txt'


def test_command_cards_round_trip_through_resume():
    with tempfile.TemporaryDirectory() as tmpdir:
        chapters_dir = os.path.join(tmpdir, "chapters")
        package_single_chapter([_command_card("a && b")], "Book", 0, chapters_dir)

        resumed = load_existing_chapters(chapters_dir)[0]
        assert is_typed(resumed[0])

        out = os.path.join(tmpdir, "again.apkg")
        package_cards(resumed, "Book", out)
        assert _note_types(out) == [("book2anki Typed", 0)]
        assert html.unescape(_read_cards_from_apkg(out)[0].answer) == "a && b"


def test_command_note_type_matches_basic_field_layout():
    assert (
        [f["name"] for f in TYPED_MODEL.fields]
        == [f["name"] for f in CARD_MODEL.fields]
    )


def _idiom_cards() -> list[Card]:
    return [
        Card(question="<pre><code>m.{{c1::computeIfAbsent(k, ArrayList::new)}}.add(v);</code></pre>",
             answer="why", chapter_title="Ch", book_title="Book", tags=[IDIOM_TAG]),
        Card(question="Given <code>ExecutorService pool</code>…", answer="pool.shutdown();",
             chapter_title="Ch", book_title="Book", tags=[IDIOM_TAG]),
    ]


def test_idioms_deck_uses_the_typed_note_types():
    with tempfile.TemporaryDirectory() as tmpdir:
        out = os.path.join(tmpdir, "idioms.apkg")
        package_practice(_idiom_cards(), "Idioms | Book", out, kind="idioms")

        assert _note_types(out) == [
            ("book2anki Typed Cloze", 1),
            ("book2anki Typed", 0),
        ]
        assert all("idioms::idioms-book" in c.tags for c in _read_cards_from_apkg(out))


def test_typed_cloze_asks_for_the_deletion_to_be_typed():
    template = TYPED_CLOZE_MODEL.templates[0]
    assert "{{type:cloze:Question}}" in template["qfmt"]
    assert "{{type:cloze:Question}}" in template["afmt"]


def test_a_method_reference_is_not_read_as_a_cloze_hint():
    """Anki splits a deletion at its second "::"; the entity keeps it whole."""
    with tempfile.TemporaryDirectory() as tmpdir:
        out = os.path.join(tmpdir, "idioms.apkg")
        package_practice(_idiom_cards()[:1], "Idioms | Book", out, kind="idioms")
        stored = _read_cards_from_apkg(out)[0].question

        assert "{{c1::computeIfAbsent(k, ArrayList:&#58;new)}}" in stored

        # Resume packages it again: the protection must not stack.
        again = os.path.join(tmpdir, "again.apkg")
        package_practice(_read_cards_from_apkg(out), "Idioms | Book", again, kind="idioms")
        assert _read_cards_from_apkg(again)[0].question == stored


def test_practice_cards_keep_the_basic_note_type():
    cards = [Card(question="Implement X", answer="<pre><code>class X {}</code></pre>",
                  chapter_title="Ch", book_title="Book")]
    with tempfile.TemporaryDirectory() as tmpdir:
        out = os.path.join(tmpdir, "practice.apkg")
        package_practice(cards, "Practice | Book", out)

        assert _note_types(out) == [("book2anki Basic", 0)]
        assert "practice::practice-book" in _read_cards_from_apkg(out)[0].tags


def test_load_existing_chapters_empty_dir():
    with tempfile.TemporaryDirectory() as tmpdir:
        assert load_existing_chapters(tmpdir) == {}


def test_load_existing_chapters_nonexistent_dir():
    assert load_existing_chapters("/nonexistent/path") == {}


def test_gap_context_blanks_bolded_word():
    assert (
        _gap_context("She had to <b>come to grips with</b> the new reality.")
        == "She had to <b>_____</b> the new reality."
    )


def test_gap_context_no_bold_returns_empty():
    assert _gap_context("no highlighted word here") == ""
    assert _gap_context("") == ""


def test_split_etymology_separates_bundled_field():
    bundled = 'Present everywhere<div class="etymology">Latin ubique = everywhere</div>'
    definition, etymology = _split_etymology(bundled)
    assert definition == "Present everywhere"
    assert etymology == "Latin ubique = everywhere"


def test_split_etymology_no_etymology():
    assert _split_etymology("Just a definition") == ("Just a definition", "")
    assert _split_etymology("") == ("", "")


def _vocab_card(word: str, tags: list[str]) -> Card:
    return Card(
        question=word,
        answer="перевод",
        chapter_title="Ch 1",
        book_title="Book",
        example=f"She had to <b>{word}</b> it.",
        image='A definition<div class="etymology">Latin</div>',
        source_url=f"Another <b>{word}</b>.",
        tags=tags,
    )


def _vocab_note_models(path: str) -> dict[str, int]:
    """Map each note's word to its note type id."""
    with zipfile.ZipFile(path) as z, tempfile.TemporaryDirectory() as d:
        z.extract("collection.anki2", d)
        conn = sqlite3.connect(os.path.join(d, "collection.anki2"))
        rows = conn.execute("SELECT flds, mid FROM notes").fetchall()
        conn.close()
    return {flds.split("\x1f", 1)[0]: mid for flds, mid in rows}


@pytest.mark.parametrize("mode, speak_model", [
    ("auto", {"to come to grips with": True, "susurrus": False}),
    ("production", {"to come to grips with": True, "susurrus": True}),
    ("recognition", {"to come to grips with": False, "susurrus": False}),
])
def test_package_vocab_picks_direction_per_word(mode, speak_model):
    cards = [
        _vocab_card("to come to grips with", [ACTIVE_TAG]),
        _vocab_card("susurrus", [PASSIVE_TAG]),
    ]
    with tempfile.TemporaryDirectory() as tmpdir:
        out = os.path.join(tmpdir, "vocab.apkg")
        package_vocab(cards, "Book C1", out, mode=mode)
        models = _vocab_note_models(out)
    assert models == {
        word: VOCAB_PRODUCTION_MODEL.model_id if speak else VOCAB_MODEL.model_id
        for word, speak in speak_model.items()
    }


def _vocab_fields(path: str) -> tuple[str, list[str]]:
    """The single note's guid and fields."""
    with zipfile.ZipFile(path) as z, tempfile.TemporaryDirectory() as d:
        z.extract("collection.anki2", d)
        conn = sqlite3.connect(os.path.join(d, "collection.anki2"))
        guid, flds = conn.execute("SELECT guid, flds FROM notes").fetchone()
        conn.close()
    return guid, flds.split("\x1f")


def test_recognition_card_shows_the_register_under_the_translation():
    """Hidden in the word until the card turned, it shifted the front."""
    word = 'susurrus<div class="ipa">/sjuːˈsʌrəs/</div><div class="register">literary</div>'
    with tempfile.TemporaryDirectory() as tmpdir:
        out = os.path.join(tmpdir, "vocab.apkg")
        package_vocab([_vocab_card(word, [PASSIVE_TAG])], "Book C1", out)
        guid, fields = _vocab_fields(out)

    word_field, _, translation = fields[:3]
    assert "register" not in word_field
    assert word_field == 'susurrus<div class="ipa">/sjuːˈsʌrəs/</div>'
    assert translation.endswith('<div class="register">literary</div>')
    # Same guid as before the move, so re-importing updates the existing note.
    assert guid == genanki.guid_for(word, "Book C1", "vocab")


def test_vocab_audio_plays_from_the_word_field_without_changing_the_guid():
    word = 'susurrus<div class="ipa">/sjuːˈsʌrəs/</div>'
    silent = _vocab_card(word, [PASSIVE_TAG])
    voiced = _vocab_card(word, [PASSIVE_TAG])
    voiced.audio = "book2anki-abc.mp3"
    with tempfile.TemporaryDirectory() as tmpdir:
        clip = os.path.join(tmpdir, "book2anki-abc.mp3")
        with open(clip, "wb") as f:
            f.write(b"mp3")
        guids = []
        for card, name in ((silent, "a.apkg"), (voiced, "b.apkg")):
            out = os.path.join(tmpdir, name)
            package_vocab([card], "Book C1", out, media_files=[clip] if card.audio else None)
            with zipfile.ZipFile(out) as z:
                z.extract("collection.anki2", os.path.join(tmpdir, name + ".d"))
                media = json.loads(z.read("media"))
            conn = sqlite3.connect(os.path.join(tmpdir, name + ".d", "collection.anki2"))
            guid, flds = conn.execute("SELECT guid, flds FROM notes").fetchone()
            conn.close()
            guids.append(guid)
        field = flds.split("\x1f")[0]
        assert field.startswith('susurrus<div class="ipa">/sjuːˈsʌrəs/ <span class="audio">')
        assert field.endswith('<audio src="book2anki-abc.mp3" preload="none"></audio></span></div>')
        assert '<svg viewBox="0 0 64 64" width="18" height="18">' in field  # small in the editor too
        assert "[sound:" not in field    # would play by itself
        assert list(media.values()) == ["book2anki-abc.mp3"]
        assert guids[0] == guids[1]


def test_vocab_picture_leads_the_definition_on_both_card_types():
    """On the back of a recognition card, and on the front of a production card."""
    with tempfile.TemporaryDirectory() as tmpdir:
        photo = os.path.join(tmpdir, "book2anki-abc.jpg")
        with open(photo, "wb") as f:
            f.write(b"jpg")
        fields = {}
        for mode in ("recognition", "production"):
            card = _vocab_card("gorse", [ACTIVE_TAG])
            card.picture = "book2anki-abc.jpg"
            out = os.path.join(tmpdir, f"{mode}.apkg")
            package_vocab([card], "Book C1", out, mode=mode, media_files=[photo])
            with zipfile.ZipFile(out) as z:
                assert list(json.loads(z.read("media")).values()) == ["book2anki-abc.jpg"]
            fields[mode] = _vocab_fields(out)[1]

    img = '<div class="picture"><img src="book2anki-abc.jpg"></div>'
    assert fields["recognition"][3] == img + 'A definition<div class="etymology">Latin</div>'
    definition, etymology = fields["production"][4], fields["production"][5]
    assert definition == img + "A definition"
    assert etymology == "Latin"
    assert "{{Definition}}" in VOCAB_PRODUCTION_MODEL.templates[0]["qfmt"]
    assert "{{Definition}}" not in VOCAB_MODEL.templates[0]["qfmt"]


def test_vocab_card_without_a_picture_keeps_its_definition_as_is():
    with tempfile.TemporaryDirectory() as tmpdir:
        out = os.path.join(tmpdir, "vocab.apkg")
        package_vocab([_vocab_card("traipse", [PASSIVE_TAG])], "Book C1", out)
        assert "picture" not in _vocab_fields(out)[1][3]
