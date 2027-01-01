#!/usr/bin/env python3
"""Render a short launch video with local ffmpeg. Standard library only.

The renderer is offline by design. It accepts approved local images, an
optional approved local music file, and a small JSON plan. It rejects copy
that breaks the comma rule or appears to contain private contact details,
internal URLs, or credential material.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap

FORMATS = {
    "landscape": (1920, 1080),
    "vertical": (1080, 1920),
    "square": (1080, 1080),
}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
AUDIO_SUFFIXES = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}
FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
)

EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
SECRET_RE = re.compile(
    r"(?i)(?:\bBearer\s+[A-Za-z0-9._~+/=-]{12,}|"
    r"\b(?:api[_-]?key|access[_-]?token|password|secret|token)\s*[:=]\s*\S+|"
    r"\b(?:sk|ghp|github_pat|xox[baprs])[-_][A-Za-z0-9_-]{16,}\b)"
)
PRIVATE_URL_RE = re.compile(
    r"(?i)https?://(?:localhost|127(?:\.\d{1,3}){3}|10(?:\.\d{1,3}){3}|"
    r"192\.168(?:\.\d{1,3}){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2}|"
    r"[A-Z0-9.-]+\.(?:local|internal|lan|home))\b"
)


def check_copy(text):
    """Return comma-rule violations found in visible or share copy."""
    low = text.lower()
    return [word for word in (", and", ", or", ", but") if word in low]


def sensitive_copy(text):
    """Return labels for sensitive patterns that block rendering."""
    findings = []
    if EMAIL_RE.search(text):
        findings.append("email address")
    if SECRET_RE.search(text):
        findings.append("credential-like value")
    if PRIVATE_URL_RE.search(text):
        findings.append("internal URL")
    return findings


def clean_text(value, field, maximum):
    if not isinstance(value, str):
        raise ValueError(f"{field} must be text")
    text = " ".join(value.split())
    if not text:
        raise ValueError(f"{field} must not be empty")
    if len(text) > maximum:
        raise ValueError(f"{field} is {len(text)} characters, limit is {maximum}")
    return text


def validate_plan(plan):
    """Validate and normalise a launch plan without mutating the input."""
    if not isinstance(plan, dict):
        raise ValueError("plan must be a JSON object")

    fmt = plan.get("format", "landscape")
    if fmt not in FORMATS:
        raise ValueError(f"format must be one of {', '.join(sorted(FORMATS))}")

    duration = plan.get("duration", 20)
    if isinstance(duration, bool) or not isinstance(duration, (int, float)):
        raise ValueError("duration must be a whole number from 15 to 25")
    if int(duration) != duration or not 15 <= int(duration) <= 25:
        raise ValueError("duration must be a whole number from 15 to 25")

    highlights = plan.get("highlights", [])
    if not isinstance(highlights, list) or len(highlights) > 3:
        raise ValueError("highlights must be a list of at most three lines")

    normalized = {
        "product": clean_text(plan.get("product", "Launch"), "product", 60),
        "hook": clean_text(plan.get("hook"), "hook", 90),
        "highlights": [
            clean_text(item, f"highlight {index}", 90)
            for index, item in enumerate(highlights, 1)
        ],
        "closing": clean_text(plan.get("closing"), "closing", 90),
        "format": fmt,
        "duration": int(duration),
        "tone": clean_text(plan.get("tone", "clear"), "tone", 60),
        "fictional": bool(plan.get("fictional", False)),
    }

    share_copy = plan.get("share_copy")
    if share_copy is None:
        share_copy = f"{normalized['hook']} {normalized['closing']}"
    normalized["share_copy"] = clean_text(share_copy, "share_copy", 280)

    music_licence = plan.get("music_licence")
    if music_licence is not None:
        normalized["music_licence"] = clean_text(
            music_licence, "music_licence", 160
        )

    visible = " ".join(build_scenes(normalized) + [normalized["share_copy"]])
    bad = check_copy(visible)
    if bad:
        raise ValueError(f"comma rule violation: {', '.join(bad)}")
    sensitive = sensitive_copy(visible)
    if sensitive:
        raise ValueError(f"sensitive copy blocked: {', '.join(sensitive)}")
    return normalized


def build_scenes(plan):
    scenes = [plan["hook"]] + list(plan.get("highlights", []))[:3] + [plan["closing"]]
    return [scene.strip() for scene in scenes if scene and scene.strip()]


def wrap_scene(text, width, height):
    """Wrap one scene and choose a font size that keeps it inside frame."""
    if width > height:
        chars, size = 42, 58
    elif height > width:
        chars, size = 28, 54
    else:
        chars, size = 32, 54

    while True:
        lines = textwrap.wrap(
            text,
            width=chars,
            break_long_words=False,
            break_on_hyphens=False,
        )
        if len(lines) <= 3 or size <= 34:
            return "\n".join(lines), size
        chars += 4
        size -= 6


def scene_frame_counts(duration, scene_count, fps=30):
    total = duration * fps
    base, remainder = divmod(total, scene_count)
    return [base + (1 if index < remainder else 0) for index in range(scene_count)]


def find_font():
    for candidate in FONT_CANDIDATES:
        if os.path.isfile(candidate):
            return candidate
    return None


def validate_media(paths, suffixes, label):
    if not paths:
        raise ValueError(f"at least one approved {label} is required")
    for path in paths:
        if not os.path.isfile(path):
            raise ValueError(f"{label} not found: {path}")
        if os.path.splitext(path)[1].lower() not in suffixes:
            raise ValueError(f"unsupported {label} type: {path}")


def run_ffmpeg(command):
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        tail = "\n".join((result.stderr or result.stdout).splitlines()[-12:])
        raise RuntimeError(f"ffmpeg failed:\n{tail}")


def render(plan, images, out_dir, music=None):
    plan = validate_plan(plan)
    validate_media(images, IMAGE_SUFFIXES, "image")
    if music:
        validate_media([music], AUDIO_SUFFIXES, "music file")
        if not plan.get("music_licence"):
            raise ValueError("music_licence is required when music is supplied")
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("ffmpeg missing, stop and report")

    width, height = FORMATS[plan["format"]]
    duration = plan["duration"]
    scenes = build_scenes(plan)
    frame_counts = scene_frame_counts(duration, len(scenes))
    font = find_font()

    os.makedirs(out_dir, exist_ok=True)
    mp4 = os.path.join(out_dir, "launch.mp4")
    poster = os.path.join(out_dir, "poster.jpg")

    with tempfile.TemporaryDirectory(prefix="launch-video-", dir=out_dir) as temp:
        inputs = []
        filters = []
        for index, (scene, frames) in enumerate(zip(scenes, frame_counts)):
            image = images[index % len(images)]
            inputs += ["-loop", "1", "-framerate", "30", "-i", image]

            wrapped, font_size = wrap_scene(scene, width, height)
            text_path = os.path.join(temp, f"scene-{index}.txt")
            with open(text_path, "w", encoding="utf-8") as fh:
                fh.write(wrapped)

            font_part = f"fontfile={font}:" if font else ""
            # A blurred full-frame backdrop plus a contained foreground keeps
            # approved UI uncropped. The lower band stays reserved for copy.
            filters.append(
                f"[{index}:v]split=2[bg{index}][fg{index}];"
                f"[bg{index}]scale={width}:{height}:"
                "force_original_aspect_ratio=increase,"
                f"crop={width}:{height},gblur=sigma=45,"
                f"eq=brightness=-0.28:saturation=0.65[back{index}];"
                f"[fg{index}]scale={int(width * 0.94)}:{int(height * 0.66)}:"
                f"force_original_aspect_ratio=decrease[front{index}];"
                f"[back{index}][front{index}]overlay=(W-w)/2:{int(height * 0.03)}[stage{index}];"
                f"[stage{index}]drawtext={font_part}textfile={text_path}:expansion=none:"
                f"fontsize={font_size}:fontcolor=white:line_spacing=10:text_align=center:"
                "box=1:boxcolor=black@0.72:boxborderw=24:"
                f"x=(w-text_w)/2:y={int(height * 0.83)}-text_h/2,"
                f"fps=30,trim=end_frame={frames},setpts=PTS-STARTPTS,setsar=1[v{index}]"
            )

        concat = "".join(f"[v{index}]" for index in range(len(scenes)))
        filters.append(f"{concat}concat=n={len(scenes)}:v=1:a=0[outv]")

        if music:
            inputs += ["-stream_loop", "-1", "-i", music]
            audio_index = len(scenes)
            fade_start = max(0, duration - 1)
            filters.append(
                f"[{audio_index}:a]atrim=0:{duration},asetpts=PTS-STARTPTS,"
                f"afade=t=out:st={fade_start}:d=1[outa]"
            )
        else:
            inputs += [
                "-f", "lavfi", "-t", str(duration),
                "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
            ]
            filters.append(f"[{len(scenes)}:a]anull[outa]")

        temp_mp4 = os.path.join(temp, "launch.mp4")
        command = [
            "ffmpeg", "-y", *inputs,
            "-filter_complex", ";".join(filters),
            "-map", "[outv]", "-map", "[outa]",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "30",
            "-c:a", "aac", "-b:a", "128k", "-ar", "48000",
            "-t", str(duration), "-movflags", "+faststart",
            "-metadata", f"title={plan['product']} launch",
            temp_mp4,
        ]
        run_ffmpeg(command)
        os.replace(temp_mp4, mp4)

        temp_poster = os.path.join(temp, "poster.jpg")
        run_ffmpeg([
            "ffmpeg", "-y", "-i", mp4, "-ss", "1", "-frames:v", "1",
            "-q:v", "2", temp_poster,
        ])
        os.replace(temp_poster, poster)

    with open(os.path.join(out_dir, "share-copy.txt"), "w", encoding="utf-8") as fh:
        fh.write(plan["share_copy"] + "\n")

    with open(os.path.join(out_dir, "plan.md"), "w", encoding="utf-8") as fh:
        fh.write(f"# {plan['product']} launch plan\n\n")
        if plan["fictional"]:
            fh.write("Dummy proof. Product and copy are fictional.\n\n")
        for index, scene in enumerate(scenes, 1):
            fh.write(f"{index}. {scene}\n")
        fh.write(
            f"\nFormat {plan['format']} {width}x{height}, duration {duration}s, "
            f"tone {plan['tone']}.\n"
        )
        if music:
            fh.write(f"Music licence: {plan['music_licence']}.\n")
        else:
            fh.write("Audio: silent track. No music supplied.\n")
    return mp4


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True)
    parser.add_argument("--images", nargs="+", required=True)
    parser.add_argument("--music")
    parser.add_argument("--out", default="launch-output")
    args = parser.parse_args(argv)

    try:
        with open(args.plan, encoding="utf-8") as fh:
            plan = json.load(fh)
        mp4 = render(plan, args.images, args.out, music=args.music)
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(mp4)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
