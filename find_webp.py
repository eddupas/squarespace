import re
from pathlib import Path

from scraper import BlogArchiver, discover_blog_posts, load_sitemap, SITEMAP_PATH

archiver = BlogArchiver()
posts = discover_blog_posts(load_sitemap(SITEMAP_PATH))

for info in posts:
    url = info["url"]
    html = archiver.fetch(url).text
    if "webp" in html.lower():
        slug = url.split("/")[-1]
        snippets = []
        for m in re.finditer(r".{0,80}webp.{0,80}", html, re.I):
            snippets.append(m.group(0).replace("\n", " "))
        print("===", slug, "===")
        for s in snippets[:5]:
            print(s)
