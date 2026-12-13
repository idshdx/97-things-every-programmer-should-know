#!/usr/bin/env python3
"""Render every Romanian chapter into a Piper WAV + MP3 audiobook pair.

Usage:
    python tools/make_audiobook_all.py [--workers 3] [--force]

Resumable: skips chapters whose WAV is non-silent and whose MP3 already exists.
Writes audio/manifest.tsv with measured duration, RMS and file sizes.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import math
import shutil
import subprocess
import sys
import wave
from array import array
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_audiobook import markdown_to_speech  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
AUDIO = REPO / "audio"
MODEL = REPO / "ro_RO-liana-high.onnx"
FFMPEG = shutil.which("ffmpeg")


def wav_stats(path: Path) -> tuple[float, float, int]:
    with wave.open(str(path), "rb") as w:
        frames = w.readframes(w.getnframes())
        rate = w.getframerate()
        duration = w.getnframes() / rate
        samples = array("h")
        samples.frombytes(frames)
        rms = math.sqrt(sum(s * s for s in samples) / len(samples)) if samples else 0.0
        return duration, rms, rate


def render(chapter: str, force: bool) -> dict[str, str | float]:
    source = REPO / "ro" / chapter / "README.md"
    txt = AUDIO / f"{chapter}_ro.txt"
    wav = AUDIO / f"{chapter}_ro.wav"
    mp3 = AUDIO / f"{chapter}_ro.mp3"

    duration, rms, rate = (0.0, 0.0, 0)
    if wav.exists():
        duration, rms, rate = wav_stats(wav)
    if not force and wav.exists() and mp3.exists() and rms > 100:
        return {"chapter": chapter, "status": "skip", "duration": duration, "rms": rms}

    prose = markdown_to_speech(source.read_text(encoding="utf-8"))
    txt.write_text(prose, encoding="utf-8", newline="\n")

    if force or not wav.exists() or rms <= 100:
        subprocess.run(
            ["piper", "-m", str(MODEL), "-i", str(txt), "-f", str(wav),
             "--sentence-silence", "0.45"],
            check=True,
        )
        duration, rms, rate = wav_stats(wav)
        if rms <= 100:
            raise RuntimeError(f"silent audio for {chapter}: rms={rms:.1f}")

    if FFMPEG and (force or not mp3.exists()):
        subprocess.run(
            [FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-i", str(wav),
             "-codec:a", "libmp3lame", "-b:a", "64k", str(mp3)],
            check=True,
        )

    return {
        "chapter": chapter,
        "status": "done",
        "chars": len(prose),
        "duration": duration,
        "rms": rms,
        "rate": rate,
        "wav_mb": wav.stat().st_size / 1024 / 1024,
        "mp3_mb": mp3.stat().st_size / 1024 / 1024 if mp3.exists() else 0.0,
    }


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workers", type=int, default=3)
    p.add_argument("--force", action="store_true")
    args = p.parse_args()

    AUDIO.mkdir(exist_ok=True)
    chapters = sorted(
        d.name for d in (REPO / "ro").iterdir()
        if d.is_dir() and d.name.startswith("thing_") and (d / "README.md").is_file()
    )
    print(f"chapters: {len(chapters)}, workers: {args.workers}, force: {args.force}", flush=True)

    rows: list[dict[str, str | float]] = []
    failures: list[tuple[str, str]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(render, c, args.force): c for c in chapters}
        for i, future in enumerate(concurrent.futures.as_completed(futures), 1):
            chapter = futures[future]
            try:
                row = future.result()
                rows.append(row)
                print(
                    f"[{i:3d}/{len(chapters)}] {row['status']:4s} {chapter} "
                    f"{float(row['duration']):6.1f}s rms={float(row['rms']):6.1f}",
                    flush=True,
                )
            except Exception as exc:  # keep going, report at the end
                failures.append((chapter, str(exc)))
                print(f"[{i:3d}/{len(chapters)}] FAIL {chapter}: {exc}", flush=True)

    manifest = AUDIO / "manifest.tsv"
    with manifest.open("w", encoding="utf-8", newline="\n") as f:
        f.write("chapter\tstatus\tchars\tduration_s\trms\trate\twav_mb\tmp3_mb\n")
        for row in sorted(rows, key=lambda r: str(r["chapter"])):
            f.write("\t".join(str(row.get(k, "")) for k in
                              ("chapter", "status", "chars", "duration", "rms", "rate", "wav_mb", "mp3_mb")) + "\n")

    total = sum(float(r["duration"]) for r in rows)
    print(f"DONE: {len(rows)} chapters, {len(failures)} failures, {total/3600:.2f} hours of audio", flush=True)
    print(f"manifest: {manifest}", flush=True)
    for chapter, error in failures:
        print(f"FAILED {chapter}: {error}", flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
