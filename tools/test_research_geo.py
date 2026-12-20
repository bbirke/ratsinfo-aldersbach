"""Tests for placing maps and reading geodata. No network, no model: python -m pytest tools/test_research_geo.py"""
import io
import math
import struct
import sys
import zipfile
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_geo as geo  # noqa: E402
import wiki_research as wr  # noqa: E402

PRJ = 'PROJCS["ETRS_1989_UTM_Zone_32N",GEOGCS["GCS_ETRS_1989"]]'
SQUARE = [(798000, 5388000), (798000, 5388100), (798200, 5388100), (798200, 5388000), (798000, 5388000)]  # clockwise, 2 ha


def archive(prj: str = PRJ) -> bytes:
    body = struct.pack("<i4d2i1i", 5, 0, 0, 0, 0, 1, len(SQUARE), 0) + b"".join(struct.pack("<dd", *p) for p in SQUARE)
    shp = bytes(100) + struct.pack(">2i", 1, len(body) // 2) + body
    field = b"NAME".ljust(11, b"\0") + b"C" + bytes(4) + bytes([20]) + bytes(15)
    dbf = bytes(4) + struct.pack("<IHH", 1, 65, 21) + bytes(20) + field + b"\r" + b" " + "Windgebiet Süd".encode().ljust(20)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for end, data in ((".shp", shp), (".dbf", dbf), (".prj", prj.encode()), (".cpg", b"UTF-8")):
            z.writestr("draft/area" + end, data)
    return out.getvalue()


@pytest.fixture
def research(tmp_path, monkeypatch):
    monkeypatch.setattr(wr, "ROOT", tmp_path)
    return wr.Research("x")


def test_geodata_is_listed_and_drawn_with_its_real_size(research):
    text = research.open_geodata("https://example.org/a.zip", "a.zip", archive())
    assert "1 shapes in 1 files" in text and "Windgebiet Süd" in text
    assert "shape 1: area, 2.0 ha" in research.read_pages("d1", 1, 1)
    answer = research.add_feature("Area", "area", "draft", "note", shapes=[{"shape": "d1:1", "label": "south"}])
    assert "2.0 hectares" in answer
    f = research.state["features"]["f1"]
    assert f["kind"] == "area" and f["labels"] == ["south"] and f["areas"][0]["m2"] == pytest.approx(20000, rel=.01)


def test_unknown_coordinate_system_and_other_zip_files_are_refused(research):
    with pytest.raises(wr.Problem, match="unknown coordinate system"):
        research.open_geodata("u", "b.zip", archive('PROJCS["DHDN_3_Degree_Gauss_Zone_4"]'))
    empty = io.BytesIO()
    with zipfile.ZipFile(empty, "w") as z:
        z.writestr("readme.txt", "x")
    with pytest.raises(wr.Problem, match="no shapefile"):
        research.open_geodata("u", "c.zip", empty.getvalue())


def test_a_wrong_control_point_shows_when_only_the_others_count():
    pixels = [(0, 0), (1000, 0), (0, 1000), (1000, 1000), (500, 500)]
    ground = [(798000 + 5 * x, 5388000 - 5 * y) for x, y in pixels]
    ground[4] = (ground[4][0] + 600, ground[4][1])
    _, errors = geo.fit(pixels, ground)
    alone = geo.without_each(pixels, ground)
    assert alone[4] == pytest.approx(600, abs=1) and alone[4] > errors[4] and alone[4] == max(alone)


def test_a_north_up_map_has_no_tilt():
    lon, lat = 13.05, 48.56
    corners = [(0, 0, lon, lat), (1000, 0, lon + .02, lat), (0, 1000, lon, lat - .0133)]
    params, _ = geo.fit([c[:2] for c in corners], [geo.to_utm(*c[2:]) for c in corners])
    assert abs(geo.tilt(params, lon, lat)) < .6


def test_positions_on_the_ground_image_are_read_back():
    bounds = (13.03, 48.55, 13.06, 48.57)
    size = (800, 900)
    g = geo.basemap_bounds(bounds, size)
    x, y = geo.world(13.04, 48.56, g[0])
    lon, lat = geo.ground_at(g, (x - g[1]) / size[0] * 1000, (y - g[2]) / size[1] * 1000)
    assert math.dist((lon, lat), (13.04, 48.56)) < 1e-7


def test_coloured_areas_are_outlined_without_thin_lines():
    page = np.full((300, 300, 3), 255, np.uint8)
    page[50:100, 50:150] = (40, 110, 170)
    page[70:80, 90:100] = 255          # lettering inside
    page[200:202, 10:290] = (40, 110, 170)  # a line
    rings = geo.outlines(page, (40, 110, 170), 60, 100)
    assert len(rings) == 1
    area = abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(rings[0], rings[0][1:] + rings[0][:1]))) / 2
    assert area == pytest.approx(5000, rel=.05)


def test_better_sources_are_mentioned_once(research):
    (research.cache / "p.html.txt").write_text("[Geodaten](https://example.org/a.zip) ", encoding="utf-8")
    (research.cache / "q.html.txt").write_text("x", encoding="utf-8")
    research.state["docs"] = {"d1": {"url": "https://example.org/", "kind": "html", "file": "p.html", "pages": 1, "title": ""},
                              "d2": {"url": "https://example.org/q", "kind": "html", "file": "q.html", "pages": 1, "title": ""}}
    research.state["features"]["f1"] = {"doc": "d2", "page": 1}
    assert "a.zip" in research.overlooked()[0]
    assert research.overlooked() == []


def test_a_refused_special_search_does_not_stop_the_work(monkeypatch, tmp_path):
    monkeypatch.setattr(wr, "ROOT", tmp_path)
    monkeypatch.setattr(wr, "SEARCH_PAUSE", 0)
    monkeypatch.setenv("RATSINFO_SEARCH_URL", "http://search.test")

    def refuse(*_, **__):
        raise OSError("refused")
    monkeypatch.setattr(wr.urllib.request, "urlopen", refuse)
    with pytest.raises(wr.Problem, match="does not mean"):
        wr.search("site:example.org filetype:pdf")


def test_a_busy_model_server_is_waited_for(monkeypatch, tmp_path):
    answers = [wr.urllib.error.HTTPError("u", 429, "busy", {}, io.BytesIO(b"busy")) for _ in range(5)] + [io.BytesIO(b'{"ok": 1}')]

    class Opener:
        def open(self, *_, **__):
            a = answers.pop(0)
            if isinstance(a, Exception):
                raise a
            return a
    monkeypatch.setattr(wr.urllib.request, "build_opener", lambda *_: Opener())
    monkeypatch.setattr(wr.time, "sleep", lambda _: None)
    monkeypatch.setenv("RATSINFO_LLM_URL", "http://model.test")
    monkeypatch.setenv("RATSINFO_LLM_MODEL", "m")
    assert wr.call([], tmp_path, "high", tools=False) == {"ok": 1}


def test_only_the_oldest_images_are_left_out_of_a_request(monkeypatch, tmp_path):
    sent = {}

    class Opener:
        def open(self, req, **_):
            sent["text"] = req.data.decode()
            return io.BytesIO(b"{}")
    monkeypatch.setattr(wr.urllib.request, "build_opener", lambda *_: Opener())
    monkeypatch.setattr(wr, "MAX_IMAGES", 100)
    monkeypatch.setenv("RATSINFO_LLM_URL", "http://model.test")
    monkeypatch.setenv("RATSINFO_LLM_MODEL", "m")
    messages = []
    for n in range(12):
        (tmp_path / f"{n}.png").write_bytes(b"x" * 20)
        messages.append({"role": "tool", "content": [{"type": "text", "text": f"v{n}"}, {"type": "image_file", "file": f"{n}.png"}]})
    wr.call(messages, tmp_path, "high", tools=False)
    assert sent["text"].count("data:image") == 4 and sent["text"].count("no longer shown") == 8
    assert messages[0]["content"][1]["type"] == "image_file"  # the history itself stays complete


def test_an_expected_map_that_is_empty_is_pointed_out_once(research):
    assert research.overlooked() == []
    research.state["map_wanted"] = True
    assert "EMPTY" in research.overlooked()[0]
    assert research.overlooked() == []


def test_a_roughly_placed_map_is_moved_onto_the_real_roads(monkeypatch):
    rng = np.random.default_rng(3)
    road = np.cumsum(np.c_[np.full(60, 100.0), rng.normal(0, 70, 60)], axis=0) + (797000, 5386000)  # a winding road, 6 km
    dense = np.concatenate([np.linspace(p, q, 30) for p, q in zip(road, road[1:])])

    def network(kind, bounds):
        w, s, e, n = bounds
        mask = np.zeros((round((n - s) / 5), round((e - w) / 5)), bool)
        rows, cols = ((n - dense[:, 1]) / 5).astype(int), ((dense[:, 0] - w) / 5).astype(int)
        inside = (rows >= 0) & (rows < mask.shape[0]) & (cols >= 0) & (cols < mask.shape[1])
        mask[rows[inside], cols[inside]] = True
        return mask, w, n, 5.0
    monkeypatch.setattr(geo, "network", network)
    true = [10.0, .4, 796000.0, 5388000.0]  # pixel -> ground
    a, b, c, d = true
    det = a * a + b * b
    pixels = [((a * (x - c) + b * (y - d)) / det, (b * (x - c) - a * (y - d)) / det) for x, y in road]
    rough = [10.3, .6, c + 350, d - 500]
    found = geo.snap_lines([pixels], rough, "roads")
    assert found["near"] > .95 and found["clear"] > 1.4
    assert max(math.dist(geo.apply(found["params"], p), geo.apply(true, p)) for p in pixels) < 25
    short = geo.snap_lines([pixels[:12]], rough, "roads")  # a short piece must not shrink to nothing
    assert .85 < short["scaled"] < 1.15
