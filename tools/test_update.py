"""python -m pytest tools/test_update.py"""
import pytest

import extract_text as xt
import geocode
import update
from verify import top_key

LISTING = ('<h3 class="x"><a>4. Ausgabe 2026</a></h3><p>x</p>'
           '<a href="https://heimatinfo.blob.core.windows.net/public/a.pdf">x</a>'
           '<h3>3. Ausgabe 2026</h3><p>Die 4. Ausgabe 2026 erscheint am 10. Dezember 2026! '
           'Die 1. Ausgabe 2027 erscheint am 11. März 2027!</p>')


def test_issue_page():
    found, nxt = update.parse_issue_page(LISTING)
    assert found == {"klosterkurier-2026-04": "https://heimatinfo.blob.core.windows.net/public/a.pdf"}
    assert nxt == {"n": "1/2027", "date": "11.03.2027"}
    assert update.parse_issue_page("<html>redesigned</html>") == ({}, None)


@pytest.mark.parametrize("printed,label", [
    ("TOP 05, 07 \u2013 09", "05,07-09"), ("TOP 04 und 05", "04-05"), ("TOP 12-16", "12-16"), ("TOP 7", "7"), ("TOP 01, 02, 03", "01,02,03")])
def test_top_labels(printed, label):
    assert xt.top_label(xt.TOP_RE.match(printed).group(1)) == label
    if "und" not in printed:
        assert top_key(printed) == top_key("TOP " + label)


def blocks(*tops):
    return [{"meeting_date": "30.09.2026", "top": t} for t in tops]


HEAD = "Infos aus der Gemeinderatssitzung vom 30.09.2026"


def test_complete():
    pages = {"1": ["TOP 99 elsewhere"], "2": [HEAD, "TOP 01", "TOP 02, 04"]}
    assert update.check_complete("i", blocks("01", "02,04"), pages) == [{"date": "30.09.2026", "tops": "03"}]


@pytest.mark.parametrize("lines,got", [
    ([HEAD, "TOP 01", "TOP 02"], ["01"]),          # an item was swallowed
    ([HEAD, "TOP 01", "TOP 02 & 3"], ["01"]),      # unknown label style
    ([HEAD, "TOP 01", "TOP 01"], ["01", "01"]),    # duplicate
    (["nothing"], []),                             # new layout
])
def test_incomplete_stops(lines, got):
    with pytest.raises(update.Stop):
        update.check_complete("i", blocks(*got), {"2": lines})


def test_strip_unverified():
    it = {"source_lines": ["Die Kosten in Walch-", "sing: 1.000 \u20ac"], "source_text_display": "Die Kosten in Walchsing: 1.000 \u20ac",
          "facts": {"amounts": [{"value": "1.000 \u20ac"}, {"value": "2.000 \u20ac"}], "places": ["Walchsing", "Passau"], "vote": "beschloss"}}
    assert len(update.strip_unverified(it)) == 3
    assert it["facts"] == {"amounts": [{"value": "1.000 \u20ac"}], "places": ["Walchsing"], "vote": None}


def test_looks_german():
    assert update.looks_german("Erschlie\u00dfung des Baugebietes erfordert eine Anbindung an die Kl\u00e4ranlage und ein Becken im Bereich der Anlage")
    assert not update.looks_german('The council approved ("stimmte der Planung f\u00fcr die und das zu") the plan for Verein der Freunde')


def test_geocode_guard():
    hit = lambda d, t="village", lat=48.55, lon=13.05: {"display": d, "type": t, "lat": lat, "lon": lon}
    assert geocode.plausible("Walchsing", hit("Walchsing, Aldersbach"), True)
    assert not geocode.plausible("Egglham", hit("Aldersbach, Egglham", "stream"), True)
    assert geocode.plausible("Egglham", hit("Egglham, Landkreis Rottal-Inn", "administrative"), False)
    assert not geocode.plausible("Sportanlage", hit("Sportanlage, Bad Birnbach", "recreation_ground"), False)
    assert not geocode.plausible("Neustadt", hit("Neustadt, Sachsen", "town", 51.0, 14.2), False)


def test_model_answers_are_retried(monkeypatch):
    answers = iter(["no json", '[{"id": "1", "include": true, "title": "T", "title_de": "T", "group": "plans", "dossier": 9}]',
                    '[{"id": "1", "include": true, "title": "T", "title_de": "T", "group": "plans", "dossier": 2}]'])
    monkeypatch.setattr(update.xi, "chat", lambda messages: next(answers))
    check = lambda rows: update.check_review(rows, {"1"}, 2)
    assert update.ask_json([], check)[0]["dossier"] == 2
    monkeypatch.setattr(update.xi, "chat", lambda messages: "[]")
    with pytest.raises(update.Stop):
        update.ask_json([], check)


def test_german_headline_without_label():
    import build_archive as ba
    it = {"source_text_display": "Infos aus der Gemeinderatssitzung vom 30.09.2026 TOP 05,07-09 Folgenden Bauantr\u00e4gen wurde zugestimmt."}
    assert ba.de_body(it).startswith("Folgenden")
    assert ba.decision_slug({"meeting_date": "30.09.2026", "top": "05,07-09"}) == "30-09-2026-top05_07-09"
