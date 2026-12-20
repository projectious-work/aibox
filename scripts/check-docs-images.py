#!/usr/bin/env python3
"""Check that every image of a built Hugo site resolves below the base path.

usage: check-docs-images.py <public-dir> <baseURL>

Every <img src>, <img srcset>, <source src|srcset> and video poster of every
HTML page must (a) resolve below the path of <baseURL> (a root-relative link
that skips the base path fails) and (b) name a file that exists in <public-dir>.
External images (another host) are listed and not checked.
"""
import os
import sys
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse, unquote


class Images(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("img", "source", "video"):
            for key in ("src", "poster"):
                if a.get(key):
                    self.found.append(a[key])
            for item in (a.get("srcset") or "").split(","):
                item = item.strip().split(" ")[0]
                if item:
                    self.found.append(item)


def main(public, base):
    public = os.path.abspath(public)
    base_parts = urlparse(base)
    base_path = base_parts.path if base_parts.path.endswith("/") else base_parts.path + "/"
    bad, total, external = [], 0, 0
    for root, _, files in os.walk(public):
        for name in files:
            if not name.endswith(".html"):
                continue
            path = os.path.join(root, name)
            rel = os.path.relpath(path, public).replace(os.sep, "/")
            page_url = urljoin(base, rel[: -len("index.html")] if rel.endswith("index.html") else rel)
            parser = Images()
            with open(path, encoding="utf-8", errors="replace") as handle:
                parser.feed(handle.read())
            for src in parser.found:
                if src.startswith("data:"):
                    continue
                total += 1
                url = urlparse(urljoin(page_url, src))
                if url.netloc and url.netloc != base_parts.netloc:
                    external += 1
                    continue
                if not url.path.startswith(base_path):
                    bad.append(f"{rel}: {src} -> {url.path} is outside {base_path}")
                    continue
                target = os.path.join(public, unquote(url.path[len(base_path):]))
                if not os.path.isfile(target):
                    bad.append(f"{rel}: {src} -> missing file {target}")
    print(f"{total} image references checked ({external} external), {len(bad)} defects")
    for line in bad:
        print("  " + line)
    return 1 if bad else 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1], sys.argv[2]))
