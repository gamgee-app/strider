"""Where two editions of a film differ by their sound, from the reference
`strider audio-reference` builds for the listener (see docs/audio.md).

The reference maps each edition's sound in 2-second cells, as shared with the
other edition (with the seconds to add to reach it there), heard only in this
edition, or too quiet to judge; and it keeps every place where the other
edition's offset jumps and then holds, found to the sample by cross-correlating
the two waveforms. Those give three kinds of difference:

    added      the offset jumps forward: edition_b has sound edition_a lacks
    removed    the offset jumps back: edition_a has sound edition_b lacks
    remixed    sound only one edition has, where the offset does not jump: the
               same stretch of film carries other sound

Jumps whose stretches overlap are one difference, added or removed by how much
longer edition_b runs over it, or replaced where it runs no longer.

A jump is placed only to within the stretch where the waveforms stop lining up,
a second or two on each side of the real cut, so each difference is given as
the stretch of each edition from where they part to where they meet again. How
much longer edition_b runs over it is exact.
"""

import json
from dataclasses import dataclass

import numpy as np

CELL = 2.0        # seconds per cell of the reference's map
SHARED, OWN = 1, 0
NEAR = 5.0        # sound only one edition has this close to a jump belongs to it
SPLICE = 0.1      # shared cells this far apart in shift are a splice the jumps missed


@dataclass(frozen=True)
class SoundDifference:
    """A place where the editions' sound differs, in seconds on each edition's clock."""
    kind: str
    a_start: float
    a_end: float
    b_start: float
    b_end: float

    @property
    def gain(self) -> float:
        """How many seconds longer edition_b runs over it than edition_a."""
        return (self.b_end - self.b_start) - (self.a_end - self.a_start)


def _editions(data, film: str, a_label: str, b_label: str) -> tuple[int, int]:
    meta = json.loads(str(data["meta"]))
    index = {(m["film"], m["label"]): i for i, m in enumerate(meta)}
    for label in (a_label, b_label):
        if (film, label) not in index:
            known = ", ".join(f"{m['film']} {m['label']}" for m in meta)
            raise ValueError(f"the sound reference has no {film} {label}; it has {known}")
    a, b = index[(film, a_label)], index[(film, b_label)]
    if meta[a]["counterpart"] != b:
        raise ValueError(f"{a_label} and {b_label} are not mapped against each other in the sound reference")
    return a, b


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """[first, last + 1) of each run of True."""
    edges = np.flatnonzero(np.diff(np.r_[0, mask.astype(np.int8), 0]))
    return list(zip(edges[::2], edges[1::2]))


def _shift_near(cells, shift, at: float) -> float | None:
    """Seconds to add to reach the other edition, by the nearest shared cell."""
    shared = np.flatnonzero(cells == SHARED)
    if not len(shared):
        return None
    return float(shift[shared[np.argmin(np.abs(shared - at / CELL))]])


def sound_differences(reference_path: str, film: str, a_label: str, b_label: str,
                      least: float = 0.0) -> list[SoundDifference]:
    """Every place the two editions' sound differs, in order of edition_a.

    Jumps that change edition_b's length by less than `least` seconds are left
    out: the reference keeps jumps down to a few milliseconds, well under a frame."""
    data = np.load(reference_path, allow_pickle=False)
    a, b = _editions(data, film, a_label, b_label)
    a_cells, a_shift, jumps = data[f"cells{a}"], data[f"shift{a}"], data[f"jumps{a}"]
    b_cells, b_shift = data[f"cells{b}"], data[f"shift{b}"]

    # [kind, a_start, a_end, b_start, b_end]
    found = [["added" if after > before else "removed", float(end), float(start),
              float(end + before), float(start + after)]
             for end, start, before, after, _ in jumps if abs(after - before) >= max(least, 1e-9)]

    # splices in the map where the jumps found none, as where the waveforms
    # correlate too weakly to follow
    runs = []  # (first cell, last cell + 1, shift) of each run of shared cells at one shift
    for first, last in _runs(a_cells == SHARED):
        cuts = np.flatnonzero(np.abs(np.diff(a_shift[first:last])) > SPLICE) + first + 1
        runs += [(f, l, float(np.median(a_shift[f:l]))) for f, l in zip([first, *cuts], [*cuts, last])]
    for (_, last, before), (first, _, after) in zip(runs, runs[1:]):
        if abs(after - before) > SPLICE and abs(after - before) >= least:
            end, start = last * CELL, first * CELL
            if not any(f[1] - NEAR < start and f[2] + NEAR > end for f in found):
                found.append(["added" if after > before else "removed", end, start, end + before, start + after])

    # sound only one edition has: part of a jump beside it, or else remixed
    own = [(first * CELL, last * CELL, side) for side, cells in (("a", a_cells), ("b", b_cells))
           for first, last in _runs(cells == OWN)]
    for start, end, side in sorted(own):
        at = (1, 2) if side == "a" else (3, 4)
        beside = [f for f in found if f[at[0]] - NEAR < end and f[at[1]] + NEAR > start]
        if beside:
            # widened on both sides alike, as the sound either side of the jump is shared,
            # so that how much longer edition_b runs stays the jump
            f = min(beside, key=lambda f: abs(f[at[0]] - start))
            earlier, later = max(f[at[0]] - start, 0.0), max(end - f[at[1]], 0.0)
            f[1:] = [f[1] - earlier, f[2] + later, f[3] - earlier, f[4] + later]
            continue
        cells, shift = (a_cells, a_shift) if side == "a" else (b_cells, b_shift)
        offset = _shift_near(cells, shift, (start + end) / 2)
        if offset is None:
            continue
        there = (start + offset, end + offset)
        found.append(["remixed", *((start, end) + there if side == "a" else there + (start, end))])

    # a widened difference may now overlap another; join them
    found.sort(key=lambda f: f[1])
    joined = []
    for f in found:
        last = joined[-1] if joined else None
        if last and f[1] <= last[2] and f[3] <= last[4]:
            last[0] = "remixed" if last[0] == f[0] == "remixed" else "jump"
            last[2], last[4] = max(last[2], f[2]), max(last[4], f[4])
        else:
            joined.append(f)
    return [SoundDifference(_kind(kind, *times), *(round(float(t), 3) for t in times)) for kind, *times in joined]


def _kind(kind: str, a_start: float, a_end: float, b_start: float, b_end: float) -> str:
    """A difference joined from several takes its kind from how much longer edition_b runs."""
    if kind != "jump":
        return kind
    gain = (b_end - b_start) - (a_end - a_start)
    return "added" if gain > 0 else "removed" if gain < 0 else "replaced"


# Picture rows that say the footage differs, rather than how the same footage looks.
DIFFERING = ("added", "removed", "replaced", "retimed", "moved")
# How far apart in seconds a picture difference and a sound difference may be, on
# both editions, and still be one place; the sound's own ends are only that close.
SAME_PLACE = 1.0
# How far, in seconds of edition_a, the sound of an edit may be cut from its picture
# and still be the same edit, when both change the length alike: the score often runs
# on over an added shot and takes up the added time at the end of a musical phrase.
SAME_EDIT = 30.0


def rows_of(heard: list[SoundDifference], fps: float) -> list:
    """The sound's differences as report rows, by the frames they span."""
    from movie_edition_comparer.compare_hashes import Frames, Row

    def frames(start, end):
        first = round(start * fps)
        return Frames(first, max(round(end * fps) - first, 0))
    return [Row(d.kind, frames(d.a_start, d.a_end), frames(d.b_start, d.b_end), seen_by="sound") for d in heard]


def _places(rows: list, fps: float) -> list[list[int]]:
    """The picture's differing rows, as places: rows a second apart or less on
    both editions are one place, as are rows beside footage that moved."""
    places = []
    for i in sorted((i for i, row in enumerate(rows) if row.kind in DIFFERING), key=lambda i: rows[i].a.start):
        row, last = rows[i], (rows[places[-1][-1]] if places else None)
        if (last and row.a.start - last.a.end <= SAME_PLACE * fps
                and ("moved" in (row.kind, last.kind) or abs(row.b.start - last.b.end) <= SAME_PLACE * fps)):
            places[-1].append(i)
        else:
            places.append([i])
    return places


def combined(rows: list, heard: list[SoundDifference], fps: float) -> list:
    """The picture's rows and the sound's, as one report.

    A sound difference is the same place as a picture difference when they are
    near each other on both editions (a moved stretch need only be near on one,
    as the sound differs at either end of it), or when they change how much
    longer edition_b runs by the same amount, to the frame, within SAME_EDIT
    seconds. The picture's rows then stand for both, since they place the
    difference to the frame, and say both found it. Every other row says which
    found it."""
    from dataclasses import replace

    def near(start, end, frames):
        return start - SAME_PLACE <= frames.end / fps and frames.start / fps - SAME_PLACE <= end

    places = _places(rows, fps)
    both, alone = set(), []
    for d in heard:
        found = [place for place in places if any(
            near(d.a_start, d.a_end, rows[i].a) and near(d.b_start, d.b_end, rows[i].b)
            or rows[i].kind == "moved" and (near(d.a_start, d.a_end, rows[i].a) or near(d.b_start, d.b_end, rows[i].b))
            for i in place)]
        if not found and abs(d.gain) * fps >= 1:
            def apart(place):  # seconds of edition_a between the place and the sound difference
                start = min(rows[i].a.start for i in place) / fps
                end = max(rows[i].a.end for i in place) / fps
                return max(start - d.a_end, d.a_start - end, 0.0)
            alike = [place for place in places
                     if abs(sum(rows[i].b.count - rows[i].a.count for i in place if rows[i].kind != "moved")
                            - d.gain * fps) <= 1 and apart(place) <= SAME_EDIT]
            found = [min(alike, key=apart)] if alike else []
        both.update(i for place in found for i in place)
        if not found:
            alone.append(d)
    return ([replace(row, seen_by="both" if i in both else "picture") for i, row in enumerate(rows)]
            + rows_of(alone, fps))
