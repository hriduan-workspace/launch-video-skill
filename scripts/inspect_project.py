#!/usr/bin/env python3
"""Safe project inspector for launch video planning. Standard library only.

The inspector is intentionally narrow. It lists public-facing file names,
reads only a root README and root package.json, skips hidden and secret-like
paths, never follows symlinks, and redacts common sensitive values before
writing its JSON summary.
"""
import argparse
import json
import os
import re
import sys

SKIP_DIRS = {
    ".git", "node_modules", "dist", "build", ".next", "__pycache__",
    "secrets", "credentials", ".venv", "venv", "target", ".cache",
    "coverage", "vendor", "tmp", "temp",
}
SKIP_NAMES = {".env", "id_rsa", "id_ed25519", ".npmrc", ".pypirc", ".netrc"}
SKIP_SUFFIXES = (
    ".pem", ".key", ".p12", ".pfx", ".keystore", ".jks", ".lock",
    "-lock.json", "-lock.yaml",
)
SECRET_WORDS = (
    "secret", "credential", "password", "passwd", "private_key",
    "private-key", "api_key", "apikey", "access_token", "auth_token", "token",
)
MAX_FILES = 400
MAX_READ = 20000

EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
ASSIGNMENT_RE = re.compile(
    r"(?i)\b(api[_-]?key|access[_-]?token|auth[_-]?token|password|passwd|secret|token)"
    r"(\s*[:=]\s*)(\S+)"
)
BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{12,}")
LONG_SECRET_RE = re.compile(r"\b(?:sk|ghp|github_pat|xox[baprs])[-_][A-Za-z0-9_-]{16,}\b")
PRIVATE_URL_RE = re.compile(
    r"(?i)https?://(?:localhost|127(?:\.\d{1,3}){3}|10(?:\.\d{1,3}){3}|"
    r"192\.168(?:\.\d{1,3}){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2}|"
    r"[A-Z0-9.-]+\.(?:local|internal|lan|home))\b(?::\d+)?(?:/\S*)?"
)


def is_secret(name):
    """Return True for names that must never be listed or read."""
    low = name.lower()
    return (
        low in SKIP_NAMES
        or low.startswith(".env")
        or low.startswith("id_")
        or low.endswith(SKIP_SUFFIXES)
        or any(word in low for word in SECRET_WORDS)
    )


def redact(text):
    """Remove common sensitive values from text copied into the summary."""
    if not isinstance(text, str):
        return ""
    text = EMAIL_RE.sub("[redacted email]", text)
    text = PRIVATE_URL_RE.sub("[redacted internal URL]", text)
    text = BEARER_RE.sub("Bearer [redacted]", text)
    text = LONG_SECRET_RE.sub("[redacted secret]", text)
    text = ASSIGNMENT_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}[redacted]", text)
    return text


def read_head(path):
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as fh:
            return fh.read(MAX_READ)
    except OSError:
        return ""


def inspect(root):
    root = os.path.abspath(root)
    files = []
    readme = ""
    meta = {}
    truncated = False

    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        rel_dir = os.path.relpath(dirpath, root)
        depth = 0 if rel_dir == "." else rel_dir.count(os.sep) + 1

        kept_dirs = []
        for dirname in sorted(dirnames):
            path = os.path.join(dirpath, dirname)
            if dirname.startswith(".") or dirname.lower() in SKIP_DIRS:
                continue
            if os.path.islink(path) or is_secret(dirname):
                continue
            kept_dirs.append(dirname)
        dirnames[:] = kept_dirs

        for name in sorted(filenames):
            if name.startswith(".") or is_secret(name):
                continue
            path = os.path.join(dirpath, name)
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            if len(files) >= MAX_FILES:
                truncated = True
                dirnames[:] = []
                break

            rel = os.path.relpath(path, root)
            files.append(rel)

            # Metadata comes only from the project root. Nested README and
            # package files are listed by name but never read.
            if depth == 0 and name.lower() == "readme.md" and not readme:
                readme = redact(read_head(path))
            elif depth == 0 and name.lower() == "package.json" and not meta:
                try:
                    data = json.loads(read_head(path))
                except ValueError:
                    data = {}
                if isinstance(data, dict):
                    meta = {
                        key: redact(str(data[key]))[:500]
                        for key in ("name", "description", "version")
                        if isinstance(data.get(key), (str, int, float))
                    }
        if truncated:
            break

    return {
        "project": os.path.basename(root),
        "file_count": len(files),
        "truncated": truncated,
        "files": files,
        "readme_head": readme,
        "package": meta,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project")
    parser.add_argument("--out", default="plan-input.json")
    args = parser.parse_args(argv)

    if not os.path.isdir(args.project) or os.path.islink(args.project):
        print("project directory not found or is a symlink", file=sys.stderr)
        return 1

    result = inspect(args.project)
    out_dir = os.path.dirname(os.path.abspath(args.out))
    os.makedirs(out_dir, exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2)
        fh.write("\n")
    print(f"inspected {result['file_count']} files, wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
