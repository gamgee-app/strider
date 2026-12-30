"""How long the listener needs to hear before it knows the film and place, and the edition.

  first     For starts spread evenly over each edition, play the film into a simulated
            room and answer once a second as `listen` does (all that was heard, up
            to 20 s, then the latest 20 s): the listening time to the first sure
            answer, and whether it was right. Runs to LIMIT seconds.
  edition   For every few seconds of each edition, answer on the 8 and 20 s of sound
            that end there, so the time to the edition can be read off for a start
            anywhere: at each moment the listener has heard min(20, elapsed)
            seconds, and the longest computed window it has heard whole is used.
            Window ends are STEP apart (INSIDE_STEP deep inside edition-only sound).
            Windows that lie wholly in sound both editions share at one shift
            cannot name the edition and are skipped (--check samples them to show it).
  difference  For every difference between the editions (each timing jump of JUMP_USE
            or more, which includes every splice and added scene, and sound only one
            edition has where the timing does not jump), find the first sound of it
            that the editions do not share (see begins), start listening up to LEAD
            seconds before that, after the previous difference, and answer once a
            second as `listen` does until AFTER seconds past it: the seconds from that
            first sound until the edition is named.
  report    Tables of the listening times: to the film and place from the start,
            and to the edition from the first difference between the editions
            that plays (sound only this edition has, a splice, or a timing jump),
            since shared sound cannot name the edition at all.

Usage:
  python tests/audio/timing.py first REFERENCE PCMS TALK PARTY CONDITIONS PER_EDITION OUT.jsonl
  python tests/audio/timing.py edition REFERENCE PCMS TALK PARTY CONDITION EDITION OUT.jsonl [--check N] [--step S] [--redo-jumps]
  python tests/audio/timing.py difference REFERENCE PCMS TALK PARTY CONDITION EDITIONS OUT.jsonl
  python tests/audio/timing.py report REFERENCE FIRST.jsonl[,...] EDITION.jsonl[,...] [DIFFERENCE.jsonl[,...]]
PCMS is a comma-separated list of the editions' sound as mono 16 kHz s16le, in the
reference's order, decoded as the reference was (see audio.decode)."""

import json
import sys
import zlib

import numpy as np

import evaluate
import simulate
from movie_edition_comparer import audio, listen

RATE = audio.SAMPLE_RATE
LIMIT = 40          # seconds the first-answer run listens before giving up
STEP = 4.0          # seconds between window ends in the edition run
INSIDE_STEP = 16.0  # and deep inside sound only this edition has, where any window names it
LENGTHS = (8, 20)
LEAD = 20.0         # seconds heard before a difference, at most, in the difference run
AFTER = 60          # seconds heard after it before giving up


def _noises(talk, party):
    return {"talk": audio.decode(talk), "party": audio.decode(party)}


def first(reference, pcms, talk, party, conditions, per_edition, out):
    room_bank, noises = simulate.rooms(40, seed=3), _noises(talk, party)
    with open(out, "w") as f:
        for name in conditions.split(","):
            for e, path in enumerate(pcms.split(",")):
                sound = np.memmap(path, np.int16, "r")
                rng = np.random.default_rng(zlib.crc32(f"{name}{e}".encode()))
                end = len(sound) / RATE - LIMIT - 1
                for k, s in enumerate((np.arange(per_edition) + rng.uniform(0, 1, per_edition)) * end / per_edition):
                    rng = np.random.default_rng(zlib.crc32(f"{name}{e}{k}".encode()))  # the same room and noise on a rerun
                    a = int(s * RATE)
                    clip = simulate.degrade(sound[a:a + LIMIT * RATE].astype(np.float32) / 32768,
                                            simulate.CONDITIONS[name], rng, room_bank, noises)
                    row = {"cond": name, "edition": e, "start": float(s), "sure": None, "wrong": None}
                    for t in range(2, LIMIT + 1):
                        heard = clip[max(0, t - 20) * RATE:t * RATE]
                        answer = listen.identify(reference, heard)
                        if not answer["sure"]:
                            continue
                        begun = s + max(0, t - 20)
                        if evaluate.judge(reference, answer, e, begun) == "wrong":
                            row["wrong"] = t
                            break
                        row["sure"] = t
                        break
                    f.write(json.dumps(row) + "\n")
                    f.flush()


def differences(e):
    """(where the editions part, where they meet again, kind, jump) for every difference in
    this edition's timeline, in order: each timing jump of JUMP_USE or more, and each run of
    sound only this edition has that no jump explains (jump 0)."""
    j = e.jumps[np.abs(e.jumps[:, 3] - e.jumps[:, 2]) >= listen.JUMP_USE]
    found = [(float(a), float(b), "cut" if abs(d - c) >= listen.BIG_JUMP else "small jump", abs(float(d - c)))
             for a, b, c, d, *_ in j]
    own = np.flatnonzero(e.cells == 0)
    for run in np.split(own, np.flatnonzero(np.diff(own) > 1) + 1) if len(own) else []:
        a, b = run[0] * listen.UNIQUE_CELL, (run[-1] + 1) * listen.UNIQUE_CELL
        if not np.any((j[:, 0] < b + 5) & (j[:, 1] > a - 5)):
            found.append((a, b, "own sound", 0.0))
    return sorted(found)


MISMATCH = 0.3  # share of peaks that match by chance where two editions' sounds differ


def _matched(sound, twin_sound, start, end, shift):
    """Each clean peak of sound in [start, end) as (frame, 1 if the counterpart's sound
    shift seconds later has a peak within a frame and a bin of it), and the frame count."""
    def peaks(s, a):
        x = s[max(int(a * RATE), 0):max(int((a + end - start) * RATE), 0)].astype(np.float32) / 32768
        level = audio.spectrogram(x)
        frames, bins, _ = audio.peaks(level)
        return frames, bins, level.shape[0]
    frames, bins, length = peaks(sound, start)
    twin_frames, twin_bins, twin_length = peaks(twin_sound, start + shift)
    near = audio.bitmap(twin_frames, twin_bins, max(length, twin_length), 1, 1)
    hit = (near[bins >> 6, frames] >> (bins & 63).astype(np.uint64)) & np.uint64(1)
    return frames, hit.astype(float), length


def difference_start(sound, twin_sound, earliest, latest, shift_before, shift_after=None):
    """Where the first sound the counterpart does not share at shift_before plays, between
    earliest and latest, in clean sound: the moment that best splits peaks the counterpart
    has at shift_before from peaks it lacks there, or has at shift_after instead."""
    a = earliest - 4
    frames, before, length = _matched(sound, twin_sound, a, latest + 4, shift_before)
    count = np.bincount(frames, minlength=length)
    lacks = MISMATCH * count
    if shift_after is not None:
        _, after, _ = _matched(sound, twin_sound, a, latest + 4, shift_after)
        lacks = np.maximum(np.bincount(frames, after, minlength=length), lacks)
    gain = np.cumsum(np.bincount(frames, before, minlength=length) - lacks)
    t = a + np.arange(length) * audio.FRAME_SECONDS
    inside = np.flatnonzero((t >= earliest) & (t <= latest))
    # the last best moment: across silence, where gain holds, the difference starts with the next sound
    return float(t[inside[len(inside) - 1 - np.argmax(gain[inside][::-1])]])


def begins(truth, sound, twin_sound, parts, meets, kind):
    """Where a difference starts to be heard: for a timing jump, the first sound the
    counterpart lacks at the shift before it, between where the shift last held and
    where it holds again; for sound only this edition has, within the cells either side
    of the map's edge when the cell before it is shared, which gives the counterpart's
    shift. Otherwise the cell before is too quiet for the map to judge, its sound may be
    shared at a shift the map has lost, and the map's edge is kept."""
    if kind == "own sound":
        c = int(parts // listen.UNIQUE_CELL) - 1
        if c < 0 or truth.cells[c] != 1:
            return parts
        return difference_start(sound, twin_sound, parts - listen.UNIQUE_CELL, parts + listen.UNIQUE_CELL,
                                float(truth.shift[c]))
    row = truth.jumps[np.abs(truth.jumps[:, 0] - parts) < 0.01][0]
    return difference_start(sound, twin_sound, float(row[0]), float(row[1]), float(row[2]), float(row[3]))


def difference_run(reference, pcms, talk, party, name, editions, out):
    room_bank, noises = simulate.rooms(40, seed=3), _noises(talk, party)
    with open(out, "w") as f:
        for e in (int(x) for x in editions.split(",")):
            sound, truth = np.memmap(pcms.split(",")[e], np.int16, "r"), reference.editions[e]
            twin_sound = np.memmap(pcms.split(",")[truth.counterpart], np.int16, "r")
            previous_end = 0.0
            for parts, meets, kind, jump in differences(truth):
                heard_from = begins(truth, sound, twin_sound, parts, meets, kind)
                lead = min(LEAD, heard_from - previous_end)
                previous_end = max(previous_end, meets)
                start = heard_from - lead
                if lead < 1 or (heard_from + AFTER) * RATE > len(sound):
                    continue
                rng = np.random.default_rng(zlib.crc32(f"{name}{e}{parts:.2f}".encode()))
                clip = simulate.degrade(sound[int(start * RATE):int((heard_from + AFTER) * RATE)].astype(np.float32) / 32768,
                                        simulate.CONDITIONS[name], rng, room_bank, noises)
                row = {"cond": name, "edition": e, "parts": parts, "begins": heard_from, "kind": kind, "jump": jump,
                       "lead": lead, "named": None, "wrong": None}
                # answers before the difference cannot name the edition; a few are asked anyway, and
                # one that names it shows the difference was placed late. Each answer stands alone.
                for t in range(max(int(np.ceil(lead)) - 4, 2), int(lead + AFTER) + 1):
                    begun = max(0, t - int(listen.HISTORY))  # the listener keeps HISTORY seconds; identify matches the latest 20
                    answer = listen.identify(reference, clip[begun * RATE:t * RATE])
                    if not answer["sure"]:
                        continue
                    # positions are where the latest HEARD_MAX seconds, which identify matched, begin
                    verdict = evaluate.judge(reference, answer, e, start + t - answer["heard_seconds"])
                    after = round(t - lead, 2)  # seconds after the editions part
                    if verdict == "wrong":
                        row["wrong"] = after
                        break
                    if verdict == "edition":
                        row["named"] = after
                        break
                f.write(json.dumps(row) + "\n")
                f.flush()


def _spans_jump(e, start, length):
    """Whether a span has PART seconds of sound either side of a timing jump big enough to use."""
    j = e.jumps
    return bool(np.any((np.abs(j[:, 3] - j[:, 2]) >= listen.JUMP_USE) & (j[:, 0] - start >= listen.PART)
                       & (start + length - j[:, 1] >= listen.PART)))


def _solid(e, start, length):
    """Whether a span lies wholly in sound the counterpart shares at one shift, with no
    timing jump in it to see."""
    first_cell, last_cell = int(start // listen.UNIQUE_CELL), int(np.ceil((start + length) / listen.UNIQUE_CELL))
    cells, shift = e.cells[max(first_cell, 0):last_cell], e.shift[max(first_cell, 0):last_cell]
    return (len(cells) > 0 and bool(np.all(cells == 1)) and float(np.ptp(shift)) <= listen.SPLICE
            and not _spans_jump(e, start, length))


def _inside(e, t):
    """Whether the 20 s window ending at t and the 20 s after it are all sound only this edition has."""
    cells = e.cells[max(int((t - LENGTHS[-1]) // listen.UNIQUE_CELL), 0):int((t + LENGTHS[-1]) // listen.UNIQUE_CELL) + 1]
    return len(cells) > 0 and bool(np.all(cells == 0))


def edition(reference, pcms, talk, party, name, e, out, check=0, step=STEP, redo_jumps=False):
    room_bank, noises = simulate.rooms(40, seed=3), _noises(talk, party)
    sound = np.memmap(pcms.split(",")[e], np.int16, "r")
    truth = reference.editions[e]
    rng = np.random.default_rng(e)  # picks the windows --check samples
    ends = np.arange(step, len(sound) / RATE, step)
    skipped = [t for t in ends if _solid(truth, t - LENGTHS[-1], LENGTHS[-1])]
    if check:  # answer a sample of the skipped windows anyway
        todo, mode = sorted(rng.choice(skipped, min(check, len(skipped)), replace=False)), "check"
    else:
        todo, mode = [t for t in ends if not _solid(truth, t - LENGTHS[-1], LENGTHS[-1])
                      and not (_inside(truth, t) and t % max(INSIDE_STEP, 2 * step))], "run"
    done = set()
    try:  # carry on from an earlier run
        done = {round(json.loads(line)["t"], 1) for line in list(open(out))[1:]}
    except (FileNotFoundError, KeyError, ValueError):
        pass
    if redo_jumps:  # answer again every window that spans a timing jump; later rows replace earlier ones
        todo = [t for t in todo if any(_spans_jump(truth, t - n, n) for n in LENGTHS if t >= n)]
    else:
        todo = [t for t in todo if round(t, 1) not in done]
    with open(out, "a" if done else "w") as f:
        if not done:
            f.write(json.dumps({"cond": name, "edition": e, "mode": mode, "ends": len(ends), "skipped": len(skipped),
                                "step": step, "duration": len(sound) / RATE}) + "\n")
        for t in todo:
            named = {}
            for length in LENGTHS:
                if t < length:
                    continue
                a = int((t - length) * RATE)
                noise = np.random.default_rng(zlib.crc32(f"{name}{e}{t:.1f}{length}".encode()))  # the same on a rerun
                clip = simulate.degrade(sound[a:a + length * RATE].astype(np.float32) / 32768,
                                        simulate.CONDITIONS[name], noise, room_bank, noises)
                answer = listen.identify(reference, clip)
                named[length] = answer.get("edition") if answer["sure"] else None
            f.write(json.dumps({"t": float(t), "named": named}) + "\n")
            f.flush()


def difference(e, start):
    """(seconds from a start until the first difference between the editions plays, its
    kind), or None when none plays before the film ends. A difference is sound only this
    edition has ("added"; 0 when the start is inside it), a splice ("cut"), or a timing
    jump of JUMP_USE or more ("jump")."""
    found = []
    c0 = int(start // listen.UNIQUE_CELL)
    previous = None  # shift of the last shared cell heard
    for c in range(c0, len(e.cells)):
        if e.cells[c] == 0:
            found.append((max(c * listen.UNIQUE_CELL - start, 0.0), "added"))
            break
        if e.cells[c] == 1:
            if previous is not None and abs(e.shift[c] - previous) > listen.SPLICE:
                found.append((c * listen.UNIQUE_CELL - start, "cut"))
                break
            previous = e.shift[c]
    j = e.jumps
    usable = (np.abs(j[:, 3] - j[:, 2]) >= listen.JUMP_USE) & (j[:, 0] > start)
    if usable.any():
        found.append((float(j[usable, 0].min()) - start, "jump"))
    return min(found) if found else None


def edition_times(reference, runs):
    """(edition, start, tool seconds or None, first difference or None, wrong) for starts
    every three window steps. A window answered again replaces its earlier answer."""
    out = []
    for header, rows in runs:
        e, truth = header["edition"], reference.editions[header["edition"]]
        named = {round(r["t"], 1): r["named"] for r in rows}
        step = header["step"]
        for s in np.arange(0, header["duration"] - 60, 3 * step):
            tool, wrong = None, False
            t = s + step
            while t <= header["duration"]:
                heard = t - s
                if heard < LENGTHS[0]:
                    t += step
                    continue
                length = max(n for n in LENGTHS if n <= min(heard, LENGTHS[-1]))
                label = named.get(round(t, 1), {}).get(str(length))
                if label is not None:
                    tool, wrong = heard, label != truth.label
                    break
                t += step
            out.append((e, float(s), tool, difference(truth, s), wrong))
    return out


def _stats(values, censored=0):
    """Listening-time summary; recordings never answered count as infinitely slow in the percentiles."""
    v = np.array(values, float)
    if not len(v):
        return {"n": censored, "never": censored}
    w = np.concatenate([v, np.full(censored, np.inf)])
    q = lambda p: float(np.percentile(w, p, method="inverted_cdf"))
    return {"n": len(w), "min": float(v.min()), "median": q(50), "mean": float(v.mean()),
            "p90": q(90), "p95": q(95), "p99": q(99), "max": float(v.max()), "never": censored}


def _row(name, st, unit=1.0):
    f = lambda x: "never" if x == np.inf else (f"{x / unit:.0f}" if unit == 1 else f"{x / unit:.1f}")
    if "min" not in st:
        return f"| {name} | {st['n']} | | | | | | | | {st['never']} |"
    return (f"| {name} | {st['n']} | {f(st['min'])} | {f(st['median'])} | {f(st['mean'])} | {f(st['p90'])} | "
            f"{f(st['p95'])} | {f(st['p99'])} | {f(st['max'])} | {st['never']} |")


HEAD = "| {} | starts | min | median | mean | p90 | p95 | p99 | max | never |\n|---|---|---|---|---|---|---|---|---|---|"


def report(reference, first_paths, edition_paths):
    label = lambda e: f"{reference.editions[e].film} {reference.editions[e].label}"
    rows = [json.loads(line) for path in first_paths for line in open(path)]
    print(f"## Film and place: seconds of listening to the first sure answer\n\nwrong: "
          f"{sum(r['wrong'] is not None for r in rows)} of {len(rows)}; never = not sure within {LIMIT} s\n")
    for title, key in [("Condition", lambda r: r["cond"]), ("Edition", lambda r: label(r["edition"]))]:
        print(HEAD.format(title))
        for g in sorted({key(r) for r in rows}, key=lambda g: (g != "clean", g)):
            sel = [r for r in rows if key(r) == g]
            print(_row(g, _stats([r["sure"] for r in sel if r["sure"]], sum(not r["sure"] for r in sel))))
        print()
    print(_row("all", _stats([r["sure"] for r in rows if r["sure"]], sum(not r["sure"] for r in rows))))
    print("\n## Edition: seconds of listening after the first difference until it is named\n")
    print("Starts with no difference before the film ends are left out; never = a difference played "
          "but the edition was not named before the film ended.\n")
    runs = {}
    for path in edition_paths:
        lines = [json.loads(line) for line in open(path)]
        runs.setdefault(lines[0]["cond"], []).append((lines[0], lines[1:]))
    for cond, group in sorted(runs.items()):
        times = [t for header, lines in sorted(group, key=lambda x: x[0]["edition"])
                 for t in edition_times(reference, [(header, lines)])]
        heard = [(e, tool, first, wrong) for e, _, tool, first, wrong in times if first is not None]
        print(f"### {cond}\n\nwindows every {group[0][0]['step']:.0f} s, the first after {LENGTHS[0]} s of listening; "
              f"wrong editions named: {sum(w for *_, w in times)}; starts with no difference: {len(times) - len(heard)}\n")
        for title, key in [("Edition", lambda h: label(h[0])), ("First difference", lambda h: h[2][1])]:
            print(HEAD.format(title))
            for g in sorted({key(h) for h in heard}):
                print(_row(g, _row_stats([h for h in heard if key(h) == g])))
            print()
        print(_row("all", _row_stats(heard)) + "\n")


def difference_report(reference, paths):
    """Seconds from the first sound of each difference that the editions do not share
    until the edition is named, by room, kind and size, and for jumps under 2 s the
    soonest the timing check can see them: PART seconds after the timing holds again."""
    rows = [json.loads(line) for path in paths for line in open(path)]
    print("\n## Edition: seconds after each difference until it is named\n")
    print(f"never = not named within {AFTER} s; soonest = median seconds until PART s past where the timing "
          "holds again, for jumps under 2 s\n")

    def soonest(r):
        j = reference.editions[r["edition"]].jumps
        row = j[np.abs(j[:, 0] - r["parts"]) < 0.01]
        # an added scene names the edition by its own sound, long before the scene ends
        return float(row[0, 1] + listen.PART - r["begins"]) if len(row) and 0 < r["jump"] < 2 else None
    size = lambda r: ("sound only one edition has" if r["kind"] == "own sound" else
                      "jump under 0.1 s" if r["jump"] < 0.1 else "jump 0.1 to 0.25 s" if r["jump"] < listen.BIG_JUMP else
                      "jump 0.25 to 2 s" if r["jump"] < 2 else "added or removed scene (2 s or more)")
    for cond in sorted({r["cond"] for r in rows}):
        sel = [r for r in rows if r["cond"] == cond]
        print(f"### {cond}\n\nwrong editions named: {sum(r['wrong'] is not None for r in sel)} of {len(sel)}\n")
        print(HEAD.format("Difference").replace("starts", "differences").replace("never |", "never | soonest |")
              .replace("|\n|", "|\n|---|", 1))
        for g in sorted({size(r) for r in sel}):
            group = [r for r in sel if size(r) == g and r["wrong"] is None]
            limits = [v for v in map(soonest, group) if v is not None]
            print(_row(g, _stats([max(r["named"], 0) for r in group if r["named"] is not None],
                                 sum(r["named"] is None for r in group))) + (f" {np.median(limits):.0f} |" if limits else " |"))
        group = [r for r in sel if r["wrong"] is None]
        print(_row("all", _stats([max(r["named"], 0) for r in group if r["named"] is not None],
                                 sum(r["named"] is None for r in group))) + " |\n")


def _row_stats(heard):
    """Listening-time summary of (edition, tool seconds, first difference, wrong) rows, from the difference."""
    return _stats([max(tool - first[0], 0.0) for _, tool, first, wrong in heard if tool is not None and not wrong],
                  sum(tool is None for _, tool, _, _ in heard))


def main():
    mode = sys.argv[1]
    reference = listen.Reference(sys.argv[2])
    if mode == "first":
        first(reference, *sys.argv[3:7], int(sys.argv[7]), sys.argv[8])
    elif mode == "difference":
        difference_run(reference, *sys.argv[3:9])
    elif mode == "edition":
        option = lambda flag, default: type(default)(sys.argv[sys.argv.index(flag) + 1]) if flag in sys.argv else default
        edition(reference, *sys.argv[3:6], sys.argv[6], int(sys.argv[7]), sys.argv[8], option("--check", 0), option("--step", STEP),
                "--redo-jumps" in sys.argv)
    else:
        report(reference, sys.argv[3].split(","), sys.argv[4].split(","))
        if len(sys.argv) > 5:
            difference_report(reference, sys.argv[5].split(","))


if __name__ == "__main__":
    main()
