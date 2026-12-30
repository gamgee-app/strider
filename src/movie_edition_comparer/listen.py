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
EVIDENT = 5.0         # sharpness the stretch that proves an edition must reach on its own
PRESENT = 5.0         # a counterpart match below this could be chance (random places reach 4.2) or placed loosely, so is not placed
PART = 3.0            # seconds heard on each side of a jump, at least, to see whether the sound jumps there
JUMP_USE = 0.04       # jumps smaller than this are left to chance; one film frame is 0.042
JUMP_TOLERANCE = 0.03 # how far a measured jump may stray from what an edition predicts
SEEN = 0.5            # share of a jump the clean sound must show from a side before that side is read
BIG_JUMP = 0.25       # a jump this big needs checking from one side only
ALONE = 15.0          # sharpness, on both sides of a smaller jump, at which one side's reading settles it
SPLICE = 0.1          # seconds two shared cells must sit apart in the counterpart to be a splice
TOLERANCE = 4.0       # seconds shared runs may overlap in the counterpart and still be in order
HEARD_MAX = 20.0      # seconds of the latest sound a listener matches
HISTORY = 60.0        # seconds of the latest sound kept to check timing jumps, which can be wider than HEARD_MAX
RECENT = (4.0, 6.0, 10.0)  # seconds of the latest sound also placed alone, shortest first, when the edition is open


@dataclass
class Edition:
    film: str          # e.g. "The Two Towers"
    imdb: str          # e.g. "tt0167261"
    label: str         # e.g. "theatrical"
    counterpart: int   # index of the film's other edition, or -1
    cells: np.ndarray  # per UNIQUE_CELL seconds: 1 shared, 0 unique to this edition, -1 unknown
    shift: np.ndarray  # per cell: seconds to add to reach the counterpart, where shared
    repeats: np.ndarray  # rows of (window start, edition, seconds to add) where this sound is heard too
    jumps: np.ndarray    # rows of (start, end, shift before, shift after, seen): where the counterpart's offset
                         # jumps, and the share of the jump the clean sound shows from this side


class Reference:
    def __init__(self, path: str):
        data = np.load(path, allow_pickle=False)
        meta = json.loads(str(data["meta"]))
        self.editions = [Edition(m["film"], m["imdb"], m["label"], m["counterpart"], data[f"cells{i}"],
                                 data[f"shift{i}"], data[f"repeats{i}"],
                                 data[f"jumps{i}"] if f"jumps{i}" in data else np.zeros((0, 5), np.float32))
                         for i, m in enumerate(meta)]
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

    def jump_shift(self, edition: int, at: float, default: float) -> float:
        """Seconds to add to reach the counterpart at a moment, by the timing jumps: the
        shift after the last jump that starts by then, or default before the first."""
        j = self.editions[edition].jumps
        passed = j[j[:, 0] <= at]
        return float(passed[np.argmax(passed[:, 0]), 3]) if len(passed) else default

    def elsewhere(self, edition: int, start: float, length: float) -> list[tuple[int, float]]:
        """Other places, as (edition, seconds to add), that have sound from this span."""
        r = self.editions[edition].repeats
        near = r[(r[:, 0] >= start - MAP_WINDOW) & (r[:, 0] <= start + length)]
        return sorted({(int(e), round(float(d), 1)) for _, e, d in near})

    def evidence(self, edition: int, start: float, length: float) -> list[tuple[float, float]]:
        """Stretches of the span, as (start, seconds) in this edition, that the
        counterpart cannot have played without a break: the longest run of whole
        cells of sound the counterpart lacks, or else the two runs of shared cells
        either side of a splice, where they sit at different places in the
        counterpart. A cell at a splice may carry the shift of the sound beside it,
        so each run needs two whole cells. Empty when the span has neither."""
        e = self.editions[edition]
        first = max(int(np.ceil(start / UNIQUE_CELL)), 0)
        last = min(int((start + length) // UNIQUE_CELL), len(e.cells))  # cells [first, last) lie wholly inside
        own = []  # [first cell, cells] for each run of cells only this edition has
        runs = []  # [shift, first cell, last cell] for each run of shared cells at one shift
        for c in range(first, last):
            if e.cells[c] == 0:
                if own and own[-1][0] + own[-1][1] == c:
                    own[-1][1] += 1
                else:
                    own.append([c, 1])
            elif e.cells[c] == 1:
                if runs and abs(e.shift[c] - runs[-1][0]) <= SPLICE:
                    runs[-1][2] = c
                else:
                    runs.append([e.shift[c], c, c])
        if own:
            c, n = max(own, key=lambda run: run[1])
            return [(c * UNIQUE_CELL, n * UNIQUE_CELL)]
        solid = [run for run in runs if run[2] - run[1] >= 1]
        for before, after in zip(solid, solid[1:]):
            if abs(after[0] - before[0]) > SPLICE:
                return [(run[1] * UNIQUE_CELL, (run[2] - run[1] + 1) * UNIQUE_CELL) for run in (before, after)]
        return []


    def timing(self, samples: np.ndarray, edition: int, start: float) -> tuple[str, float, bool] | None:
        """Whether the sound heard either side of a jump between the editions runs on
        without a break in this edition ("here") or jumps as the counterpart's does
        ("twin"), with the counterpart's shift where the recording starts. Every
        difference between the editions that changes the timing, even by one film
        frame, shows here once a recording spans it. Also whether every jump that
        decided it settles it from this side alone: BIG_JUMP or more, or heard
        either side at a sharpness of ALONE or more. None
        when no jump is spanned, the sound is too faint or unclear, or two jumps
        disagree. Jumps the clean sound barely shows from this side (seen under
        SEEN) are not read."""
        e, rate = self.editions[edition], audio.SAMPLE_RATE
        end = start + len(samples) / rate
        verdicts = []  # (verdict, counterpart's shift where the recording starts, settles alone), first jump first
        for before_end, after_start, shift_before, shift_after, seen in e.jumps:
            jump = shift_after - shift_before
            if abs(jump) < JUMP_USE or seen < SEEN or before_end - start < PART or end - after_start < PART:
                continue
            first = max(start, before_end - 2 * PART)
            last = min(end, after_start + 2 * PART)
            before, before_sharpness = self.matcher.locate(
                samples[int((first - start) * rate):int((before_end - start) * rate)], edition, [first])
            # where the sound after the jump sits in this edition if this edition is playing, and if the counterpart is
            after = samples[int((after_start - start) * rate):int((last - start) * rate)]
            on, jumped = after_start, after_start - jump
            found, after_sharpness = self.matcher.locate(after, edition, [on, jumped])
            if min(before_sharpness, after_sharpness) < EVIDENT:
                continue
            measured = (found - after_start) - (before - first)
            tolerance = min(0.35 * abs(jump), JUMP_TOLERANCE)
            if not (abs(measured) <= tolerance or abs(measured + jump) <= tolerance):
                continue
            verdict = "here" if abs(measured) <= tolerance else "twin"
            # Where the counterpart adds sound at a big jump, its version never appears in
            # this edition, so the guesses above cannot see it. Sound that runs on here
            # only proves this edition if it does not match the counterpart running on.
            if verdict == "here" and abs(jump) >= BIG_JUMP and e.counterpart >= 0:
                running_on = int(round((after_start + shift_before) / audio.FRAME_SECONDS))
                if self.matcher.confirm(after, [(e.counterpart, running_on)])[0].sharpness >= PARTIAL * after_sharpness:
                    continue
            # A smaller jump is settled from one side only when the sound either side
            # matches far more sharply than noise allows; in stress tests, noisy recordings
            # that read part of a jump as unbroken matched below 10.
            alone = abs(jump) >= BIG_JUMP or min(before_sharpness, after_sharpness) >= ALONE
            verdicts.append((verdict, float(shift_before), alone))
        if len({v for v, _, _ in verdicts}) != 1:
            return None
        return verdicts[0][0], verdicts[0][1], all(a for _, _, a in verdicts)

    def proven_by_timing(self, samples: np.ndarray, edition: int, start: float) -> tuple[str, float] | None:
        """The timing verdict for a recording placed at start in edition, checked from
        both editions' side: "here" with the counterpart's shift, or "twin". At some
        small jumps only part of the sound moves, and in a room a recording can read
        as unbroken from either side, so both sides must agree. The counterpart's side
        is read wherever the jumps and the map put the recording in it, and any two
        readings that disagree leave it unproven. A jump of BIG_JUMP or more moves all
        the sound by many frames, and is seen from one side only when the other
        edition adds sound there, so one side settles it; so does a smaller jump
        heard either side at a sharpness of ALONE or more, as in clean sound, where
        one side can show the whole jump and the other almost none of it."""
        mine = self.timing(samples, edition, start)
        twin = self.editions[edition].counterpart
        length = len(samples) / audio.SAMPLE_RATE
        places = {self.counterpart_seconds(edition, start, length), start + self.jump_shift(edition, start, np.nan)}
        if mine:
            places.add(start + mine[1])
        readings = [self.timing(samples, twin, there) for there in places if there is not None and not np.isnan(there)]
        theirs = [t for t in readings if t]
        if len({t[0] for t in theirs}) > 1:
            return None
        theirs = theirs[0] if theirs else None
        if mine and theirs:
            return (mine[0], mine[1]) if mine[0] != theirs[0] else None
        if mine and mine[2]:
            return mine[0], mine[1]
        if theirs and theirs[2]:
            return ("here" if theirs[0] == "twin" else "twin"), -theirs[1]
        return None

def identify(reference: Reference, samples: np.ndarray) -> dict:
    """Place a recording. The answer says what is certain and nothing more. Only the
    latest HEARD_MAX seconds are matched; all of it is used to check timing jumps,
    whose either side can lie further apart than that. When that places the film but
    not the edition, the latest RECENT seconds are also placed on their own: just after
    an edition's own sound starts, most of a long recording is still sound both editions
    share, and the other edition goes on matching it strongly. A recent stretch that
    names the edition at the same place settles it."""
    answer = _identify(reference, samples)
    if not answer["sure"] or answer["edition"] is not None:
        return answer
    heard = answer["heard_seconds"]
    for seconds in RECENT:
        if seconds >= heard:
            break
        recent = _identify(reference, samples[-int(seconds * audio.SAMPLE_RATE):])
        if not recent["sure"] or recent["edition"] is None or recent["film"] != answer["film"]:
            continue
        # positions are where each matched stretch begins
        same = [p for p in answer["places"] if p["edition"] == recent["edition"] and any(
            abs(p["position"] + heard - seconds - q["position"]) <= 0.25 for q in recent["places"])]
        if same:
            answer.update(edition=recent["edition"], places=same)
            return answer
    return answer


def _identify(reference: Reference, samples: np.ndarray) -> dict:
    history = samples
    samples = samples[-int(HEARD_MAX * audio.SAMPLE_RATE):]
    earlier = (len(history) - len(samples)) / audio.SAMPLE_RATE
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
        proof = reference.proven_by_timing(history, edition, match.seconds - earlier)
        if proof and proof[0] == "here":
            answer["edition"] = reference.editions[edition].label
            answer["places"] = [_place(reference, match)]
            return answer
        if proof:  # the sound jumps where the counterpart's does: the counterpart is playing
            # the map places what was matched; the jumps alone miss offsets that change between them
            there = reference.counterpart_seconds(edition, match.seconds, heard)
            if there is None:
                there = match.seconds + reference.jump_shift(edition, match.seconds, proof[1])
            answer["edition"] = reference.editions[twin].label
            answer["places"] = [{"film": film.film, "edition": answer["edition"], "position": round(there, 2)}]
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
        evidence = reference.evidence(edition, match.seconds, heard)
        # A whole recording can match an edition more sharply than the one playing when
        # the other's version of a stretch is sparser, and the map's edges are rough, so
        # each stretch that tells them apart must itself be heard in this edition. Sound
        # the map says only this edition has must also match more sharply here than at
        # any place the map gives for its surroundings in the counterpart; each side of
        # a splice is in the counterpart too, and what it proves is that they are heard
        # one after the other.
        shifts = sorted({round(s, 1) for s in reference.shifts(edition, match.seconds, heard)})
        heard_there = True
        for at, seconds in evidence:
            part = samples[max(int((at - match.seconds) * audio.SAMPLE_RATE), 0):
                           int((at - match.seconds + seconds) * audio.SAMPLE_RATE)]
            only_here = reference.editions[edition].cells[int(at // UNIQUE_CELL)] == 0
            places = [(edition, at)] + ([(twin, at + shift) for shift in shifts] if only_here else [])
            own, *there = reference.matcher.confirm(part, [(e, int(round(x / audio.FRAME_SECONDS))) for e, x in places])
            heard_there &= own.sharpness >= EVIDENT and all(m.sharpness < PARTIAL * own.sharpness for m in there)
        if other < (PARTIAL if evidence else ABSENT_SHARE) * match.sharpness and heard_there:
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


JUMP_WINDOW = 1.0     # seconds of sound cross-correlated at a time to find the editions' exact offset
JUMP_STEP = 0.5       # seconds between those windows
JUMP_SEARCH = 0.4     # seconds either side of the map's shift searched
JUMP_STEADY = 4.0     # an offset must hold this long on each side of a jump
JUMP_SAME = 0.006     # offsets this close are the same
JUMP_AGREE = 0.012    # clean sound must show a jump this closely through the matcher to keep it


def _offsets(sound, twin_sound, cells, shift):
    """The counterpart's exact offset, every JUMP_STEP: (start, seconds to add,
    correlation) from cross-correlating JUMP_WINDOW of waveform around the map's shift."""
    from scipy import signal
    rate, width = audio.SAMPLE_RATE, int(JUMP_WINDOW * audio.SAMPLE_RATE)
    reach, shared = int(JUMP_SEARCH * rate), np.flatnonzero(cells == 1)
    rows = []
    for at in range(0, len(sound) - width, int(JUMP_STEP * rate)):
        if not len(shared):
            break
        cell = at / rate / UNIQUE_CELL
        nearest = shared[np.argmin(np.abs(shared - cell))]
        base = at + int(round(shift[nearest] * rate))
        if abs(nearest - cell) > 3 or base - reach < 0 or base + width + reach > len(twin_sound):
            continue
        a = sound[at:at + width].astype(np.float64)
        a -= a.mean()
        if np.sqrt(np.mean(a * a)) < 1e-3:
            continue
        b = twin_sound[base - reach:base + width + reach].astype(np.float64)
        b -= b.mean()
        energy = np.concatenate([[0], np.cumsum(b * b)])
        score = signal.fftconvolve(b, a[::-1], "valid") / (np.sqrt((energy[width:] - energy[:-width]) * np.sum(a * a)) + 1e-12)
        best = int(np.argmax(score))
        rows.append((at / rate, (base - reach + best - at) / rate, score[best]))
    return np.array(rows).reshape(-1, 3)


def _seen(matcher, own, other, edition, row):
    """The share of a jump that the timing check reads from this edition's side on clean
    sound: the reading for this edition's sound minus the reading for the counterpart's
    sound played on unbroken from before the jump, over the jump. Near 1 where all the
    sound moves; at some one-frame jumps the peaks barely move, and noise can then
    read either way. 1 for a jump of BIG_JUMP or more: the sound after it is checked
    against places many frames apart, and the counterpart's unbroken sound is often
    another scene, which gives no reading."""
    end, start, before, after = row
    rate, jump = audio.SAMPLE_RATE, after - before
    if abs(jump) >= BIG_JUMP:
        return 1.0
    first, last = end - 2 * PART, start + 2 * PART

    def reading(sound, offset):
        a, b = int((first + offset) * rate), int((last + offset) * rate)
        if a < 0 or b > len(sound):
            return None
        clip = sound[a:b]
        at, _ = matcher.locate(clip[:int(2 * PART * rate)], edition, [first])
        found, _ = matcher.locate(clip[int((start - first) * rate):], edition, [start, start - jump])
        return (found - start) - (at - first)

    here, twin = reading(own, 0.0), reading(other, before)
    return 0.0 if here is None or twin is None else abs(here - twin) / abs(jump)


def find_jumps(matcher: audio.Matcher, sound, twin_sound, edition: int, twin: int, cells, shift):
    """Every place the counterpart's offset jumps and then holds, as rows of (end of the
    sound before, start of the sound after, shift before, shift after, seen) for this
    edition and for the counterpart. The offset is found to the sample by cross-correlation,
    smoothed so that a jump must hold JUMP_STEADY seconds on each side, and each jump is
    kept only if the matcher sees it too in the clean sound."""
    from scipy.ndimage import median_filter
    offsets = _offsets(sound, twin_sound, cells, shift)
    offsets = offsets[offsets[:, 2] > 0.5]
    if len(offsets) < 9:
        return np.zeros((0, 5), np.float32), np.zeros((0, 5), np.float32)
    smooth = median_filter(offsets[:, 1], size=9, mode="nearest")
    runs = []  # [first start, last start, offsets]
    for (at, raw, _), level in zip(offsets, smooth):
        if runs and abs(level - np.median(runs[-1][2])) <= JUMP_SAME and at - runs[-1][1] <= 8.0:
            runs[-1][1] = at
            runs[-1][2].append(raw)
        else:
            runs.append([at, at, [raw]])
    runs = [(a, b, float(np.median(v))) for a, b, v in runs if b - a >= JUMP_STEADY]
    here, there, rate = [], [], audio.SAMPLE_RATE
    for (_, last, before), (first, _, after) in zip(runs, runs[1:]):
        if abs(after - before) <= JUMP_SAME:
            continue
        # windows straddling the jump may have joined either run
        end, start = last - JUMP_STEP, first + JUMP_WINDOW + JUMP_STEP
        if end - PART < 0 or start + PART > len(sound) / rate:
            continue
        a, b = sound[int((end - PART) * rate):int(end * rate)], sound[int(start * rate):int((start + PART) * rate)]
        at_a, _ = matcher.locate(a, twin, [end - PART + before])
        at_b, _ = matcher.locate(b, twin, [start + before, start + after])
        if abs((at_b - start) - (at_a - end + PART) - (after - before)) > JUMP_AGREE:
            continue
        mirror = (end + before, start + after, -before, -after)
        row = (end, start, before, after)
        here.append(row + (_seen(matcher, sound, twin_sound, edition, row),))
        there.append(mirror + (_seen(matcher, twin_sound, sound, twin, mirror),))
    return np.array(here, np.float32).reshape(-1, 5), np.array(sorted(there), np.float32).reshape(-1, 5)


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
    for i, entry in enumerate(manifest):
        twin = entry["counterpart"]
        if twin < 0:
            arrays[f"jumps{i}"] = np.zeros((0, 5), np.float32)
        elif i < twin:
            arrays[f"jumps{i}"], arrays[f"jumps{twin}"] = find_jumps(
                matcher, sounds[i], sounds[twin], i, twin, arrays[f"cells{i}"], arrays[f"shift{i}"])
            print(f"{entry['film']}: {len(arrays[f'jumps{i}'])} timing jumps between the editions", file=log, flush=True)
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
    plays and a splice between editions can be seen; up to HISTORY seconds are kept
    to check timing jumps whose two sides lie further apart. The latest `recent` seconds
    are also matched alone: when they are sure of a place the longer stretch does
    not agree with, playback has jumped, and the older sound is dropped. Positions
    are given at the end of what was heard, so they track the film as it plays."""
    buffer = np.zeros(0, np.float32)
    due = minimum
    short = int(recent * audio.SAMPLE_RATE)
    last, known = None, None  # last sure answer, and the edition it established
    for chunk in chunks:
        buffer = np.concatenate([buffer, chunk])[-int(HISTORY * audio.SAMPLE_RATE):]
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
