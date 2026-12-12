#!/usr/bin/env python3
"""Generate three short MP3s for testing how headphones order playback (fork helper).

Each file beeps a different number of times, so you can tell which one is playing without a
screen. Run it inside the container, which has FFmpeg:

    docker compose exec app python scripts/make_order_test_files.py

The files appear in ``data/openswim_order_test`` on the host. See
``Documentation/WINDOWS_LAPTOP.md`` for the test procedure.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

DEFAULT_OUTPUT = Path("/data/openswim_order_test")

# (filename, beeps, pitch Hz). Copy them to the device in the order 003, 001, 002.
FILES = (
    ("001_order_test_one_beep.mp3", 1, 660),
    ("002_order_test_two_beeps.mp3", 2, 880),
    ("003_order_test_three_beeps.mp3", 3, 1100),
)
BEEP_SECONDS = 0.35
PERIOD_SECONDS = 0.8
TRAILING_SILENCE_SECONDS = 4.0


def ffmpeg_command(path: Path, beeps: int, pitch: int, track: int) -> list[str]:
    duration = beeps * PERIOD_SECONDS + TRAILING_SILENCE_SECONDS
    expr = (
        f"if(lt(t,{beeps * PERIOD_SECONDS})*lt(mod(t,{PERIOD_SECONDS}),{BEEP_SECONDS}),"
        f"0.4*sin(2*PI*{pitch}*t),0)"
    )
    return [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-n",
        "-f", "lavfi", "-i", f"aevalsrc=exprs='{expr}':s=44100:d={duration}",
        "-c:a", "libmp3lame", "-q:a", "4",
        "-metadata", f"title=Order test {track} ({beeps} beep{'s' if beeps > 1 else ''})",
        "-metadata", "album=PAR order test",
        "-metadata", f"track={track}",
        str(path),
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    if shutil.which("ffmpeg") is None:
        print("ffmpeg not found; run this inside the container.", file=sys.stderr)
        return 1

    args.output.mkdir(parents=True, exist_ok=True)
    for index, (name, beeps, pitch) in enumerate(FILES, start=1):
        target = args.output / name
        if target.exists():
            print(f"exists, kept: {target}")
            continue
        subprocess.run(ffmpeg_command(target, beeps, pitch, index), check=True)
        print(f"created: {target}")
    print("Copy them to the headphones ONE AT A TIME in this order: 003, then 001, then 002.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
