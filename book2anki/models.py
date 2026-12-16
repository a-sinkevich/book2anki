import re
from dataclasses import dataclass, field


@dataclass
class BookImage:
    """An image extracted from the source book or web page."""
    id: str          # "book-img-1" (per-chapter sequential)
    data: bytes      # raw image bytes (empty if url is set)
    ext: str         # file extension: "png", "jpg", etc.
    caption: str     # description for the LLM
    url: str = ""    # source URL for lazy download (web images)


@dataclass
class Chapter:
    title: str
    text: str
    index: int
    images: list[BookImage] = field(default_factory=list)


@dataclass
class Card:
    question: str
    answer: str
    chapter_title: str
    book_title: str
    source_url: str = ""
    example: str = ""
    image: str = ""
    tags: list[str] = field(default_factory=list)
    audio: str = ""  # media file name of a vocab word's pronunciation
    wikipedia: str = ""  # article title, when a vocab word names a thing worth a photo
    picture: str = ""  # media file name of that article's lead photo


# Anki cloze deletion: {{c1::answer}} or {{c1::answer::hint}}. Lives here
# because the generator matches it against raw question text, before a Card
# exists, and the packager needs it to pick a note type afterwards.
CLOZE_RE = re.compile(r"\{\{c\d+::(.+?)(?:::.*?)?}}", re.DOTALL)


def is_cloze(card: Card) -> bool:
    """Whether a card should be packaged with Anki's cloze note type.

    Read off the question rather than a marker tag: the deletion is the only
    thing that makes the cloze note type correct, it survives the .apkg round
    trip that resume depends on, and a separate flag could only ever drift out
    of agreement with the text it describes.
    """
    return bool(CLOZE_RE.search(card.question))


# A command card asks the reader to type a one-line command or idiom, which
# Anki then compares with the answer character by character. Nothing in the
# text marks one, unlike a cloze, so a tag carries it: tags survive the .apkg
# round trip that resume depends on.
COMMAND_TAG = "kind::command"

# An idiom card drills a code idiom for interviews: a whole line to type, or a
# snippet with its key piece hidden as a cloze that is typed in.
IDIOM_TAG = "kind::idiom"


def is_typed(card: Card) -> bool:
    """Whether a card is answered by typing, which Anki checks character by character."""
    return COMMAND_TAG in card.tags or IDIOM_TAG in card.tags


# Which way a vocab card is asked. The model judges per word whether the reader
# would ever use it themselves; a word they only need to understand on the page
# gets a recognition card even in a production deck.
ACTIVE_TAG = "usage::active"
PASSIVE_TAG = "usage::passive"


def is_passive(card: Card) -> bool:
    """Whether a vocab card is for a word the reader only needs to recognise."""
    return PASSIVE_TAG in card.tags


SKIP_TITLES = {
    "copyright", "dedication", "epigraph", "contents", "table of contents",
    "also by", "series", "series page", "title page", "titlepage",
    "about the author", "about the authors",
    "about the publisher", "about this ebook",
    "acknowledgments", "acknowledgements", "bibliography", "notes", "index",
    "credits", "cover", "illustrations", "glossary", "preface", "foreword",
    "appendix", "endnotes", "praise", "annotation", "maps",
    "works by", "other books by",
    "содержание", "оглавление", "предисловие", "вступление",
    "об авторе", "об авторах", "благодарности", "библиография", "словарик",
    "посвящение", "примечания", "алфавитный указатель",
    "приложение", "сноски", "комментарии", "иллюстрации",
    "список литературы", "дисклеймер", "карты",
    "источники иллюстраций", "аннотация", "от автора",
}

MIN_CHAPTER_LENGTH = 500  # chars — skip trivially short pages (title pages, separators)

_ROMAN_RE = re.compile(r"^[IVXLCDM]+$", re.IGNORECASE)

_NUMBERED_TITLE_RE = None


def _is_numbered_title(title: str) -> bool:
    """Return True if title looks like a numbered chapter (Глава I, Chapter 3, etc.)."""
    global _NUMBERED_TITLE_RE
    if _NUMBERED_TITLE_RE is None:
        _NUMBERED_TITLE_RE = re.compile(
            r"(?:^|\s—\s)"  # start or "Section — " prefix
            r"(\d+[\.\s:]|chapter\s|глава\s|раздел\s|лекция\s|книга\s|book\s)",
            re.IGNORECASE,
        )
    return bool(_NUMBERED_TITLE_RE.search(title.strip()))


def _is_skip_match(title_lower: str, skip: str) -> bool:
    """Check if a skip title matches as a whole word in the title."""
    return bool(re.search(r'\b' + re.escape(skip) + r'\b', title_lower))


def should_skip_chapter(title: str, text: str, book_title: str = "",
                        bare_numbers_are_chapters: bool = False) -> bool:
    """Skip non-content sections like copyright, bibliography, etc.

    A title that is only a number ("12") is an endnote section unless the
    caller knows the book numbers its chapters that way.
    """
    title_lower = title.lower().strip()
    if any(_is_skip_match(title_lower, skip) for skip in SKIP_TITLES):
        return True
    if title_lower.startswith("section "):
        return True
    bare_number = title_lower.isdigit()
    if bare_number and not bare_numbers_are_chapters:
        return True
    if len(title_lower) <= 2 and not bare_number and not _ROMAN_RE.match(title_lower):
        return True
    if len(text) < MIN_CHAPTER_LENGTH and not _is_numbered_title(title):
        return True
    if book_title and title.strip().lower() == book_title.strip().lower():
        # Only skip short title-page entries, not real content chapters
        if len(text) < MIN_CHAPTER_LENGTH:
            return True
    return False
