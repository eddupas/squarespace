#!/usr/bin/env python3
"""Build a single chronological reading copy from archived blog posts."""

from __future__ import annotations

import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
POSTS_DIR = PROJECT_ROOT / "archive" / "posts"
OUTPUT_FILE = PROJECT_ROOT / "archive" / "all-posts-chronological.txt"

FRONTMATTER_PATTERN = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)", re.DOTALL)


def parse_post(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    match = FRONTMATTER_PATTERN.match(text)
    if not match:
        raise ValueError(f"Missing frontmatter: {path.name}")

    frontmatter, body = match.groups()
    fields: dict[str, str] = {"body": body.strip()}
    for line in frontmatter.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        fields[key.strip()] = value.strip().strip('"')
    return fields


def main() -> None:
    posts: list[tuple[str, dict[str, str]]] = []
    for path in sorted(POSTS_DIR.glob("*.md")):
        post = parse_post(path)
        posts.append((post.get("date", ""), post))

    posts.sort(key=lambda item: item[0])

    lines: list[str] = [
        "Ed Dupas Blog Archive — Chronological Reading Copy",
        f"Generated from {len(posts)} archived posts",
        "",
    ]

    for index, (date, post) in enumerate(posts, start=1):
        title = post.get("title", "Untitled")
        url = post.get("original_url", "")
        body = post.get("body", "")

        lines.extend(
            [
                "=" * 80,
                f"Post {index} of {len(posts)}",
                f"Title: {title}",
                f"Date: {date}",
            ]
        )
        if url:
            lines.append(f"URL: {url}")
        lines.extend(["", body, ""])

    OUTPUT_FILE.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    print(f"Wrote {OUTPUT_FILE} ({len(posts)} posts)")


if __name__ == "__main__":
    main()
