import json
import urllib.parse

from book2anki import pictures
from book2anki.models import Card
from book2anki.pictures import attach_pictures, picture_url

GORSE_URL = "https://upload.wikimedia.org/thumb/d/db/Whin_or_Gorse.JPG/480px-Whin_or_Gorse.JPG?utm=x"


def _card(word: str, wikipedia: str = "") -> Card:
    return Card(question=word, answer="", chapter_title="Ch", book_title="Book", wikipedia=wikipedia)


def _api(source: str | None, disambiguation: bool = False) -> bytes:
    page: dict[str, object] = {"title": "Ulex"}
    if source:
        page["thumbnail"] = {"source": source}
    if disambiguation:
        page["pageprops"] = {"disambiguation": ""}
    return json.dumps({"query": {"pages": {"1": page}}}).encode()


class _Web:
    """Wikipedia's API and file server, answering from a table of article titles."""

    def __init__(self, photos: dict[str, str | None]) -> None:
        self.photos = photos
        self.requests: list[str] = []

    def __call__(self, url: str, *args: object, **kwargs: object) -> bytes:
        self.requests.append(url)
        if "api.php" in url:
            title = urllib.parse.unquote_plus(url.split("titles=")[1])
            return _api(self.photos.get(title))
        return b"photo of " + url.encode()


def test_picture_url_asks_for_a_thumbnail_following_redirects(monkeypatch):
    web = _Web({"Corvus corax": GORSE_URL})
    monkeypatch.setattr(pictures, "_get", web)
    assert picture_url("Corvus corax") == GORSE_URL
    [request] = web.requests
    assert "prop=pageimages" in request and "redirects=1" in request
    assert "pithumbsize=480" in request


def test_a_disambiguation_page_gives_none_even_with_an_image(monkeypatch):
    monkeypatch.setattr(pictures, "_get", lambda *_: _api(GORSE_URL, disambiguation=True))
    assert picture_url("Pike") is None


def test_the_request_asks_whether_the_page_is_a_disambiguation(monkeypatch):
    web = _Web({"Pike (weapon)": GORSE_URL})
    monkeypatch.setattr(pictures, "_get", web)
    assert picture_url("Pike (weapon)") == GORSE_URL
    assert "ppprop=disambiguation" in web.requests[0]


def test_a_page_without_a_photo_gives_none(monkeypatch):
    monkeypatch.setattr(pictures, "_get", _Web({}))
    assert picture_url("Nonexistent page") is None


class TestAttachPictures:
    def test_only_words_with_an_article_get_a_photo(self, monkeypatch, tmp_path):
        monkeypatch.setattr(pictures, "_get", _Web({"Ulex": GORSE_URL}))
        gorse, traipse = _card("gorse", "Ulex"), _card("to traipse")
        media = attach_pictures([gorse, traipse], log=lambda _: None, cache_dir=tmp_path)
        assert gorse.picture.endswith(".jpg") and not traipse.picture
        assert media == [str(tmp_path / gorse.picture)]
        assert (tmp_path / gorse.picture).read_bytes().startswith(b"photo of ")

    def test_the_file_name_does_not_give_the_word_away(self, monkeypatch, tmp_path):
        monkeypatch.setattr(pictures, "_get", _Web({"Ulex": GORSE_URL}))
        gorse = _card("gorse", "Ulex")
        attach_pictures([gorse], log=lambda _: None, cache_dir=tmp_path)
        assert "ulex" not in gorse.picture.lower() and "gorse" not in gorse.picture.lower()

    def test_one_article_is_fetched_once_and_then_from_the_cache(self, monkeypatch, tmp_path):
        web = _Web({"Ulex": GORSE_URL})
        monkeypatch.setattr(pictures, "_get", web)
        cards = [_card("gorse", "Ulex"), _card("furze", "ulex")]
        attach_pictures(cards, log=lambda _: None, cache_dir=tmp_path)
        assert len(web.requests) == 2  # one lookup, one download
        assert cards[0].picture == cards[1].picture

        again = _card("whin", "Ulex")
        logs: list[str] = []
        attach_pictures([again], log=logs.append, cache_dir=tmp_path)
        assert len(web.requests) == 2
        assert again.picture == cards[0].picture
        assert logs == ["Pictures: 1 cached"]

    def test_a_missing_photo_or_a_failed_request_leaves_the_card_without_one(
            self, monkeypatch, tmp_path):
        def get(url: str, *args: object, **kwargs: object) -> bytes:
            if "Pteridium" in url:
                raise OSError("network down")
            return _api(None)
        monkeypatch.setattr(pictures, "_get", get)
        cards = [_card("bracken", "Pteridium aquilinum"), _card("snark", "Snarkus")]
        logs: list[str] = []
        assert attach_pictures(cards, log=logs.append, cache_dir=tmp_path) == []
        assert not any(c.picture for c in cards)
        assert logs == ["Pictures: 2 missing"]

    def test_no_taxa_means_no_requests_and_no_log(self, monkeypatch, tmp_path):
        monkeypatch.setattr(pictures, "_get", lambda *_: (_ for _ in ()).throw(AssertionError))
        logs: list[str] = []
        assert attach_pictures([_card("to traipse")], log=logs.append, cache_dir=tmp_path) == []
        assert logs == []
