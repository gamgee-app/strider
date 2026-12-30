"""Measure identify on simulated microphone recordings of the films.

Each case is a stretch of a film, put through a room, speaker and noise (see
simulate.py), then answered after 2, 3, 4 ... 15 seconds of listening, as the
listen command would. A case is judged at every length:

  wrong     sure, but the film is wrong, the position is off by more than
            MAX_ERROR in every edition named, or the named edition is wrong
  placed    sure, film right, position right (edition named or not)
  edition   placed and the right edition named

Usage: python tests/audio/evaluate.py REFERENCE CASES.npz OUT.json
CASES.npz holds data (n, samples), cond, edition (index into the reference),
start (seconds); edition -1 marks a recording with no film in it, where any sure answer is wrong."""

import json
import sys
import time
from collections import defaultdict

import numpy as np

from movie_edition_comparer import audio, listen

LENGTHS = [2, 3, 4, 6, 8, 10, 12, 15]
MAX_ERROR = 0.1  # seconds; a frame of film is 0.042


def judge(reference, answer, edition, start):
    """Whether a sure answer is right, given the case's true edition and start."""
    if not answer["sure"]:
        return "unsure"
    if edition < 0:  # a recording with no film in it
        return "wrong"
    truth = reference.editions[edition]
    if answer["film"] != truth.film:
        return "wrong"
    if answer["edition"] is not None and answer["edition"] != truth.label:
        return "wrong"
    # The counterpart's place is right wherever either edition's side of the shared-sound
    # map puts this sound; across a splice there can be more than one such place.
    heard = answer["heard_seconds"]
    for place in answer["places"]:
        if place["edition"] == truth.label:
            ok = abs(place["position"] - start) <= MAX_ERROR
        else:
            twin = truth.counterpart
            # where the map cannot judge the sound, the timing jumps still give the shift on either side
            jumps = truth.jumps[(truth.jumps[:, 0] >= start - 1) & (truth.jumps[:, 1] <= start + heard + 1)]
            ok = any(abs(place["position"] - start - shift) <= MAX_ERROR
                     for shift in list(reference.shifts(edition, start, heard)) + list(jumps[:, 2]) + list(jumps[:, 3])) or \
                any(abs(start - place["position"] - shift) <= MAX_ERROR
                    for shift in reference.shifts(twin, place["position"], heard))
        if not ok:
            return "wrong"
    return "edition" if answer["edition"] == truth.label else "placed"


def main():
    reference = listen.Reference(sys.argv[1])
    cases = np.load(sys.argv[2])
    lengths = [n for n in LENGTHS if n * audio.SAMPLE_RATE <= cases["data"].shape[1]]
    results = []
    times = []
    for k in range(len(cases["cond"])):
        samples = cases["data"][k]
        edition, start = int(cases["edition"][k]), float(cases["start"][k])
        verdicts, answers = [], []
        for n in lengths:
            began = time.perf_counter()
            answer = listen.identify(reference, samples[: n * audio.SAMPLE_RATE])
            times.append((n, time.perf_counter() - began))
            verdict = judge(reference, answer, edition, start)
            verdicts.append(verdict)
            answers.append(answer)
            if verdict == "wrong":
                print("WRONG", cases["cond"][k], reference.editions[edition].label, start, n, json.dumps(answer), flush=True)
        results.append({"cond": str(cases["cond"][k]), "edition": edition, "start": start, "verdicts": verdicts,
                        "answers": answers})
        if k % 50 == 0:
            print(k, "cases", flush=True)
    summary = defaultdict(dict)
    for cond in sorted({r["cond"] for r in results}):
        rows = [r for r in results if r["cond"] == cond]
        for i, n in enumerate(lengths):
            v = [r["verdicts"][i] for r in rows]
            summary[cond][n] = {key: v.count(key) / len(v) for key in ("wrong", "unsure", "placed", "edition")}
    by_length = defaultdict(list)
    for n, t in times:
        by_length[n].append(t)
    out = {"lengths": lengths, "summary": summary, "results": results,
           "seconds_to_answer": {n: [float(np.median(t)), float(np.percentile(t, 95))] for n, t in by_length.items()}}
    json.dump(out, open(sys.argv[3], "w"), indent=1)
    for cond, row in summary.items():
        cells = "  ".join(f"{n}s {row[n]['placed'] + row[n]['edition']:4.0%}/{row[n]['wrong']:.0%}" for n in lengths)
        print(f"{cond:22s} sure&right/wrong: {cells}")
    print("seconds to answer (median, p95) by length:", out["seconds_to_answer"])


if __name__ == "__main__":
    main()
