#!/usr/bin/env python3
"""
run_cup.py — Round-robin tournament runner for Cyber Empire Generals Cup.

Runs all custom_bots/*_bot.py (plus optional benchmark bosses) using
generals_arena.py with side-swapping, zero LLM cost, and Markdown summary output.

Usage:
  python run_cup.py --games 12 --seed 42
  python run_cup.py --games 8 --seed 42 --include-bosses
"""

from __future__ import annotations

import argparse
import itertools
import re
import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
ARENA = BASE_DIR / "generals_arena.py"
CUSTOM_DIR = BASE_DIR / "custom_bots"
OUT_MD = CUSTOM_DIR / "cup_results.md"

SCORE_RE = re.compile(r"Wins\s+(\d+)\s+Losses\s+(\d+)\s+Draws\s+(\d+)\s+Score\s+([\d.]+)%")


def label_of(path_or_name: str) -> str:
    p = Path(path_or_name)
    return p.stem if p.suffix == ".py" else path_or_name


def run_pair(bot_a: str, bot_b: str, games: int, seed: int) -> tuple[int, int, int]:
    proc = subprocess.run(
        [sys.executable, str(ARENA), "match", bot_a, bot_b, "--games", str(games), "--seed", str(seed)],
        cwd=str(BASE_DIR),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    out = proc.stdout + "\n" + proc.stderr
    m = SCORE_RE.search(out)
    if not m:
        raise RuntimeError(f"Failed to parse match output for {bot_a} vs {bot_b}:\n{out}")
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def main() -> int:
    parser = argparse.ArgumentParser(description="Cyber Empire Generals Cup round-robin runner")
    parser.add_argument("--games", type=int, default=12, help="Games per matchup (even recommended for side swap)")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--include-bosses", action="store_true", help="Also include Doubao.py, Muse.py, Claude.py, DeepSeek.py, GPT.py")
    args = parser.parse_args()

    bots = sorted(str(p.relative_to(BASE_DIR)) for p in CUSTOM_DIR.glob("*_bot*.py"))
    if args.include_bosses:
        for b in ("bots/Doubao.py", "bots/Muse.py", "bots/Claude.py", "bots/DeepSeek.py", "bots/GPT.py"):
            if (BASE_DIR / b).exists():
                bots.append(b)
    if len(bots) < 2:
        print("Need at least 2 bots to run a tournament.")
        return 1

    stats = {b: {"w": 0, "l": 0, "d": 0, "pts": 0.0, "played": 0} for b in bots}
    matrix_lines = []

    print(f"=== Cyber Empire Generals Cup ({len(bots)} bots, {args.games} games/pair, seed {args.seed}) ===")
    for a, b in itertools.combinations(bots, 2):
        w, l, d = run_pair(a, b, args.games, args.seed)
        stats[a]["w"] += w; stats[a]["l"] += l; stats[a]["d"] += d
        stats[a]["pts"] += w + 0.5 * d; stats[a]["played"] += w + l + d
        stats[b]["w"] += l; stats[b]["l"] += w; stats[b]["d"] += d
        stats[b]["pts"] += l + 0.5 * d; stats[b]["played"] += w + l + d
        la, lb = label_of(a), label_of(b)
        line = f"- **{la}** vs **{lb}**: `{w}-{l}-{d}` ({(w + 0.5 * d) / max(1, w + l + d) * 100:.1f}%)"
        matrix_lines.append(line)
        print(f"  {la:16s} vs {lb:16s} -> {w}-{l}-{d}")

    ranked = sorted(
        bots,
        key=lambda b: (-(stats[b]["pts"] / max(1, stats[b]["played"])), -stats[b]["w"], label_of(b)),
    )
    md = [
        f"# 🏆 賽博帝國 Generals 盃戰績（每組 {args.games} 場，seed `{args.seed}`）",
        "",
        "| 排名 | 選手 | 勝 | 敗 | 和 | 總勝率 |",
        "|---:|---|---:|---:|---:|---:|",
    ]
    print("\n--- LEADERBOARD ---")
    for i, b in enumerate(ranked, 1):
        s = stats[b]
        rate = s["pts"] / max(1, s["played"]) * 100.0
        nm = label_of(b)
        md.append(f"| #{i} | `{nm}` | {s['w']} | {s['l']} | {s['d']} | **{rate:.1f}%** |")
        print(f"  #{i} {nm:16s}  W:{s['w']:3d}  L:{s['l']:3d}  D:{s['d']:2d}  ({rate:5.1f}%)")
    md.extend(["", "## 對戰明細", *matrix_lines, ""])
    OUT_MD.write_text("\n".join(md), encoding="utf-8")
    print(f"\nSaved summary -> {OUT_MD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
