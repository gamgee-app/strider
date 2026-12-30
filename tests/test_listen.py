"""identify places a recording in a film, and names the edition only when the sound proves it."""

import json
import subprocess

import numpy as np
import pytest

from movie_edition_comparer import audio, listen

RATE = audio.SAMPLE_RATE


def _music(seconds, seed):
    """Short, overlapping plucks over a little noise: like film sound, it never repeats
    itself a fraction of a second later."""
    rng = np.random.default_rng(seed)
    n = int(seconds * RATE)
    out = rng.standard_normal(n) * 0.003
    seg = np.arange(int(0.15 * RATE)) / RATE
    for t in rng.integers(0, n - len(seg), int(seconds * 40)):
        frequency = rng.uniform(250, 3500)
        out[t:t + len(seg)] += 0.2 * np.exp(-seg * 30) * np.sin(2 * np.pi * frequency * seg)
    return out.astype(np.float32)


def _write(path, samples):
    pcm = (np.clip(samples, -1, 1) * 32767).astype(np.int16).tobytes()
    subprocess.run(["ffmpeg", "-v", "error", "-f", "s16le", "-ar", str(RATE), "-ac", "1", "-i", "-", "-y", str(path)],
                   input=pcm, check=True)


@pytest.fixture(scope="module")
def film(tmp_path_factory):
    """A theatrical edition of 120 s that plays 80-86 s again at 100 s, as a film reuses a
    cue; the extended adds 20 s of its own after 40 s."""
    folder = tmp_path_factory.mktemp("film")
    theatrical = _music(120, 1)
    theatrical[100 * RATE:106 * RATE] = theatrical[80 * RATE:86 * RATE]
    scene = _music(20, 2)
    extended = np.concatenate([theatrical[:40 * RATE], scene, theatrical[40 * RATE:]])
    _write(folder / "theatrical.wav", theatrical)
    _write(folder / "extended.wav", extended)
    manifest = folder / "manifest.json"
    manifest.write_text(json.dumps([
        {"film": "Test", "imdb": "tt0", "label": "theatrical", "path": str(folder / "theatrical.wav")},
        {"film": "Test", "imdb": "tt0", "label": "extended", "path": str(folder / "extended.wav")}]))
    listen.build_reference(str(manifest), str(folder / "reference.npz"))
    return listen.Reference(str(folder / "reference.npz")), theatrical, extended


def _heard(samples, start, seconds, seed=0):
    """A stretch of the film at a lower level, over a little noise."""
    clip = samples[int(start * RATE):int((start + seconds) * RATE)].copy() * 0.3
    return clip + np.random.default_rng(seed).standard_normal(len(clip)).astype(np.float32) * 0.01


def test_shared_sound_gives_the_place_in_both_editions_and_no_edition(film):
    reference, theatrical, _ = film
    answer = listen.identify(reference, _heard(theatrical, 70.0, 4))
    assert answer["sure"] and answer["film"] == "Test" and answer["edition"] is None
    places = {p["edition"]: p["position"] for p in answer["places"]}
    assert places["theatrical"] == pytest.approx(70.0, abs=0.05)
    assert places["extended"] == pytest.approx(90.0, abs=0.05)


def test_sound_only_one_edition_has_names_it(film):
    reference, _, extended = film
    answer = listen.identify(reference, _heard(extended, 48.0, 4))
    assert answer["sure"] and answer["edition"] == "extended"
    assert answer["places"][0]["position"] == pytest.approx(48.0, abs=0.05)


def test_sound_too_short_for_the_map_is_still_named_when_the_other_edition_lacks_it(film):
    reference, _, extended = film
    answer = listen.identify(reference, _heard(extended, 41.0, 2))  # within no whole 2 s cell of the added scene
    assert answer["sure"] and answer["edition"] == "extended"
    assert [p["position"] for p in answer["places"]] == [pytest.approx(41.0, abs=0.05)]


def test_playing_on_through_a_splice_names_the_edition_without_the_insert(film):
    reference, theatrical, _ = film
    answer = listen.identify(reference, _heard(theatrical, 33.0, 14))
    assert answer["sure"] and answer["edition"] == "theatrical"
    assert answer["places"][0]["position"] == pytest.approx(33.0, abs=0.05)


def test_a_recording_that_runs_on_past_the_end_is_still_placed(film):
    reference, theatrical, _ = film
    heard = np.concatenate([_heard(theatrical, 114.0, 6), np.zeros(6 * RATE, np.float32)])
    answer = listen.identify(reference, heard)
    assert answer["sure"]
    places = {p["edition"]: p["position"] for p in answer["places"]}
    assert places["theatrical"] == pytest.approx(114.0, abs=0.05)


def test_sound_heard_in_two_places_is_not_placed(film):
    reference, theatrical, _ = film
    answer = listen.identify(reference, _heard(theatrical, 101.0, 4))
    assert not answer["sure"] and answer["reason"] == "the sound also matches elsewhere"


def test_sound_from_no_film_is_not_placed(film):
    reference, _, _ = film
    noise = _music(6, 99)
    assert not listen.identify(reference, noise)["sure"]


@pytest.fixture(scope="module")
def trimmed(tmp_path_factory):
    """Editions of 60 s where the extended lacks 0.1 s of the theatrical at 30 s: too
    little for the map of shared sound to show, as when a release trims a few frames."""
    folder = tmp_path_factory.mktemp("trimmed")
    theatrical = _music(60, 3)
    extended = np.concatenate([theatrical[:30 * RATE], theatrical[int(30.1 * RATE):]])
    _write(folder / "theatrical.wav", theatrical)
    _write(folder / "extended.wav", extended)
    manifest = folder / "manifest.json"
    manifest.write_text(json.dumps([
        {"film": "Test", "imdb": "tt0", "label": "theatrical", "path": str(folder / "theatrical.wav")},
        {"film": "Test", "imdb": "tt0", "label": "extended", "path": str(folder / "extended.wav")}]))
    listen.build_reference(str(manifest), str(folder / "reference.npz"))
    return listen.Reference(str(folder / "reference.npz")), theatrical, extended


@pytest.mark.parametrize("label", ["theatrical", "extended"])
def test_a_recording_spanning_a_trim_of_a_few_frames_names_the_edition_by_its_timing(trimmed, label):
    reference, theatrical, extended = trimmed
    samples = theatrical if label == "theatrical" else extended
    answer = listen.identify(reference, _heard(samples, 22.0, 16))
    assert answer["sure"] and answer["edition"] == label
    assert answer["places"][0]["position"] == pytest.approx(22.0, abs=0.05)


def test_sound_before_a_trim_names_no_edition(trimmed):
    reference, theatrical, _ = trimmed
    answer = listen.identify(reference, _heard(theatrical, 10.0, 16))
    assert answer["sure"] and answer["edition"] is None


@pytest.fixture(scope="module")
def trimmed_in_silence(tmp_path_factory):
    """Editions of 80 s with 16 s of silence from 30 s, inside which the extended lacks
    0.1 s: the sound either side of the trim lies further apart than one 20 s match."""
    folder = tmp_path_factory.mktemp("silence")
    theatrical = _music(80, 6)
    theatrical[30 * RATE:46 * RATE] = 0
    extended = np.concatenate([theatrical[:38 * RATE], theatrical[int(38.1 * RATE):]])
    _write(folder / "theatrical.wav", theatrical)
    _write(folder / "extended.wav", extended)
    manifest = folder / "manifest.json"
    manifest.write_text(json.dumps([
        {"film": "Test", "imdb": "tt0", "label": "theatrical", "path": str(folder / "theatrical.wav")},
        {"film": "Test", "imdb": "tt0", "label": "extended", "path": str(folder / "extended.wav")}]))
    listen.build_reference(str(manifest), str(folder / "reference.npz"))
    return listen.Reference(str(folder / "reference.npz")), theatrical, extended


@pytest.mark.parametrize("label", ["theatrical", "extended"])
def test_a_trim_whose_sides_lie_more_than_one_match_apart_is_named_from_what_was_heard_before(trimmed_in_silence, label):
    reference, theatrical, extended = trimmed_in_silence
    samples = theatrical if label == "theatrical" else extended
    answer = listen.identify(reference, _heard(samples, 24.0, 28))  # 6 s of sound, 16 s of silence, 6 s of sound
    assert answer["sure"] and answer["edition"] == label
