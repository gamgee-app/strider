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
  report    Tables of the listening times, with the earliest the audio allows:
            from the map, the first moment the sound heard includes sound only
            this edition has or a splice, plus one second to hear it.

Usage:
  python tests/audio/timing.py first REFERENCE PCMS TALK PARTY CONDITIONS PER_EDITION OUT.jsonl
  python tests/audio/timing.py edition REFERENCE PCMS TALK PARTY CONDITION EDITION OUT.jsonl [--check N] [--step S] [--redo-jumps]
  python tests/audio/timing.py report REFERENCE FIRST.jsonl[,...] EDITION.jsonl[,...]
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
EVIDENCE = 1.0      # seconds of edition-only sound, or sound past a splice, the earliest point allows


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


def earliest(e, start):
    """Seconds from a start until the sound heard can prove the edition, by the map and
    the timing jumps: the first cell only this edition has, the first splice, or the
    first jump with sound heard before it, plus EVIDENCE to hear it."""
    found = []
    c0 = int(start // listen.UNIQUE_CELL)
    previous = None  # shift of the last shared cell heard
    for c in range(c0, len(e.cells)):
        if e.cells[c] == 0:
            found.append(max(c * listen.UNIQUE_CELL - start, 0) + EVIDENCE)
            break
        if e.cells[c] == 1:
            if previous is not None and abs(e.shift[c] - previous) > listen.SPLICE:
                found.append(c * listen.UNIQUE_CELL - start + EVIDENCE)
                break
            previous = e.shift[c]
    j = e.jumps
    usable = (np.abs(j[:, 3] - j[:, 2]) >= listen.JUMP_USE) & (j[:, 0] - start >= EVIDENCE)
    if usable.any():
        found.append(float(j[usable, 1].min()) - start + EVIDENCE)
    return min(found) if found else None


def edition_times(reference, runs):
    """(edition, start, tool seconds or None, earliest seconds or None, wrong) for starts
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
            out.append((e, float(s), tool, earliest(truth, s), wrong))
    return out


def by_rule(e, start, reference_edition_index, reference):
    """Seconds from a start until the map rule identify uses (evidence over the
    latest 20 s) finds evidence, on perfect audio, checked every second; None if never."""
    for heard in np.arange(LENGTHS[0], len(e.cells) * listen.UNIQUE_CELL - start, 1.0):
        span = min(heard, listen.HEARD_MAX)
        if reference.evidence(reference_edition_index, start + heard - span, span):
            return float(heard)
    return None


def _stats(values, censored=0):
    """Listening-time summary; recordings never answered count as infinitely slow in the percentiles."""
    v = np.array(values, float)
    if not len(v):
        return {"n": censored, "never": censored}
    w = np.concatenate([v, np.full(censored, np.inf)])
    q = lambda p: float(np.percentile(w, p, method="inverted_cdf"))
    return {"n": len(w), "min": float(v.min()), "median": q(50), "mean": float(v.mean()),
            "p90": q(90), "p95": q(95), "max": float(v.max()), "never": censored}


def _row(name, st, unit=1.0):
    f = lambda x: "never" if x == np.inf else (f"{x / unit:.0f}" if unit == 1 else f"{x / unit:.1f}")
    if "min" not in st:
        return f"| {name} | {st['n']} | | | | | | | {st['never']} |"
    return (f"| {name} | {st['n']} | {f(st['min'])} | {f(st['median'])} | {f(st['mean'])} | {f(st['p90'])} | "
            f"{f(st['p95'])} | {f(st['max'])} | {st['never']} |")


HEAD = "| {} | starts | min | median | mean | p90 | p95 | max | never |\n|---|---|---|---|---|---|---|---|---|"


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
    print("\n## Edition: minutes of listening until it is named\n")
    runs = {}
    for path in edition_paths:
        lines = [json.loads(line) for line in open(path)]
        runs.setdefault(lines[0]["cond"], []).append((lines[0], lines[1:]))
    limits = {}
    for cond, group in sorted(runs.items()):
        print(f"### {cond}\n")
        print(HEAD.format("Edition"))
        everything, wrong = [], 0
        for header, lines in sorted(group, key=lambda x: x[0]["edition"]):
            times = edition_times(reference, [(header, lines)])
            wrong += sum(w for *_, w in times)
            tool = [t for _, _, t, _, w in times if t is not None and not w]
            print(_row(label(header["edition"]), _stats(tool, sum(t is None for _, _, t, _, _ in times)), 60))
            everything += times
            limits[header["edition"]] = header
        tool = [t for _, _, t, _, w in everything if t is not None and not w]
        print(_row("all", _stats(tool, sum(t is None for _, _, t, _, _ in everything)), 60))
        print(f"\nwrong editions named: {wrong}\n")
    for title, fn in [("Earliest the audio allows (map)", lambda e, s: earliest(reference.editions[e], s)),
                      ("Map rule on perfect audio", lambda e, s: by_rule(reference.editions[e], s, e, reference))]:
        print(f"### {title}\n\n" + HEAD.format("Edition"))
        pooled, never = [], 0
        for e in sorted(limits):
            step = limits[e]["step"] if title.startswith("Earliest") else 12.0
            values = [fn(e, s) for s in np.arange(0, limits[e]["duration"] - 60, 12.0)]
            ok = [v for v in values if v is not None]
            pooled += ok; never += len(values) - len(ok)
            print(_row(label(e), _stats(ok, len(values) - len(ok)), 60))
        print(_row("all", _stats(pooled, never), 60) + "\n")


def main():
    mode = sys.argv[1]
    reference = listen.Reference(sys.argv[2])
    if mode == "first":
        first(reference, *sys.argv[3:7], int(sys.argv[7]), sys.argv[8])
    elif mode == "edition":
        option = lambda flag, default: type(default)(sys.argv[sys.argv.index(flag) + 1]) if flag in sys.argv else default
        edition(reference, *sys.argv[3:6], sys.argv[6], int(sys.argv[7]), sys.argv[8], option("--check", 0), option("--step", STEP),
                "--redo-jumps" in sys.argv)
    else:
        report(reference, sys.argv[3].split(","), sys.argv[4].split(","))


if __name__ == "__main__":
    main()
