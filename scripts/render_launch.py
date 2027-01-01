#!/usr/bin/env python3
"""Render a short launch video with local ffmpeg. Standard library only.

The renderer is offline by design. It accepts approved local images, an
optional approved local music file, and a small JSON plan. It rejects copy
that breaks the comma rule or appears to contain private contact details,
internal URLs, or credential material.
"""
import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import struct
import textwrap
import wave

FORMATS = {
    "landscape": (1920, 1080),
    "vertical": (1080, 1920),
    "square": (1080, 1080),
}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
AUDIO_SUFFIXES = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}
DISPLAY_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/noto/NotoSerifDisplay-SemiBold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansDisplay-SemiBold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)
LABEL_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/noto/NotoSansDisplay-Medium.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Medium.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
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
    voice_licence = plan.get("voice_licence")
    if voice_licence is not None:
        normalized["voice_licence"] = clean_text(
            voice_licence, "voice_licence", 160
        )
    accent = plan.get("accent", "D8B56A")
    if not isinstance(accent, str) or not re.fullmatch(r"[0-9A-Fa-f]{6}", accent):
        raise ValueError("accent must be a six digit hex colour")
    normalized["accent"] = accent.upper()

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
        chars, size = 34, 68
    elif height > width:
        chars, size = 24, 62
    else:
        chars, size = 28, 62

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


def find_font(candidates=DISPLAY_FONT_CANDIDATES):
    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate
    return None


def write_generated_score(path, duration, sample_rate=48000):
    """Write an original local ambient score as stereo WAV.

    A slow four chord pad with soft plucked notes. No samples, no network
    and no third party composition.
    """
    chords = [
        (110.00, 164.81, 261.63, 329.63),
        (87.31, 130.81, 174.61, 261.63),
        (98.00, 146.83, 196.00, 293.66),
        (110.00, 164.81, 220.00, 329.63),
    ]
    melody = [440.00, 523.25, 659.25, 523.25, 587.33, 440.00, 392.00, 493.88]
    total = int(duration * sample_rate)
    frames = bytearray()
    for sample in range(total):
        t = sample / sample_rate
        chord = chords[int(t // 5) % len(chords)]
        local = t % 5
        chord_env = min(1.0, local / 1.2, max(0.0, (5 - local) / 1.2))
        left = right = 0.0
        for note_index, freq in enumerate(chord):
            amp = 0.055 if note_index else 0.075
            phase = 2 * math.pi * freq * t
            left += amp * math.sin(phase + note_index * 0.35)
            right += amp * math.sin(phase - note_index * 0.35)
        left *= chord_env
        right *= chord_env
        beat = t % 2.5
        note = melody[int(t // 2.5) % len(melody)]
        pluck_env = math.exp(-2.4 * beat) * min(1.0, beat / 0.03)
        pluck = 0.11 * pluck_env * (
            math.sin(2 * math.pi * note * t)
            + 0.35 * math.sin(4 * math.pi * note * t)
        )
        left += pluck * 0.82
        right += pluck
        fade = min(1.0, t / 0.8, max(0.0, (duration - t) / 1.6))
        left = max(-0.92, min(0.92, left * fade))
        right = max(-0.92, min(0.92, right * fade))
        frames += struct.pack("<hh", int(left * 32767), int(right * 32767))
    with wave.open(path, "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(bytes(frames))
    return path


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


def render(plan, images, out_dir, music=None, voiceover=None):
    plan = validate_plan(plan)
    validate_media(images, IMAGE_SUFFIXES, "image")
    if music:
        validate_media([music], AUDIO_SUFFIXES, "music file")
        if not plan.get("music_licence"):
            raise ValueError("music_licence is required when music is supplied")
    if voiceover:
        validate_media([voiceover], AUDIO_SUFFIXES, "voiceover file")
        if not plan.get("voice_licence"):
            raise ValueError("voice_licence is required when voiceover is supplied")
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("ffmpeg missing, stop and report")

    width, height = FORMATS[plan["format"]]
    duration = plan["duration"]
    scenes = build_scenes(plan)
    frame_counts = scene_frame_counts(duration, len(scenes))
    transition = 0.55
    display_font = find_font(DISPLAY_FONT_CANDIDATES)
    label_font = find_font(LABEL_FONT_CANDIDATES)
    accent = plan["accent"]

    os.makedirs(out_dir, exist_ok=True)
    mp4 = os.path.join(out_dir, "launch.mp4")
    poster = os.path.join(out_dir, "poster.jpg")

    with tempfile.TemporaryDirectory(prefix="launch-video-", dir=out_dir) as temp:
        inputs = []
        filters = []
        label_path = os.path.join(temp, "label.txt")
        with open(label_path, "w", encoding="utf-8") as fh:
            fh.write(plan["product"].upper())

        for index, (scene, frames) in enumerate(zip(scenes, frame_counts)):
            image = images[index % len(images)]
            inputs += ["-loop", "1", "-framerate", "30", "-i", image]
            scene_seconds = frames / 30
            render_seconds = scene_seconds + (transition if index < len(scenes) - 1 else 0)
            render_frames = round(render_seconds * 30)
            wrapped, font_size = wrap_scene(scene, width, height)
            text_path = os.path.join(temp, f"scene-{index}.txt")
            with open(text_path, "w", encoding="utf-8") as fh:
                fh.write(wrapped)

            display_part = f"fontfile={display_font}:" if display_font else ""
            label_part = f"fontfile={label_font}:" if label_font else ""
            margin = int(width * 0.062)
            label_size = max(24, int(width * 0.018))
            text_y = int(height * 0.72)
            label_y = int(height * 0.665)
            line_y = int(height * 0.705)
            alpha = (
                f"if(lt(t\\,0.45)\\,t/0.45\\,"
                f"if(gt(t\\,{scene_seconds - 0.35:.2f})\\,"
                f"max(0\\,({scene_seconds:.2f}-t)/0.35)\\,1))"
            )
            slide = f"{margin}+(1-min(t/0.65\\,1))*36"
            zoom = "min(1+0.00055*on\\,1.075)" if index % 2 == 0 else "max(1.075-0.00055*on\\,1)"
            pan_x = "iw/2-(iw/zoom/2)" if index % 2 == 0 else "iw/2-(iw/zoom/2)+(on*0.35)"
            # Full bleed cinematic crop, slow camera move, restrained grade
            # and a soft lower shade. Copy is left aligned with no black box.
            filters.append(
                f"[{index}:v]scale={int(width * 1.35)}:{int(height * 1.35)}:"
                "force_original_aspect_ratio=increase,"
                f"crop={int(width * 1.35)}:{int(height * 1.35)},"
                f"zoompan=z='{zoom}':x='{pan_x}':y='ih/2-(ih/zoom/2)':"
                f"d={render_frames}:s={width}x{height}:fps=30,"
                "eq=contrast=1.06:saturation=1.10:brightness=-0.025,"
                "vignette=PI/5,"
                f"split=2[base{index}][shadesrc{index}];"
                f"[shadesrc{index}]crop={width}:{height}:0:0,format=rgba,"
                "geq=r=0:g=0:b=0:a='255*0.68*pow(max(0\\,(Y-H*0.46)/(H*0.54))\\,1.35)'"
                f"[softshade{index}];[base{index}][softshade{index}]"
                f"overlay=0:0[graded{index}];[graded{index}]"
                f"drawbox=x={margin}:y={line_y}:w={int(width * 0.055)}:h=4:"
                f"color=0x{accent}@0.95:t=fill,"
                f"drawtext={label_part}textfile={label_path}:expansion=none:"
                f"fontsize={label_size}:fontcolor=0x{accent}:alpha='{alpha}':"
                f"x='{slide}':y={label_y}:shadowcolor=black@0.55:shadowx=2:shadowy=2,"
                f"drawtext={display_part}textfile={text_path}:expansion=none:"
                f"fontsize={font_size}:fontcolor=white:line_spacing=12:"
                f"alpha='{alpha}':x='{slide}':y={text_y}:"
                "shadowcolor=black@0.65:shadowx=3:shadowy=3,"
                f"trim=end_frame={render_frames},setpts=PTS-STARTPTS,setsar=1[v{index}]"
            )

        if len(scenes) == 1:
            filters.append("[v0]null[outv]")
        else:
            current = "v0"
            offset = frame_counts[0] / 30 - transition
            for index in range(1, len(scenes)):
                target = "outv" if index == len(scenes) - 1 else f"mix{index}"
                filters.append(
                    f"[{current}][v{index}]xfade=transition=fade:"
                    f"duration={transition}:offset={offset:.3f}[{target}]"
                )
                current = target
                if index < len(scenes) - 1:
                    offset += frame_counts[index] / 30

        next_input = len(scenes)
        if music:
            inputs += ["-stream_loop", "-1", "-i", music]
            music_index = next_input
            next_input += 1
        else:
            score = os.path.join(temp, "generated-score.wav")
            write_generated_score(score, duration)
            inputs += ["-i", score]
            music_index = next_input
            next_input += 1

        fade_start = max(0, duration - 1.4)
        music_volume = "0.34" if voiceover else "0.82"
        filters.append(
            f"[{music_index}:a]atrim=0:{duration},asetpts=PTS-STARTPTS,"
            f"aresample=48000,volume={music_volume},"
            f"afade=t=in:st=0:d=0.7,afade=t=out:st={fade_start}:d=1.4[musicbed]"
        )
        if voiceover:
            inputs += ["-i", voiceover]
            voice_index = next_input
            filters.append(
                f"[{voice_index}:a]atrim=0:{duration},asetpts=PTS-STARTPTS,"
                "aresample=48000,adelay=350|350,volume=1.05,"
                "acompressor=threshold=-18dB:ratio=3:attack=8:release=180[voice]"
            )
            filters.append(
                "[musicbed][voice]amix=inputs=2:duration=first:"
                "dropout_transition=0:normalize=0,"
                "loudnorm=I=-16:TP=-1.5:LRA=11,alimiter=limit=0.92[outa]"
            )
        else:
            filters.append("[musicbed]loudnorm=I=-16:TP=-1.5:LRA=11,alimiter=limit=0.92[outa]")

        temp_mp4 = os.path.join(temp, "launch.mp4")
        command = [
            "ffmpeg", "-y", *inputs,
            "-filter_complex", ";".join(filters),
            "-map", "[outv]", "-map", "[outa]",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "30",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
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
            fh.write("Music: original ambient score generated locally.\n")
        if voiceover:
            fh.write(f"Voice licence: {plan['voice_licence']}.\n")
    return mp4


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True)
    parser.add_argument("--images", nargs="+", required=True)
    parser.add_argument("--music")
    parser.add_argument("--voiceover")
    parser.add_argument("--out", default="launch-output")
    args = parser.parse_args(argv)

    try:
        with open(args.plan, encoding="utf-8") as fh:
            plan = json.load(fh)
        mp4 = render(plan, args.images, args.out, music=args.music, voiceover=args.voiceover)
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(mp4)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
