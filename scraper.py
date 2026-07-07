#!/usr/bin/env python3
"""Archive EdDupas.com blog posts from sitemap.xml."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
import re
import ssl
import sys
import time
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urljoin, urlparse

import html2text
import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter

PROJECT_ROOT = Path(__file__).resolve().parent
SITEMAP_PATH = PROJECT_ROOT / "sitemap.xml"
ARCHIVE_DIR = PROJECT_ROOT / "archive"
POSTS_DIR = ARCHIVE_DIR / "posts"
IMAGES_DIR = ARCHIVE_DIR / "images"
LOGS_DIR = PROJECT_ROOT / "logs"

BLOG_POST_PATTERN = re.compile(
    r"^https?://(?:www\.)?eddupas\.com/blog-1/\d{4}/\d{1,2}/\d{1,2}/[^/]+/?$",
    re.IGNORECASE,
)
CATEGORY_PAGE_PATTERN = re.compile(
    r"^https?://(?:www\.)?eddupas\.com/blog-1/category/[^/]+/?$",
    re.IGNORECASE,
)
TAG_PAGE_PATTERN = re.compile(
    r"^https?://(?:www\.)?eddupas\.com/blog-1/tag/[^/]+/?$",
    re.IGNORECASE,
)
POST_PATH_PATTERN = re.compile(
    r"/blog-1/\d{4}/\d{1,2}/\d{1,2}/[^/#\s\"']+",
    re.IGNORECASE,
)

IMAGE_URL_PATTERN = re.compile(
    r"https://(?:images\.squarespace-cdn\.com/content/v1/[^\s\"'<>\\]+"
    r"|static\d*\.squarespace\.com/static/[^\s\"'<>\\]+)",
    re.IGNORECASE,
)
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".heif", ".avif", ".tif", ".tiff")
IMAGE_SKIP_FRAGMENTS = (
    "squarespace.com/universal",
    "default-favicon",
    "graph.facebook.com",
    "assets.squarespace.com/universal",
)
USER_AGENT = (
    "SquarespaceArchiveBot/1.0 (+https://github.com/local/archive; blog preservation)"
)
REQUEST_TIMEOUT = 30
REQUEST_DELAY_SECONDS = 0.5


class TLSAdapter(HTTPAdapter):
    """Use the OS certificate store (fixes Windows SSL issues with certifi-only bundles)."""

    def init_poolmanager(self, *args, **kwargs):
        kwargs["ssl_context"] = ssl.create_default_context()
        return super().init_poolmanager(*args, **kwargs)


@dataclass
class ImageInfo:
    url: str
    caption: str = ""
    local_path: str = ""


@dataclass
class PostRecord:
    title: str
    date: str
    last_modified: str
    categories: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    original_url: str = ""
    slug: str = ""
    article_html: str = ""
    clean_text: str = ""
    images: list[ImageInfo] = field(default_factory=list)
    markdown_file: str = ""
    html_file: str = ""
    status: str = "pending"
    error: str = ""


def setup_logging() -> None:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler(LOGS_DIR / "scrape.log", encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )


def normalize_url(url: str) -> str:
    parsed = urlparse(url.strip())
    path = parsed.path.rstrip("/")
    return f"https://www.eddupas.com{path}"


def slug_from_url(url: str) -> str:
    path = urlparse(url).path.rstrip("/")
    return path.split("/")[-1]


def parse_iso_date(value: str | None) -> str:
    if not value:
        return ""
    value = value.strip()
    cleaned = value.replace("Z", "+00:00")
    if re.search(r"[+-]\d{4}$", cleaned):
        cleaned = f"{cleaned[:-5]}{cleaned[-5:-2]}:{cleaned[-2:]}"
    try:
        return datetime.fromisoformat(cleaned).strftime("%Y-%m-%d")
    except ValueError:
        pass
    match = re.match(r"(\d{4}-\d{2}-\d{2})", value)
    return match.group(1) if match else value


def date_from_url(url: str) -> str:
    match = re.search(r"/blog-1/(\d{4})/(\d{1,2})/(\d{1,2})/", url)
    if not match:
        return ""
    year, month, day = match.groups()
    return f"{year}-{int(month):02d}-{int(day):02d}"


def load_sitemap(path: Path) -> BeautifulSoup:
    content = path.read_text(encoding="utf-8")
    start = content.find("<urlset")
    if start == -1:
        raise ValueError(f"Could not find <urlset> in {path}")
    if start > 0:
        logging.warning(
            "Stripping %d bytes of non-XML preamble from sitemap before parsing",
            start,
        )
        content = content[start:]
    return BeautifulSoup(content, "lxml-xml")


def discover_blog_posts(sitemap: BeautifulSoup) -> list[dict[str, str]]:
    posts: list[dict[str, str]] = []
    for url_tag in sitemap.find_all("url"):
        loc = url_tag.find("loc")
        if not loc or not loc.text:
            continue
        url = normalize_url(loc.text)
        if not BLOG_POST_PATTERN.match(url):
            continue
        lastmod_tag = url_tag.find("lastmod")
        lastmod = lastmod_tag.text.strip() if lastmod_tag and lastmod_tag.text else ""
        posts.append({"url": url, "sitemap_lastmod": lastmod})
    posts.sort(key=lambda item: item["url"], reverse=True)
    return posts


def discover_taxonomy_pages(sitemap: BeautifulSoup) -> tuple[list[str], list[str]]:
    categories: list[str] = []
    tags: list[str] = []
    for url_tag in sitemap.find_all("url"):
        loc = url_tag.find("loc")
        if not loc or not loc.text:
            continue
        url = normalize_url(loc.text)
        if CATEGORY_PAGE_PATTERN.match(url):
            categories.append(url)
        elif TAG_PAGE_PATTERN.match(url):
            tags.append(url)
    return categories, tags


class BlogArchiver:
    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.mount("https://", TLSAdapter())
        self.session.headers.update({"User-Agent": USER_AGENT})
        self.downloaded_images: dict[str, str] = {}
        self.category_map: dict[str, list[str]] = {}
        self.tag_map: dict[str, list[str]] = {}
        self.stats = {
            "discovered": 0,
            "archived": 0,
            "failed": 0,
            "skipped": 0,
            "images_downloaded": 0,
        }

    def fetch(self, url: str) -> requests.Response:
        response = self.session.get(url, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        time.sleep(REQUEST_DELAY_SECONDS)
        return response

    def build_taxonomy_maps(self, sitemap: BeautifulSoup) -> None:
        category_pages, tag_pages = discover_taxonomy_pages(sitemap)
        logging.info(
            "Building taxonomy index from %d category pages and %d tag pages",
            len(category_pages),
            len(tag_pages),
        )

        for page_url in category_pages:
            label = unquote(page_url.rstrip("/").split("/")[-1])
            try:
                html = self.fetch(page_url).text
            except requests.RequestException as exc:
                logging.warning("Could not fetch category page %s: %s", page_url, exc)
                continue
            for match in POST_PATH_PATTERN.findall(html):
                post_url = normalize_url(match)
                self.category_map.setdefault(post_url, [])
                if label not in self.category_map[post_url]:
                    self.category_map[post_url].append(label)

        for page_url in tag_pages:
            label = unquote(page_url.rstrip("/").split("/")[-1].replace("+", " "))
            try:
                html = self.fetch(page_url).text
            except requests.RequestException as exc:
                logging.warning("Could not fetch tag page %s: %s", page_url, exc)
                continue
            for match in POST_PATH_PATTERN.findall(html):
                post_url = normalize_url(match)
                self.tag_map.setdefault(post_url, [])
                if label not in self.tag_map[post_url]:
                    self.tag_map[post_url].append(label)

    def extract_title(self, soup: BeautifulSoup) -> str:
        article = soup.select_one("article.entry")
        if article:
            title_el = article.select_one(".entry-title")
            if title_el:
                return title_el.get_text(" ", strip=True)
        og_title = soup.find("meta", property="og:title")
        if og_title and og_title.get("content"):
            return og_title["content"].split("—")[0].strip()
        if soup.title:
            return soup.title.get_text(strip=True).split("—")[0].strip()
        return ""

    def extract_dates(self, soup: BeautifulSoup, url: str) -> tuple[str, str]:
        published = ""
        modified = ""

        json_ld = soup.find("script", type="application/ld+json")
        if json_ld and json_ld.string:
            try:
                data = json.loads(json_ld.string)
                if isinstance(data, dict):
                    published = parse_iso_date(data.get("datePublished"))
                    modified = parse_iso_date(data.get("dateModified"))
            except json.JSONDecodeError:
                pass

        if not published:
            meta_pub = soup.find("meta", attrs={"itemprop": "datePublished"})
            if meta_pub and meta_pub.get("content"):
                published = parse_iso_date(meta_pub["content"])

        if not modified:
            meta_mod = soup.find("meta", attrs={"itemprop": "dateModified"})
            if meta_mod and meta_mod.get("content"):
                modified = parse_iso_date(meta_mod["content"])

        article = soup.select_one("article.entry")
        if article:
            if not published:
                pub_time = article.select_one("time.dt-published")
                if pub_time and pub_time.get("datetime"):
                    published = parse_iso_date(pub_time["datetime"])
            if not modified:
                mod_time = article.select_one("time.dt-updated")
                if mod_time and mod_time.get("datetime"):
                    modified = parse_iso_date(mod_time["datetime"])

        if not published:
            published = date_from_url(url)
        if not modified:
            modified = published
        return published, modified

    def extract_taxonomy_from_article(self, article: BeautifulSoup) -> tuple[list[str], list[str]]:
        categories: list[str] = []
        tags: list[str] = []

        for link in article.select('a[href*="/blog-1/category/"]'):
            label = link.get_text(strip=True)
            if label and label not in categories:
                categories.append(label)

        for link in article.select('a[href*="/blog-1/tag/"]'):
            label = unquote(link.get_text(strip=True))
            if label and label not in tags:
                tags.append(label)

        for block in article.select(".entry-categories a, .entry-tags a, .post-categories a, .post-tags a"):
            href = block.get("href", "")
            label = block.get_text(strip=True)
            if not label:
                continue
            if "/category/" in href and label not in categories:
                categories.append(label)
            elif "/tag/" in href and label not in tags:
                tags.append(label)

        return categories, tags

    def resolve_image_url(self, raw_url: str, page_url: str) -> str:
        if not raw_url:
            return ""
        url = urljoin(page_url, raw_url.strip())
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            return ""
        return url.split("#")[0]

    def canonical_image_key(self, url: str) -> str:
        parsed = urlparse(url)
        return f"{parsed.scheme}://{parsed.netloc}{unquote(parsed.path)}".lower()

    def is_content_image_url(self, url: str) -> bool:
        if not url or not url.startswith("http"):
            return False
        if any(skip in url for skip in IMAGE_SKIP_FRAGMENTS):
            return False
        path = urlparse(url).path.lower()
        return (
            "squarespace-cdn.com/content/v1/" in url.lower()
            or "static" in urlparse(url).netloc.lower()
            and "squarespace.com" in urlparse(url).netloc.lower()
        ) and (path.endswith(IMAGE_EXTENSIONS) or "/content/v1/" in url.lower())

    def pick_best_image_url(self, img_tag: Any) -> str:
        candidates: list[str] = []
        for attr in ("data-image", "data-src", "src"):
            value = img_tag.get(attr)
            if value and not value.startswith("data:"):
                candidates.append(value)

        for attr in ("srcset", "data-srcset"):
            srcset = img_tag.get(attr)
            if not srcset:
                continue
            parts = [part.strip().split()[0] for part in srcset.split(",") if part.strip()]
            candidates.extend(parts)

        for candidate in candidates:
            if self.is_content_image_url(self.resolve_image_url(candidate, "")):
                return candidate
        return candidates[0] if candidates else ""

    def caption_for_image(self, img_tag: Any, figure: Any | None) -> str:
        if figure:
            caption_el = figure.find("figcaption")
            if not caption_el:
                caption_el = figure.select_one(".image-caption, .image-caption-wrapper")
            if caption_el:
                return caption_el.get_text(" ", strip=True)
        alt_text = img_tag.get("alt", "").strip() if img_tag else ""
        return alt_text

    def urls_from_style(self, style: str) -> list[str]:
        if not style:
            return []
        return re.findall(r'url\(["\']?(https?://[^"\')]+)["\']?\)', style, flags=re.IGNORECASE)

    def add_image(
        self,
        images: list[ImageInfo],
        seen: set[str],
        raw_url: str,
        page_url: str,
        caption: str = "",
    ) -> None:
        url = self.resolve_image_url(raw_url, page_url)
        if not url or not self.is_content_image_url(url):
            return
        key = self.canonical_image_key(url)
        if key in seen:
            return
        images.append(ImageInfo(url=url, caption=caption))
        seen.add(key)

    def extract_images(self, article: BeautifulSoup, page_url: str) -> list[ImageInfo]:
        images: list[ImageInfo] = []
        seen: set[str] = set()

        for figure in article.select("figure"):
            img = figure.find("img")
            if img:
                url = self.pick_best_image_url(img)
                self.add_image(images, seen, url, page_url, self.caption_for_image(img, figure))
                continue
            for tag in figure.find_all(style=True):
                for style_url in self.urls_from_style(tag.get("style", "")):
                    self.add_image(images, seen, style_url, page_url)

        for picture in article.select("picture"):
            figure = picture.find_parent("figure")
            caption = ""
            if figure:
                caption = self.caption_for_image(picture.find("img"), figure)
            for source in picture.find_all("source"):
                for attr in ("srcset", "data-srcset", "src", "data-src"):
                    val = source.get(attr)
                    if not val:
                        continue
                    if attr.endswith("srcset"):
                        parts = [p.strip().split()[0] for p in val.split(",") if p.strip()]
                        for part in parts:
                            self.add_image(images, seen, part, page_url, caption)
                    else:
                        self.add_image(images, seen, val, page_url, caption)
            img = picture.find("img")
            if img:
                self.add_image(
                    images, seen, self.pick_best_image_url(img), page_url, caption or self.caption_for_image(img, figure)
                )

        for img in article.find_all("img"):
            self.add_image(
                images,
                seen,
                self.pick_best_image_url(img),
                page_url,
                self.caption_for_image(img, img.find_parent("figure")),
            )

        for tag in article.find_all(style=True):
            for style_url in self.urls_from_style(tag.get("style", "")):
                self.add_image(images, seen, style_url, page_url)

        for match in IMAGE_URL_PATTERN.finditer(str(article)):
            self.add_image(images, seen, unquote(match.group(0)), page_url)

        return images

    def extract_article_html(self, soup: BeautifulSoup) -> BeautifulSoup | None:
        article = soup.select_one("article.entry")
        if not article:
            return None
        content = article.select_one(".entry-content")
        if not content:
            return None
        return content

    def html_to_markdown(self, content: BeautifulSoup) -> str:
        converter = html2text.HTML2Text()
        converter.body_width = 0
        converter.ignore_links = False
        converter.ignore_images = False
        converter.single_line_break = False
        return converter.handle(str(content)).strip()

    def clean_text_from_html(self, content: BeautifulSoup) -> str:
        text = content.get_text("\n", strip=True)
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        return "\n\n".join(lines)

    def sanitize_filename(self, name: str) -> str:
        name = unquote(name)
        name = unicodedata.normalize("NFKD", name)
        name = re.sub(r"[^\w.\-]+", "_", name, flags=re.UNICODE)
        return name.strip("._") or "image"

    def image_local_name(self, url: str) -> str:
        parsed = urlparse(url)
        parts = [unquote(part) for part in parsed.path.split("/") if part]
        basename = self.sanitize_filename(parts[-1]) if parts else "image"
        if not basename or basename == "image":
            digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]
            return f"image_{digest}.jpg"
        if not Path(basename).suffix:
            basename += ".jpg"

        # Squarespace stores each upload in a unique folder; use that to avoid collisions
        # on generic names like image-asset.jpeg.
        skip_prefixes = {"content", "v1", "static", "t"}
        candidate_ids = [
            self.sanitize_filename(part)
            for part in parts[:-1]
            if part not in skip_prefixes and not re.fullmatch(r"[a-f0-9]{24}", part, re.I)
        ]
        if candidate_ids:
            folder_id = candidate_ids[-1]
            if folder_id:
                return f"{folder_id}_{basename}"

        digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]
        stem = Path(basename).stem
        suffix = Path(basename).suffix
        return f"{stem}_{digest}{suffix}"

    def download_image(self, url: str) -> str:
        if url in self.downloaded_images:
            return self.downloaded_images[url]

        filename = self.image_local_name(url)
        destination = IMAGES_DIR / filename

        if not destination.exists():
            response = self.session.get(url, timeout=REQUEST_TIMEOUT)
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
            self.stats["images_downloaded"] += 1
            logging.info("Downloaded image %s -> images/%s", url, destination.name)
            time.sleep(REQUEST_DELAY_SECONDS)

        relative = f"images/{destination.name}"
        self.downloaded_images[url] = relative
        return relative

    def rewrite_image_urls(self, content: BeautifulSoup, images: list[ImageInfo]) -> None:
        url_map = {image.url: image.local_path for image in images if image.local_path}
        for img in content.find_all("img"):
            original = self.resolve_image_url(self.pick_best_image_url(img), "")
            for candidate in (original, img.get("src"), img.get("data-src"), img.get("data-image")):
                if not candidate:
                    continue
                resolved = self.resolve_image_url(candidate, original or "")
                if resolved in url_map:
                    img["src"] = f"../{url_map[resolved]}"
                    for attr in ("data-src", "data-image", "srcset"):
                        if img.has_attr(attr):
                            del img[attr]
                    break

    def build_markdown(self, post: PostRecord, markdown_body: str) -> str:
        front_matter = {
            "title": post.title,
            "date": post.date,
            "last_modified": post.last_modified,
            "categories": post.categories,
            "tags": post.tags,
            "original_url": post.original_url,
        }
        yaml_lines = ["---"]
        for key, value in front_matter.items():
            if isinstance(value, list):
                if value:
                    yaml_lines.append(f"{key}:")
                    for item in value:
                        yaml_lines.append(f"  - {json.dumps(item, ensure_ascii=False)}")
                else:
                    yaml_lines.append(f"{key}: []")
            else:
                yaml_lines.append(f"{key}: {json.dumps(value, ensure_ascii=False)}")
        yaml_lines.append("---")
        return "\n".join(yaml_lines) + "\n\n" + markdown_body + "\n"

    def post_is_complete(self, slug: str) -> bool:
        md_path = POSTS_DIR / f"{slug}.md"
        html_path = POSTS_DIR / f"{slug}.html"
        return md_path.exists() and html_path.exists() and md_path.stat().st_size > 0

    def scrape_post(self, url: str, sitemap_lastmod: str = "") -> PostRecord:
        slug = slug_from_url(url)
        record = PostRecord(title="", date="", last_modified="", original_url=url, slug=slug)

        response = self.fetch(url)
        soup = BeautifulSoup(response.text, "lxml")

        record.title = self.extract_title(soup)
        published, modified = self.extract_dates(soup, url)
        record.date = published
        record.last_modified = modified or parse_iso_date(sitemap_lastmod) or published

        article = soup.select_one("article.entry")
        if not article:
            raise ValueError("Could not find article content")

        article_categories, article_tags = self.extract_taxonomy_from_article(article)
        record.categories = article_categories or self.category_map.get(url, [])
        record.tags = article_tags or self.tag_map.get(url, [])

        content = self.extract_article_html(soup)
        if content is None:
            raise ValueError("Could not find entry content")

        record.images = self.extract_images(content, url)
        for image in record.images:
            image.local_path = self.download_image(image.url)

        content_copy = BeautifulSoup(str(content), "lxml")
        content_root = content_copy.find()
        if content_root is None:
            raise ValueError("Could not clone entry content")
        self.rewrite_image_urls(content_root, record.images)

        record.article_html = content_root.decode_contents()
        record.clean_text = self.clean_text_from_html(content_root)
        markdown_body = self.html_to_markdown(content_root)

        for image in record.images:
            if not image.local_path:
                continue
            local_ref = f"../{image.local_path}"
            markdown_body = markdown_body.replace(image.url, local_ref)
            markdown_body = markdown_body.replace(image.local_path, local_ref)
            basename = Path(image.local_path).name
            markdown_body = re.sub(
                rf"!\[([^\]]*)\]\((?:\.\./)?(?:images/)?{re.escape(basename)}\)",
                rf"![\1]({local_ref})",
                markdown_body,
            )

        POSTS_DIR.mkdir(parents=True, exist_ok=True)
        md_path = POSTS_DIR / f"{slug}.md"
        html_path = POSTS_DIR / f"{slug}.html"

        md_path.write_text(self.build_markdown(record, markdown_body), encoding="utf-8")
        html_path.write_text(record.article_html, encoding="utf-8")

        record.markdown_file = f"posts/{slug}.md"
        record.html_file = f"posts/{slug}.html"
        record.status = "archived"
        return record

    def write_metadata(self, records: list[PostRecord]) -> None:
        metadata_path = ARCHIVE_DIR / "metadata.json"
        existing_posts: dict[str, dict[str, Any]] = {}
        if metadata_path.exists():
            try:
                payload = json.loads(metadata_path.read_text(encoding="utf-8"))
                for post in payload.get("posts", []):
                    url = post.get("original_url")
                    if url:
                        existing_posts[url] = post
            except json.JSONDecodeError:
                logging.warning("Could not parse existing metadata.json; rebuilding from scratch")

        merged: dict[str, dict[str, Any]] = dict(existing_posts)
        for record in records:
            if record.status != "archived":
                continue
            merged[record.original_url] = {
                "title": record.title,
                "date": record.date,
                "last_modified": record.last_modified,
                "categories": record.categories,
                "tags": record.tags,
                "original_url": record.original_url,
                "slug": record.slug,
                "markdown_file": record.markdown_file,
                "html_file": record.html_file,
                "clean_text_excerpt": record.clean_text[:300],
                "images": [asdict(image) for image in record.images],
                "image_count": len(record.images),
            }

        posts = sorted(merged.values(), key=lambda item: item["date"], reverse=True)
        payload = {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "total_posts": len(posts),
            "posts": posts,
        }
        metadata_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    def write_redirects(self, records: list[PostRecord]) -> None:
        redirect_path = ARCHIVE_DIR / "redirects.csv"
        rows: dict[str, list[str]] = {}
        if redirect_path.exists():
            with redirect_path.open("r", encoding="utf-8", newline="") as handle:
                reader = csv.DictReader(handle)
                for row in reader:
                    url = row.get("original_url", "")
                    if url:
                        rows[url] = [
                            row.get("original_url", ""),
                            row.get("archive_markdown", ""),
                            row.get("archive_html", ""),
                        ]

        for record in records:
            if record.status != "archived":
                continue
            rows[record.original_url] = [
                record.original_url,
                record.markdown_file,
                record.html_file,
            ]

        with redirect_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["original_url", "archive_markdown", "archive_html"])
            for url in sorted(rows):
                writer.writerow(rows[url])

    def summarize_records(self, records: list[PostRecord]) -> dict[str, Any]:
        dates = [record.date for record in records if record.date]
        return {
            "count": len(records),
            "archived": sum(1 for record in records if record.status == "archived"),
            "failed": sum(1 for record in records if record.status == "failed"),
            "earliest": min(dates) if dates else "",
            "latest": max(dates) if dates else "",
            "images": sum(len(record.images) for record in records if record.status == "archived"),
        }


def print_test_summary(records: list[PostRecord]) -> None:
    print("\n" + "=" * 72)
    print("TEST MODE SUMMARY — first 3 posts")
    print("=" * 72)
    for index, record in enumerate(records, start=1):
        print(f"\n[{index}] {record.title}")
        print(f"    URL:            {record.original_url}")
        print(f"    Date:           {record.date}")
        print(f"    Last modified:  {record.last_modified}")
        print(f"    Categories:     {', '.join(record.categories) or '(none)'}")
        print(f"    Tags:           {', '.join(record.tags) or '(none)'}")
        print(f"    Images:         {len(record.images)}")
        for image in record.images:
            caption = image.caption or "(no caption)"
            print(f"      - {image.local_path}: {caption[:80]}")
        print(f"    Markdown:       archive/{record.markdown_file}")
        print(f"    HTML:           archive/{record.html_file}")
        print(f"    Text excerpt:   {record.clean_text[:180].replace(chr(10), ' ')}...")
        if record.status == "failed":
            print(f"    ERROR:          {record.error}")
    print("\n" + "=" * 72)


def load_archived_record(url: str, slug: str) -> PostRecord:
    metadata_path = ARCHIVE_DIR / "metadata.json"
    if metadata_path.exists():
        try:
            payload = json.loads(metadata_path.read_text(encoding="utf-8"))
            for post in payload.get("posts", []):
                if post.get("original_url") == url:
                    images = [ImageInfo(**image) for image in post.get("images", [])]
                    return PostRecord(
                        title=post.get("title", ""),
                        date=post.get("date", date_from_url(url)),
                        last_modified=post.get("last_modified", ""),
                        categories=post.get("categories", []),
                        tags=post.get("tags", []),
                        original_url=url,
                        slug=slug,
                        images=images,
                        markdown_file=post.get("markdown_file", f"posts/{slug}.md"),
                        html_file=post.get("html_file", f"posts/{slug}.html"),
                        status="archived",
                    )
        except json.JSONDecodeError:
            pass

    return PostRecord(
        title=slug.replace("-", " ").title(),
        date=date_from_url(url),
        last_modified="",
        original_url=url,
        slug=slug,
        markdown_file=f"posts/{slug}.md",
        html_file=f"posts/{slug}.html",
        status="archived",
    )


def ensure_directories() -> None:
    for path in (ARCHIVE_DIR, POSTS_DIR, IMAGES_DIR, LOGS_DIR):
        path.mkdir(parents=True, exist_ok=True)


def validate_archive(archiver: BlogArchiver, discovered_posts: list[dict[str, str]]) -> int:
    metadata_path = ARCHIVE_DIR / "metadata.json"
    if not metadata_path.exists():
        print("No archive/metadata.json found. Run the scraper first.")
        return 1

    payload = json.loads(metadata_path.read_text(encoding="utf-8"))
    posts = payload.get("posts", [])
    errors: list[str] = []

    for post in posts:
        slug = post.get("slug", "")
        for img in post.get("images", []):
            local_path = img.get("local_path", "")
            file_path = ARCHIVE_DIR / local_path
            if not file_path.exists():
                errors.append(f"{slug}: missing image file {local_path}")

        html_path = POSTS_DIR / f"{slug}.html"
        if html_path.exists():
            html = html_path.read_text(encoding="utf-8")
            for match in re.finditer(r'src="(\.\./images/[^"]+)"', html):
                rel = match.group(1)
                if not (ARCHIVE_DIR / rel.replace("../", "", 1)).exists():
                    errors.append(f"{slug}: broken html src {rel}")

    print("\n" + "=" * 72)
    print("ARCHIVE VALIDATION")
    print("=" * 72)
    print(f"Posts in metadata:     {len(posts)}")
    print(f"Image files on disk:   {len(list(IMAGES_DIR.glob('*')))}")
    print(f"Markdown files:        {len(list(POSTS_DIR.glob('*.md')))}")
    print(f"HTML files:            {len(list(POSTS_DIR.glob('*.html')))}")

    if errors:
        print(f"\nIssues found: {len(errors)}")
        for err in errors[:20]:
            print(f"  - {err}")
        if len(errors) > 20:
            print(f"  ... and {len(errors) - 20} more")
    else:
        print("\nAll image files exist and HTML image paths resolve correctly.")
        print("Open posts from archive/posts/ in your browser to preview locally.")

    audit_code = audit_live_images(archiver, discovered_posts)
    return 1 if errors else audit_code


def audit_live_images(archiver: BlogArchiver, discovered_posts: list[dict[str, str]]) -> int:
    metadata_path = ARCHIVE_DIR / "metadata.json"
    archived_counts: dict[str, int] = {}
    if metadata_path.exists():
        payload = json.loads(metadata_path.read_text(encoding="utf-8"))
        for post in payload.get("posts", []):
            url = post.get("original_url")
            if url:
                archived_counts[url] = len(post.get("images", []))

    print("\n" + "=" * 72)
    print("IMAGE AUDIT — live site vs archive")
    print("=" * 72)
    mismatches = 0
    for post_info in discovered_posts:
        url = post_info["url"]
        slug = slug_from_url(url)
        html = archiver.fetch(url).text
        soup = BeautifulSoup(html, "lxml")
        content = soup.select_one("article.entry .entry-content")
        live_count = len(archiver.extract_images(content, url)) if content else 0
        saved_count = archived_counts.get(url, 0)
        if live_count != saved_count:
            mismatches += 1
            print(f"{slug}: live={live_count}, archive={saved_count}")
            print(f"  {url}")

    if mismatches == 0:
        print("All blog posts match (same image count on live site and in archive).")
        print("Note: browsers often load .webp versions of .jpg URLs via Squarespace CDN.")
        print("      The archive stores the original JPEG/PNG/WebP from the page HTML.")
    else:
        print(f"\n{mismatches} post(s) differ. Re-run: python scraper.py --force")
    print("=" * 72)
    return 1 if mismatches else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Archive EdDupas.com blog posts.")
    parser.add_argument(
        "--test",
        action="store_true",
        help="Process only the first three blog posts.",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Skip posts that already have Markdown and HTML saved.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-fetch posts even if Markdown and HTML already exist (use after image fixes).",
    )
    parser.add_argument(
        "--audit",
        action="store_true",
        help="Compare live-site image counts to the archive without downloading.",
    )
    parser.add_argument(
        "--validate",
        action="store_true",
        help="Check archived files, image paths, and compare counts to the live site.",
    )
    parser.add_argument(
        "--epk",
        action="store_true",
        help="Archive the one-page EPK at eddupas.com/epk.",
    )
    parser.add_argument(
        "--validate-epk",
        action="store_true",
        help="Validate the local EPK archive under archive/epk/.",
    )
    parser.add_argument(
        "--albums",
        action="store_true",
        help="Archive the music/albums page at eddupas.com/albums.",
    )
    parser.add_argument(
        "--validate-albums",
        action="store_true",
        help="Validate the local albums archive under archive/albums/.",
    )
    args = parser.parse_args()

    ensure_directories()
    setup_logging()

    if args.validate_epk:
        from epk import validate_epk

        return validate_epk()

    if args.validate_albums:
        from albums import validate_albums

        return validate_albums()

    if args.epk:
        from epk import EpkArchiver

        try:
            metadata = EpkArchiver().archive()
            print("\nEPK archive complete.")
            print(f"  Title:   {metadata['title']}")
            print(f"  Images:  {metadata['image_count']}")
            print(f"  Quotes:  {len(metadata['press_quotes'])}")
            print(f"  Output:  archive/epk/")
            return 0
        except Exception as exc:
            logging.exception("EPK archive failed: %s", exc)
            return 1

    if args.albums:
        from albums import AlbumsArchiver

        try:
            metadata = AlbumsArchiver().archive()
            print("\nAlbums archive complete.")
            print(f"  Title:   {metadata['title']}")
            print(f"  Albums:  {len(metadata['albums'])}")
            print(f"  Images:  {metadata['image_count']}")
            print(f"  Embeds:  {len(metadata['embeds'])}")
            print(f"  Output:  archive/albums/")
            return 0
        except Exception as exc:
            logging.exception("Albums archive failed: %s", exc)
            return 1

    if not SITEMAP_PATH.exists():
        logging.error("sitemap.xml not found at %s", SITEMAP_PATH)
        return 1

    sitemap = load_sitemap(SITEMAP_PATH)
    discovered_posts = discover_blog_posts(sitemap)
    archiver = BlogArchiver()
    archiver.stats["discovered"] = len(discovered_posts)

    logging.info("Discovered %d blog posts in sitemap", len(discovered_posts))

    if args.audit:
        return audit_live_images(archiver, discovered_posts)

    if args.validate:
        return validate_archive(archiver, discovered_posts)

    archiver.build_taxonomy_maps(sitemap)

    target_posts = discovered_posts[:3] if args.test else discovered_posts

    records: list[PostRecord] = []
    for index, post_info in enumerate(target_posts, start=1):
        url = post_info["url"]
        slug = slug_from_url(url)

        if args.resume and not args.force and archiver.post_is_complete(slug):
            logging.info("Skipping already archived post (%d/%d): %s", index, len(target_posts), url)
            archiver.stats["skipped"] += 1
            records.append(load_archived_record(url, slug))
            continue

        logging.info("Archiving (%d/%d): %s", index, len(target_posts), url)
        try:
            record = archiver.scrape_post(url, post_info.get("sitemap_lastmod", ""))
            archiver.stats["archived"] += 1
            records.append(record)
        except Exception as exc:
            logging.exception("Failed to archive %s: %s", url, exc)
            archiver.stats["failed"] += 1
            records.append(
                PostRecord(
                    title="",
                    date=date_from_url(url),
                    last_modified="",
                    original_url=url,
                    slug=slug,
                    status="failed",
                    error=str(exc),
                )
            )

    if records:
        archiver.write_metadata(records)
        archiver.write_redirects(records)

    if args.test:
        print_test_summary([record for record in records if record.status == "archived"])
        print(
            "\nTest mode complete. Review the output above, then run a full archive with:\n"
            "  python scraper.py --resume\n"
        )
        return 0

    summary = archiver.summarize_records(records)
    print("\n" + "=" * 72)
    print("ARCHIVE COMPLETE")
    print("=" * 72)
    print(f"Blog posts discovered:   {archiver.stats['discovered']}")
    print(f"Successfully archived:   {archiver.stats['archived']}")
    print(f"Failed:                  {archiver.stats['failed']}")
    print(f"Skipped (resume):        {archiver.stats['skipped']}")
    print(f"Images downloaded:       {archiver.stats['images_downloaded']}")
    print(f"Earliest publication:    {summary['earliest']}")
    print(f"Latest publication:      {summary['latest']}")
    print("=" * 72)
    return 0 if archiver.stats["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
