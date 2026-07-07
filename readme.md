# Squarespace Blog Archive

Archives blog posts from [eddupas.com](https://www.eddupas.com) using `sitemap.xml` as the source of truth. Built to preserve the full blog before a future website migration.

## Features

- Parses the Squarespace sitemap and selects blog posts matching `/blog-1/YYYY/M/D/post-slug`
- Ignores category, tag, newsfeed, and other non-post pages
- Extracts title, dates, categories, tags, article HTML, clean text, and images
- Downloads images into `archive/images/`
- Exports each post as Markdown with YAML front matter plus raw HTML
- Writes `archive/metadata.json` and `archive/redirects.csv`
- Supports `--test` (first 3 posts) and `--resume` (skip completed posts)
- Logs activity to `logs/scrape.log`

## Setup

```bash
pip install -r requirements.txt
```

## Usage

Run a small test archive first (recommended):

```bash
python scraper.py --test
```

Review the printed metadata summary and the files under `archive/`. When you are ready for the full archive:

```bash
python scraper.py --resume
```

Use `--resume` after a test run so the three completed posts are skipped. To run the full archive from scratch:

```bash
python scraper.py
```

To continue a previously interrupted full run:

```bash
python scraper.py --resume
```

To re-fetch all posts after a scraper fix (for example, corrected image filenames):

```bash
python scraper.py --force
```

To check whether the live site has images missing from the archive:

```bash
python scraper.py --audit
```

To validate the local archive (files exist, HTML image paths work when opened from `archive/posts/`):

```bash
python scraper.py --validate
```

### Previewing archived posts locally

Open any file in `archive/posts/*.html` directly in your browser. Images use `../images/` paths so they resolve correctly from that folder. Plain unstyled HTML is expected — styling was not part of the archive.

## EPK archive

Archive the one-page press kit at [eddupas.com/epk](https://www.eddupas.com/epk):

```bash
python scraper.py --epk
```

Validate the EPK archive:

```bash
python scraper.py --validate-epk
```

EPK output:

```text
archive/epk/
├── epk.raw.html    # Full page HTML as fetched
├── epk.html        # Main content only (images rewritten for local viewing)
├── epk.md          # Markdown version
├── metadata.json   # Title, headings, quotes, links, embeds, contact, social
└── images/         # Downloaded photos and assets
```

Open `archive/epk/epk.html` in your browser to preview. Images use `images/` paths relative to that folder.

## Albums archive

Archive the music page at [eddupas.com/albums](https://www.eddupas.com/albums):

```bash
python scraper.py --albums
```

Validate the albums archive:

```bash
python scraper.py --validate-albums
```

Albums output:

```text
archive/albums/
├── albums.raw.html   # Full page HTML as fetched
├── albums.html       # Main content only (images rewritten for local viewing)
├── albums.md         # Markdown version
├── metadata.json     # Title, album sections, quotes, links, embeds
└── images/           # Downloaded cover art and assets
```

Open `archive/albums/albums.html` in your browser to preview.

## Images and WebP

Squarespace often converts phone photos to WebP on its CDN. Your browser may show `image-asset.webp` in DevTools even when the page HTML references `image-asset.jpeg` — both point to the same photo. The scraper downloads JPEG, PNG, and WebP when they appear in the page source.

If a specific post is missing images after an edit on Squarespace, re-run `python scraper.py --force`. If images still differ, run `--audit` and share the post URL — some newer block types may need JavaScript rendering (Playwright).

## Output layout

```text
archive/
├── posts/          # Markdown + HTML for each article
├── images/         # Downloaded blog images
├── epk/            # One-page press kit archive
├── albums/         # Music/albums page archive
├── metadata.json   # Blog structured metadata
└── redirects.csv   # Original URL to archive file mapping

logs/
└── scrape.log
```

## Notes

- The scraper uses `requests` and BeautifulSoup. Playwright is not required for this site.
- Categories and tags are taken from each post when present, and supplemented from Squarespace category/tag index pages when the template does not render them on the post itself.
- Image captions are captured from figure captions or image alt text when available.
