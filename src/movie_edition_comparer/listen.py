"""Say which film and edition is playing, and where, from what a microphone hears.

A reference holds every edition's peaks (see audio.py) and, for each edition,
which stretches of its sound the film's other edition shares. A recording is
placed only when its best match stands well clear of every other place, so a
reused cue or a passing likeness is reported as not sure yet rather than
guessed. The edition is named only when the recording covers sound that its
counterpart does not have: in shared scenes both editions are reported, with
the position in each, until playback reaches a stretch only one edition has.
"""

import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import numpy as np

from movie_edition_comparer import audio

SURE = 8.0            # sharpness a match needs; chance and lookalikes stay below 6
CLEAR = 3.0           # how far it must stand above any other place
UNIQUE_CELL = 2.0     # seconds per cell of the shared-sound map
PARTIAL = 0.8         # the counterpart must match less sharply than this share of the best for the edition to be named
ABSENT_SHARE = 0.3    # or this share, where the map cannot show the counterpart lacks the sound
PRESENT = 4.0         # a counterpart match below this could be chance (random places reach 4.2), so cannot be placed
SPLICE = 0.1          # seconds two shared cells must sit apart in the counterpart to be a splice
TOLERANCE = 4.0       # seconds shared runs may overlap in the counterpart and still be in order
HEARD_MAX = 20.0      # seconds of the latest sound a listener matches


@dataclass
class Edition:
    film: str          # e.g. "The Two Towers"
    imdb: str          # e.g. "tt0167261"
    label: str         # e.g. "theatrical"
    counterpart: int   # index of the film's other edition, or -1
    cells: np.ndarray  # per UNIQUE_CELL seconds: 1 shared, 0 unique to this edition, -1 unknown
    shift: np.ndarray  # per cell: seconds to add to reach the counterpart, where shared
    repeats: np.ndarray  # rows of (window start, edition, seconds to add) where this sound is heard too


class Reference:
    def __init__(self, path: str):
        data = np.load(path, allow_pickle=False)
        meta = json.loads(str(data["meta"]))
        self.editions = [Edition(m["film"], m["imdb"], m["label"], m["counterpart"], data[f"cells{i}"],
                                 data[f"shift{i}"], data[f"repeats{i}"]) for i, m in enumerate(meta)]
        self.matcher = audio.Matcher([(data[f"frames{i}"], data[f"bins{i}"]) for i in range(len(meta))])

    def shifts(self, edition: int, start: float, length: float) -> list[float]:
        """Seconds to add to reach the counterpart, for each shared cell the span touches,
        widened by a cell either side because cell edges only roughly mark a splice."""
        e = self.editions[edition]
        first = max(int(start // UNIQUE_CELL) - 1, 0)
        last = min(int((start + length) // UNIQUE_CELL) + 2, len(e.cells))
        return [float(e.shift[c]) for c in range(first, last) if e.cells[c] == 1] if e.counterpart >= 0 else []

    def counterpart_seconds(self, edition: int, start: float, length: float = 0.0) -> float | None:
        """Where the span starts in the counterpart, by the shift most of it shares."""
        found = self.shifts(edition, start, length)
        if not found:
            return None
        values, counts = np.unique(np.round(found, 1), return_counts=True)
        common = values[np.argmax(counts)]
        return start + float(np.median([f for f in found if abs(f - common) <= 0.05]))

    def elsewhere(self, edition: int, start: float, length: float) -> list[tuple[int, float]]:
        """Other places, as (edition, seconds to add), that have sound from this span."""
        r = self.editions[edition].repeats
        near = r[(r[:, 0] >= start - MAP_WINDOW) & (r[:, 0] <= start + length)]
        return sorted({(int(e), round(float(d), 1)) for _, e, d in near})

    def span_is_unique(self, edition: int, start: float, length: float) -> bool:
        """Whether the counterpart cannot have played this span without a break: the span
        covers a whole cell of sound the counterpart lacks, or a splice, where shared
        cells sit at different places in the counterpart. A cell at a splice may carry
        the shift of the sound beside it, so a splice needs two whole cells either side."""
        e = self.editions[edition]
        first = max(int(np.ceil(start / UNIQUE_CELL)), 0)
        last = min(int((start + length) // UNIQUE_CELL), len(e.cells))  # cells [first, last) lie wholly inside
        cells, shifts = e.cells[first:last], e.shift[first:last]
        if np.any(cells == 0):
            return True
        runs = []  # [shift, cells] for each run of shared cells at one shift
        for cell, shift in zip(cells, shifts):
            if cell == 1 and runs and abs(shift - runs[-1][0]) <= SPLICE:
                runs[-1][1] += 1
            elif cell == 1:
                runs.append([shift, 1])
        solid = [shift for shift, count in runs if count >= 2]
        return len(solid) > 1 and max(solid) - min(solid) > SPLICE


def identify(reference: Reference, samples: np.ndarray) -> dict:
    """Place a recording. The answer says what is certain and nothing more."""
    heard = len(samples) / audio.SAMPLE_RATE
    matches = reference.matcher.search(samples)
    answer: dict = {"heard_seconds": round(heard, 2), "sure": False}
    if not matches or matches[0].sharpness < SURE:
        answer["reason"] = "no confident match yet"
        return answer
    best = matches[0]
    film = reference.editions[best.edition]

    def same_place(m: audio.Match) -> bool:
        """Whether a match is the best one's sound, in its own edition or where the
        counterpart shares it, judged from either side of the shared-sound map."""
        if m.edition == best.edition:
            return abs(m.frame - best.frame) <= 4
        if m.edition != film.counterpart:
            return False
        return any(abs(m.seconds - best.seconds - shift) <= 0.25 for shift in reference.shifts(best.edition, best.seconds, heard)) \
            or any(abs(best.seconds - m.seconds - shift) <= 0.25 for shift in reference.shifts(m.edition, m.seconds, heard))

    # every other place known to have this sound is checked, not only those the search found
    known = [(e, int(round((best.seconds + d) / audio.FRAME_SECONDS)))
             for e, d in reference.elsewhere(best.edition, best.seconds, heard)]
    candidates = matches[1:] + (reference.matcher.confirm(samples, known) if known else [])
    rival = max((m for m in candidates if not same_place(m)), key=lambda m: m.sharpness, default=None)
    if rival and rival.sharpness > best.sharpness - CLEAR:
        answer["reason"] = "the sound also matches elsewhere"
        answer["rival"] = _place(reference, rival)
        return answer
    answer.update(sure=True, film=film.film, imdb=film.imdb, sharpness=round(best.sharpness, 1))

    # the film's editions, each at its own best match for this sound
    found = {best.edition: best}
    if film.counterpart >= 0:
        twin = next((m for m in matches if m.edition == film.counterpart and same_place(m)), None)
        if twin:
            found[film.counterpart] = twin
    for edition, match in sorted(found.items(), key=lambda item: -item[1].sharpness):
        twin = reference.editions[edition].counterpart
        if twin < 0:
            answer["edition"] = reference.editions[edition].label
            answer["places"] = [_place(reference, match)]
            return answer
        # A counterpart that only has part of the span matches it less sharply, in
        # proportion; one that matches nearly as well has all of it, whatever the map
        # says. It is checked wherever either side of the map puts this sound in it,
        # not only where the search happened to look; where the map has no place for
        # it, at every place the search found in it. Where the map shows the
        # counterpart lacks the span, a modest drop proves it; elsewhere (passages too
        # quiet to map, or spans shorter than a cell) the counterpart must clearly not
        # play it.
        mapped = [(twin, int(round((match.seconds + shift) / audio.FRAME_SECONDS)))
                  for shift in sorted({round(s, 1) for s in reference.shifts(edition, match.seconds, heard)})]
        here = ([found[twin]] if twin in found else []) + (reference.matcher.confirm(samples, mapped) if mapped else [])
        anywhere = here or [m for m in matches if m.edition == twin]
        other = max([m.sharpness for m in anywhere], default=0.0)
        share = PARTIAL if reference.span_is_unique(edition, match.seconds, heard) else ABSENT_SHARE
        if other < share * match.sharpness:
            answer["edition"] = reference.editions[edition].label
            answer["places"] = [_place(reference, match)]
            return answer
        if other < PRESENT:  # too faint to rule out, too faint to place
            return {"heard_seconds": answer["heard_seconds"], "sure": False,
                    "reason": "the other edition may have this sound, but too faintly to place it"}
        if here:  # the edition stays open: give the counterpart's place that matches best
            found[twin] = max(here, key=lambda m: m.sharpness)
    answer["edition"] = None
    answer["places"] = [_place(reference, m) for m in found.values()]
    if len(found) == 1:
        there = reference.counterpart_seconds(best.edition, best.seconds, heard)
        if there is not None:
            answer["places"].append({"film": film.film, "edition": reference.editions[film.counterpart].label,
                                     "position": round(there, 2)})
    return answer


MAP_WINDOW = 4.0      # seconds of an edition matched against the others at a time
SCAN_SHORTLIST = 8    # places per edition the map's searches confirm
SCAN_PEAKS = 300      # strongest peaks of each clean window the map's searches slide
REPEAT = 6.0          # sharpness at which clean sound counts as also being somewhere else
SHARED = 10.0         # clean sound the counterpart shares scores 20 to 60
ABSENT = 6.0          # and sound it lacks stays below this
DISTINCT = 15.0       # a window must match itself this well before its absence elsewhere counts


def in_order(cells: np.ndarray, shift: np.ndarray, counterpart: int):
    """Keep as shared only the runs of shared cells that follow each other in both editions.

    An extended edition is its theatrical edition with scenes added, so the sound they
    share runs forward in both together. A run that breaks that order is a cue the
    counterpart reuses somewhere else, such as music from an early scene played again
    in the extended edition's credits: it is the same sound at another place, not this
    place, and becomes a repeat. The runs kept are the longest chain, by cells, that
    never steps back by more than TOLERANCE seconds in either edition."""
    runs = []  # [first cell, last cell + 1, shift]
    for cell in range(len(cells)):
        if cells[cell] == 1 and runs and runs[-1][1] == cell and abs(shift[cell] - runs[-1][2]) <= SPLICE:
            runs[-1][1] = cell + 1
        elif cells[cell] == 1:
            runs.append([cell, cell + 1, float(shift[cell])])
    best, previous = [0] * len(runs), [-1] * len(runs)
    for j, (first, last, s) in enumerate(runs):
        best[j] = last - first
        for i in range(j):
            if runs[i][1] * UNIQUE_CELL + runs[i][2] <= first * UNIQUE_CELL + s + TOLERANCE and best[i] + last - first > best[j]:
                best[j], previous[j] = best[i] + last - first, i
    keep = set()
    j = int(np.argmax(best)) if runs else -1
    while j >= 0:
        keep.add(j)
        j = previous[j]
    cells, reused = cells.copy(), []
    for j, (first, last, s) in enumerate(runs):
        if j not in keep:
            cells[first:last] = -1
            reused += [(cell * UNIQUE_CELL, counterpart, s) for cell in range(first, last)]
    return cells, shift, reused


def scan_edition(matcher: audio.Matcher, samples: np.ndarray, edition: int, counterpart: int):
    """Match each MAP_WINDOW of an edition against every edition, and return

    cells and shift: each UNIQUE_CELL seconds labelled as shared with its counterpart
    (1, with the seconds to add to reach it), unique to this edition (0), or unknown
    (-1), such as quiet passages too bare to tell; and
    repeats: rows of (window start, edition, seconds to add) for every other place
    that has this sound too, such as a cue reused in the end credits."""
    step = UNIQUE_CELL
    width = int(MAP_WINDOW * audio.SAMPLE_RATE)
    starts = np.arange(0, len(samples) / audio.SAMPLE_RATE - MAP_WINDOW + 1e-9, step)
    windows, elsewhere = [], []  # (label, shift) per window; (start, edition, shift)
    for index, start in enumerate(starts):
        clip = samples[int(start * audio.SAMPLE_RATE):][:width]
        own = matcher.confirm(clip, [(edition, int(round(start / audio.FRAME_SECONDS)))])[0]
        # every other window searches all editions for repeats; windows overlap, so
        # any repeat of twice MAP_WINDOW or more is caught whole
        everywhere = index % 2 == 0 or counterpart < 0
        found = matcher.search(clip, editions=None if everywhere else [counterpart],
                               shortlist=SCAN_SHORTLIST, cap=SCAN_PEAKS)
        other = next((m for m in found if m.edition == counterpart), None)
        if other and other.sharpness >= SHARED:
            windows.append((1, other.seconds - start))
        elif own.sharpness >= DISTINCT and (other is None or other.sharpness < ABSENT):
            windows.append((0, 0.0))
        else:
            windows.append((-1, 0.0))
        elsewhere += [(start, m.edition, m.seconds - start) for m in found
                      if m.sharpness >= REPEAT and not (m.edition == edition and abs(m.seconds - start) <= 1.0)]
    cells = np.full(int(np.ceil(len(samples) / audio.SAMPLE_RATE / step)), -1, np.int8)
    shift = np.zeros(len(cells), np.float32)
    per_window = int(round(MAP_WINDOW / step))
    for cell in range(len(cells)):
        covering = [windows[w] for w in range(cell - per_window + 1, cell + 1) if 0 <= w < len(windows)]
        shifts = [s for label, s in covering if label == 1]
        if shifts and max(shifts) - min(shifts) <= SPLICE:
            cells[cell] = 1
            shift[cell] = float(np.median(shifts))
        elif shifts:
            cells[cell] = -1  # straddles a splice
        elif covering and all(label == 0 for label, _ in covering):
            cells[cell] = 0
    cells, shift, reused = in_order(cells, shift, counterpart)
    # the counterpart's own copy of shared sound is no repeat
    repeats = reused
    for start, other, delta in elsewhere:
        near = shift[max(int(start // step) - 2, 0):int(start // step) + per_window + 2]
        near_cells = cells[max(int(start // step) - 2, 0):int(start // step) + per_window + 2]
        if other == counterpart and np.any((near_cells == 1) & (np.abs(near - delta) <= 0.5)):
            continue
        repeats.append((start, other, delta))
    return cells, shift, np.array(repeats, np.float32).reshape(-1, 3)


def build_reference(manifest_path: str, out_path: str, log=sys.stderr):
    """Fingerprint every edition in a manifest, and map the sound each pair shares and
    the sound heard in more than one place.

    The manifest is a JSON list of {"film", "imdb", "label", "path", "stream"}; two
    entries with the same imdb are a film's two editions."""
    manifest = json.load(open(manifest_path))
    for i, entry in enumerate(manifest):
        twins = [j for j, other in enumerate(manifest) if j != i and other["imdb"] == entry["imdb"]]
        entry["counterpart"] = twins[0] if twins else -1
    arrays = {}

    def fingerprint(entry):
        started = time.time()
        sound = audio.decode(entry["path"], entry.get("stream"))
        frames, bins = audio.film_peaks(sound)
        print(f"{entry['film']} {entry['label']}: {len(sound) / audio.SAMPLE_RATE / 60:.0f} min, "
              f"{len(frames)} peaks in {time.time() - started:.0f}s", file=log, flush=True)
        return sound, frames, bins

    with ThreadPoolExecutor(len(manifest)) as pool:  # ffmpeg decodes the editions side by side
        results = list(pool.map(fingerprint, manifest))
    sounds = [sound for sound, _, _ in results]
    for i, (_, frames, bins) in enumerate(results):
        arrays[f"frames{i}"], arrays[f"bins{i}"] = frames, bins
    matcher = audio.Matcher([(arrays[f"frames{i}"], arrays[f"bins{i}"]) for i in range(len(manifest))])
    for i, entry in enumerate(manifest):
        started = time.time()
        cells, shift, repeats = scan_edition(matcher, sounds[i], i, entry["counterpart"])
        arrays[f"cells{i}"], arrays[f"shift{i}"], arrays[f"repeats{i}"] = cells, shift, repeats
        print(f"{entry['film']} {entry['label']}: {np.mean(cells == 1):.0%} shared, {np.mean(cells == 0):.0%} unique, "
              f"{np.mean(cells == -1):.0%} unknown, {len(repeats)} windows heard elsewhere too, "
              f"in {time.time() - started:.0f}s", file=log, flush=True)
    meta = [{k: e[k] for k in ("film", "imdb", "label", "counterpart")} for e in manifest]
    np.savez(out_path, meta=json.dumps(meta), **arrays)


def _place(reference: Reference, match: audio.Match) -> dict:
    e = reference.editions[match.edition]
    return {"film": e.film, "edition": e.label, "position": round(match.seconds, 2),
            "sharpness": round(match.sharpness, 1)}


def microphone(device: str, input_format: str):
    """Stream mono samples from a capture device through ffmpeg, a quarter second at a time."""
    command = ["ffmpeg", "-v", "error", "-nostdin", "-f", input_format, "-i", device,
               "-ac", "1", "-ar", str(audio.SAMPLE_RATE), "-f", "s16le", "-"]
    process = subprocess.Popen(command, stdout=subprocess.PIPE)
    chunk = audio.SAMPLE_RATE // 4 * 2
    try:
        while data := process.stdout.read(chunk):
            yield np.frombuffer(data, np.int16).astype(np.float32) / 32768
    finally:
        process.kill()


def listen(reference: Reference, chunks, every: float = 1.0, minimum: float = 2.0, recent: float = 4.0,
           out=sys.stdout):
    """Match what was heard every `every` seconds and print each answer as a JSON line.

    Up to HEARD_MAX seconds are matched at once, so evidence builds while the film
    plays and a splice between editions can be seen. The latest `recent` seconds
    are also matched alone: when they are sure of a place the longer stretch does
    not agree with, playback has jumped, and the older sound is dropped. Positions
    are given at the end of what was heard, so they track the film as it plays."""
    buffer = np.zeros(0, np.float32)
    due = minimum
    short = int(recent * audio.SAMPLE_RATE)
    last, known = None, None  # last sure answer, and the edition it established
    for chunk in chunks:
        buffer = np.concatenate([buffer, chunk])[-int(HEARD_MAX * audio.SAMPLE_RATE):]
        due -= len(chunk) / audio.SAMPLE_RATE
        if last:
            for place in last["places"]:
                place["position"] += len(chunk) / audio.SAMPLE_RATE
        if due > 0 or len(buffer) < minimum * audio.SAMPLE_RATE:
            continue
        due = every
        started = time.perf_counter()
        answer = _at_end(identify(reference, buffer), len(buffer))
        if len(buffer) > 1.5 * short:
            latest = _at_end(identify(reference, buffer[-short:]), short)
            if latest["sure"] and not _agree(answer, latest):
                buffer = buffer[-short:]
                answer = latest
        if answer["sure"]:
            if not (last and _agree(answer, last)):
                known = None  # playback jumped, or this is the first sure answer
            if answer["edition"]:
                known = answer["edition"]
            elif known:
                # the splice or edition-only scene that settled it has scrolled out of what is matched
                answer["edition"] = known
                answer["places"] = [p for p in answer["places"] if p["edition"] == known]
            last = json.loads(json.dumps(answer))
        answer["seconds_to_answer"] = round(time.perf_counter() - started, 3)
        print(json.dumps(answer), file=out, flush=True)


def _at_end(answer: dict, samples: int) -> dict:
    """Move an answer's positions from the start of what was heard to its end."""
    for place in answer.get("places", []):
        place["position"] = round(place["position"] + samples / audio.SAMPLE_RATE, 2)
    return answer


def _agree(a: dict, b: dict) -> bool:
    """Whether two answers, positioned at the same moment, put the film in the same place."""
    return a["sure"] and a["film"] == b["film"] and any(
        p["edition"] == q["edition"] and abs(p["position"] - q["position"]) <= 0.25
        for p in a["places"] for q in b["places"])


def configure_reference_parser(parser):
    parser.add_argument("manifest", help="JSON list of {film, imdb, label, path, stream} per edition")
    parser.add_argument("out", help="Reference file to write (.npz)")


def run_reference(args):
    build_reference(args.manifest, args.out)


def configure_identify_parser(parser):
    parser.add_argument("--reference", required=True, help="Reference file from audio-reference")
    parser.add_argument("recording", help="Any file ffmpeg can read, such as a phone recording")
    parser.add_argument("--start", type=float, help="Seconds into the recording to start at")
    parser.add_argument("--duration", type=float, help="Seconds of the recording to use")


def run_identify(args):
    reference = Reference(args.reference)
    samples = audio.decode(args.recording, start=args.start, duration=args.duration)
    started = time.perf_counter()
    answer = identify(reference, samples)
    answer["seconds_to_answer"] = round(time.perf_counter() - started, 3)
    print(json.dumps(answer, indent=2))


def configure_listen_parser(parser):
    parser.add_argument("--reference", required=True, help="Reference file from audio-reference")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--device", default="default",
                        help="Capture device for ffmpeg, such as default (pulse), :0 (avfoundation)")
    source.add_argument("--file", help="Play a recording through the listener in real time instead")
    parser.add_argument("--format", default="pulse", help="ffmpeg capture format: pulse, alsa, avfoundation, dshow")
    parser.add_argument("--every", type=float, default=1.0, help="Seconds between answers")


def _replay(path):
    samples = audio.decode(path)
    step = audio.SAMPLE_RATE // 4
    for start in range(0, len(samples), step):
        time.sleep(0.25)
        yield samples[start:start + step]


def run_listen(args):
    reference = Reference(args.reference)
    chunks = _replay(args.file) if args.file else microphone(args.device, args.format)
    listen(reference, chunks, every=args.every)
