"""One-page albums/music page archiver for eddupas.com/albums."""

from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import html2text
from bs4 import BeautifulSoup

from scraper import (
    IMAGE_URL_PATTERN,
    ImageInfo,
    PROJECT_ROOT,
    REQUEST_DELAY_SECONDS,
    BlogArchiver,
)

ALBUMS_DIR = PROJECT_ROOT / "archive" / "albums"
ALBUMS_IMAGES_DIR = ALBUMS_DIR / "images"
ALBUMS_URL = "https://www.eddupas.com/albums"
ALBUMS_RAW_HTML = ALBUMS_DIR / "albums.raw.html"
ALBUMS_HTML = ALBUMS_DIR / "albums.html"
ALBUMS_MD = ALBUMS_DIR / "albums.md"
ALBUMS_METADATA = ALBUMS_DIR / "metadata.json"

EMAIL_PATTERN = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
SOCIAL_HOSTS = (
    "facebook.com",
    "instagram.com",
    "youtube.com",
    "soundcloud.com",
    "spotify.com",
    "twitter.com",
    "x.com",
)
EMBED_HOSTS = ("youtube.com", "youtu.be", "soundcloud.com", "spotify.com", "vimeo.com")


class AlbumsArchiver(BlogArchiver):
    """Archive the Squarespace music/albums page."""

    def __init__(self) -> None:
        super().__init__()
        self.downloaded: dict[str, str] = {}

    def ensure_dirs(self) -> None:
        ALBUMS_DIR.mkdir(parents=True, exist_ok=True)
        ALBUMS_IMAGES_DIR.mkdir(parents=True, exist_ok=True)

    def extract_main_content(self, soup: BeautifulSoup) -> BeautifulSoup | None:
        main = soup.select_one("#content.main-content")
        if not main:
            return None
        page_layout = main.select_one('.sqs-layout[data-type="page"]')
        return page_layout or main

    def extract_page_title(self, soup: BeautifulSoup) -> str:
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            return og["content"].split("—")[0].strip()
        if soup.title:
            return soup.title.get_text(strip=True).split("—")[0].strip()
        return "Music"

    def extract_headings(self, content: BeautifulSoup) -> list[str]:
        headings: list[str] = []
        for level in ("h1", "h2", "h3", "h4", "h5", "h6"):
            for tag in content.find_all(level):
                text = tag.get_text(" ", strip=True)
                if text and text not in headings:
                    headings.append(text)
        return headings

    def extract_links(self, content: BeautifulSoup, page_url: str) -> list[dict[str, str]]:
        links: list[dict[str, str]] = []
        seen: set[str] = set()
        for anchor in content.find_all("a", href=True):
            href = anchor.get("href", "").strip()
            if not href or href.startswith("#") or href.startswith("javascript:"):
                continue
            absolute = urljoin(page_url, href)
            if absolute in seen:
                continue
            seen.add(absolute)
            links.append(
                {
                    "text": anchor.get_text(" ", strip=True),
                    "url": absolute,
                }
            )
        return links

    def extract_press_quotes(self, content: BeautifulSoup) -> list[dict[str, str]]:
        quotes: list[dict[str, str]] = []
        for blockquote in content.find_all("blockquote"):
            quote_text = blockquote.get_text(" ", strip=True)
            quote_text = re.sub(r"^[“\"]+|[”\"]+$", "", quote_text).strip()
            source = ""
            figure = blockquote.find_parent("figure")
            if figure:
                source_el = figure.select_one("figcaption.source, figcaption")
                if source_el:
                    source = source_el.get_text(" ", strip=True).lstrip("—").strip()
            if not source and blockquote.find("a"):
                link = blockquote.find("a")
                source = link.get_text(" ", strip=True) if link else ""
            if quote_text:
                quotes.append({"quote": quote_text, "source": source})
        return quotes

    def extract_albums(self, content: BeautifulSoup) -> list[dict[str, str]]:
        albums: list[dict[str, str]] = []
        for h2 in content.find_all("h2"):
            title = h2.get_text(" ", strip=True)
            if not title or title.startswith("***"):
                continue
            section = {"title": title, "description": ""}
            parts: list[str] = []
            for sibling in h2.next_siblings:
                if getattr(sibling, "name", None) == "h2":
                    break
                if getattr(sibling, "name", None) in ("p", "blockquote"):
                    parts.append(sibling.get_text(" ", strip=True))
            section["description"] = "\n\n".join(part for part in parts if part)
            albums.append(section)
        return albums

    def extract_embeds(self, content: BeautifulSoup, page_url: str) -> list[dict[str, str]]:
        embeds: list[dict[str, str]] = []
        seen: set[str] = set()

        for iframe in content.find_all("iframe", src=True):
            src = urljoin(page_url, iframe["src"])
            if src in seen:
                continue
            seen.add(src)
            embed_type = "iframe"
            for host in EMBED_HOSTS:
                if host in src.lower():
                    embed_type = host.split(".")[0]
                    break
            embeds.append({"type": embed_type, "url": src})

        for node in content.select("[data-html]"):
            raw = node.get("data-html", "")
            if "youtube.com/embed/" in raw:
                match = re.search(r'src="([^"]+youtube[^"]+)"', raw)
                if match:
                    src = match.group(1)
                    if src not in seen:
                        seen.add(src)
                        embeds.append({"type": "youtube", "url": src})

        for link in content.find_all("a", href=True):
            href = urljoin(page_url, link["href"])
            if href in seen:
                continue
            if any(host in href.lower() for host in EMBED_HOSTS):
                seen.add(href)
                embeds.append({"type": "link", "url": href})

        return embeds

    def extract_contact_info(self, content: BeautifulSoup, page_url: str) -> dict[str, list[str]]:
        emails: set[str] = set()
        phones: set[str] = set()

        for anchor in content.find_all("a", href=True):
            href = anchor["href"]
            if href.startswith("mailto:"):
                email = href.replace("mailto:", "").split("?")[0].strip()
                if email:
                    emails.add(email)

        for match in EMAIL_PATTERN.findall(content.get_text("\n", strip=True)):
            emails.add(match)

        text = content.get_text("\n", strip=True)
        for match in re.findall(r"\+?\d[\d\s().-]{8,}\d", text):
            cleaned = re.sub(r"\s+", " ", match.strip())
            if len(cleaned) >= 10:
                phones.add(cleaned)

        return {
            "emails": sorted(emails),
            "phones": sorted(phones),
        }

    def extract_social_links(self, content: BeautifulSoup, page_url: str) -> list[dict[str, str]]:
        social: list[dict[str, str]] = []
        seen: set[str] = set()
        for anchor in content.find_all("a", href=True):
            href = urljoin(page_url, anchor["href"])
            if href in seen:
                continue
            host = urlparse(href).netloc.lower()
            if not any(social_host in host for social_host in SOCIAL_HOSTS):
                continue
            seen.add(href)
            social.append(
                {
                    "label": anchor.get("aria-label") or anchor.get_text(" ", strip=True),
                    "url": href,
                }
            )
        return social

    def collect_image_urls(self, content: BeautifulSoup, page_url: str) -> list[ImageInfo]:
        images = self.extract_images(content, page_url)

        for anchor in content.select("a.image-slide-anchor[href], a[href*='squarespace-cdn.com']"):
            href = anchor.get("href", "")
            if href and self.is_content_image_url(self.resolve_image_url(href, page_url)):
                url = self.resolve_image_url(href, page_url)
                key = self.canonical_image_key(url)
                if not any(self.canonical_image_key(img.url) == key for img in images):
                    images.append(ImageInfo(url=url, caption=anchor.get("data-title", "").strip()))

        for match in IMAGE_URL_PATTERN.finditer(str(content)):
            url = self.resolve_image_url(match.group(0), page_url)
            if not self.is_content_image_url(url):
                continue
            key = self.canonical_image_key(url)
            if not any(self.canonical_image_key(img.url) == key for img in images):
                images.append(ImageInfo(url=url))

        for anchor in content.find_all("a", href=True):
            href = anchor["href"]
            if href.startswith("/s/") or re.search(r"\.(png|jpe?g|webp|gif|pdf)$", href, re.I):
                asset_url = urljoin(page_url, href)
                key = self.canonical_image_key(asset_url)
                if not any(self.canonical_image_key(img.url) == key for img in images):
                    images.append(ImageInfo(url=asset_url, caption=Path(urlparse(asset_url).path).name))

        return images

    def download_image(self, url: str) -> str:
        if url in self.downloaded:
            return self.downloaded[url]

        filename = self.image_local_name(url)
        destination = ALBUMS_IMAGES_DIR / filename

        if not destination.exists():
            response = self.session.get(url, timeout=30)
            response.raise_for_status()
            content_type = response.headers.get("Content-Type", "").lower()
            if "webp" in content_type and destination.suffix.lower() != ".webp":
                destination = destination.with_suffix(".webp")
            elif "png" in content_type and destination.suffix.lower() not in (".png", ".webp"):
                destination = destination.with_suffix(".png")
            elif ("jpeg" in content_type or "jpg" in content_type) and destination.suffix.lower() not in (
                ".jpg",
                ".jpeg",
                ".webp",
            ):
                destination = destination.with_suffix(".jpg")
            destination.write_bytes(response.content)
            logging.info("Downloaded albums asset %s -> albums/images/%s", url, destination.name)
            time.sleep(REQUEST_DELAY_SECONDS)

        relative = f"images/{destination.name}"
        self.downloaded[url] = relative
        return relative

    def rewrite_image_urls(self, content: BeautifulSoup, images: list[ImageInfo]) -> None:
        url_map = {image.url: image.local_path for image in images if image.local_path}
        canonical_map = {self.canonical_image_key(url): path for url, path in url_map.items()}

        for img in content.find_all("img"):
            for candidate in (
                self.pick_best_image_url(img),
                img.get("src"),
                img.get("data-src"),
                img.get("data-image"),
            ):
                if not candidate:
                    continue
                resolved = self.resolve_image_url(candidate, "")
                key = self.canonical_image_key(resolved)
                if key in canonical_map:
                    img["src"] = canonical_map[key]
                    for attr in ("data-src", "data-image", "srcset"):
                        if img.has_attr(attr):
                            del img[attr]
                    break

        for anchor in content.find_all("a", href=True):
            resolved = self.resolve_image_url(anchor["href"], "")
            key = self.canonical_image_key(resolved)
            if key in canonical_map:
                anchor["href"] = canonical_map[key]

    def html_to_markdown(self, content: BeautifulSoup) -> str:
        converter = html2text.HTML2Text()
        converter.body_width = 0
        converter.ignore_links = False
        converter.ignore_images = False
        converter.single_line_break = False
        return converter.handle(str(content)).strip()

    def build_metadata(
        self,
        *,
        title: str,
        page_url: str,
        headings: list[str],
        albums: list[dict[str, str]],
        images: list[ImageInfo],
        links: list[dict[str, str]],
        embeds: list[dict[str, str]],
        press_quotes: list[dict[str, str]],
        contact_info: dict[str, list[str]],
        social_links: list[dict[str, str]],
    ) -> dict[str, Any]:
        return {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "original_url": page_url,
            "title": title,
            "headings": headings,
            "albums": albums,
            "images": [image.__dict__ for image in images],
            "image_count": len(images),
            "links": links,
            "embeds": embeds,
            "press_quotes": press_quotes,
            "contact_info": contact_info,
            "social_links": social_links,
        }

    def archive(self, page_url: str = ALBUMS_URL) -> dict[str, Any]:
        self.ensure_dirs()
        logging.info("Fetching albums page: %s", page_url)

        response = self.fetch(page_url)
        raw_html = response.text
        ALBUMS_RAW_HTML.write_text(raw_html, encoding="utf-8")

        soup = BeautifulSoup(raw_html, "lxml")
        content = self.extract_main_content(soup)
        if content is None:
            raise ValueError("Could not find albums page main content")

        title = self.extract_page_title(soup)
        headings = self.extract_headings(content)
        album_sections = self.extract_albums(content)
        images = self.collect_image_urls(content, page_url)
        for image in images:
            image.local_path = self.download_image(image.url)

        content_copy = BeautifulSoup(str(content), "lxml")
        content_root = content_copy.find()
        if content_root is None:
            raise ValueError("Could not clone albums page content")

        self.rewrite_image_urls(content_root, images)
        clean_html = content_root.decode_contents()
        markdown_body = self.html_to_markdown(content_root)

        for image in images:
            if image.local_path:
                markdown_body = markdown_body.replace(image.url, image.local_path)
                basename = Path(image.local_path).name
                markdown_body = re.sub(
                    rf"!\[([^\]]*)\]\((?:\.\./)?(?:images/)?{re.escape(basename)}\)",
                    rf"![\1]({image.local_path})",
                    markdown_body,
                )

        ALBUMS_HTML.write_text(clean_html, encoding="utf-8")
        ALBUMS_MD.write_text(f"# {title}\n\n{markdown_body}\n", encoding="utf-8")

        metadata = self.build_metadata(
            title=title,
            page_url=page_url,
            headings=headings,
            albums=album_sections,
            images=images,
            links=self.extract_links(content, page_url),
            embeds=self.extract_embeds(content, page_url),
            press_quotes=self.extract_press_quotes(content),
            contact_info=self.extract_contact_info(content, page_url),
            social_links=self.extract_social_links(content, page_url),
        )
        ALBUMS_METADATA.write_text(json.dumps(metadata, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        logging.info(
            "Albums page archived: %d images, %d albums, %d quotes, %d embeds",
            len(images),
            len(album_sections),
            len(metadata["press_quotes"]),
            len(metadata["embeds"]),
        )
        return metadata


def validate_albums() -> int:
    errors: list[str] = []

    required_files = [ALBUMS_RAW_HTML, ALBUMS_HTML, ALBUMS_MD, ALBUMS_METADATA]
    for path in required_files:
        if not path.exists():
            errors.append(f"Missing file: {path.relative_to(PROJECT_ROOT)}")

    metadata: dict[str, Any] = {}
    if ALBUMS_METADATA.exists():
        try:
            metadata = json.loads(ALBUMS_METADATA.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            errors.append("albums/metadata.json is not valid JSON")

    images = metadata.get("images", [])
    for image in images:
        local_path = image.get("local_path", "")
        if not local_path:
            errors.append(f"Image missing local_path: {image.get('url', '')}")
            continue
        file_path = ALBUMS_DIR / local_path
        if not file_path.exists():
            errors.append(f"Missing image file: {local_path}")

    if ALBUMS_HTML.exists():
        html = ALBUMS_HTML.read_text(encoding="utf-8")
        for match in re.finditer(r'src="(images/[^"]+)"', html):
            rel = match.group(1)
            if not (ALBUMS_DIR / rel).exists():
                errors.append(f"Broken HTML image path: {rel}")

    print("\n" + "=" * 72)
    print("ALBUMS VALIDATION")
    print("=" * 72)
    print(f"Original URL:     {metadata.get('original_url', ALBUMS_URL)}")
    print(f"Title:            {metadata.get('title', '(unknown)')}")
    print(f"Album sections:   {len(metadata.get('albums', []))}")
    print(f"Images:           {len(images)}")
    print(f"Press quotes:     {len(metadata.get('press_quotes', []))}")
    print(f"Embeds:           {len(metadata.get('embeds', []))}")
    print(f"Links:            {len(metadata.get('links', []))}")
    print(f"Files on disk:    {len(list(ALBUMS_IMAGES_DIR.glob('*')))} in albums/images/")

    if errors:
        print(f"\nIssues found: {len(errors)}")
        for err in errors:
            print(f"  - {err}")
    else:
        print("\nAlbums archive is complete. Open archive/albums/albums.html in your browser to preview.")

    print("=" * 72)
    return 1 if errors else 0
