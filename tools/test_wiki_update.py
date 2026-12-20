"""Checks of the wiki update that need no model."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import wiki_update as wu  # noqa: E402

OWN = {
    "A001": {"ref": "12.11.2025#TOP04", "text": "Der Gemeinderat beschliesst den Bau fuer 300.000 Euro."},
    "P2026-04:16": {"ref": "2026-04:16", "text": "Der Bau wurde fertiggestellt. Im naechsten Jahr folgt der Zaun."},
}
OLD = ["# Title", "Lead stands here. [A001]", "## What it costs", "The council approved 300,000 euros. [A001]", "## What is open", "No start has been announced. [A001]"]


def problems(*changes):
    return wu.wrong_changes({"changes": list(changes)}, OLD, OWN, ["P2026-04:16"], 300)


def test_untouched_blocks_stay_word_for_word():
    result = wu.apply(OLD, [{"op": "replace", "block": 6, "text": "It is finished. [P2026-04:16]"},
                            {"op": "insert_after", "block": 4, "text": "A fence follows in 2027. [P2026-04:16]"}])
    assert [t for t, n in result if n and n != 6] == OLD[:5]
    assert result[4] == ("A fence follows in 2027. [P2026-04:16]", None)


def test_delete_with_heading():
    result = wu.apply(OLD, [{"op": "delete", "block": 5}, {"op": "delete", "block": 6}])
    assert [t for t, _ in result] == OLD[:4]


def test_change_needs_a_new_source():
    assert any("no new source" in p for p in problems({"op": "replace", "block": 4, "text": "The council approved it. [A001]"}))
    assert not problems({"op": "replace", "block": 6, "text": "It is finished. [P2026-04:16]"})


def test_invented_number_is_refused():
    assert any("not printed" in p for p in problems({"op": "replace", "block": 4, "text": "It cost 412,000 euros. [P2026-04:16]"}))


def test_next_year_may_be_worked_out():
    assert not problems({"op": "replace", "block": 6, "text": "The fence follows in 2027. [P2026-04:16]"})


def test_structure_is_kept():
    assert problems({"op": "delete", "block": 2})                                   # the lead
    assert problems({"op": "replace", "block": 5, "text": "No heading. [P2026-04:16]"})
    assert problems({"op": "delete", "block": 6})                                   # heading without text
    assert problems({"op": "replace", "block": 4, "text": "One. [P2026-04:16]\n\nTwo. [P2026-04:16]"})
    assert problems({"op": "replace", "block": 9, "text": "Nowhere. [P2026-04:16]"})


def test_ids_travel_both_ways():
    stored = "Done. [12.11.2025#TOP04; 2026-04:16] Old scan. [2024-01:3]"
    short = wu.short_ids(stored, OWN)
    assert short == "Done. [A001, P2026-04:16] Old scan. [2024-01:3]"
    assert wu.ww.lasting(short, OWN) == stored


def test_unchanged_german_is_taken_over_without_a_model():
    german = ["# Titel", "Einstieg.", "## Kosten", "Text.", "## Offen", "Nichts."]
    assert wu.translate(OLD, german, [(t, n) for n, t in enumerate(OLD, 1)][:4]) == german[:4]
