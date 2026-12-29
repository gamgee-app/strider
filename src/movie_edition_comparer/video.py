"""Cutting frames and clips out of an edition's video.

Seeking a video is not exact: a seek lands a few frames either side of
where it was asked to. A frame wanted by its index is placed by the frames
about it that are already hashed, the way hash_video finds where it left
off, so what is cut is the frame that was reported and not one near it.
"""

import os
import subprocess
from dataclasses import dataclass
from datetime import timedelta

import cv2
import ffmpeg
from numpy import ndarray
from progress.bar import Bar

from movie_edition_comparer.algorithms import hash_md5
from movie_edition_comparer.db import landmarks_near
from movie_edition_comparer.hash_video import MAX_SEEK_ERROR, seek_error, seek_to


@dataclass(frozen=True)
class Source:
    """One edition's video, and what to call it."""
    video: str
    label: str
    edition: str


# --- frames ------------------------------------------------------------------

def frame_filename(index: int) -> str:
    return f"frame_{index:012d}.png"


def extract_frame(cap, target: int, landmarks: list[tuple[int, str]],
                  max_error: int = MAX_SEEK_ERROR) -> tuple[ndarray | None, int | None]:
    """The frame at target, placed by the landmarks about it.

    Reads a stretch wide enough to hold the landmarks and the target
    however far the seek lands, and takes the frame that sits at the target
    once the landmarks say how far off it was. Given back with how far off
    that was -- or None, when the landmarks could not be found and the frame
    is whatever the seek happened to give.
    """
    indexes = [index for index, _ in landmarks] + [target]
    first = max(0, min(indexes) - max_error)
    last = max(indexes) + max_error

    cap.set(cv2.CAP_PROP_POS_FRAMES, first)
    frames = []
    for _ in range(last - first + 1):
        ret, frame = cap.read()
        frames.append(frame if ret else None)

    # Only the places a landmark could have been read need hashing.
    could_be = {index - first - error
                for index, _ in landmarks
                for error in range(-max_error, max_error + 1)}
    md5s = [hash_md5(frame) if place in could_be and frame is not None else None
            for place, frame in enumerate(frames)]

    error = seek_error(md5s, first, landmarks, max_error)
    place = target - first - (error or 0)
    return (frames[place] if 0 <= place < len(frames) else None), error


def extract_frames(video: str, indexes: list[int], output_dir: str,
                   db_path: str | None = None, edition: str | None = None) -> None:
    """Write the frames at these indexes as PNGs, skipping any already there.

    Placed by their neighbours when the edition's database is given;
    otherwise wherever the seek lands.
    """
    os.makedirs(output_dir, exist_ok=True)
    wanted = sorted(index for index in {max(0, index) for index in indexes}
                    if not os.path.isfile(os.path.join(output_dir, frame_filename(index))))
    if not wanted:
        return

    os.environ.setdefault("OPENCV_LOG_LEVEL", "SILENT")
    cap = cv2.VideoCapture(video)
    try:
        with Bar("Frames", max=len(wanted)) as bar:
            for index in wanted:
                if db_path and edition:
                    frame, error = extract_frame(cap, index, landmarks_near(db_path, edition, index))
                    if error is None:
                        print(f"\nFrame {index} could not be placed; saved as the seek found it")
                else:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, index)
                    ret, frame = cap.read()
                    frame = frame if ret else None
                if frame is not None:
                    cv2.imwrite(os.path.join(output_dir, frame_filename(index)), frame)
                bar.next()
    finally:
        cap.release()


# --- clips -------------------------------------------------------------------

def _filename_time(time: timedelta) -> str:
    return str(time).replace(":", ".")


def trim_video(video: str, label: str, index: int,
               start: timedelta, end: timedelta, output_dir: str) -> str:
    """A stretch of the video between two times, copied as it is.

    Cut on keyframes, so it starts a little before and ends a little after,
    but with the picture and sound untouched.
    """
    _, extension = os.path.splitext(video)
    filename = f"{output_dir}/{index}-{_filename_time(start)}-{_filename_time(end)}-{label}{extension}"
    if not os.path.isfile(filename):
        (
            ffmpeg
            .input(video)
            .output(filename, ss=start, to=end, c="copy")
            .run(quiet=True)
        )
    return filename


def clip_filename(start: int, count: int) -> str:
    return f"clip_{start:012d}_{start + count:012d}.mp4"


def clip_command(video: str, width: int, height: int, sound_from: float, count: int,
                 output: str, fps: float) -> list[str]:
    """The ffmpeg invocation that makes a 720p clip of the pictures piped to it.

    The pictures come in raw, as OpenCV decodes them, and are the clip's
    frames as they are. The sound is the film's own, from sound_from, the
    time the film gives its first picture, for as long as the pictures last.
    Timestamps are kept as the film has them (-copyts), so the sound is cut
    at that time whichever packet ffmpeg's seek lands on.
    """
    return [
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{width}x{height}", "-r", f"{fps}", "-i", "pipe:",
        "-ss", f"{max(0.0, sound_from - 10):.6f}", "-i", video,
        "-copyts", "-map", "0:v", "-map", "1:a:0?",
        "-vf", "scale=1280:-2",
        "-af", f"atrim=start={sound_from:.6f}:duration={count / fps:.6f},asetpts=PTS-STARTPTS",
        "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart",
        output,
    ]


def _video_start(video: str) -> float:
    """When the film's video starts, in seconds: OpenCV gives times from it."""
    stream = ffmpeg.probe(video, select_streams="v:0")["streams"][0]
    return float(stream.get("start_time", 0))


def extract_clip(video: str, start: int, count: int, output_dir: str, fps: float,
                 db_path: str, edition: str) -> str:
    """A clip of exactly the count frames from start, re-encoded at 720p.

    The frames are read here, the first placed by the frames about it as
    hashing places where it picks up, and handed to ffmpeg one by one. A
    frame's number turned into a time lands early on films whose frames are
    not evenly timed from zero, so ffmpeg is not trusted to find them.
    """
    os.makedirs(output_dir, exist_ok=True)
    output = os.path.join(output_dir, clip_filename(start, count))
    if count <= 0 or os.path.isfile(output):
        return output

    os.environ.setdefault("OPENCV_LOG_LEVEL", "SILENT")
    cap = cv2.VideoCapture(video)
    try:
        seek_to(cap, start, db_path, edition)
        ret, picture = cap.read()
        if not ret:
            return output
        sound_from = _video_start(video) + cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
        height, width = picture.shape[:2]
        command = clip_command(video, width, height, sound_from, count, output, fps)
        encoder = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        for _ in range(count):
            encoder.stdin.write(picture.tobytes())
            ret, picture = cap.read()
            if not ret:
                break
        _, errors = encoder.communicate()
        if encoder.returncode:
            raise subprocess.CalledProcessError(encoder.returncode, command, stderr=errors)
    finally:
        cap.release()
    return output


# --- everything reported -----------------------------------------------------

def cut_differences(pairs, a: Source, b: Source, db_path: str, output_dir: str,
                    padding: float, fps: float,
                    trim: bool, frames: bool, clips: bool) -> None:
    """Cut what was reported out of both videos.

    Each pair is a stretch of frames in edition a and the stretch it
    answers to in edition b, either of which may be empty. For each: the
    stretch and some padding copied out as it is, the frames either side of
    it and at each end of it, and a clip of exactly its frames.
    """
    def time(frame: int) -> timedelta:
        return timedelta(seconds=frame / fps)

    def edges(stretch) -> list[int]:
        """The frame before, the first, the last, and the frame after."""
        return [stretch.start - 1, stretch.start,
                stretch.start + stretch.count - 1, stretch.start + stretch.count]

    os.makedirs(output_dir, exist_ok=True)
    video_padding = timedelta(seconds=padding)

    if trim:
        with Bar("Cutting", max=len(pairs)) as bar:
            for index, (a_frames, b_frames) in enumerate(pairs):
                a_start, a_end = time(a_frames.start), time(a_frames.start + max(0, a_frames.count - 1))
                b_start, b_end = time(b_frames.start), time(b_frames.start + max(0, b_frames.count - 1))
                trim_video(a.video, a.label, index, a_start - video_padding, a_start, output_dir)
                trim_video(a.video, a.label, index, a_start, a_end + video_padding, output_dir)
                trim_video(b.video, b.label, index, b_start - video_padding, b_end + video_padding, output_dir)
                bar.next()

    if frames:
        for source, side in ((a, 0), (b, 1)):
            extract_frames(source.video, [index for pair in pairs for index in edges(pair[side])],
                           os.path.join(output_dir, source.label), db_path, source.edition)

    if clips:
        for source, side in ((a, 0), (b, 1)):
            stretches = [pair[side] for pair in pairs if pair[side].count > 0]
            with Bar(f"Clips of {source.label}", max=len(stretches)) as bar:
                for stretch in stretches:
                    extract_clip(source.video, stretch.start, stretch.count,
                                 os.path.join(output_dir, source.label), fps, db_path, source.edition)
                    bar.next()
