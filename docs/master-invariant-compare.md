# Comparing editions whatever the master

A summary of the work on the `master-invariant-compare` branch (October–November 2026).

## The aim

Compare two releases of a film so that the master they were made from does not matter:

- the same edition from a different master should show almost no differences in where frames sit;
- results between different editions should be alike whichever masters are compared;
- only the stored picture hashes and block averages are used, with no new features read from the films.

## Position is not picture

A link between two frames says they are at the same point in the film, carrying the same footage. It does
not say they look the same. A remaster that recolours a scene (Arwen's vision, for one) is a real
difference, and is reported as one. Alignment (which frame corresponds to which) is kept apart from how
different the linked frames look.

## How frames are placed

1. **Hashes** line the releases up where the pictures hash alike.
2. **Structure check.** Each frame's inner 14×14 block averages and their gradients, each z-scored within
   the frame, so that brightness, contrast and grade drop out. Two frames are the same footage when their
   structures are within `SAME_STRUCTURE` (0.35). Links are moved up to two frames, unlinked when too far
   apart, and grown along runs that agree.
3. **Pairing stretches.** Only links placed beyond doubt are kept as fences: the same frame, or a picture
   clearly nearer its partner (under 0.8×) than the frames either side. Each stretch between two fences
   is then paired as a whole, as the pairing that keeps the order and is most alike in all (a heaviest
   rising chain), so where a difference starts and ends is settled by every frame either side of it.
   - Each frame's candidates are its 16 nearest frames on the other side, and the frame at either
     fence's offset. A pair at a fence's offset counts as slightly nearer (1% of the limit), so a still
     shot, where every frame is as near as the next by noise alone, runs on at the offset of the shots
     around it instead of drifting.
   - A frame may be paired at up to 1.6× the usual limit when it is clearly nearer its partner than the
     frames either side, or keeps a fence's offset, as regraded footage does (Arwen's vision, between
     masters, sits at 1.1–1.5× the limit).
   - Footage that moved is set aside while stretches are paired, and kept where nothing else took it;
     what is left unpaired on both sides is linked as moved when it runs on for at least 12 frames.
4. **Looks apart.** Links whose grey pictures, after the film's tone curve, are far apart for their
   contrast are undone, unless they make a regraded shot of at least 240 frames. Two measures, each a
   median over ±6 links: the root mean square of the blocks' difference over the plainer picture's
   standard deviation (over 0.5), and the one inner block that differs most over the same (over 2). The
   second catches credit cards alike but for a name, which the structure cannot tell apart. Both limits
   are for two releases of one grade, where linked footage is a median 0.03 apart; for releases graded
   apart shot by shot (HDR against SDR, or another master: 0.33) they rise in proportion.
5. **Flat frames** (black and other flat pictures, standard deviation under 2) cannot be told from one
   another, so two flat frames are 0 apart. Runs of repeated flat frames are split into single frames so
   that black lines up with black. Flat frames are linked only frame for frame on from shared footage,
   at either end of it, and from the start and end of both films.

## How linked frames look: regraded

For each pair of releases, one tone curve over the whole film maps each grey level of one to the level the
other uses for it (the median per level, kept monotone). That absorbs one release being darker overall, or
an HDR release taken to SDR. What is left after the curve, averaged over about a second (±12 links), is how
far apart the frames look. Footage in the same place that is more than 6 grey levels apart is reported as
`regraded`; two encodes of one master sit near 0.6. Each reported row carries the value (`grey_apart`).

The kinds reported are added, removed, replaced (not the same footage), moved, reencoded (same footage,
same place, looking alike) and regraded.

## Results

Same edition, share of frames reported added, removed, replaced or moved (median):

| Releases compared | Hashes alone | Now |
|---|---|---|
| Same master | — | 0.2% |
| Same master, HDR vs SDR | — | 0.5% |
| Different masters | 53.1% | 0.7% |

Share of the film reported regraded (median):

| Releases compared | Regraded |
|---|---|
| Same master, both SDR or both HDR | 0.0% (at most 0.3%) |
| Same master, HDR vs SDR | 26% |
| Different masters | about 66% |

- Between the masters the film-wide tone curve is near identity: the remaster's changes are shot by shot.
  The largest is Arwen's vision, 54 grey levels apart over 1,211 frames from 1:40:22.
- The 26% for HDR vs SDR mixes the 4K and 1080p discs' own grades with error in the fixed HDR-to-SDR
  curve; this data cannot tell the two apart.

### Against an independent alignment

Theatrical against extended, scored frame for frame against an alignment made apart from Strider: every
frame of the 4K releases decoded to a 96×54 grey thumbnail, matched where unmistakable, and the gaps
aligned by dynamic programming on the thumbnails. A wrong place is a stretch reported added or removed
that is not (false), one not reported that is (missed), one whose ends are off (boundary), or footage
linked to the wrong frames (mislinked). Wrong places, with wrong frames in brackets:

| Film, before the end credits | Hashes alone | `--with-averages` before | Now |
|---|---|---|---|
| The Fellowship of the Ring | 458 (7,806) | 87 (3,279) | 35 (1,680) |
| The Two Towers | 318 (5,961) | 32 (1,325) | 13 (153) |
| The Return of the King | 426 (4,945) | 60 (3,094) | 26 (504) |

| End credits | Hashes alone | `--with-averages` before | Now |
|---|---|---|---|
| The Fellowship of the Ring | 39 (332) | 37 (4,932) | 32 (560) |
| The Two Towers | 7 (309) | 14 (819) | 2 (4) |
| The Return of the King | 220 (12,308) | 188 (8,617) | 274 (12,848) |

The Return of the King's credits are faint sketches crossing into one another under rolling names, where
the thumbnails themselves are at the edge of telling frames apart; most of what is left there is a few
frames' disagreement on where each card starts. What is left before the credits is mostly still shots a
frame or three apart, where one release repeats a frame and drops one later in the shot: the 16×16
averages tell those offsets apart by 0.002–0.009 a frame, too little against how many frames a shot
pairs.

Same edition on other releases of The Two Towers, share of frames reported added, removed, replaced,
moved or retimed (4K HDR theatrical or extended against each):

| Against | Hashes alone | `--with-averages` before | Now |
|---|---|---|---|
| its own tone-mapped SDR | 0.00% | 0.01% | 0.01% |
| the 1080p SDR Blu-ray | 88.2% | 0.10% | 0.18% |
| Amazon web (48 frames shorter at the start) | 88.5% | 1.13% | 0.72% |
| HONE web, extended | 77.7% | 1.05% | 1.04% |

Against the Blu-ray, Gandalf's white reveal at 0:43 is graded with three times the 4K's contrast, more
than the film's one tone curve allows for; about 130 frames there are reported replaced.

## Facts checked along the way

- The theatrical and extended end credits never match (other font sizes, and the extended has the fan club
  credits), so any link between them is false.
- The Two Towers extended remaster remux and hybrid (both FraMeSToR) carry 120 frames of black at 1:46:34
  (frames 153,307–153,426), the disc break, checked by eye. The 4K, BHD and HONE releases leave it out.
- The AMZN releases lack the first 48 frames of the disc releases.

## Still open

- The overnight analysis script gets the AMZN start offset backwards (and probably HONE's), which
  understates AMZN's agreement between editions in the earlier report.
- Not checked by eye: that logos and file endings differ genuinely, the 5 end-logo frames reported moved
  in the remaster vs VC-1 credits, and a 12-frame dissolve linked falsely at 1:21:30.
- Flat frames include white, so a white flash could be linked to black.
- Proposed, not approved: an edge-map feature, and scaling the structure check for comparing by averages
  alone.
- The Ithilien still is still reported as replaced.

## Where things are

- Code: `compare_hashes.py` (placing, regraded), `averages.py` (structure), `compare_averages.py`.
- Tests: `tests/test_check_by_averages.py`, `tests/test_regraded.py`.
- The databases are not in git; the structure and regrade are worked out from the stored block averages,
  so existing databases need no new hashing.
- A page showing the process: https://claude.ai/artifact/Uco1NzctXSsTxftFVfHyNV
