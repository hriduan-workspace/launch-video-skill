#!/usr/bin/env python3
"""Extract launch-video audit frames and verify basic media facts.

This deterministic check proves container facts and produces frames for the
mandatory human visual audit. It does not claim to detect every visual flaw.
Standard library only. Uses local ffprobe and ffmpeg.
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys

FORMATS = {
    "landscape": (1920, 1080),
    "vertical": (1080, 1920),
    "square": (1080, 1080),
}


def frame_times(duration, scenes=5):
    """Return one centred timestamp for each scene."""
    if duration <= 0:
        raise ValueError("duration must be positive")
    if scenes < 1:
        raise ValueError("scenes must be at least one")
    step = duration / scenes
    return [round(step * index + step / 2, 3) for index in range(scenes)]


def parse_probe(data):
    streams = data.get("streams", [])
    video = next((item for item in streams if item.get("codec_type") == "video"), None)
    audio = next((item for item in streams if item.get("codec_type") == "audio"), None)
    if not video:
        raise ValueError("no video stream found")
    duration = float(data.get("format", {}).get("duration") or video.get("duration") or 0)
    return {
        "duration": duration,
        "width": int(video["width"]),
        "height": int(video["height"]),
        "video_codec": video.get("codec_name"),
        "audio_codec": audio.get("codec_name") if audio else None,
        "fps": video.get("avg_frame_rate"),
    }


def run(command):
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        tail = "\n".join((result.stderr or result.stdout).splitlines()[-12:])
        raise RuntimeError(tail)
    return result.stdout


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify(video, out_dir, expected_format=None, expected_duration=None, scenes=5):
    if shutil.which("ffprobe") is None or shutil.which("ffmpeg") is None:
        raise RuntimeError("ffmpeg and ffprobe are required")
    if not os.path.isfile(video):
        raise ValueError(f"video not found: {video}")

    probe = json.loads(run([
        "ffprobe", "-v", "error", "-show_streams", "-show_format",
        "-of", "json", video,
    ]))
    facts = parse_probe(probe)
    errors = []

    if expected_format:
        if expected_format not in FORMATS:
            raise ValueError(f"unknown format: {expected_format}")
        if (facts["width"], facts["height"]) != FORMATS[expected_format]:
            errors.append(
                f"size {facts['width']}x{facts['height']} does not match {expected_format}"
            )
    if expected_duration is not None and abs(facts["duration"] - expected_duration) > 0.25:
        errors.append(
            f"duration {facts['duration']:.3f}s does not match {expected_duration}s"
        )
    if not 15 <= facts["duration"] <= 25.25:
        errors.append(f"duration {facts['duration']:.3f}s is outside 15 to 25 seconds")

    os.makedirs(out_dir, exist_ok=True)
    frames = []
    for index, timestamp in enumerate(frame_times(facts["duration"], scenes), 1):
        path = os.path.join(out_dir, f"frame-{index:02d}-{timestamp:.2f}s.jpg")
        run([
            "ffmpeg", "-y", "-ss", str(timestamp), "-i", video,
            "-frames:v", "1", "-q:v", "2", path,
        ])
        size = os.path.getsize(path)
        if size == 0:
            errors.append(f"empty audit frame: {path}")
        frames.append({
            "scene": index,
            "time": timestamp,
            "path": path,
            "bytes": size,
            "sha256": sha256(path),
        })

    unique = len({frame["sha256"] for frame in frames})
    if scenes > 1 and unique == 1:
        errors.append("all audit frames are identical")

    return {
        "video": video,
        "facts": facts,
        "frames": frames,
        "unique_frames": unique,
        "errors": errors,
        "visual_audit": "human review required for cut-off text, overlap, glitch and sensitive data",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", required=True)
    parser.add_argument("--out", default="audit-frames")
    parser.add_argument("--format", choices=sorted(FORMATS))
    parser.add_argument("--duration", type=int)
    parser.add_argument("--scenes", type=int, default=5)
    args = parser.parse_args(argv)

    try:
        result = verify(
            args.video,
            args.out,
            expected_format=args.format,
            expected_duration=args.duration,
            scenes=args.scenes,
        )
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1

    report_path = os.path.join(args.out, "verification.json")
    with open(report_path, "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2)
        fh.write("\n")
    print(json.dumps(result, indent=2))
    return 1 if result["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
