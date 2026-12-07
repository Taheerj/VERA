from vera.brain.worker import drop_rules, reply_room, stuck_on_a_rule
from vera.tools.notes import note_filename, write_note


def test_a_row_of_dashes_stops_and_is_left_out_of_the_reply():
    wall = "Hello\n" + ("-" * 40) + "\n\nThere."
    assert stuck_on_a_rule("Hello\n" + ("-" * 12))
    assert stuck_on_a_rule("One\n---\nTwo\n---")
    assert not stuck_on_a_rule("One\n---\nStill writing")
    assert drop_rules(wall) == "Hello\n\nThere."
    assert drop_rules("- keep this\n- and this") == "- keep this\n- and this"


def test_a_negative_budget_uses_the_rest_of_the_window():
    assert reply_room(-1, 8192, 400) == 8192 - 400 - 16
    assert reply_room(160, 8192, 400) == 160


def test_a_note_stays_inside_the_notes_folder(tmp_path):
    path = write_note(tmp_path, "../secrets", "# Hello\n\nThe full reply.", "20261207-170000")
    assert path.parent == (tmp_path / "data" / "notes").resolve()
    assert path.name == note_filename("../secrets", "20261207-170000")
    assert ".." not in path.name
    assert path.read_text(encoding="utf-8").startswith("# Hello")
