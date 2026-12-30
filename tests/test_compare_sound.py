"""Comparing by both picture and sound reports each edit once, even where the
sound of an edit is cut some seconds away from its picture."""

from movie_edition_comparer.compare_hashes import Frames, Row
from movie_edition_comparer.compare_sound import SoundDifference, combined

FPS = 24000 / 1001


def test_the_sound_of_an_added_shot_cut_later_is_the_same_edit():
    # 189 frames of picture added at 1000; the score runs on and takes up the
    # same time 20 s later, as in The Fellowship of the Ring at 2:44:20
    picture = [Row("added", Frames(1000, 0), Frames(1000, 189))]
    later = 1000 / FPS + 20
    same_length = SoundDifference("added", later, later + 3, later + 189 / FPS, later + 3 + 2 * 189 / FPS)
    rows = combined(picture, [same_length], FPS)
    assert [(row.kind, row.a.start, row.b.count, row.seen_by) for row in rows] == [("added", 1000, 189, "both")]


def test_the_sound_of_an_edit_joins_the_nearest_edit_of_its_length():
    earlier = Row("added", Frames(1000, 0), Frames(1000, 189))
    nearer = Row("added", Frames(1400, 0), Frames(1589, 189))
    at = 1400 / FPS + 5
    sound = SoundDifference("added", at, at + 3, at + 2 * 189 / FPS, at + 3 + 3 * 189 / FPS)
    rows = combined([earlier, nearer], [sound], FPS)
    assert [(row.a.start, row.seen_by) for row in rows] == [(1000, "picture"), (1400, "both")]


def test_sound_that_changes_the_length_otherwise_is_its_own_difference():
    picture = [Row("added", Frames(1000, 0), Frames(1000, 189))]
    later = 1000 / FPS + 20
    other_length = SoundDifference("added", later, later + 3, later + 189 / FPS, later + 3 + 189 / FPS + 0.5)
    rows = combined(picture, [other_length], FPS)
    assert [(row.kind, row.seen_by) for row in rows] == [("added", "picture"), ("added", "sound")]
