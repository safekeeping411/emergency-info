#!/usr/bin/env python3
"""Check that relative links in tracked Markdown files point at files that exist.

Offline on purpose: http(s), mailto and other external links are skipped so
CI never fails because a website is slow or down. Anchors (#section) are
not checked. Exits 0 when there are no Markdown files.
"""
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

# [text](target) or [text](target "title"), and reference-style [id]: target
INLINE = re.compile(r"!?\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+[\"'][^)]*[\"'])?\s*\)")
REFDEF = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*<?(\S+?)>?(?:\s+.*)?$", re.M)
FENCE = re.compile(r"^(```|~~~).*?^\1", re.M | re.S)
CODE = re.compile(r"`[^`\n]*`")
EXTERNAL = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:|^//")


def main() -> int:
    files = subprocess.run(
        ["git", "ls-files", "*.md", "*.markdown"],
        capture_output=True, text=True, check=True,
    ).stdout.split()
    if not files:
        print("No Markdown files found. Nothing to check.")
        return 0

    root = Path.cwd().resolve()
    broken = 0
    for name in files:
        path = Path(name)
        text = path.read_text(encoding="utf-8", errors="replace")
        text = CODE.sub("", FENCE.sub("", text))
        targets = INLINE.findall(text) + REFDEF.findall(text)
        for target in targets:
            if EXTERNAL.match(target) or target.startswith("#"):
                continue
            rel = unquote(target.split("#", 1)[0].split("?", 1)[0])
            if not rel:
                continue
            base = root if rel.startswith("/") else path.parent
            dest = (base / rel.lstrip("/")).resolve()
            if not dest.exists():
                print(f"{name}: broken link -> {target}")
                broken += 1

    print(f"Checked {len(files)} Markdown file(s); {broken} broken relative link(s).")
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main())
