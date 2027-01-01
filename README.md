# Launch Video Skill

A lean agent skill for planning, rendering and verifying short product launch videos with local tools.

It reads a project safely, turns approved images plus concise copy into a 15 to 25 second MP4, writes share copy and extracts audit frames for human review. The scripts use Python standard library only. Rendering uses local `ffmpeg`. Verification uses local `ffprobe`. No package downloads. No hosted upload service.

## What it does

- Inspects public-facing project files without reading secret files, hidden paths, symlinks, build output or lock files
- Redacts common sensitive values from the planning summary
- Blocks visible copy with emails, internal URLs or credential-like values
- Renders landscape, vertical or square video from approved local images
- Full bleed cinematic crop with slow zoom or pan
- Crossfades, restrained grade and animated editorial typography
- Original local ambient score when no music is supplied
- Optional approved voiceover mixed over the score
- Writes `launch.mp4`, `poster.jpg`, `share-copy.txt` and `plan.md`
- Extracts one centred audit frame per scene
- Supports approved local music and voiceover only when the plan records each licence

## Safety model

The inspector reads only the root `README.md` and root `package.json`. Other files are listed by name only. Secret-like names are excluded. Symlinks are not followed.

Copy checks are a guardrail, not proof that an image is safe. Review every audit frame before publishing. Never auto-publish from this skill.

## Requirements

- Python 3
- `ffmpeg`
- `ffprobe`

## Quick start

Inspect a project:

```bash
python3 scripts/inspect_project.py /path/to/project --out plan-input.json
```

Create a plan like `examples/launch-plan.json`, then render with approved images:

```bash
python3 scripts/render_launch.py \
  --plan examples/launch-plan.json \
  --images image-1.png image-2.png image-3.png image-4.png image-5.png \
  --out launch-output
```

Verify the result and extract audit frames:

```bash
python3 scripts/verify_frames.py \
  --video launch-output/launch.mp4 \
  --out launch-output/audit-frames \
  --format landscape \
  --duration 20 \
  --scenes 5
```

## Formats

| Format | Size |
| --- | --- |
| Landscape | 1920x1080 |
| Vertical | 1080x1920 |
| Square | 1080x1080 |

Duration must be a whole number from 15 to 25 seconds. Scene copy is capped at 90 characters so text stays inside frame.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## Known limits

- Still images with camera motion and crossfades
- No generated video scenes or bundled third party music
- No full security scan
- Human frame review remains mandatory

## Licence

MIT. See `LICENSE`.
