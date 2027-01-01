---
name: launch_video
description: Lean in-house launch video builder. Reads a project safely, plans a 15 to 25 second promo, renders with local ffmpeg from approved images, writes share copy, and verifies frames before delivery. Standard library only, offline, no external skill install.
---

# Launch Video

In-house alternative inspired by the audited /brag workflow. Cherry-picked ideas only. No external code, no npx downloads, no hosted upload service.

## Safety locks

- Never read env files, secret files, keys, credential material, token stores or git internals.
- Never carry secrets, personal data, real customer names, emails or internal URLs into plan, video or share copy. Use fictional stand-ins and say so.
- Never download or execute tools during a run. Use local ffmpeg only. If ffmpeg is missing, stop and report.
- Music only from files Hriduan supplies or approves, with licence noted in the plan, or the original ambient score generated locally by the renderer. No bundled third-party tracks.
- Human review of frames is mandatory before publishing. Never auto-publish.
- No comma before and, or or but in visible copy and share copy.
- Brand locks of the target project override every default here.

## Workflow

1. Inspect safely: `python3 scripts/inspect_project.py <project-dir> --out plan-input.json`
   The inspector lists public-facing files, reads only the root README and root package metadata, skips hidden paths, secrets, symlinks, build output and lock files, then redacts common sensitive values.
2. Plan: write `launch-plan.json` with product name, hook, up to three highlights, closing line, tone, format and duration. Hook inside the first two seconds. Show real UI or real copy. No generic SaaS language. Scene copy is capped at 90 characters so text stays inside frame.
3. Render: `python3 scripts/render_launch.py --plan launch-plan.json --images img1.png img2.png img3.png --out launch-output/`
   Produces `launch.mp4`, `poster.jpg`, `share-copy.txt` and `plan.md`. Formats: landscape 1920x1080, vertical 1080x1920, square 1080x1080. Duration 15 to 25 seconds. Approved images fill the frame with a slow camera move, restrained grade, soft lower shade, crossfades and animated editorial typography. Add `--music <approved-file>` only when `music_licence` is present in the plan. Without supplied music the renderer generates an original local ambient score. Add `--voiceover <approved-file>` only when `voice_licence` is present in the plan. Audio is loudness normalised for social playback.
4. Verify: `python3 scripts/verify_frames.py --video launch-output/launch.mp4 --out launch-output/audit-frames --format landscape --duration 20 --scenes 5`
   The verifier checks stream facts, extracts one centred frame per scene and writes `verification.json`. Then inspect every frame visually for cut-off text, overlap, glitch and sensitive data. Fix and re-render until clean.
5. Deliver the MP4 with share copy and measured checks. Publishing needs Hriduan approval.

## Tests

Run `python3 -m unittest discover -s tests -v` after any script change.

## Known limits

- Approved still images receive camera motion and crossfades. No generated video scenes or bundled third party music.
- Copy checks catch common sensitive patterns. They cannot prove an image is safe. Frame review remains mandatory.
- The inspector is a planning aid, not a full security scanner.

## Credit discipline

- One render pass, one frame audit, one fix pass. Stop after two failed renders and report the blocker.
- Prefer existing approved images. Generate new images only when a scene has none.
