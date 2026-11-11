"""Validate the T03 brand options package.

Usage (from the repository root):

    python tools/brand/check_brand_options.py
    python tools/brand/check_brand_options.py --self-test

Checks: required files, direction fields, weights/totals, disclaimers, forbidden
claims, board/PNG dimensions, old-name leakage, relative links, and git scope.
`--self-test` builds a temporary copy, confirms it passes, then breaks it in
three different ways and confirms the checker fails each time.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import struct
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
DOCS = ROOT / "docs" / "brand" / "options"

REQUIRED = [
    "README.md", "comparison.md", "comparison.html", "comparison.png",
    "naming-criteria.md", "trademark-notes.md", "current-brand-inventory.md",
    "directions/01-diqi.md", "directions/02-xiao-chang-mian.md",
    "directions/03-shi-yin.md", "directions/04-hua-da-zi.md",
    "directions/05-you-pu.md",
    "boards/diqi.html", "boards/diqi.png",
    "boards/xiao-chang-mian.html", "boards/xiao-chang-mian.png",
    "boards/shi-yin.html", "boards/shi-yin.png",
    "concept-cards/hua-da-zi.md", "concept-cards/hua-da-zi.html", "concept-cards/hua-da-zi.png",
    "concept-cards/you-pu.md", "concept-cards/you-pu.html", "concept-cards/you-pu.png",
    "packaging/route-a-tool.md", "packaging/route-b-coach.md",
    "packaging/route-c-archive.md", "packaging/privacy-angle.md",
    "packaging/commercial-model.md",
    "shortlist/recommendation.md",
    "handoff/copy-matrix.md", "handoff/t08-brief.md", "handoff/brand-tokens.md",
    "assets/brand-board.css",
]

DIRECTION_FIELDS = ["Chinese name", "Slogan", "Positioning", "Target user", "Tone",
                    "Why it fits", "Risks / association checks", "Route fit"]

BOARDS = ["boards/diqi.html", "boards/xiao-chang-mian.html", "boards/shi-yin.html"]
CARDS = ["concept-cards/hua-da-zi.html", "concept-cards/you-pu.html"]

FORBIDDEN = ["100% 离线", "保证", "录用", "通过率", "全网最", "第一品牌", "最专业", "最有效", "包过"]
CLAIM_ALLOW = ["不构成录用判断", "不是录用判断", "不保证", "训练参考，不是能力判定", "不承诺"]
CLAIM_FILES = BOARDS + CARDS + ["comparison.html", "comparison.md",
                                "handoff/copy-matrix.md", "shortlist/recommendation.md"]
STATUS_WORDS = ["final name", "chosen", "winner", "最终名字", "已选定", "获胜"]
ALLOWED_SCOPE = ("docs/brand/options/", "tools/brand/")
WEIGHT_RE = re.compile(r"^\|\s*(C\d)\s*\|\s*[^|]*\|\s*(\d+)%\s*\|", re.M)
SCORE_RE = re.compile(r"^\|\s*(\d\d?)\s+([^|]+?)\s*\|(.+)\|\s*$", re.M)


def png_size(path: Path) -> tuple[int, int] | None:
    try:
        with path.open("rb") as fh:
            head = fh.read(24)
    except OSError:
        return None
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", head[16:24])


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def parse_weights(criteria: str) -> dict[str, int]:
    return {m.group(1): int(m.group(2)) for m in WEIGHT_RE.finditer(criteria)}


def parse_matrix(criteria: str) -> list[tuple[str, list[int], float]]:
    rows: list[tuple[str, list[int], float]] = []
    for m in SCORE_RE.finditer(criteria):
        cells = [c.strip() for c in (m.group(2) + "|" + m.group(3)).split("|")]
        cells = [c for c in cells if c != ""]
        if len(cells) < 11:
            continue
        try:
            scores = [int(c) for c in cells[1:10]]
            total = float(cells[10])
        except ValueError:
            continue
        rows.append((cells[0], scores, total))
    return rows


def check_root(root: Path, require_git: bool = True) -> list[str]:
    docs = root / "docs" / "brand" / "options"
    problems: list[str] = []

    for rel in REQUIRED:
        p = docs / rel
        if not p.exists():
            problems.append(f"MISSING {rel}")
        elif p.stat().st_size == 0:
            problems.append(f"EMPTY {rel}")

    # --- direction fields ---
    for rel in [r for r in REQUIRED if r.startswith("directions/")]:
        p = docs / rel
        if not p.exists():
            continue
        text = read(p)
        for field in DIRECTION_FIELDS:
            inline = re.search(rf"\*\*{re.escape(field)}:\*\*\s*\S", text)
            heading = re.search(rf"^##\s*{re.escape(field)}\s*$", text, re.M)
            if not (inline or heading):
                problems.append(f"FIELD {rel}: **{field}:** or '## {field}'")
        if "not the final name" not in text.lower():
            problems.append(f"STATUS {rel}: missing 'not chosen, not the final name'")

    # --- weights and totals ---
    criteria_path = docs / "naming-criteria.md"
    if criteria_path.exists():
        criteria = read(criteria_path)
        weights = parse_weights(criteria)
        if len(weights) != 9:
            problems.append(f"WEIGHTS found {len(weights)} criteria, expected 9")
        if sum(weights.values()) != 100:
            problems.append(f"WEIGHTS sum {sum(weights.values())} != 100")
        rows = parse_matrix(criteria)
        if len(rows) != 5:
            problems.append(f"MATRIX found {len(rows)} rows, expected 5")
        for name, scores, total in rows:
            if len(scores) != 9:
                problems.append(f"MATRIX {name}: {len(scores)} scores, expected 9")
                continue
            expected = round(sum(s * weights.get(f"C{i+1}", 0) for i, s in enumerate(scores)) / 100, 2)
            if abs(expected - total) > 0.005:
                problems.append(f"MATRIX {name}: total {total} != recomputed {expected:.2f}")

    # --- disclaimers ---
    notes = docs / "trademark-notes.md"
    if notes.exists() and "not legal clearance" not in read(notes).lower():
        problems.append("DISCLAIMER trademark-notes.md lacks 'not legal clearance'")
    for rel in BOARDS + CARDS:
        p = docs / rel
        if not p.exists():
            continue
        text = read(p)
        for needle, label in [("not legal clearance", "legal disclaimer"),
                              ("AI 语音模拟面试", "descriptor"),
                              ("训练参考，不是能力判定", "training disclaimer")]:
            if needle not in text:
                problems.append(f"BOARD {rel}: missing {label}")

    # --- old name leakage / status words on boards ---
    for rel in BOARDS + CARDS:
        p = docs / rel
        if not p.exists():
            continue
        text = read(p)
        if "面镜" in text or "MIRROR INTERVIEW" in text:
            problems.append(f"LEAK {rel}: old name present")
        stripped = text.replace("not the final name", "").replace("OPTIONS ONLY", "")
        for word in STATUS_WORDS:
            if word in stripped.lower() or word in stripped:
                problems.append(f"STATUS {rel}: contains '{word}'")

    # --- forbidden claims ---
    for rel in CLAIM_FILES:
        p = docs / rel
        if not p.exists():
            continue
        text = read(p)
        for allowed in CLAIM_ALLOW:
            text = text.replace(allowed, "")
        for bad in FORBIDDEN:
            if bad in text:
                problems.append(f"CLAIM {rel}: forbidden claim '{bad}'")

    # --- image sizes ---
    for rel in ["boards/diqi.png", "boards/xiao-chang-mian.png", "boards/shi-yin.png"]:
        p = docs / rel
        if not p.exists():
            continue
        size = png_size(p)
        if size is None:
            problems.append(f"PNG {rel}: unreadable")
        elif size[0] < 1600 or size[1] < 1000:
            problems.append(f"PNG {rel}: {size[0]}x{size[1]} < 1600x1000")
    for rel in ["concept-cards/hua-da-zi.png", "concept-cards/you-pu.png", "comparison.png"]:
        p = docs / rel
        if not p.exists():
            continue
        size = png_size(p)
        if size is None:
            problems.append(f"PNG {rel}: unreadable")
        elif size[0] < 1600 or size[1] < 560:
            problems.append(f"PNG {rel}: {size[0]}x{size[1]} too small")

    # --- links ---
    for rel in ["README.md", "comparison.md"]:
        p = docs / rel
        if not p.exists():
            continue
        text = read(p)
        for target in re.findall(r"\]\(([^)\s]+)\)", text):
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            clean = target.split("#", 1)[0]
            if not clean:
                continue
            if not (p.parent / clean).resolve().exists():
                problems.append(f"LINK {rel}: {target} does not resolve")

    # --- scope ---
    if require_git:
        try:
            out = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "-uall"],
                                 capture_output=True, text=True, check=False)
        except OSError:
            out = None
        if out is not None and out.returncode == 0:
            for line in out.stdout.splitlines():
                if not line.strip():
                    continue
                path = line[3:].strip().strip('"').replace("\\", "/")
                if " -> " in path:
                    path = path.split(" -> ", 1)[1].strip().strip('"')
                if not path.startswith(ALLOWED_SCOPE):
                    problems.append(f"SCOPE unexpected change: {path}")

    return problems


def self_test() -> int:
    failures: list[str] = []

    def expect(label: str, base: Path, should_pass: bool) -> None:
        problems = check_root(base, require_git=False)
        ok = not problems
        if ok != should_pass:
            failures.append(f"{label}: expected {'pass' if should_pass else 'fail'}, got {len(problems)} problems")
            for p in problems[:4]:
                failures.append(f"    {p}")

    with tempfile.TemporaryDirectory(prefix="t03-check-") as td:
        base = Path(td)
        shutil.copytree(DOCS, base / "docs" / "brand" / "options")
        expect("clean fixture", base, True)

        # 1. remove a required field from a direction brief
        target = base / "docs/brand/options/directions/01-diqi.md"
        original = read(target)
        target.write_text(original.replace("**Slogan:**", "**SloganX:**"), encoding="utf-8")
        expect("broken field", base, False)
        target.write_text(original, encoding="utf-8")

        # 2. change one weight so the totals no longer recompute
        crit = base / "docs/brand/options/naming-criteria.md"
        crit_original = read(crit)
        crit.write_text(crit_original.replace("| C2 | Differentiation / ownability | 25% |",
                                              "| C2 | Differentiation / ownability | 30% |"), encoding="utf-8")
        expect("broken weight", base, False)
        crit.write_text(crit_original, encoding="utf-8")

        # 3. add a status word to a board
        board = base / "docs/brand/options/boards/diqi.html"
        board_original = read(board)
        board.write_text(board_original.replace("OPTIONS ONLY", "CHOSEN NAME"), encoding="utf-8")
        expect("status leakage", base, False)
        board.write_text(board_original, encoding="utf-8")

        expect("restored fixture", base, True)

    if failures:
        print("SELF-TEST FAIL")
        for f in failures:
            print("  " + f)
        return 1
    print("SELF-TEST PASS (clean pass, 3 mutations fail, restore passes)")
    return 0


def main(argv: list[str]) -> int:
    if "--self-test" in argv:
        return self_test()
    problems = check_root(ROOT, require_git=True)
    if problems:
        print(f"FAIL ({len(problems)} problems)")
        for p in problems:
            print("  " + p)
        return 1
    print("PASS: required files, fields, weights/totals, disclaimers, claims, images, links, scope")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
