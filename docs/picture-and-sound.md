# Finding differences by picture, by sound, or by both

`strider compare` finds where two editions differ by their pictures (the frame hashes and block averages). With
`--detect audio` it finds where they differ by their sound instead, and with `--detect both` it reports both,
each row saying which found it:

```sh
uv run strider compare --db fellowship.db --edition-a theatrical --edition-b extended --with-averages \
    --detect both --audio-reference lotr.npz --audio-film "The Fellowship of the Ring"
```

The sound comes from the reference `strider audio-reference` builds for the listener (see `docs/audio.md` on
master): its map of 2-second cells of sound shared with the other edition or heard only in one, and the timing
jumps found by cross-correlating the two waveforms. A jump forward is sound `added` in edition B, a jump back is
sound `removed`, and sound only one edition has where the timing does not jump is `remixed`: the same stretch of
film carrying other sound. A jump changes the length to the millisecond, but is placed only within the second
or two where the waveforms stop lining up, so a sound row's ends are a second or two wide of the cut. Jumps
under half a frame are left out. `--audio-editions` names the editions in the reference when their database
names differ, as `theatrical_uhd_remux` does.

`both` is every place either finds. A sound difference is the same place as a picture difference when the two
are within a second of each other on both editions, or when they change the length by the same amount, to the
frame, within 30 seconds: the score often runs on over an added shot and takes up the added time at the end of
a phrase. The picture's rows then stand for the place, marked `both`, since they place it to the frame. Every
other row is marked `picture` or `sound`.

## Where the two agree

Theatrical against extended, 4K remuxes, before the end credits. Picture differences a second apart are one
place, as are a picture and a sound difference joined as above.

| Film | Places | Found by both | of which the same length to the frame | Picture only | Sound only |
|---|---|---|---|---|---|
| The Fellowship of the Ring | 66 | 35 | 32 | 22 | 9 |
| The Two Towers | 60 | 43 | 39 | 10 | 7 |
| The Return of the King | 51 | 47 | 44 | 2 | 2 |

In the end credits the sound finds 40 places the picture does not (remixed music under the same cards), and the
picture finds 60 the sound does not, 51 of them in The Return of the King's sketch credits, where
the picture's own pairing is least sure (see master-invariant-compare.md).

Each kind of disagreement, checked by hand on the films:

- **New picture, same sound.** The Return of the King at 2:36:58 uses another take of Gandalf at the Black Gate
  over sound that matches the other edition at 0.99 to 1.00 (spectrograms, against 0.45 to 0.5 for unrelated
  sound). The Fellowship's Moria gate shots at 1:44:05 are the same.
- **One-frame picture trims under unbroken sound.** At 1:12:33 in The Fellowship the extended picture slips a
  frame ahead, then three back, then level within eight seconds, frame by frame on thumbnails, while its sound
  runs on 4 ms from the theatrical's throughout. 14 of the 22 Fellowship picture-only places are 1 or 2 frames.
- **Remixed sound over the same picture.** At 2:11:28 in The Fellowship the Uruk-hai chase is the same picture
  in both, and the sound matches at only 0.51 to 0.67. Over the prologue (5:10 to 6:03) part of the extended
  sound is laid 183 ms later than the theatrical's while the picture does not move.
- **Sound moved by a frame, picture not.** The Two Towers' extended sound sits 21 ms after its picture
  against the theatrical, and at 1-frame sound jumps (6:15, 7:59, 14:07 and others) it flips to 20 ms before:
  half a frame either way, which whole frames of picture cannot show.
- **The same edit, cut in another place.** In 60 of the 125 places both find, one end of the sound's
  difference lies more than 5 seconds from the picture's. At 2:44:20 in The Fellowship the extended adds 7.9 s
  of picture, but its sound runs on as the theatrical's (waveforms alike at 0.97 to 0.99) and adds its 7.6 s
  about 20 seconds later. At 2:22:53 the picture removes 81 frames, the sound 106 frames 15 seconds later.
  10 of the 125 change the length by different amounts, where several edits sit close together and the sound
  and picture are cut at different points among them.
