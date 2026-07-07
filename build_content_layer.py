#!/usr/bin/env python3
"""Build the /content layer from the immutable /archive snapshot."""

from __future__ import annotations

import csv
import json
import re
import unicodedata
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
ARCHIVE_DIR = PROJECT_ROOT / "archive"
CONTENT_DIR = PROJECT_ROOT / "content"
POSTS_DIR = ARCHIVE_DIR / "posts"

FRONTMATTER_PATTERN = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)", re.DOTALL)

CATEGORIES = {
    "music-creativity": "Music & Creativity",
    "following-the-path": "Following the Path",
    "living-ideas": "Living Ideas",
    "sacred-rocks-sedona": "Sacred Rocks Sedona",
}

CATEGORY_DESCRIPTIONS = {
    "music-creativity": (
        "Essays on songwriting, recording, albums, and the creative life of making music."
    ),
    "following-the-path": (
        "Reflections on intuition, personal growth, spiritual practice, and learning to trust the journey."
    ),
    "living-ideas": (
        "Essays on society, philosophy, science, politics, belief, and the big questions of living."
    ),
    "sacred-rocks-sedona": (
        "A four-part series from a strange and formative journey through Sedona, Arizona."
    ),
}

# Category assignments based on essay content (not title alone).
POST_CATEGORIES: dict[str, str] = {
    "a-good-american-blog": "following-the-path",
    "well-worn-wide-awake-music": "music-creativity",
    "inspiration-dont-be-a-hero": "music-creativity",
    "the-art-of-forgetting-yourself": "music-creativity",
    "a-good-american-life-examined": "music-creativity",
    "the-art-of-give-and-take": "living-ideas",
    "i-have-a-confession-to-make": "following-the-path",
    "thoughts-on-pseudoscience": "living-ideas",
    "the-mystery-of-timeless-songwriting": "music-creativity",
    "creating-from-essential-nature": "music-creativity",
    "thinking-inside-the-box": "music-creativity",
    "the-non-linear-life": "living-ideas",
    "its-all-about-the-mystery-ingredient": "music-creativity",
    "forget-fundamental-answers-lets-talk-about-fundamental-questions": "living-ideas",
    "making-records-and-learning-to-be-a-servant-of-songs-step-by-step": "music-creativity",
    "the-head-the-heart-and-the-ongoing-difficulty-with-the-gmo-debate": "living-ideas",
    "learning-to-follow-intuition-in-songs": "music-creativity",
    "energy-inspiration-and-a-strange-descent-into-the-tennessee-night": "music-creativity",
    "old-systems-new-thinking-and-the-thing-about-american-politics": "living-ideas",
    "purpose-progress-and-the-possible-point-of-earths-evolution": "living-ideas",
    "now-from-the-beginning-how-songwriting-led-me-down-a-strange-road": "music-creativity",
    "clearing-the-clutter-of-the-mind-and-following-into-a-quieter-space": "following-the-path",
    "sacred-rocks-sedona-how-my-westward-journey-came-full-circle": "sacred-rocks-sedona",
    "beliefs-the-downside-of-static-thinking-within-an-evolving-reality": "living-ideas",
    "releasing-personal-identification-in-an-age-of-collective-paralysis": "living-ideas",
    "changing-the-way-we-see-reality-changing-the-way-we-see-ourselves": "living-ideas",
    "some-brief-thoughts-on-utopia-dystopia-and-everything-in-between": "living-ideas",
    "a-few-words-regarding-my-arrival-at-the-place-from-which-i-started": "following-the-path",
    "changing-paradigms-a-fools-guide-to-navigating-lifes-grand-design": "following-the-path",
    "2-sacred-rocks-sedona-the-first-of-three-strange-days-in-the-desert": "sacred-rocks-sedona",
    "life-lessons-in-following-the-path-and-learning-to-trust-ones-steps": "following-the-path",
    "choosing-to-leave-the-past-in-the-past-in-life-love-and-blogs": "following-the-path",
    "3-how-i-moved-from-insight-to-in-sight-in-mighty-strange-fashion": "following-the-path",
    "3-the-rarefied-art-of-getting-where-you-need-to-be-by-not-trying": "following-the-path",
    "living-in-a-world-that-is-addicted-to-feeding-the-wrong-wolf": "living-ideas",
    "keeping-my-feet-on-the-path-even-when-it-seems-totally-ridiculous": "following-the-path",
    "2-sacred-rocks-sedona-a-contemplation-on-the-nature-of-stillness": "sacred-rocks-sedona",
    "sacred-rocks-sedona-an-exercise-in-balancing-reason-and-faith": "sacred-rocks-sedona",
    "notes-from-the-lonesome-side-of-town": "music-creativity",
    "notes-from-this-old-heart": "music-creativity",
    "good-things-on-the-horizon": "music-creativity",
    "box-of-lonely-men-is-here": "music-creativity",
    "behind-codename-california": "music-creativity",
}

FOOTER_MARKERS = (
    "well worn wide awake music",
    "for more information about music, shows, merchandise and ed",
    "americana singer songwriter ed dupas",
    "http://eddupas.com",
    "https://facebook.com/eddupas",
    "https://twitter.com/eddupas",
    "https://soundcloud.com/eddupas",
)


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-")


def parse_frontmatter(path: Path) -> tuple[dict[str, object], str]:
    text = path.read_text(encoding="utf-8")
    match = FRONTMATTER_PATTERN.match(text)
    if not match:
        raise ValueError(f"Missing frontmatter: {path}")

    frontmatter_raw, body = match.groups()
    fields: dict[str, object] = {}
    current_key: str | None = None
    current_list: list[str] | None = None

    for line in frontmatter_raw.splitlines():
        stripped = line.strip()
        if stripped.startswith("- ") and current_key and current_list is not None:
            current_list.append(stripped[2:].strip().strip('"'))
            continue
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()
        if value == "":
            current_key = key
            current_list = []
            fields[key] = current_list
            continue
        current_key = None
        current_list = None
        if value.startswith('"') and value.endswith('"'):
            fields[key] = value.strip('"')
        else:
            fields[key] = value

    return fields, body


def is_footer_line(line: str) -> bool:
    lower = line.lower().strip()
    if not lower:
        return False
    if any(marker in lower for marker in FOOTER_MARKERS):
        return True
    if lower.startswith("_for more information"):
        return True
    if re.match(r"^[_*]*https?://(?:www\.)?(?:eddupas\.com|facebook\.com/eddupas|twitter\.com/eddupas|soundcloud\.com/eddupas)", lower):
        return True
    if re.fullmatch(r"[_*\s]+", line):
        return True
    return False


def strip_trailing_footer(lines: list[str]) -> list[str]:
    trimmed = list(lines)
    while trimmed and (not trimmed[-1].strip() or is_footer_line(trimmed[-1])):
        trimmed.pop()
    while trimmed and trimmed[-1].strip().lower() in {"* * *", "***"}:
        trimmed.pop()
        while trimmed and (not trimmed[-1].strip() or is_footer_line(trimmed[-1])):
            trimmed.pop()
    return trimmed


def clean_body(body: str, image_prefix: str) -> str:
    lines = body.splitlines()
    cleaned: list[str] = []

    for line in lines:
        lower = line.lower().strip()
        if lower in {"view fullsize", "view full size"}:
            continue
        if is_footer_line(line):
            continue
        line = line.replace("../images/", f"{image_prefix}/")
        cleaned.append(line.rstrip())

    cleaned = strip_trailing_footer(cleaned)
    text = "\n".join(cleaned)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def yaml_list(values: list[str]) -> str:
    if not values:
        return " []"
    return "\n" + "\n".join(f'  - "{value}"' for value in values)


def build_post_frontmatter(
    meta: dict[str, object],
    legacy_slug: str,
    category_label: str,
) -> str:
    title = str(meta.get("title", "Untitled"))
    date = str(meta.get("date", ""))
    original_url = str(meta.get("original_url", ""))
    tags = meta.get("tags") or []
    if not isinstance(tags, list):
        tags = []
    categories = meta.get("categories") or []
    if isinstance(categories, list):
        merged_tags = list(dict.fromkeys([*tags, *categories]))
    else:
        merged_tags = list(tags)

    return (
        "---\n"
        f'title: "{title}"\n'
        f'date: "{date}"\n'
        f'category: "{category_label}"\n'
        f"tags:{yaml_list(merged_tags)}\n"
        f'original_url: "{original_url}"\n'
        f'legacy_slug: "{legacy_slug}"\n'
        f'legacy_publish_date: "{date}"\n'
        "status: active\n"
        "---"
    )


def migrate_thoughts() -> list[dict[str, str]]:
    index_rows: list[dict[str, str]] = []
    used_names: set[str] = set()

    for slug, folder in POST_CATEGORIES.items():
        source = POSTS_DIR / f"{slug}.md"
        if not source.exists():
            raise FileNotFoundError(f"Missing archived post: {source}")

        meta, body = parse_frontmatter(source)
        category_label = CATEGORIES[folder]
        image_prefix = "../../../archive/images"
        cleaned = clean_body(body, image_prefix)
        frontmatter = build_post_frontmatter(meta, slug, category_label)

        date = str(meta.get("date", "unknown"))
        title_slug = slugify(str(meta.get("title", slug)))
        filename = f"{date}-{title_slug}.md"
        if filename in used_names:
            filename = f"{date}-{slug}.md"
        used_names.add(filename)

        target_dir = CONTENT_DIR / "thoughts" / folder
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / filename
        target.write_text(f"{frontmatter}\n\n{cleaned}\n", encoding="utf-8")

        index_rows.append(
            {
                "Title": str(meta.get("title", "")),
                "Date": date,
                "Category": category_label,
                "Original URL": str(meta.get("original_url", "")),
                "Filename": f"thoughts/{folder}/{filename}",
            }
        )

    return sorted(index_rows, key=lambda row: row["Date"])


def write_thoughts_indexes(index_rows: list[dict[str, str]]) -> None:
    thoughts_dir = CONTENT_DIR / "thoughts"
    readme_lines = [
        "# Thoughts",
        "",
        "Authoritative essays migrated from the Squarespace archive.",
        "New writing belongs here before publication anywhere else.",
        "",
    ]

    for folder, label in CATEGORIES.items():
        rows = [row for row in index_rows if row["Category"] == label]
        readme_lines.extend(
            [
                f"## {label}",
                "",
                CATEGORY_DESCRIPTIONS[folder],
                "",
                f"**Essay count:** {len(rows)}",
                "",
            ]
        )
        for row in rows:
            readme_lines.append(f"- {row['Date']} — [{row['Title']}]({row['Filename'].split('/', 1)[1]})")
        readme_lines.append("")

    (thoughts_dir / "README.md").write_text("\n".join(readme_lines).rstrip() + "\n", encoding="utf-8")

    with (thoughts_dir / "index.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["Title", "Date", "Category", "Original URL", "Filename"],
        )
        writer.writeheader()
        writer.writerows(index_rows)


def write_albums() -> None:
    albums_dir = CONTENT_DIR / "albums"
    albums_dir.mkdir(parents=True, exist_ok=True)
    metadata = json.loads((ARCHIVE_DIR / "albums" / "metadata.json").read_text(encoding="utf-8"))

    codename_body = (
        "Codename California is Ed Dupas' latest album.\n\n"
        "> Codename California became an exercise in rediscovering my musical voice, "
        "reconnecting to authenticity, and finding my way back to the center—to the eye of "
        "the storm, the only place in this reality capable of offering us peace. The journey "
        "is lifelong, and the destination imagined, I know. But life feels lighter now, and "
        "there’s a quiet excitement in me about what might come next. I truly hope you enjoy "
        "listening to Codename California as much as I enjoyed making it.\n\n"
        "![Codename California cover](../../archive/albums/images/"
        "a5d42525-2767-452a-a2a7-4821925180d0_Codename_California_sml.jpg)\n\n"
        "- [Get Merch & CDs](https://eddupas.bandcamp.com/)\n"
        "- Official video: [Box of Lonely Men](https://www.youtube.com/watch?v=JWAGbRPTves)\n"
    )
    write_doc(
        albums_dir / "codename-california.md",
        title="Codename California",
        date="2025-10-24",
        status="active",
        original_url="https://www.eddupas.com/albums",
        body=codename_body,
        tags=["album"],
    )

    album_specs = [
        ("the-lonesome-side-of-town.md", "The Lonesome Side of Town", "2019", 0),
        ("tennessee-night.md", "Tennessee Night", "2017", 1),
        ("a-good-american-life.md", "A Good American Life", "2015", 2),
    ]
    for filename, title, year, index in album_specs:
        album = metadata["albums"][index]
        body = album["description"].replace("\n\n", "\n\n")
        write_doc(
            albums_dir / filename,
            title=title,
            date=f"{year}-01-01",
            status="active",
            original_url=str(metadata.get("original_url", "")),
            body=body,
            tags=["album"],
        )

    readme = [
        "# Albums",
        "",
        "Authoritative album reference pages.",
        "",
        "- [Codename California](codename-california.md)",
        "- [The Lonesome Side of Town](the-lonesome-side-of-town.md)",
        "- [Tennessee Night](tennessee-night.md)",
        "- [A Good American Life](a-good-american-life.md)",
        "",
    ]
    (albums_dir / "README.md").write_text("\n".join(readme), encoding="utf-8")


def write_epk() -> None:
    epk_dir = CONTENT_DIR / "epk"
    epk_dir.mkdir(parents=True, exist_ok=True)
    metadata = json.loads((ARCHIVE_DIR / "epk" / "metadata.json").read_text(encoding="utf-8"))

    body = "\n".join(
        [
            "# Press Kit",
            "",
            "![Promo image](../../archive/epk/images/"
            "877fdf77-fcd4-4d1d-ba95-b0b3306a7c3f_greenvignette300.webp)",
            "",
            "> “Garage country at its finest ... owning it is a measure of how cool you are, just saying.”",
            "> — AMERICANA UK",
            "",
            "## Bio",
            "",
            "Ed Dupas (Du-paw) is an Americana artist with a knack for crafting songs that stick with you — "
            "songs that balance grit and vulnerability while cutting to the heart of things. His music has "
            "earned airplay across the U.S., Canada, and Europe, resonating with listeners drawn to its "
            "emotional weight and lyrical honesty.",
            "",
            "Born in Houston and raised in Winnipeg, Dupas now calls Ann Arbor, Michigan, home. His geographic "
            "journey mirrors an inner one — a lifelong search for meaning that runs through his songwriting. "
            "A self-described searcher and thinker, he draws from country, blues, and rock traditions to create "
            "music that doesn’t chase trends but taps into something lasting and real.",
            "",
            "While his sound draws comparisons to legends like Springsteen and Kristofferson, Dupas forges his "
            "own path, creating music that’s deeply personal yet universally relatable. His latest release, "
            "_Codename California_, captures a songwriter in motion — wrestling with change, chasing truth, and "
            "laying it all bare in a record both timely and timeless.",
            "",
            "![Promo image](../../archive/epk/images/"
            "d79c2f62-9944-4adc-9a72-7f0ac0526e15_vignette300.webp)",
            "",
            "## Official Video — \"Box of Lonely Men\"",
            "",
            "- [Watch on YouTube](https://www.youtube.com/watch?v=JWAGbRPTves)",
            "",
            "## Stream the Full Album",
            "",
            "- [Spotify](https://open.spotify.com/artist/2ylDe6h2Eo0902qZVLdoVM?si=tdLEuJKDS42cxlAZGO5H8w)",
            "- [SoundCloud](http://soundcloud.com/eddupas)",
            "",
            "> “Songs that could or should have come from the pens of Springsteen, Kristofferson or more recently Sturgill Simpson...”",
            "> — No Depression",
            "",
            "## Promo Shots",
            "",
            "| Image | File |",
            "| --- | --- |",
        ]
    )

    for image in metadata["images"]:
        if image["local_path"].startswith("images/"):
            name = Path(image["local_path"]).name
            body += f"| ![{name}](../../archive/epk/{image['local_path']}) | `{name}` |\n"

    body += "\n".join(
        [
            "",
            "## Media Assets",
            "",
            "- [Hi-res Codename California cover](../../archive/epk/images/s_Codename-California-Cover.png)",
            "",
            "## Contact",
            "",
            "- Artist: [eddupasmusic@gmail.com](mailto:eddupasmusic@gmail.com)",
            "- U.S. Radio: Twin Vision Radio Promotion — Katherine or Peter Hay — "
            "[contact@twinvision.net](mailto:contact@twinvision.net) — "
            "[twinvision.net](https://www.twinvision.net/)",
            "- UK/Ireland Press & Radio: G Promo PR — Geraint or Deb Jones — "
            "[gpromo@btinternet.com](mailto:gpromo@btinternet.com) — "
            "[gpromopr.com](http://www.gpromopr.com/)",
            "",
            "## Social Links",
            "",
            "- [Facebook](https://www.facebook.com/eddupas)",
            "- [SoundCloud](http://soundcloud.com/eddupas)",
            "- [YouTube](http://www.youtube.com/channel/UCpNjn9y6OS6n7xJ-aMawP3w)",
            "- [Instagram](https://www.instagram.com/eddupas)",
            "- [Spotify](https://open.spotify.com/artist/2ylDe6h2Eo0902qZVLdoVM?si=tdLEuJKDS42cxlAZGO5H8w)",
            "",
            "## Photo Credits (Top > Bottom, Left > Right)",
            "",
            "Caroline Barlow, Robert Sherrow, Chris Rugowski, Unknown",
            "",
        ]
    )

    write_doc(
        epk_dir / "press-kit.md",
        title="Press Kit",
        date="2025-01-01",
        status="active",
        original_url=str(metadata.get("original_url", "")),
        body=body,
        tags=["epk"],
    )


def write_press_recognition() -> None:
    press_dir = CONTENT_DIR / "press-recognition"
    press_dir.mkdir(parents=True, exist_ok=True)

    reviews = """# Reviews

Reference list of published album and song reviews.

## A Good American Life

- **National Country Review** — [Album review](http://www.nationalcountryreview.com/album-review/a-good-american-life-ed-dupas/)
  - "Sonically, the album consistently retains a dusky hue, reminiscent of Nebraska-era Springsteen or early Red House Painters. Ed’s music is essentially acoustic at its core; the recordings include some accompaniment complete with flourishes of overdriven, midwestern guitar shapes and pedal steel over top spare and sure drumming, while the occasional harmonica embellishes the quintessentially American folk sense of these tunes. Ed’s baritone vocals retain an easy, warm, and melodic tone, his lyrics refreshingly well articulated with just a touch of sardonic wit beneath the heartfelt and at times aching delivery."

- **No Depression** — [Album review](http://nodepression.com/album-review/ed-dupas-good-american-life)
  - "Songs that could or should have come from the pens of Springsteen, Kristofferson or more recently Sturgill Simpson...."

## Tennessee Night

- **Americana UK** — [Interview with Ed Dupas](http://americana-uk.com/interview-ed-dupas)
  - "The latest ‘Tennessee Night’, banged out in 3 days and tracked live is an arse kicker of a record, 'garage country' at its finest, owning it is a measure of how cool you are, just saying." — Rudie Hayes

## Codename California

- **No Depression** — [Press quote archived from EPK](https://www.eddupas.com/epk)
  - "Songs that could or should have come from the pens of Springsteen, Kristofferson or more recently Sturgill Simpson..."
"""

    interviews = """# Interviews

Reference list of interviews and artist profiles.

- **Americana UK** — [Interview with Ed Dupas](http://americana-uk.com/interview-ed-dupas)
  - Context: Tennessee Night release coverage and artist interview.
"""

    awards = """# Awards & Chart Recognition

Reference list drawn from the archived EPK accolades section.

- **2015** — Featured in _The Atlantic_ for the song "A Good American Life"
- **2015** — Named to _The Telegraph_ (UK) Top Country Albums of the Year for _A Good American Life_
- **2015** — Featured by _For The Country Record_ for "A Good American Life"
- **2015** — "Flag" selected for Allan's 5 Songs list — _MusicRiot.co.uk_
- **2017** — Top Ten Songs of the Week — _The Alternate Root_
- **2017** — Spotlighted by _The Irish Times_ for the album _Tennessee Night_
- **2019** — Song Competition Winner — Woody Guthrie Folk Festival ("Train")
- **2019** — Reached #72 on the _Americana Music Association_ Top 100 Albums Chart
- **2019** — Album of the Week — _Roots Paradise_
"""

    media_features = """# Media Features

Reference list of media features, spotlight coverage, and list inclusions.

## Song & Album Features

- **The Atlantic** — Featured song: "A Good American Life" (2015)
- **For The Country Record** — Featured song: "A Good American Life" (2015)
- **The Irish Times** — Spotlight on album _Tennessee Night_ (2017)
- **MusicRiot.co.uk** — "Flag" selected for Allan's 5 Songs list (2015)

## List Inclusions

- **The Telegraph (UK)** — Best country albums of 2015 — _A Good American Life_
- **Americana Music Association** — Top 100 Albums Chart, #72 (2019)
- **Roots Paradise** — Album of the Week (2019)
- **The Alternate Root** — Top Ten Songs of the Week (2017)

## Festival Recognition

- **Woody Guthrie Folk Festival** — Song competition winner for "Train" (2019)
"""

    (press_dir / "reviews.md").write_text(reviews.strip() + "\n", encoding="utf-8")
    (press_dir / "interviews.md").write_text(interviews.strip() + "\n", encoding="utf-8")
    (press_dir / "awards.md").write_text(awards.strip() + "\n", encoding="utf-8")
    (press_dir / "media-features.md").write_text(media_features.strip() + "\n", encoding="utf-8")

    readme = [
        "# Press & Recognition",
        "",
        "Reference documents compiled from the archived EPK and albums pages.",
        "These are source-of-truth citations, not summaries of the underlying coverage.",
        "",
        "- [Reviews](reviews.md)",
        "- [Interviews](interviews.md)",
        "- [Awards & Chart Recognition](awards.md)",
        "- [Media Features](media-features.md)",
        "",
    ]
    (press_dir / "README.md").write_text("\n".join(readme), encoding="utf-8")


def write_doc(
    path: Path,
    *,
    title: str,
    date: str,
    status: str,
    original_url: str,
    body: str,
    tags: list[str],
) -> None:
    frontmatter = (
        "---\n"
        f'title: "{title}"\n'
        f'date: "{date}"\n'
        f"tags:{yaml_list(tags)}\n"
        f'original_url: "{original_url}"\n'
        f"status: {status}\n"
        "---"
    )
    path.write_text(f"{frontmatter}\n\n{body.strip()}\n", encoding="utf-8")


def write_root_readme() -> None:
    readme = """# Content Layer

This directory is the **authoritative source of truth** for Ed Dupas written work.

## Repository Layers

- `archive/` — Immutable historical snapshot of the old Squarespace website. Never edit.
- `content/` — Living repository for essays, albums, EPK, and press references.

## Future Workflow

1. Write a new essay in `content/thoughts/...`
2. Commit to Git
3. Publish to Squarespace or another presentation layer

Squarespace is a publishing destination, not the master repository.

## Structure

- `thoughts/` — Essays organized by theme
- `albums/` — Album reference pages
- `epk/` — Press kit
- `press-recognition/` — Reviews, interviews, awards, and media features
"""
    (CONTENT_DIR / "README.md").write_text(readme, encoding="utf-8")


def validate_post_coverage() -> None:
    archived = {path.stem for path in POSTS_DIR.glob("*.md")}
    mapped = set(POST_CATEGORIES)
    missing = archived - mapped
    extra = mapped - archived
    if missing:
        raise ValueError(f"Uncategorized archived posts: {sorted(missing)}")
    if extra:
        raise ValueError(f"Unknown mapped posts: {sorted(extra)}")


def main() -> None:
    validate_post_coverage()
    index_rows = migrate_thoughts()
    write_thoughts_indexes(index_rows)
    write_albums()
    write_epk()
    write_press_recognition()
    write_root_readme()
    print(f"Built content layer with {len(index_rows)} essays.")


if __name__ == "__main__":
    main()
