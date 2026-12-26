"""Find where a few seconds of film audio, heard through a microphone, sit in each edition.

Each edition is stored as the peaks of its spectrogram: the loudest points in
small patches of time and frequency, which survive room echo, background noise
and small speakers better than anything else in the sound. A recording is
matched by sliding its own peaks along every edition and counting how many land
on, or right next to, the edition's peaks. The best places are then checked
against the same place shifted by a fraction of a second: a true match is a
sharp spike, while music or noise that merely resembles the recording scores
about as well at any shift.
"""

import subprocess
from dataclasses import dataclass

import numba
import numpy as np
from scipy import ndimage, signal

SAMPLE_RATE = 16000          # rate recordings and films are decoded at
ANALYSIS_RATE = 8000         # rate the spectrogram is taken at
FFT_SIZE = 512               # 64 ms window
HOP = 128                    # 16 ms between frames
FRAME_SECONDS = HOP / ANALYSIS_RATE
LOW_BIN = 16                 # 250 Hz: small speakers reproduce little below this
HIGH_BIN = 243               # 3.8 kHz: rooms and phone microphones keep little above this
BINS = HIGH_BIN - LOW_BIN
WORDS = (BINS + 63) // 64    # 64-bit words per frame of a bitmap
PEAK_TIME = 2                # a peak is the loudest point within +-2 frames
PEAK_FREQUENCY = 4           # and +-4 bins
MIN_LEVEL = 1.0              # above its frame's smoothed spectrum, in log units

COARSE_STRIDE = 4            # the first pass tries every fourth frame...
COARSE_PEAKS = 600           # ...with at most this many of the recording's strongest peaks
SHORTLIST = 40               # places per edition the first pass hands to the second
NULL_SHIFTS = np.r_[-40:-7:3, 8:41:3]  # frames the second pass shifts by to judge sharpness
EDGE = int(20 / FRAME_SECONDS)         # silence around each edition, so a recording may run off either end


def decode(path: str, stream: int | None = None, start: float | None = None,
           duration: float | None = None) -> np.ndarray:
    """Decode an audio stream of any file ffmpeg reads to mono float samples.

    Samples follow the stream's timestamps, as a player does: where the stream jumps,
    such as at the join between the two discs of an extended edition, silence is
    added or overlapping sound dropped, rather than the sound running on early or late."""
    command = ["ffmpeg", "-v", "error", "-nostdin"]
    if start is not None:
        command += ["-ss", str(start)]
    if duration is not None:
        command += ["-t", str(duration)]
    command += ["-i", path, "-map", f"0:a:{stream or 0}", "-af", "aresample=async=1:min_hard_comp=0.01:first_pts=0",
                "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "s16le", "-"]
    result = subprocess.run(command, capture_output=True, check=True)
    return np.frombuffer(result.stdout, np.int16).astype(np.float32) / 32768


def spectrogram(samples: np.ndarray) -> np.ndarray:
    """Log magnitude by frame and bin, with each frame's slow spectral tilt removed
    so that the colour of a speaker or room does not move the peaks."""
    x = signal.resample_poly(samples, ANALYSIS_RATE, SAMPLE_RATE).astype(np.float32)
    if len(x) < FFT_SIZE:
        x = np.pad(x, (0, FFT_SIZE - len(x)))
    frames = np.lib.stride_tricks.sliding_window_view(x, FFT_SIZE)[::HOP]
    spectrum = np.abs(np.fft.rfft(frames * np.hanning(FFT_SIZE).astype(np.float32), axis=1))
    level = np.log(spectrum[:, LOW_BIN:HIGH_BIN].astype(np.float32) + 1e-4)
    return level - ndimage.uniform_filter1d(level, 31, axis=1, mode="nearest")


def peaks(level: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Frame, bin and strength of every local maximum of a spectrogram."""
    size = (2 * PEAK_TIME + 1, 2 * PEAK_FREQUENCY + 1)
    is_peak = (level == ndimage.maximum_filter(level, size=size, mode="nearest")) & (level > MIN_LEVEL)
    frame, bin_ = np.nonzero(is_peak)
    return frame.astype(np.int32), bin_.astype(np.int16), level[frame, bin_]


def film_peaks(samples: np.ndarray, chunk_seconds: int = 600) -> tuple[np.ndarray, np.ndarray]:
    """Peaks of a whole film, taken in overlapping chunks to bound memory."""
    chunk = chunk_seconds * SAMPLE_RATE
    overlap = 5 * SAMPLE_RATE
    hop = HOP * SAMPLE_RATE // ANALYSIS_RATE
    frames, bins = [], []
    for start in range(0, len(samples), chunk):
        frame, bin_, _ = peaks(spectrogram(samples[start:start + chunk + overlap]))
        if start + chunk < len(samples):
            keep = frame < chunk // hop
            frame, bin_ = frame[keep], bin_[keep]
        frames.append(frame + start // hop)
        bins.append(bin_)
    return np.concatenate(frames), np.concatenate(bins)


@numba.njit(cache=True)
def _bitmap(frames, bins, length, spread_time, spread_bin):
    """Pack peaks into WORDS 64-bit words per frame, each spread over its neighbours."""
    out = np.zeros((WORDS, length), np.uint64)
    for k in range(len(frames)):
        for dt in range(-spread_time, spread_time + 1):
            t = frames[k] + dt
            if t < 0 or t >= length:
                continue
            for df in range(-spread_bin, spread_bin + 1):
                b = bins[k] + df
                if b < 0 or b >= BINS:
                    continue
                out[b >> 6, t] |= np.uint64(1) << np.uint64(b & 63)
    return out


def bitmap(frames: np.ndarray, bins: np.ndarray, length: int, spread_time: int = 0,
           spread_bin: int = 0) -> np.ndarray:
    return _bitmap(frames.astype(np.int64), bins.astype(np.int64), length, spread_time, spread_bin)


@numba.njit(inline="always")
def _popcount(x):
    x = x - ((x >> np.uint64(1)) & np.uint64(0x5555555555555555))
    x = (x & np.uint64(0x3333333333333333)) + ((x >> np.uint64(2)) & np.uint64(0x3333333333333333))
    x = (x + (x >> np.uint64(4))) & np.uint64(0x0F0F0F0F0F0F0F0F)
    return (x * np.uint64(0x0101010101010101)) >> np.uint64(56)


@numba.njit(parallel=True, cache=True)
def _correlate(reference, frame, word, mask, length, stride):
    """For every stride-th offset, how many of the recording's peaks land on the reference's."""
    offsets = (reference.shape[1] - length) // stride + 1
    out = np.zeros(max(offsets, 0), np.int32)
    block = 4096
    for b in numba.prange((offsets + block - 1) // block):
        first = b * block
        last = min(offsets, first + block)
        total = np.zeros(last - first, np.int32)
        for e in range(len(frame)):
            f, w, m = frame[e], word[e], mask[e]
            for k in range(first, last):
                total[k - first] += _popcount(reference[w, k * stride + f] & m)
        out[first:last] = total
    return out


def _entries(packed: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The non-empty (frame, word) cells of a recording's bitmap, and their bits."""
    word, frame = np.nonzero(packed)
    return frame.astype(np.int64), word.astype(np.int64), packed[word, frame]


@dataclass
class Match:
    edition: int         # index into the reference's editions
    frame: int           # frame of the edition the recording starts at
    sharpness: float     # how far the hits stand above the same place shifted; the confidence

    @property
    def seconds(self) -> float:
        return self.frame * FRAME_SECONDS


class Matcher:
    """Searches every edition for a recording."""

    def __init__(self, edition_peaks: list[tuple[np.ndarray, np.ndarray]]):
        self.fine, self.coarse, self.coverage = [], [], []
        for frames, bins in edition_peaks:
            # bitmaps run EDGE frames past each end: a recording that starts before the film
            # or runs on past its last sound must still be tried where it belongs
            frames = frames.astype(np.int64) + EDGE
            length = int(frames.max()) + 1 + EDGE
            self.fine.append(bitmap(frames, bins, length, 1, 1))
            coarse = bitmap(frames, bins, length, 2, 1)
            self.coarse.append(coarse)
            occupied = np.bitwise_count(coarse).sum(0, dtype=np.int64)
            self.coverage.append(np.r_[0, np.cumsum(occupied)])

    def _shortlist(self, frames, bins, strength, length, editions, shortlist, cap):
        if len(frames) > cap:
            keep = np.sort(np.argpartition(-strength, cap)[:cap])
            frames, bins = frames[keep], bins[keep]
        frame, word, mask = _entries(bitmap(frames, bins, length))
        places = []
        for edition in editions:
            reference = self.coarse[edition]
            hits = _correlate(reference, frame, word, mask, length, COARSE_STRIDE).astype(np.float64)
            if len(hits) == 0:
                continue
            offsets = np.arange(len(hits)) * COARSE_STRIDE
            # hits expected by chance where the edition is busy, per peak of the recording
            chance = (self.coverage[edition][offsets + length] - self.coverage[edition][offsets]) / (length * BINS)
            excess = hits / len(frames) - chance
            best = np.argpartition(-excess, min(shortlist, len(excess)) - 1)[:shortlist]
            places += [(edition, int(offsets[k]) - EDGE) for k in best]
        return places

    def _hits(self, edition, entries, offsets):
        """Hits at each of the edition's frames in offsets."""
        frame, word, mask = entries
        reference = self.fine[edition]
        columns = offsets[:, None] + EDGE + frame[None, :]
        inside = (columns >= 0) & (columns < reference.shape[1])
        cells = reference[word[None, :], np.clip(columns, 0, reference.shape[1] - 1)] & mask[None, :]
        return (np.bitwise_count(cells) * inside).sum(1)

    def _confirm(self, edition, start, entries, reach=4):
        near = np.arange(start - reach, start + reach + 1)
        hits = self._hits(edition, entries, near)
        best = int(np.argmax(hits))
        frame = int(near[best])
        shifted = self._hits(edition, entries, frame + NULL_SHIFTS).astype(np.float64)
        spread = max(shifted.std(), np.sqrt(max(shifted.mean(), 1.0)))
        return Match(edition, frame, float((hits[best] - shifted.mean()) / spread))

    def _prepare(self, samples):
        level = spectrogram(samples)
        frames, bins, strength = peaks(level)
        return frames, bins, strength, level.shape[0]

    def search(self, samples: np.ndarray, editions=None, shortlist: int = SHORTLIST,
               cap: int = COARSE_PEAKS) -> list[Match]:
        """Every place the recording may come from, most confident first."""
        frames, bins, strength, length = self._prepare(samples)
        if len(frames) == 0:
            return []
        entries = _entries(bitmap(frames, bins, length))
        editions = range(len(self.coarse)) if editions is None else editions
        matches: list[Match] = []
        for edition, start in self._shortlist(frames, bins, strength, length, editions, shortlist, cap):
            if any(m.edition == edition and abs(m.frame - start) <= COARSE_STRIDE + 1 for m in matches):
                continue
            matches.append(self._confirm(edition, start, entries))
        matches.sort(key=lambda m: -m.sharpness)
        return matches

    def locate(self, samples: np.ndarray, edition: int, guesses: list[float], reach: int = 6) -> tuple[float, float]:
        """Where in an edition the recording lines up best, in seconds to a fraction of a
        frame, searching `reach` frames either side of each guess (seconds); and how
        sharply it matches there. The hit count peaks over about three frames, so the
        top three give the peak between frames."""
        frames, bins, _, length = self._prepare(samples)
        if len(frames) == 0:
            return guesses[0], 0.0
        entries = _entries(bitmap(frames, bins, length))
        near = np.unique(np.concatenate([np.arange(g - reach, g + reach + 1) for g in
                                         (int(round(x / FRAME_SECONDS)) for x in guesses)]))
        hits = self._hits(edition, entries, near).astype(np.float64)
        best = int(np.argmax(hits))
        step = 0.0
        if 0 < best < len(near) - 1 and near[best + 1] - near[best - 1] == 2:
            curve = hits[best - 1] - 2 * hits[best] + hits[best + 1]
            step = 0.5 * (hits[best - 1] - hits[best + 1]) / curve if curve < 0 else 0.0
        shifted = self._hits(edition, entries, near[best] + NULL_SHIFTS).astype(np.float64)
        spread = max(shifted.std(), np.sqrt(max(shifted.mean(), 1.0)))
        return (near[best] + step) * FRAME_SECONDS, float((hits[best] - shifted.mean()) / spread)

    def confirm(self, samples: np.ndarray, places: list[tuple[int, int]]) -> list[Match]:
        """How sharply the recording matches each (edition, frame), looking a few frames either side."""
        frames, bins, _, length = self._prepare(samples)
        if len(frames) == 0:
            return [Match(edition, frame, 0.0) for edition, frame in places]
        entries = _entries(bitmap(frames, bins, length))
        return [self._confirm(edition, frame, entries) for edition, frame in places]
