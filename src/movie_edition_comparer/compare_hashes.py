"""Compare two editions of a film, frame by frame.

Each frame was hashed twice. hash_md5 says what its pixels are, and is equal
only between frames that are the same frame. hash_block_mean_0 says what it
looks like, and is equal -- or very nearly -- between two renderings of one
picture. Two editions are separate transfers, so footage they share is
ordinarily the same picture carried by different pixels; both hashes are
needed to tell that apart from footage one edition does not have.

Frames that repeat carry nothing on their own, so the unit that gets matched
is a run of them: black between scenes, a fade, a held frame, a static shot.
"""

import argparse
import bisect
import datetime
import itertools
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass, field
from datetime import timedelta

import numpy as np
from tabulate import tabulate

from movie_edition_comparer.algorithms import PICTURE_HASHES
from movie_edition_comparer.video import Source, cut_differences

# Picture hashes this many bits apart or fewer are the same picture.
perceptual_match_threshold = 5


@dataclass(frozen=True)
class Frame:
    """One frame: what its pixels are, and what it looks like."""
    index: int
    data_hash: str
    picture_hash: str


@dataclass
class Run:
    """Frames one after another that are the same frame."""
    start: int
    count: int
    data_hash: str
    picture_hash: str
    # The picture hash as a number, so that how far two pictures are apart
    # is one exclusive-or and a count of the bits left standing.
    picture_bits: int = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        self.picture_bits = int(self.picture_hash, 16)

    @property
    def end(self) -> int:
        return self.start + self.count


@dataclass(frozen=True)
class Frames:
    """A stretch of frames on one side: how many, and where they start."""
    start: int
    count: int

    @property
    def end(self) -> int:
        return self.start + self.count

    def __str__(self) -> str:
        if self.count == 0:
            return f"nothing at {self.start}"
        return f"{self.count} frame{'s' if self.count != 1 else ''} at {self.start}"


@dataclass(frozen=True)
class Difference:
    """A place where the two editions hold different footage, and how.

    added       edition_b has footage edition_a does not
    removed     edition_a has footage edition_b does not
    replaced    each has footage there, and it is not the same footage
    reencoded   the same footage at the same place for the same length,
                looking alike, carried by other frames
    regraded    the same footage at the same place, its look changed by more
                than encoding changes it: brighter, darker, another colour
    retimed     the same footage, held for a different length

    A link between the two editions says where footage is, not that it
    looks the same: how it looks is told apart by reencoded and regraded.
    """
    a: Frames
    b: Frames
    kind: str
    # How far apart the two sides are to look at, as stretches of (frames,
    # bits): the picture hashes of a re-encoding or a retiming, and of a
    # replacement whose sides are the same length, frame against frame.
    # Empty where one side has nothing, or the sides cannot be laid side by
    # side. Kept so that a report can draw the line between "the same
    # picture" and "another picture" for itself.
    bits: tuple[tuple[int, int], ...] = ()
    # How many grey levels apart the two sides look once the grade the whole
    # film takes from one edition to the other is allowed for, where the
    # block averages are known: how far a stretch was regraded.
    regrade: float | None = None

    def __str__(self) -> str:
        return f"{self.kind:<10} edition_a: {str(self.a):<22} edition_b: {self.b}"

    @property
    def bits_apart(self) -> int | None:
        """The most any frame is from its counterpart, or None if unknown."""
        return max((apart for _, apart in self.bits), default=None)


@dataclass(frozen=True)
class Move:
    """Footage in both editions, in a different place in each.

    Says more than a difference at each of the two places would: it is the
    same footage relocated, not two unrelated stretches that disagree.
    """
    count: int
    a_start: int
    b_start: int

    def __str__(self) -> str:
        plural = "s" if self.count != 1 else ""
        return (f"{self.count} frame{plural} at {self.a_start} in edition_a "
                f"appear at {self.b_start} in edition_b")


def read_frames(db_path: str, edition: str, picture_hash: str = "block_mean_0") -> list[Frame]:
    """An edition's frames, each with its pixel hash and the picture hash named."""
    if picture_hash not in PICTURE_HASHES:
        raise ValueError(f"{picture_hash!r} is not a picture hash; the hashes are {', '.join(PICTURE_HASHES)}")
    with closing(sqlite3.connect(db_path)) as connection:
        cursor = connection.cursor()
        cursor.execute(f"""
            SELECT
                frame_index,
                hash_md5,
                hash_{picture_hash}
            FROM
                frame_hashes
            WHERE
                edition = ?
            ORDER BY
                frame_index
        """, (edition,))
        frames = [Frame(*row) for row in cursor.fetchall()]
    if any(frame.picture_hash is None for frame in frames):
        raise ValueError(f"{edition} was not hashed with {picture_hash}")
    return frames


def runs_of(frames: list[Frame]) -> list[Run]:
    """Frames gathered into runs of the same frame repeated."""
    runs: list[Run] = []
    for frame in frames:
        if runs and runs[-1].data_hash == frame.data_hash and runs[-1].end == frame.index:
            runs[-1].count += 1
        else:
            runs.append(Run(frame.index, 1, frame.data_hash, frame.picture_hash))
    return runs


def bits_apart(a: Run, b: Run) -> int:
    return (a.picture_bits ^ b.picture_bits).bit_count()


def same_frame(a: Run, b: Run) -> bool:
    """The same frame: the very same pixels."""
    return a.data_hash == b.data_hash


def same_picture(a: Run, b: Run) -> bool:
    """The same picture, however its pixels were arrived at."""
    return bits_apart(a, b) <= perceptual_match_threshold


class Alignment:
    """Which run of edition_a is which run of edition_b."""

    def __init__(self, a_runs: list[Run], b_runs: list[Run]):
        self.a_runs = a_runs
        self.b_runs = b_runs
        self.a_to_b: dict[int, int] = {}
        self.b_to_a: dict[int, int] = {}
        self.masks = _piece_masks(a_runs + b_runs)

    def link(self, a_index: int, b_index: int) -> None:
        self.a_to_b[a_index] = b_index
        self.b_to_a[b_index] = a_index

    def unlink(self, a_index: int) -> None:
        del self.b_to_a[self.a_to_b.pop(a_index)]

    def a_free(self) -> list[int]:
        return [i for i in range(len(self.a_runs)) if i not in self.a_to_b]

    def b_free(self) -> list[int]:
        return [j for j in range(len(self.b_runs)) if j not in self.b_to_a]

    def pairs(self) -> list[tuple[int, int]]:
        return sorted(self.a_to_b.items())


def _only_once(indexes: list[int], key_of) -> dict[str, int]:
    """The keys carried by exactly one of these runs, and which run that is."""
    seen: dict[str, int | None] = {}
    for index in indexes:
        key = key_of(index)
        seen[key] = index if key not in seen else None
    return {key: index for key, index in seen.items() if index is not None}


def _link_unique(alignment: Alignment, key_of) -> None:
    """Link runs that carry a key no other unlinked run on either side carries.

    Heckel's anchoring step: a run that is one of a kind in both editions can
    only be itself, so it can be linked without looking at anything around it.
    """
    a_once = _only_once(alignment.a_free(), lambda i: key_of(alignment.a_runs[i]))
    b_once = _only_once(alignment.b_free(), lambda j: key_of(alignment.b_runs[j]))
    for key, a_index in a_once.items():
        if key in b_once:
            alignment.link(a_index, b_index=b_once[key])


def _piece_masks(runs: list[Run]) -> list[int]:
    """The bits of the picture hash that vary across the film, cut into more
    pieces than a match is allowed to differ by bits.

    Two hashes close enough to be one picture have a piece in common, since
    there are more pieces than bits they may differ by. Looking only at runs
    sharing a piece finds every match without reading every pair.

    Only the bits that vary are cut up. The rows above and below a
    letterboxed picture hash the same on every frame, so a piece holding
    them is shared by every frame and finds nothing; and two hashes a few
    bits apart are as few apart on the bits that vary, so leaving the rest
    out loses no match.
    """
    if not runs:
        return [0] * (perceptual_match_threshold + 1)
    hash_bits = len(runs[0].picture_hash) * 4
    hashes = np.frombuffer(b"".join(bytes.fromhex(run.picture_hash) for run in runs),
                           dtype=np.uint8).reshape(len(runs), hash_bits // 8)
    set_in = np.unpackbits(hashes, axis=1).sum(axis=0)
    # unpackbits gives the first byte's high bit first; as a number, that is the top bit.
    varying = sorted(hash_bits - 1 - place for place, count in enumerate(set_in)
               if 0.02 * len(runs) < count < 0.98 * len(runs))
    count = perceptual_match_threshold + 1
    size = -(-len(varying) // count)
    return [sum(1 << bit for bit in varying[piece * size:(piece + 1) * size])
            for piece in range(count)]


def _pieces(run: Run, masks: list[int]) -> list[str]:
    return [f"{piece}:{run.picture_bits & mask:x}" for piece, mask in enumerate(masks)]


def _lookalikes(run: Run, others: list[Run], sharing: dict[str, list[int]],
                masks: list[int], at_most: int) -> list[int]:
    """Which of the others look like this run, up to as many as matter.

    Only runs sharing a piece of the hash are looked at, and looking stops
    once at_most have been found, since past that the answer is the same:
    too many.
    """
    found: list[int] = []
    for piece in _pieces(run, masks):
        for index in sharing.get(piece, ()):
            if index not in found and same_picture(run, others[index]):
                found.append(index)
                if len(found) == at_most:
                    return found
    return found


def _sharing(indexes: list[int], runs: list[Run], masks: list[int]) -> dict[str, list[int]]:
    """Which of these runs carry each piece of hash."""
    sharing = defaultdict(list)
    for index in indexes:
        for piece in _pieces(runs[index], masks):
            sharing[piece].append(index)
    return sharing


def _link_alike(alignment: Alignment) -> None:
    """Link runs that look like one run on the other side and no other.

    What is left once equal hashes have been used up: two renderings of one
    picture that are a bit apart to look at as well. A run that looks like
    two is not placed by looks, so once two are found there is no need to
    go on finding them -- which matters, since a dark frame looks like
    every other dark frame.
    """
    a_free, b_free = alignment.a_free(), alignment.b_free()
    b_sharing = _sharing(b_free, alignment.b_runs, alignment.masks)

    only = {}
    for a_index in a_free:
        alike = _lookalikes(alignment.a_runs[a_index], alignment.b_runs, b_sharing,
                            alignment.masks, at_most=2)
        if len(alike) == 1:
            only[a_index] = alike[0]

    a_sharing = _sharing(a_free, alignment.a_runs, alignment.masks)
    for a_index, b_index in only.items():
        if _lookalikes(alignment.b_runs[b_index], alignment.a_runs, a_sharing,
                       alignment.masks, at_most=2) == [a_index]:
            alignment.link(a_index, b_index)


def _extend_links(alignment: Alignment, matches) -> None:
    """Carry each link out to its neighbours while they still agree.

    Heckel's second step. A run that repeats is one of a kind nowhere, so it
    can only be placed by what it sits between.
    """
    for a_index, b_index in alignment.pairs():
        for step in (1, -1):
            i, j = a_index + step, b_index + step
            while (0 <= i < len(alignment.a_runs) and 0 <= j < len(alignment.b_runs)
                   and i not in alignment.a_to_b and j not in alignment.b_to_a
                   and matches(alignment.a_runs[i], alignment.b_runs[j])):
                alignment.link(i, j)
                i, j = i + step, j + step


def _link_between(alignment: Alignment, moved: set[int]) -> None:
    """Pair what is left between one anchor and the next, first with first.

    A frame that looks like more than one run on the other side is not
    placed by looks. It is placed by where it sits: among the runs standing
    between the same two frames that stayed put, taken in order, it is the
    first that looks like it and stands after whatever was paired last --
    since nothing else can tell two black frames apart. What is placed by
    where it sits cannot then be said to have moved, so this comes after
    the moves are known and cannot make any.
    """
    anchors = [(i, j) for i, j in alignment.pairs() if i not in moved]
    fences = [(-1, -1)] + anchors + [(len(alignment.a_runs), len(alignment.b_runs))]
    for (a_left, b_left), (a_right, b_right) in zip(fences, fences[1:]):
        b_between = [j for j in range(b_left + 1, b_right) if j not in alignment.b_to_a]
        if not b_between:
            continue
        b_sharing = _sharing(b_between, alignment.b_runs, alignment.masks)
        after = b_left
        for i in range(a_left + 1, a_right):
            if i in alignment.a_to_b:
                continue
            j = _first_lookalike_after(alignment.a_runs[i], alignment.b_runs, b_sharing,
                                       alignment.masks, after)
            if j is not None:
                alignment.link(i, j)
                after = j


def _first_lookalike_after(run: Run, others: list[Run], sharing: dict[str, list[int]],
                           masks: list[int], after: int) -> int | None:
    """The first of the others past a place that looks like this run."""
    first = None
    for piece in _pieces(run, masks):
        indexes = sharing.get(piece, ())
        for index in indexes[bisect.bisect_right(indexes, after):]:
            if first is not None and index >= first:
                break
            if same_picture(run, others[index]):
                first = index
                break
    return first


def align(a_runs: list[Run], b_runs: list[Run]) -> Alignment:
    """Pair up the runs the two editions share.

    The same frame is the strongest thing a run can be, so those are matched
    first and a run of them is never given away to a mere rendering of the
    same picture.
    """
    alignment = Alignment(a_runs, b_runs)

    _link_unique(alignment, lambda run: run.data_hash)
    _extend_links(alignment, same_frame)

    _link_unique(alignment, lambda run: run.picture_hash)
    _extend_links(alignment, same_picture)

    _link_alike(alignment)
    _extend_links(alignment, same_picture)

    return alignment


def _rising_lengths(values: list[int]) -> list[int]:
    """For each place, the longest rising run of values ending there."""
    lengths: list[int] = []
    tails: list[int] = []
    for value in values:
        place = bisect.bisect_left(tails, value)
        if place == len(tails):
            tails.append(value)
        else:
            tails[place] = value
        lengths.append(place + 1)
    return lengths


def _moved_runs(alignment: Alignment) -> set[int]:
    """Which runs of edition_a turn up somewhere else in edition_b.

    The footage that stays put is the links that rise together, and a link
    only counts as staying if every longest rising run of links holds it.
    Where two pieces of footage have swapped there is no saying which of them
    is the one that stayed, so both have moved.
    """
    pairs = alignment.pairs()
    if not pairs:
        return set()

    b_indexes = [j for _, j in pairs]
    rising = _rising_lengths(b_indexes)
    falling = list(reversed(_rising_lengths([-j for j in reversed(b_indexes)])))
    longest = max(up + down - 1 for up, down in zip(rising, falling))

    could_stay = [up + down - 1 == longest for up, down in zip(rising, falling)]
    contested = Counter(rising[k] for k in range(len(pairs)) if could_stay[k])
    staying = [k for k in range(len(pairs)) if could_stay[k] and contested[rising[k]] == 1]

    # Footage sitting at the same frame in both editions has not gone anywhere.
    # The links that stay rise together, so each of these joins them wherever
    # it does not cross the ones either side of it.
    for which, (a_index, b_index) in enumerate(pairs):
        if alignment.a_runs[a_index].start != alignment.b_runs[b_index].start:
            continue
        place = bisect.bisect_left(staying, which)
        if place < len(staying) and staying[place] == which:
            continue
        before = pairs[staying[place - 1]][1] if place else -1
        after = pairs[staying[place]][1] if place < len(staying) else float("inf")
        if before < b_index < after:
            staying.insert(place, which)

    return {pairs[k][0] for k in set(range(len(pairs))) - set(staying)}


def _crossed_by_noise(alignment: Alignment, moved: set[int]) -> list[int]:
    """Links that cross only because frames that all look alike were paired
    by which looked most alike.

    Two transfers of a static shot give frames that differ by a bit or two
    from each other in every direction, so the closest match to a frame is
    as likely to be its neighbour's counterpart as its own, and the links
    cross. Nothing moved: the footage is there in order on both sides. Such
    a link -- a single frame each side, alike but not the same frame,
    looking like the frame beside its partner, and landing a few frames from
    where the links around it say it belongs -- is undone, so that the pass
    that pairs what is left in order can put it where it belongs. Footage
    that really moved lands far from where its neighbours' links point, and
    is left alone.
    """
    a_runs, b_runs = alignment.a_runs, alignment.b_runs
    noise = []
    for i in moved:
        j = alignment.a_to_b[i]
        a, b = a_runs[i], b_runs[j]
        if a.count != 1 or b.count != 1 or same_frame(a, b):
            continue
        near = any(abs(alignment.a_to_b[k] - j) <= 8
                   for k in range(max(0, i - 4), min(len(a_runs), i + 5))
                   if k in alignment.a_to_b and k not in moved)
        alike_beside = (any(same_picture(a, b_runs[k]) for k in (j - 1, j + 1) if 0 <= k < len(b_runs))
                        or any(same_picture(a_runs[k], b) for k in (i - 1, i + 1) if 0 <= k < len(a_runs)))
        if near and alike_beside:
            noise.append(i)
    return noise


def _moves(alignment: Alignment, moved: set[int]) -> list[Difference | Move]:
    """Footage that moved, with runs that travelled together reported as one.

    Footage that does not last as long once it gets there has moved only as
    far as both editions hold it. The frames one edition has over and above
    that are a difference standing beside the move, since a move says one
    length and there are two.
    """
    moves: list[Move] = []
    retimed: list[Difference] = []
    previous = None
    for a_index in sorted(moved):
        b_index = alignment.a_to_b[a_index]
        a_run, b_run = alignment.a_runs[a_index], alignment.b_runs[b_index]
        travelled = min(a_run.count, b_run.count)
        alike = a_run.count == b_run.count

        if alike and previous == (a_index - 1, b_index - 1):
            moves[-1] = Move(moves[-1].count + travelled,
                             moves[-1].a_start, moves[-1].b_start)
        else:
            moves.append(Move(travelled, a_run.start, b_run.start))

        if a_run.count > travelled:
            retimed.append(Difference(
                Frames(a_run.start + travelled, a_run.count - travelled),
                Frames(b_run.end, 0), "removed"))
        elif b_run.count > travelled:
            retimed.append(Difference(
                Frames(a_run.end, 0),
                Frames(b_run.start + travelled, b_run.count - travelled), "added"))

        previous = (a_index, b_index) if alike else None
    return moves + retimed


@dataclass(frozen=True)
class _Block:
    """Runs with nothing on the other side to answer for them."""
    run: int
    frames: Frames


def _unmatched_blocks(runs: list[Run], linked: dict[int, int],
                      lower: int, upper: int) -> list[_Block]:
    """Footage between two anchors that the other edition does not have.

    Runs that touch are one piece of footage, so they are reported together
    rather than one difference each.
    """
    blocks: list[_Block] = []
    previous = None
    for index in range(lower, upper):
        if index in linked:
            continue
        if previous == index - 1:
            blocks[-1] = _Block(blocks[-1].run,
                                Frames(blocks[-1].frames.start,
                                       blocks[-1].frames.count + runs[index].count))
        else:
            blocks.append(_Block(index, Frames(runs[index].start, runs[index].count)))
        previous = index
    return blocks


def _would_sit_at(runs: list[Run], linked: dict[int, int],
                  other: list[Run], before: int) -> int:
    """Where footage the other edition does not have would have sat.

    Just after whatever the nearest footage before it turned into, or at the
    very start if there is nothing before it that both editions hold.
    """
    for index in range(before - 1, -1, -1):
        if index in linked:
            return other[linked[index]].end
    return 0


def _difference_of(a: Run, b: Run, apart=None) -> Difference | None:
    """What to report of two runs that hold the same picture.

    Nothing, if they are the same frame for the same length of time. The
    picture being the same is not enough: a re-encoding is footage the two
    editions do not hold identically, and so is footage held longer.
    """
    if same_frame(a, b) and a.count == b.count:
        return None
    return Difference(Frames(a.start, a.count), Frames(b.start, b.count),
                      "reencoded" if a.count == b.count else "retimed",
                      ((a.count, (apart or bits_apart)(a, b)),))


def _at(item: Difference | Move) -> int:
    return item.a_start if isinstance(item, Move) else item.a.start


def compare_runs(a_runs: list[Run], b_runs: list[Run],
                 averages: tuple | None = None, grey: tuple | None = None) -> list[Difference | Move]:
    """Everything to report between two editions, in the order it comes.

    Given the two editions' block averages, every link the hashes made is
    checked by them before anything is reported. Given their grey block
    averages, footage that is in the same place but looks different is told
    from footage that looks the same.
    """
    alignment = align(a_runs, b_runs)
    moved = _moved_runs(alignment)
    for a_index in _crossed_by_noise(alignment, moved):
        alignment.unlink(a_index)
    moved = _moved_runs(alignment)
    _link_between(alignment, moved)
    _extend_links(alignment, same_picture)
    if averages is not None:
        check_by_averages(alignment, *averages, *(grey or (None, None)))
        moved = _moved_runs(alignment)
    regrade = _regrades(alignment, *grey) if grey is not None else None
    return differences_of(alignment, moved, regrade=regrade)


def differences_of(alignment: Alignment, moved: set[int], apart=None,
                   regrade: dict[int, float] | None = None) -> list[Difference | Move]:
    """The differences and moves an alignment of the two editions makes.

    apart says how far apart two runs are to look at, for the report; by
    default, the bits their picture hashes are apart. regrade says, for a
    linked run of edition_a, how many grey levels apart it and its partner
    look once the film's grade is allowed for; a re-encoding further apart
    than REGRADED is reported as regraded.
    """
    apart = apart or bits_apart
    a_runs, b_runs = alignment.a_runs, alignment.b_runs
    anchors = [(i, j) for i, j in alignment.pairs() if i not in moved]
    fences = [(-1, -1)] + anchors + [(len(a_runs), len(b_runs))]

    found: list[Difference | Move] = []
    stretch: list[Difference] = []  # re-encodings that make the last thing found, if nothing has come since
    for left, right in zip(fences, fences[1:]):
        between = _between(alignment, left, right, apart)
        if between and len(stretch) > 1:
            found[-1] = _joined(stretch)
        found += between
        if between:
            stretch = []
        if right[0] < len(a_runs):
            difference = _difference_of(a_runs[right[0]], b_runs[right[1]], apart)
            if difference and regrade is not None and right[0] in regrade:
                grade = regrade[right[0]]
                kind = "regraded" if difference.kind == "reencoded" and grade > REGRADED else difference.kind
                difference = Difference(difference.a, difference.b, kind, difference.bits, grade)
            if difference and stretch and _touching(stretch[-1], difference):
                stretch.append(difference)
                continue
            if len(stretch) > 1:
                found[-1] = _joined(stretch)
            if difference:
                found.append(difference)
            stretch = [difference] if difference and difference.kind in JOINED else []
    if len(stretch) > 1:
        found[-1] = _joined(stretch)
    found += _moves(alignment, moved)
    return sorted(found, key=_at)


def check_by_averages(alignment, a_averages, b_averages, same: float | None = None,
                      a_flat=None, b_flat=None, a_grey=None, b_grey=None) -> None:
    """Check every link by the two editions' block averages, which tell a
    frame from its neighbour where a picture hash cannot, and pair what is
    left by them.

    A link to a frame that is not its partner's picture is undone, and so is
    one between two flat frames that are not the same frame, since one black
    frame looks like any other. Links that cross the rest only because still
    frames look alike are undone. Then each stretch between two links that
    stay in place is paired as a whole: of every way of pairing its runs that
    keeps their order, the one whose pairs are most alike in all, so that
    where a difference starts and ends is settled by every frame either side
    of it. Last, every link is carried out to its neighbours while they are
    the same picture, which takes footage that moved beyond the frames that
    placed it, and a fade to the shot it fades from or into. What is still
    unpaired on both sides is looked for elsewhere, as footage that moved.

    The block averages of a run are those of its first frame, since its
    frames are the same frame. same is how near is the same picture, in
    whatever the averages are given as; by default, SAME_PICTURE grey
    levels. Given which frames of each edition are flat, two flat frames are
    the same picture to carry a link on through, as averages that say nothing
    of a picture's structure cannot tell them apart. Given the grey block
    averages as well, links whose pictures do not look alike once the film's
    grade is allowed for are undone, as _unlink_looks_apart says.
    """
    from movie_edition_comparer.averages import SAME_PICTURE
    same = SAME_PICTURE if same is None else same

    a_runs, b_runs = alignment.a_runs, alignment.b_runs
    a_starts, b_starts = [run.start for run in a_runs], [run.start for run in b_runs]
    far = _Far(a_averages[a_starts], b_averages[b_starts],
               None if a_flat is None else a_flat[a_starts], None if b_flat is None else b_flat[b_starts])

    for i, j in alignment.pairs():
        if far.a_flat[i] and far.b_flat[j]:
            alignment.unlink(i)
        elif not same_frame(a_runs[i], b_runs[j]) and far(i, j) > same:
            alignment.unlink(i)

    moved = _moved_runs(alignment)
    for i in _crossed_alike(alignment, moved, far, same):
        alignment.unlink(i)

    # Only a link placed beyond doubt fences a stretch in: the same frame, or
    # a picture clearly nearer its partner than the frames either side. In a
    # still shot every frame is about as near as the next, so a link there
    # says little, and the stretch is paired as a whole instead.
    pairs = [(i, j) for i, j in alignment.pairs() if not same_frame(a_runs[i], b_runs[j])]
    if pairs:
        i, j = np.array(pairs).T
        beside = np.minimum.reduce([far.many(i, j - 1), far.many(i, j + 1), far.many(i - 1, j), far.many(i + 1, j)])
        for k in np.flatnonzero(~(far.many(i, j) < CLOSER_THAN_BESIDE * beside)):
            alignment.unlink(int(i[k]))

    # Footage that moved is set aside while each stretch is paired in order,
    # and kept only if neither of its runs is paired there: a shot used twice
    # in one edition is placed where the order puts it.
    moved = {i: alignment.a_to_b[i] for i in _moved_runs(alignment)}
    for i in moved:
        alignment.unlink(i)
    _pair_stretches(alignment, far, same)
    for i, j in moved.items():
        if i not in alignment.a_to_b and j not in alignment.b_to_a:
            alignment.link(i, j)
    _link_moved(alignment, far, same)
    _grow(alignment, far, same)
    if a_grey is not None:
        _unlink_looks_apart(alignment, np.asarray(a_grey, np.float32)[a_starts],
                            np.asarray(b_grey, np.float32)[b_starts], far)
    _link_fades(alignment, far)


def _link_fades(alignment, far) -> None:
    """Link flat runs -- black, a fade's last nearly black frames -- frame for
    frame on from footage both editions share, at either end of it, and from
    the start and end of both films; and no others. A fade belongs to the
    shot it fades from or into. Black that touches no shared footage,
    between two credits that differ, is not the same black though it looks
    it."""
    a_runs, b_runs = alignment.a_runs, alignment.b_runs
    for i, j in alignment.pairs():
        if far.a_flat[i] and far.b_flat[j]:
            alignment.unlink(i)
    def walk(i, j, step):
        while (0 <= i < len(a_runs) and 0 <= j < len(b_runs) and far.a_flat[i] and far.b_flat[j]
               and i not in alignment.a_to_b and j not in alignment.b_to_a):
            alignment.link(i, j)
            i, j = i + step, j + step
    for i, j in alignment.pairs():
        walk(i + 1, j + 1, 1)
        walk(i - 1, j - 1, -1)
    walk(0, 0, 1)
    walk(len(a_runs) - 1, len(b_runs) - 1, -1)


# How far apart linked pictures may look, once the film's grade is allowed
# for, against how much the plainer of them varies: the root mean square of
# their blocks' difference over the standard deviation of its blocks, as a
# middle over LOOKS_SPAN links either side along the stretch they are linked
# in. Measured on The Two Towers, theatrical against extended: footage both
# hold, reframed or moved, is at most 0.43 for any stretch; a dissolve into
# other footage, a flash, another take, or two credits that differ, 0.6 and
# up, though their blocks' structure can be as alike as the same picture's.
LOOKS_APART = 0.5
LOOKS_SPAN = 6

# The same, for the one inner block that differs most: a credit card whose
# names differ is alike everywhere but where the names are. Footage both
# hold is at most 1.25 in any frame; two credits that differ, 2.6 and up.
PEAK_APART = 2.0

# Both limits are for two releases of one grade, where linked footage looks
# this far apart, as a middle over the film. Releases graded apart shot by
# shot -- HDR against SDR, or another master -- are a middle of 0.33 apart,
# their footage as far apart as a dissolve is in one grade; the limits are
# raised in proportion, so that only what stands out from such a pair's own
# spread is undone.
ONE_GRADE = 0.03

# A stretch linked by its structure that looks apart for at least this many
# frames, ten seconds, is a shot regraded by another master, and stays linked.
REGRADE_LEAST = 240


def _unlink_looks_apart(alignment, a_grey, b_grey, far) -> None:
    """Undo links between pictures that share a structure but do not look
    alike, unless they make a whole shot regraded. The very same frame, as
    a release and its own tone-mapped copy hold, is never undone: its looks
    differ only by the tone mapping."""
    a_runs, b_runs = alignment.a_runs, alignment.b_runs
    pairs = [(i, j) for i, j in alignment.pairs()
             if not (far.a_flat[i] and far.b_flat[j]) and not same_frame(a_runs[i], b_runs[j])]
    if not pairs:
        return
    i, j = np.array(pairs).T
    curve = _grade_curve(a_grey[i], b_grey[j])
    if curve is None:
        return
    a = np.interp(a_grey[i], np.arange(256), curve)
    b = b_grey[j]
    plain = np.maximum(np.minimum(a.std(axis=1), b.std(axis=1)), 1.0)
    ratio = np.sqrt(((a - b) ** 2).mean(axis=1)) / plain
    inner = np.abs(a - b).reshape(-1, 16, 16)[:, 1:15, 1:15]
    peak = inner.reshape(len(i), -1).max(axis=1) / plain
    spread = max(1.0, float(np.median(ratio)) / ONE_GRADE)
    # stretches: links that run on frame for frame on both sides
    breaks = np.flatnonzero((np.diff(i) != 1) | (np.diff(j) != 1)) + 1
    def middle(values):
        return np.median(np.lib.stride_tricks.sliding_window_view(
            np.pad(values, LOOKS_SPAN, mode="edge"), 2 * LOOKS_SPAN + 1), axis=1)
    for stretch in np.split(np.arange(len(i)), breaks):
        apart = ((middle(ratio[stretch]) > LOOKS_APART * spread)
                 | (middle(peak[stretch]) > PEAK_APART * spread))
        if not apart.any():
            continue
        frames = sum(a_runs[k].count for k in i[stretch])
        if frames >= REGRADE_LEAST and apart.mean() > 0.5:
            continue
        for k in stretch[apart]:
            alignment.unlink(int(i[k]))


def _crossed_alike(alignment, moved: set[int], far, same: float) -> list[int]:
    """Links that cross the rest only because still frames look alike: a
    single frame each side, not the same frame, alike to the frame beside its
    partner, landing a few frames from where the links around it point."""
    a_runs, b_runs = alignment.a_runs, alignment.b_runs
    def alike(i, j):
        return 0 <= i < len(a_runs) and 0 <= j < len(b_runs) and far(i, j) <= same
    noise = []
    for i in moved:
        j = alignment.a_to_b[i]
        if a_runs[i].count != 1 or b_runs[j].count != 1 or same_frame(a_runs[i], b_runs[j]):
            continue
        near = any(abs(alignment.a_to_b[k] - j) <= 8
                   for k in range(max(0, i - 4), min(len(a_runs), i + 5))
                   if k in alignment.a_to_b and k not in moved)
        if near and (alike(i, j - 1) or alike(i, j + 1) or alike(i - 1, j) or alike(i + 1, j)):
            noise.append(i)
    return noise


# Footage found elsewhere on the other side is said to have moved only when
# this many frames of it run on together there, half a second: a few frames
# that happen to look like a few frames elsewhere are no move.
MOVE_LEAST = 12


def _link_moved(alignment, far, same: float) -> None:
    """Link footage left unpaired on both sides that is the same footage in
    another place: runs whose nearest unpaired picture on the other side
    runs on with them, run after run, for at least MOVE_LEAST frames. Where
    footage is used twice on one side, both copies find the one copy on the
    other; the first takes it, and the second stays unpaired."""
    a_runs = alignment.a_runs
    a_free = np.array([i for i in alignment.a_free() if not far.a_flat[i]], dtype=int)
    b_free = np.array([j for j in alignment.b_free() if not far.b_flat[j]], dtype=int)
    if not len(a_free) or not len(b_free):
        return
    i, j, apart = _close_pairs(far.a[a_free], far.b[b_free], same, far.size, nearest=1)
    partner = dict(zip(a_free[i].tolist(), b_free[j].tolist()))
    chain: list[tuple[int, int]] = []
    def keep():
        if (sum(a_runs[a].count for a, _ in chain) >= MOVE_LEAST
                and not any(b in alignment.b_to_a for _, b in chain)):
            for a, b in chain:
                alignment.link(a, b)
    for a in sorted(partner):
        b = partner[a]
        if chain and a == chain[-1][0] + 1 and b == chain[-1][1] + 1:
            chain.append((a, b))
        else:
            keep()
            chain = [(a, b)]
    keep()


# How much further apart than the same-picture limit a run may look from a
# run in the stretch it is paired within, and still be paired with it.
# Footage regraded by another master -- a vision bright and grey in one,
# dark and blue in the other -- moves its blocks' structure, but either its
# own motion puts each frame clearly nearer its counterpart than the frames
# either side, or, where it hardly moves, it keeps the frame offset of the
# links either side. A dissolve into other footage or another take of a
# shot does neither, and is paired only within the same-picture limit.
PLACED = 1.6

# How much nearer than the frames either side a run must be to be paired
# beyond the same-picture limit.
CLOSER_THAN_BESIDE = 0.8

# Pairs of runs measured at once when pairing a stretch, which bounds the
# memory it takes; and how many of the nearest runs within reach each run
# may be paired with. Where many pictures are alike -- the black and white of
# the credits -- every one is within reach of every other, and keeping them
# all would hold millions of pairs to no purpose.
BLOCK = 4_000_000
NEAREST = 16

# How much nearer, as a share of the same-picture limit, a pair counts for
# when it keeps the frame offset of the link fencing its stretch on either
# side. In a still shot every frame is as near as the next by its noise
# alone -- trees in no wind, an empty landscape -- and footage both hold
# runs on at the offset of the shots around it. Measured on The Fellowship
# of the Ring: such frames are within 0.005 of each other, where frames a
# moving shot apart are 0.05 and more.
ON_OFFSET = 0.01


def _pair_stretches(alignment, far, same: float) -> None:
    """Pair the runs left between each two links that stay in place, as a
    whole: the pairing that keeps their order and is most alike in all.
    Flat runs are left to be carried on from the footage beside them."""
    moved = _moved_runs(alignment)
    anchors = [(i, j) for i, j in alignment.pairs() if i not in moved]
    fences = [(-1, -1)] + anchors + [(len(alignment.a_runs), len(alignment.b_runs))]
    reach = same * PLACED
    for (a_left, b_left), (a_right, b_right) in zip(fences, fences[1:]):
        a_gap = np.array([i for i in range(a_left + 1, a_right)
                          if not far.a_flat[i] and i not in alignment.a_to_b], dtype=int)
        b_gap = np.array([j for j in range(b_left + 1, b_right)
                          if not far.b_flat[j] and j not in alignment.b_to_a], dtype=int)
        if not len(a_gap) or not len(b_gap):
            continue
        i, j, apart = _close_pairs(far.a[a_gap], far.b[b_gap], reach, far.size)
        i, j, apart, on_offset = _with_offsets(alignment, far, (a_left, b_left), (a_right, b_right),
                                               a_gap, b_gap, i, j, apart, reach)
        beyond = apart > same
        if beyond.any():
            ai, bj = a_gap[i[beyond]], b_gap[j[beyond]]
            beside = np.minimum.reduce([far.many(ai, bj - 1), far.many(ai, bj + 1),
                                        far.many(ai - 1, bj), far.many(ai + 1, bj)])
            keep = ~beyond
            keep[beyond] = (apart[beyond] < CLOSER_THAN_BESIDE * beside) | on_offset[beyond]
            i, j, apart, on_offset = i[keep], j[keep], apart[keep], on_offset[keep]
        for k in heaviest_rising(i, j, reach - apart + ON_OFFSET * same * on_offset):
            alignment.link(int(a_gap[i[k]]), int(b_gap[j[k]]))


def _with_offsets(alignment, far, left, right, a_gap, b_gap, i, j, apart, reach):
    """The pairs found near each other, and with them each run of a's gap
    paired with the run of b's at the frame offset of either fence, if near
    enough; and which pairs keep a fence's offset."""
    a_runs, b_runs = alignment.a_runs, alignment.b_runs
    offsets = []
    if left[0] >= 0:
        offsets.append(b_runs[left[1]].start - a_runs[left[0]].start)
    if right[0] < len(a_runs):
        offsets.append(b_runs[right[1]].start - a_runs[right[0]].start)
    else:
        offsets.append(b_runs[-1].end - a_runs[-1].end)
    b_starts = np.array([b_runs[k].start for k in b_gap])
    a_starts = np.array([a_runs[k].start for k in a_gap])
    extra_i, extra_j = [], []
    for offset in offsets:
        frame = a_starts + offset
        at = np.searchsorted(b_starts, frame, side="right") - 1
        ok = at >= 0
        ok[ok] = frame[ok] < np.array([b_runs[k].end for k in b_gap[at[ok]]])
        extra_i.append(np.flatnonzero(ok))
        extra_j.append(at[ok])
    ei, ej = np.concatenate(extra_i), np.concatenate(extra_j)
    if len(ei):
        e_apart = far.many(a_gap[ei], b_gap[ej])
        near = e_apart <= reach
        ei, ej, e_apart = ei[near], ej[near], e_apart[near]
    key = np.concatenate([i, ei]).astype(np.int64) * len(b_gap) + np.concatenate([j, ej])
    key, first = np.unique(key, return_index=True)
    apart = np.concatenate([apart, e_apart if len(ei) else np.empty(0, apart.dtype)])[first]
    on_offset = np.isin(key, ei.astype(np.int64) * len(b_gap) + ej)
    return key // len(b_gap), key % len(b_gap), apart, on_offset


def _close_pairs(a: np.ndarray, b: np.ndarray, reach: float, size: int, nearest: int = None):
    """For each run of a, its nearest runs of b within reach of it, as many
    as NEAREST, as (a index, b index, how far apart). Every pair is measured,
    a block at a time: where many pictures are alike, as in the credits, that
    is quicker than looking only near each, which then finds them all."""
    nearest = NEAREST if nearest is None else nearest
    bb = (b * b).sum(1)
    rows = max(1, BLOCK // len(b))
    found = []
    for start in range(0, len(a), rows):
        x = a[start:start + rows]
        apart = np.sqrt(np.maximum((x * x).sum(1)[:, None] + bb[None, :] - 2 * x @ b.T, 0) / size)
        if apart.shape[1] > nearest:
            keep = np.argpartition(apart, nearest, axis=1)[:, :nearest]
            apart = np.take_along_axis(apart, keep, axis=1)
        else:
            keep = np.broadcast_to(np.arange(apart.shape[1]), apart.shape)
        i, k = np.nonzero(apart <= reach)
        found.append((i + start, keep[i, k], apart[i, k]))
    return tuple(np.concatenate(x) for x in zip(*found))


def heaviest_rising(i: np.ndarray, j: np.ndarray, weight: np.ndarray) -> list[int]:
    """Which of the pairs (i, j) to keep so that both rise together and their
    weights add up to the most: the alignment of two stretches that keeps
    their order and pairs each picture with the one most like it overall.

    The pairs are taken in order of i, and of j falling where i is the same,
    so that one i is never paired twice; each is chained on to the best chain
    ending before its j, found in a tree of running maxima over j.
    """
    if not len(i):
        return []
    order = np.lexsort((-j, i))
    ranks = np.unique(j, return_inverse=True)[1] + 1
    size = int(ranks.max())
    tree_score = [0.0] * (size + 1)
    tree_at = [-1] * (size + 1)
    score = [0.0] * len(i)
    before = [-1] * len(i)
    for p in order.tolist():
        r = int(ranks[p]) - 1
        best, at = 0.0, -1
        while r > 0:
            if tree_score[r] > best:
                best, at = tree_score[r], tree_at[r]
            r -= r & -r
        score[p] = best + float(weight[p])
        before[p] = at
        r = int(ranks[p])
        while r <= size:
            if score[p] > tree_score[r]:
                tree_score[r], tree_at[r] = score[p], p
            r += r & -r
    p = max(range(len(i)), key=score.__getitem__)
    kept = []
    while p != -1:
        kept.append(p)
        p = before[p]
    return kept[::-1]


# How many grey levels apart, once the film's grade is allowed for and
# averaged over a second, footage in the same place may look and still be
# called a re-encoding. Two encodes of one master were measured at 0.6 for
# most frames and under 6 for all but one in a thousand; across the 2020
# remaster and the original Blu-ray, Arwen's vision is 56 apart.
REGRADED = 6.0

# Over how many linked runs either side a run's regrade is averaged, so that
# a shot is judged rather than a frame's noise: about a second.
REGRADE_SPAN = 12


def _regrades(alignment: Alignment, a_grey, b_grey) -> dict[int, float]:
    """For every linked run of edition_a, how many grey levels apart it and
    its partner look, once the grade the whole film takes from one edition
    to the other is allowed for.

    One master may be darker or flatter than another throughout, and an HDR
    edition taken to SDR by a fixed curve will be; that is one curve for the
    film, found from every link: for each grey level of edition_a, the
    middle level edition_b has for it. What the curve does not explain is
    how far the footage was regraded on its own: a shot recoloured, a scene
    made brighter. A run's regrade is the root mean square of its blocks'
    distance from the curve, averaged over the runs about it.
    """
    pairs = alignment.pairs()
    if not pairs:
        return {}
    i, j = np.array(pairs).T
    a = np.asarray(a_grey, np.float32)[[alignment.a_runs[k].start for k in i]]
    b = np.asarray(b_grey, np.float32)[[alignment.b_runs[k].start for k in j]]
    curve = _grade_curve(a, b)
    if curve is None:
        return {}
    apart = np.sqrt(((np.interp(a, np.arange(256), curve) - b) ** 2).mean(axis=1))
    width = 2 * REGRADE_SPAN + 1
    sums = np.convolve(apart, np.ones(width), mode="same")
    counts = np.convolve(np.ones(len(apart)), np.ones(width), mode="same")
    return dict(zip(i.tolist(), (sums / counts).tolist()))


def _grade_curve(a, b):
    """The grade the whole film takes from one edition to the other, from
    the block averages of linked frames: for each grey level of a, the middle
    level b has for it, kept rising. None if nothing is linked."""
    sample = slice(None, None, max(1, len(a) // 20000))
    levels = np.clip(a[sample].astype(int), 0, 255).ravel()
    found = b[sample].ravel()
    curve = np.full(256, np.nan)
    order = np.argsort(levels, kind="stable")
    bounds = np.searchsorted(levels[order], np.arange(257))
    for level in range(256):
        if bounds[level + 1] - bounds[level] >= 20:
            curve[level] = np.median(found[order[bounds[level]:bounds[level + 1]]])
    known = ~np.isnan(curve)
    if not known.any():
        return None
    return np.maximum.accumulate(np.interp(np.arange(256), np.nonzero(known)[0], curve[known]))


class _Far:
    """How far apart run i of edition_a and run j of edition_b look, by the
    averages of their first frames: one pair at a time, or many at once,
    where a run beyond either end is infinitely far, and two flat runs, if
    which are flat is given, are no distance apart."""

    def __init__(self, a, b, a_flat=None, b_flat=None):
        self.a, self.b = np.ascontiguousarray(a, np.float32), np.ascontiguousarray(b, np.float32)
        self.size = self.a.shape[1]
        self.a_flat = np.zeros(len(a), bool) if a_flat is None else np.asarray(a_flat, bool)
        self.b_flat = np.zeros(len(b), bool) if b_flat is None else np.asarray(b_flat, bool)

    def __call__(self, i: int, j: int) -> float:
        if self.a_flat[i] and self.b_flat[j]:
            return 0.0
        d = self.a[i] - self.b[j]
        return float(np.sqrt(d.dot(d) / self.size))

    def many(self, i, j):
        i, j = np.asarray(i), np.asarray(j)
        inside = (i >= 0) & (i < len(self.a)) & (j >= 0) & (j < len(self.b))
        out = np.full(len(i), np.inf, np.float32)
        d = self.a[i[inside]] - self.b[j[inside]]
        out[inside] = np.where(self.a_flat[i[inside]] & self.b_flat[j[inside]], 0,
                               np.sqrt(np.einsum("ij,ij->i", d, d) / self.size))
        return out


def _grow(alignment, far, same: float) -> None:
    """Link the runs either side of every link, frame for frame outwards,
    while they are the same picture."""
    a_runs, b_runs = alignment.a_runs, alignment.b_runs
    grown = True
    while grown:
        grown = False
        for i, j in alignment.pairs():
            for step in (1, -1):
                k, m = i + step, j + step
                while (0 <= k < len(a_runs) and 0 <= m < len(b_runs)
                       and k not in alignment.a_to_b and m not in alignment.b_to_a
                       and far(k, m) <= same):
                    alignment.link(k, m)
                    grown = True
                    k, m = k + step, m + step


# The kinds that come in stretches, frame after frame, and are reported a
# stretch at a time.
JOINED = ("reencoded", "regraded")


def _touching(before: Difference, after: Difference) -> bool:
    """Two re-encodings, or two regradings, with nothing between them on
    either side.

    A transfer re-encodes every frame, and a grade takes a whole shot, so
    such frames come in stretches, and a stretch is one difference rather
    than one for each frame of it. A frame held for longer is its own
    difference, since a stretch has one length and that has two.
    """
    return (after.kind in JOINED and before.kind == after.kind
            and before.a.end == after.a.start and before.b.end == after.b.start)


def _mean_regrade(items) -> float | None:
    """The regrade of a stretch: its parts' regrades, weighed by their frames."""
    if any(item.regrade is None for item in items):
        return None
    frames = sum(item.a.count for item in items)
    return sum(item.regrade * item.a.count for item in items) / frames if frames else None


def _joined(stretch: list[Difference]) -> Difference:
    first = stretch[0]
    return Difference(Frames(first.a.start, sum(d.a.count for d in stretch)),
                      Frames(first.b.start, sum(d.b.count for d in stretch)), first.kind,
                      _stretches(tuple(bits for d in stretch for bits in d.bits)), _mean_regrade(stretch))


def _stretches(bits: tuple[tuple[int, int], ...]) -> tuple[tuple[int, int], ...]:
    """Stretches of frames the same number of bits apart, run together."""
    out: list[tuple[int, int]] = []
    for frames, apart in bits:
        if out and out[-1][1] == apart:
            out[-1] = (out[-1][0] + frames, apart)
        else:
            out.append((frames, apart))
    return tuple(out)


def _side_by_side(a_runs: list[Run], b_runs: list[Run], apart=None) -> tuple[tuple[int, int], ...]:
    """How far apart two stretches of the same length are, frame against frame."""
    def frames(runs):
        for run in runs:
            for _ in range(run.count):
                yield run
    apart = apart or bits_apart
    return _stretches(tuple((1, apart(a, b)) for a, b in zip(frames(a_runs), frames(b_runs))))


def _between(alignment: Alignment,
             left: tuple[int, int], right: tuple[int, int], apart=None) -> list[Difference]:
    """The differences lying between two anchors."""
    a_blocks = _unmatched_blocks(alignment.a_runs, alignment.a_to_b, left[0] + 1, right[0])
    b_blocks = _unmatched_blocks(alignment.b_runs, alignment.b_to_a, left[1] + 1, right[1])

    found = []
    for a_block, b_block in itertools.zip_longest(a_blocks, b_blocks):
        a_frames = a_block.frames if a_block else Frames(
            _would_sit_at(alignment.b_runs, alignment.b_to_a,
                          alignment.a_runs, b_block.run), 0)
        b_frames = b_block.frames if b_block else Frames(
            _would_sit_at(alignment.a_runs, alignment.a_to_b,
                          alignment.b_runs, a_block.run), 0)
        bits = ()
        if a_block and b_block and a_frames.count == b_frames.count:
            bits = _side_by_side(_runs_of_block(alignment.a_runs, a_block),
                                 _runs_of_block(alignment.b_runs, b_block), apart)
        found.append(Difference(a_frames, b_frames,
                                "replaced" if a_block and b_block else "removed" if a_block else "added",
                                bits))
    return found


def _runs_of_block(runs: list[Run], block: _Block) -> list[Run]:
    out, index = [], block.run
    while index < len(runs) and runs[index].start < block.frames.end:
        out.append(runs[index])
        index += 1
    return out


def compare_editions(db_path: str, edition_a: str, edition_b: str,
                     picture_hash: str = "block_mean_0",
                     with_averages: bool = False, looks: str = "structure") -> list[Difference | Move]:
    """Everything to report between two editions of the one film, its links
    checked by the editions' block averages if asked, seen as grey levels or
    as structure."""
    a_frames = read_frames(db_path, edition_a, picture_hash)
    b_frames = read_frames(db_path, edition_b, picture_hash)
    a_runs, b_runs = runs_of(a_frames), runs_of(b_frames)
    averages = grey = None
    if with_averages:
        from movie_edition_comparer.averages import Looks, read_averages
        grey = (read_averages(db_path, edition_a, len(a_frames)), read_averages(db_path, edition_b, len(b_frames)))
        a_looks, b_looks = Looks(grey[0], looks), Looks(grey[1], looks)
        averages = (a_looks.features, b_looks.features, a_looks.same, a_looks.flat, b_looks.flat)
        if looks == "structure":
            # A flat frame's structure is its noise, made as large as any picture's.
            a_runs, b_runs = _split_flat(a_runs, a_looks.flat), _split_flat(b_runs, b_looks.flat)
    return compare_runs(a_runs, b_runs, averages, grey)


def _split_flat(runs: list[Run], flat) -> list[Run]:
    """Runs of a flat frame repeated, as frames one at a time. One master
    holds black as the one frame over and over and another as frames that
    differ by their noise, so that as runs one edition's black is a single
    run and the other's many; frame by frame, they line up."""
    out: list[Run] = []
    for run in runs:
        if run.count > 1 and flat[run.start]:
            out += [Run(run.start + k, 1, run.data_hash, run.picture_hash) for k in range(run.count)]
        else:
            out.append(run)
    return out


# --- reporting ---------------------------------------------------------------

# Film on Blu-ray runs at 24000/1001 frames a second, exactly. Written out
# as a decimal it was 23.976216, eight parts in a million fast, which over a
# three-hour film puts a time worked out from a frame index two frames late.
fps = 24000 / 1001


def frame_to_time(frame: int) -> timedelta:
    return datetime.timedelta(seconds=frame / fps)


def clock(frame: int) -> str:
    """A frame's place in the film, as h:mm:ss.ss."""
    seconds = frame / fps
    return f"{int(seconds // 3600)}:{int(seconds % 3600 // 60):02d}:{seconds % 60:05.2f}"


def length(count: int) -> str:
    """A number of frames, and how long they last."""
    seconds = count / fps
    return f"{count} ({int(seconds // 60)}:{seconds % 60:05.2f})" if count else "0"


@dataclass(frozen=True)
class Row:
    """One thing reported, as the table and the JSON say it.

    Both sides are given by frame and by time, since the database and the
    frames cut from the video go by the one and a person goes by the other.
    """
    kind: str
    a: Frames
    b: Frames
    bits: tuple[tuple[int, int], ...] = ()
    regrade: float | None = None
    # Which the difference was found by, "picture", "sound" or both, when the
    # sound was compared too.
    seen_by: str | None = None

    @classmethod
    def of(cls, item: Difference | Move, same_picture_within: int | None = None) -> list["Row"]:
        """The rows for one thing reported: one, unless a line is drawn.

        Given how many bits apart is still the same picture, a re-encoding
        further apart than that is a replacement, and a replacement of the
        same length whose frames are within it is a re-encoding -- in
        stretches, where a stretch is some of each.
        """
        if isinstance(item, Move):
            return [cls("moved", Frames(item.a_start, item.count), Frames(item.b_start, item.count))]
        if same_picture_within is None or item.kind not in ("reencoded", "replaced") or not item.bits:
            return [cls(item.kind, item.a, item.b, item.bits, item.regrade)]
        rows, a_at, b_at = [], item.a.start, item.b.start
        for frames, apart in item.bits:
            kind = "reencoded" if apart <= same_picture_within else "replaced"
            if rows and rows[-1].kind == kind:
                last = rows[-1]
                rows[-1] = cls(kind, Frames(last.a.start, last.a.count + frames),
                               Frames(last.b.start, last.b.count + frames), last.bits + ((frames, apart),),
                               item.regrade)
            else:
                rows.append(cls(kind, Frames(a_at, frames), Frames(b_at, frames), ((frames, apart),), item.regrade))
            a_at += frames
            b_at += frames
        return rows

    @property
    def bits_apart(self) -> int | None:
        return max((apart for _, apart in self.bits), default=None)

    @property
    def size(self) -> int:
        return max(self.a.count, self.b.count)

    @staticmethod
    def span(frames: Frames) -> str:
        return f"{frames.start}–{frames.end - 1}" if frames.count else "—"

    def cells(self) -> tuple:
        return (self.kind,
                self.span(self.a), clock(self.a.start),
                self.span(self.b), clock(self.b.start),
                length(self.a.count), length(self.b.count),
                "—" if self.bits_apart is None else self.bits_apart,
                "—" if self.regrade is None else f"{self.regrade:.1f}") + ((self.seen_by,) if self.seen_by else ())

    def record(self) -> dict:
        side = lambda frames: {"start": frames.start, "count": frames.count, "time": clock(frames.start)}
        record = {"type": self.kind, "a": side(self.a), "b": side(self.b),
                  "bits_apart": self.bits_apart, "bits": [list(stretch) for stretch in self.bits],
                  "grey_apart": None if self.regrade is None else round(self.regrade, 1)}
        return record | ({"seen_by": self.seen_by} if self.seen_by else {})


HEADERS = ["Type", "A frames", "A at", "B frames", "B at", "A length", "B length", "Bits apart", "Grey apart"]


def report(reported: list[Difference | Move], same_picture_within: int | None = None) -> list[Row]:
    """Everything reported as rows, smallest first, so what matters most is
    last on the screen. Given a number of bits, the line between the same
    picture and another is drawn there rather than where the comparison
    drew it."""
    rows = [row for item in reported for row in Row.of(item, same_picture_within)]
    return sorted(_folded(rows), key=lambda row: row.size)


def _folded(rows: list[Row]) -> list[Row]:
    """Rows of one kind that touch on both sides, run together.

    Drawing the line elsewhere than the comparison did can leave a
    replacement beside a re-encoding beside another replacement, all of
    one frame; where they are now the same kind they are one stretch.
    """
    out: list[Row] = []
    for row in sorted(rows, key=lambda row: (row.a.start, row.b.start)):
        last = out[-1] if out else None
        if (last and row.kind == last.kind and row.kind in ("reencoded", "replaced")
                and last.a.end == row.a.start and last.b.end == row.b.start
                and (row.kind == "reencoded" or (last.bits and row.bits))):
            out[-1] = Row(row.kind, Frames(last.a.start, last.a.count + row.a.count),
                          Frames(last.b.start, last.b.count + row.b.count), _stretches(last.bits + row.bits),
                          _mean_regrade([last, row]))
        else:
            out.append(row)
    return out


def configure_parser(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--db", default=None,
                        help="Path to the film's database, e.g. data/two_towers.db")
    parser.add_argument("--edition-a", required=True,
                        help="Name of the first edition, as it was hashed")
    parser.add_argument("--edition-b", required=True,
                        help="Name of the second edition, as it was hashed")
    parser.add_argument("--label-a", default=None,
                        help="What to call the first edition in output filenames (default: its name)")
    parser.add_argument("--label-b", default=None,
                        help="What to call the second edition in output filenames (default: its name)")
    parser.add_argument("--movie-a", default=None,
                        help="Path to the first edition's video, to cut clips and frames from")
    parser.add_argument("--movie-b", default=None,
                        help="Path to the second edition's video, to cut clips and frames from")
    parser.add_argument("--output-dir", default="out",
                        help="Where to put clips and frames (default: out)")
    parser.add_argument("--padding", type=float, default=5,
                        help="Seconds of footage to keep either side of a clip (default: 5)")
    parser.add_argument("--json", action="store_true",
                        help="Print what was reported as JSON as well, one record per row")
    parser.add_argument("--picture-hash", default="block_mean_0", choices=list(PICTURE_HASHES), metavar="HASH",
                        help="Which picture hash to go by: " + ", ".join(PICTURE_HASHES) + " (default: %(default)s)")
    parser.add_argument("--link-within", type=int, default=perceptual_match_threshold, metavar="BITS",
                        help="Picture hashes this many bits apart or fewer are the same picture when "
                             "the editions are lined up (default: %(default)s)")
    parser.add_argument("--same-picture-within", type=int, default=None, metavar="BITS",
                        help="Draw the line between re-encoded and replaced footage here in the report, "
                             "which may be tighter or looser than --link-within (default: the same)")
    parser.add_argument("--with-averages", action="store_true",
                        help="Check every link the picture hash makes by the frames' block averages "
                             "(strider average must have been run on both editions)")
    parser.add_argument("--by-averages", action="store_true",
                        help="Line the editions up by the frames' block averages alone, with no picture "
                             "hash; how far apart frames are is then given in hundredths of a grey level")
    parser.add_argument("--looks", choices=["grey", "structure"], default=None,
                        help="How the averages modes see a frame: its blocks' grey levels, or its structure -- "
                             "the blocks against their own mean and spread, and the steps between them -- which "
                             "a regrade by another master leaves largely alone (default: structure with "
                             "--with-averages, grey with --by-averages, which cannot yet search structure "
                             "across a whole film)")
    parser.add_argument("--detect", choices=["video", "audio", "both"], default="video",
                        help="Find differences by the picture, by the sound, or by both: every place either "
                             "finds, each row saying which found it, and the picture's frames where both do "
                             "(default: %(default)s). The sound needs --audio-reference and --audio-film")
    parser.add_argument("--audio-reference", default=None, metavar="PATH",
                        help="The reference strider audio-reference built, which maps where the editions' sound differs")
    parser.add_argument("--audio-film", default=None, metavar="FILM",
                        help="The film's name in the audio reference, e.g. 'The Two Towers'")
    parser.add_argument("--audio-editions", default=None, metavar="A,B",
                        help="The two editions' labels in the audio reference "
                             "(default: --edition-a and --edition-b)")
    parser.add_argument("--no-trim", action="store_true",
                        help="Do not copy out the stretches of video, even when both videos are given")
    parser.add_argument("--no-frames", action="store_true",
                        help="Do not extract frames, even when both videos are given")
    parser.add_argument("--clips", action="store_true",
                        help="Cut a clip of exactly the frames of each difference, re-encoded at 720p (slow)")


def run(args: argparse.Namespace) -> None:
    label_a = args.label_a or args.edition_a
    label_b = args.label_b or args.edition_b

    global perceptual_match_threshold
    perceptual_match_threshold = args.link_within

    if args.detect != "audio" and not args.db:
        raise SystemExit("the picture needs --db, the film's database")
    heard = None
    if args.detect != "video":
        if not (args.audio_reference and args.audio_film):
            raise SystemExit(f"--detect {args.detect} needs --audio-reference and --audio-film")
        from movie_edition_comparer import compare_sound
        a_label, b_label = (args.audio_editions.split(",") if args.audio_editions
                            else (args.edition_a, args.edition_b))
        heard = compare_sound.sound_differences(args.audio_reference, args.audio_film, a_label, b_label,
                                                least=0.5 / fps)

    print()
    if args.detect == "audio":
        rows = sorted(compare_sound.rows_of(heard, fps), key=lambda row: row.size)
    else:
        if args.by_averages:
            from movie_edition_comparer import compare_averages
            reported = compare_averages.compare_editions(args.db, args.edition_a, args.edition_b,
                                                         args.looks or "grey")
        else:
            reported = compare_editions(args.db, args.edition_a, args.edition_b, args.picture_hash,
                                        with_averages=args.with_averages, looks=args.looks or "structure")
        rows = report(reported, args.same_picture_within)
        if heard is not None:
            rows = sorted(compare_sound.combined(rows, heard, fps), key=lambda row: row.size)

    kinds = Counter(row.kind for row in rows)
    print(f"Count ({len(rows)}): " + ", ".join(
        f"{kinds[kind]} {kind}"
        for kind in ("added", "removed", "replaced", "remixed", "reencoded", "regraded", "retimed", "moved")
        if kinds[kind]))
    if heard is not None:
        seen = Counter(row.seen_by for row in rows if row.kind not in ("reencoded", "regraded"))
        print("Found by " + ", ".join(f"{name}: {seen[name]}" for name in ("picture", "sound", "both") if seen[name]))
    print()
    print(tabulate([row.cells() for row in rows], headers=HEADERS + (["Seen by"] if heard is not None else []),
                   tablefmt="github",
                   colalign=("left", "right", "right", "right", "right", "right", "right", "right")))

    if args.json:
        print(json.dumps([row.record() for row in rows]))

    if args.movie_a and args.movie_b:
        print()
        cut_differences(
            [(row.a, row.b) for row in rows],
            Source(args.movie_a, label_a, args.edition_a),
            Source(args.movie_b, label_b, args.edition_b),
            args.db, args.output_dir, args.padding, fps,
            trim=not args.no_trim, frames=not args.no_frames, clips=args.clips)


def main():
    parser = argparse.ArgumentParser(
        prog="strider compare",
        description="Report where two hashed editions of a film differ")
    configure_parser(parser)
    run(parser.parse_args())


if __name__ == "__main__":
    main()
