#!/usr/bin/env python3
"""Render a Romanian Markdown chapter into a Piper WAV audiobook file.

Usage:
    python tools/make_audiobook.py 01
    python tools/make_audiobook.py 01 --model C:/path/ro_RO-liana-high.onnx

The Markdown is reduced to speakable prose: headings, emphasis, quote markers,
link syntax and URLs are removed while link labels are kept. Piper receives
only plain UTF-8 text, never raw Markdown.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import wave
from pathlib import Path

DEFAULT_MODEL = Path.home() / ".local/share/piper/voices/ro_RO-liana-high.onnx"
REPO_ROOT = Path(__file__).resolve().parent.parent

LINK_RE = re.compile(r"!?\[([^\]]+)\]\([^)]*\)")
HTML_RE = re.compile(r"<[^>]+>")
EMPHASIS_RE = re.compile(r"(?<!\w)[*_]{1,3}(?!\w)")
FENCE_RE = re.compile(r"^```.*$", re.MULTILINE)


def markdown_to_speech(markdown: str) -> str:
    """Convert a chapter to plain Romanian prose for TTS."""
    text = FENCE_RE.sub("", markdown)

    def keep_label(match: re.Match[str]) -> str:
        # The translation sometimes glues a link label to the preceding word.
        prefix = " " if match.start() > 0 and text[match.start() - 1].isalnum() else ""
        return prefix + match.group(1)

    text = LINK_RE.sub(keep_label, text)             # keep the label, drop the URL
    text = HTML_RE.sub("", text)
    text = EMPHASIS_RE.sub("", text)
    lines: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            lines.append("")
            continue
        line = re.sub(r"^#{1,6}\s*", "", line)       # heading marker
        line = re.sub(r"^\s*>\s*", "", line)        # blockquote marker
        line = re.sub(r"^\s*[-*+]\s+", "", line)    # list marker
        line = line.replace("`", "").strip()
        line = re.sub(r"^[*_]+|[*_]+$", "", line).strip()
        lines.append(line)
    prose = "\n".join(lines)
    prose = re.sub(r"\n{3,}", "\n\n", prose)
    # Insert a space where link labels were glued to the previous word.
    prose = re.sub(r"(?<=[a-zA-ZăâîșțĂÂÎȘȚ])(?=[A-Z][a-zăâîșț])", " ", prose)
    return prose.strip() + "\n"


def wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / w.getframerate()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("chapter", help="chapter number, e.g. 01 or thing_01")
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--sentence-silence", type=float, default=0.45)
    parser.add_argument("--outdir", type=Path, default=REPO_ROOT / "audio")
    args = parser.parse_args(argv)

    chapter = args.chapter if args.chapter.startswith("thing_") else f"thing_{int(args.chapter):02d}"
    source = REPO_ROOT / "ro" / chapter / "README.md"
    if not source.is_file():
        parser.error(f"missing source chapter: {source}")
    if not args.model.is_file():
        parser.error(f"missing Piper model: {args.model}")

    prose = markdown_to_speech(source.read_text(encoding="utf-8"))
    args.outdir.mkdir(parents=True, exist_ok=True)
    text_file = args.outdir / f"{chapter}_ro.txt"
    wav_file = args.outdir / f"{chapter}_ro.wav"
    text_file.write_text(prose, encoding="utf-8", newline="\n")

    command = [
        sys.executable if "piper" in Path(sys.executable).name else "piper",
        "-m", str(args.model),
        "-i", str(text_file),
        "-f", str(wav_file),
        "--sentence-silence", str(args.sentence_silence),
    ]
    # The piper CLI can be a console script rather than a python module.
    if command[0] != "piper" and shutil.which("piper"):
        command[0] = "piper"
    subprocess.run(command, check=True)

    duration = wav_duration(wav_file)
    print(f"source:   {source}")
    print(f"text:     {text_file} ({len(prose)} chars)")
    print(f"audio:    {wav_file} ({wav_file.stat().st_size / 1024 / 1024:.2f} MB, {duration:.1f}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
