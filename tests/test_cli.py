"""The strider command drives the comparer from the command line alone."""

import hashlib
import json
import sqlite3
from contextlib import closing

from movie_edition_comparer import cli
from movie_edition_comparer.db import create_database, write_frames


def _frames(letters: str) -> list[tuple[int, str, str]]:
    """A frame per letter, hashed as hash_video would hash it: 128 bits of
    pixels and 256 bits of picture."""
    return [(index, hashlib.md5(letter.encode()).hexdigest(), hashlib.sha256(letter.encode()).hexdigest())
            for index, letter in enumerate(letters)]


def _film(tmp_path) -> str:
    """Three frames in the theatrical edition; the extended adds one between the last two."""
    path = str(tmp_path / "film.db")
    create_database(path)
    with closing(sqlite3.connect(path)) as connection:
        write_frames(connection, "theatrical", _frames("abc"))
        write_frames(connection, "extended", _frames("abxc"))
        connection.commit()
    return path


def test_compare_reports_from_the_database_named(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", [
        "strider", "compare", "--db", _film(tmp_path),
        "--edition-a", "theatrical", "--edition-b", "extended", "--json"])
    cli.main()
    out = capsys.readouterr().out
    assert "Count (1): 1 added" in out
    assert json.loads(out.splitlines()[-1]) == [
        {"type": "added",
         "a": {"start": 2, "count": 0, "time": "0:00:00.08"},
         "b": {"start": 2, "count": 1, "time": "0:00:00.08"},
         "bits_apart": None, "bits": [], "grey_apart": None}]


def test_compare_reports_footage_that_moved_as_a_row(tmp_path, monkeypatch, capsys):
    path = str(tmp_path / "film.db")
    create_database(path)
    with closing(sqlite3.connect(path)) as connection:
        write_frames(connection, "theatrical", _frames("abcd"))
        write_frames(connection, "extended", _frames("acdb"))
        connection.commit()
    monkeypatch.setattr("sys.argv", [
        "strider", "compare", "--db", path, "--edition-a", "theatrical", "--edition-b", "extended", "--json"])
    cli.main()
    out = capsys.readouterr().out
    assert "Count (1): 1 moved" in out
    assert "| moved  |" in out
    assert json.loads(out.splitlines()[-1]) == [
        {"type": "moved",
         "a": {"start": 1, "count": 1, "time": "0:00:00.04"},
         "b": {"start": 3, "count": 1, "time": "0:00:00.13"},
         "bits_apart": None, "bits": [], "grey_apart": None}]


def test_compare_needs_both_editions(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", [
        "strider", "compare", "--db", _film(tmp_path), "--edition-a", "theatrical"])
    try:
        cli.main()
    except SystemExit as left:
        assert left.code == 2
    else:
        raise AssertionError("ran without an edition to compare against")
    assert "--edition-b" in capsys.readouterr().err


def _numbered(count: int, start: int = 0) -> list[tuple[int, str, str]]:
    """A frame each, hashed from its number."""
    return [(index, hashlib.md5(str(n).encode()).hexdigest(), hashlib.sha256(str(n).encode()).hexdigest())
            for index, n in enumerate(range(start, start + count))]


def _sound_reference(tmp_path) -> str:
    """The sound as strider audio-reference would map it: the extended edition's sound
    runs 2 s later after 10 s of the theatrical's, and 16 to 20 s into the theatrical
    carries sound the extended does not, with no jump there."""
    import numpy as np
    meta = [{"film": "Film", "imdb": "tt1", "label": "theatrical", "counterpart": 1},
            {"film": "Film", "imdb": "tt1", "label": "extended", "counterpart": 0}]
    a_cells = np.ones(13, np.int8)
    a_cells[8:10] = 0
    a_shift = np.where(np.arange(13) < 5, 0.0, 2.0).astype(np.float32)
    b_cells = np.ones(14, np.int8)
    b_cells[5] = -1
    b_shift = np.where(np.arange(14) < 5, 0.0, -2.0).astype(np.float32)
    path = str(tmp_path / "sound.npz")
    np.savez(path, meta=json.dumps(meta), cells0=a_cells, shift0=a_shift, cells1=b_cells, shift1=b_shift,
             jumps0=np.array([[9.0, 11.0, 0.0, 2.0, 1.0]], np.float32),
             jumps1=np.array([[9.0, 13.0, 0.0, -2.0, 1.0]], np.float32))
    return path


def _compare(monkeypatch, capsys, *args) -> list[dict]:
    monkeypatch.setattr("sys.argv", ["strider", "compare", "--edition-a", "theatrical",
                                     "--edition-b", "extended", "--json", *args])
    cli.main()
    return json.loads(capsys.readouterr().out.splitlines()[-1])


def test_compare_finds_differences_by_the_sound_alone(tmp_path, monkeypatch, capsys):
    rows = _compare(monkeypatch, capsys, "--detect", "audio",
                    "--audio-reference", _sound_reference(tmp_path), "--audio-film", "Film")
    assert sorted((r["type"], r["a"]["start"], r["a"]["count"], r["b"]["start"], r["b"]["count"], r["seen_by"])
                  for r in rows) == [
        ("added", 216, 48, 216, 96, "sound"),      # 9-11 s against 9-13 s
        ("remixed", 384, 96, 432, 95, "sound"),    # 16-20 s, 18-22 s in the extended
    ]


def test_compare_by_both_says_which_found_each_difference(tmp_path, monkeypatch, capsys):
    path = str(tmp_path / "film.db")
    create_database(path)
    with closing(sqlite3.connect(path)) as connection:
        write_frames(connection, "theatrical", _numbered(600))
        write_frames(connection, "extended", _numbered(240) + [
            (240 + i, *hashed[1:]) for i, hashed in enumerate(_numbered(48, start=1000) + _numbered(360, start=240))])
        connection.commit()
    rows = _compare(monkeypatch, capsys, "--db", path, "--detect", "both",
                    "--audio-reference", _sound_reference(tmp_path), "--audio-film", "Film")
    assert sorted((r["type"], r["a"]["start"], r["a"]["count"], r["b"]["start"], r["b"]["count"], r["seen_by"])
                  for r in rows) == [
        ("added", 240, 0, 240, 48, "both"),        # the picture's frames, which the sound also heard
        ("remixed", 384, 96, 432, 95, "sound"),
    ]
