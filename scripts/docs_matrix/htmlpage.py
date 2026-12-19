"""Reads the facts of one HTML page that the archive rules need (canonical link, metadata, references, the Releases
dropdown, the prerelease notice, edit links and the text of <pre> blocks). stdlib only; tolerant of minified HTML
(unquoted attributes, omitted end tags)."""
from __future__ import annotations

from html.parser import HTMLParser

from .core import NAV_LABEL

_VOID = ("meta", "link", "img", "br", "hr", "input")


class Page(HTMLParser):
    def __init__(self, exempt_attr=None):
        super().__init__(convert_charrefs=True)
        self.exempt_attr = exempt_attr
        self.canonical = None
        self.meta: dict = {}
        self.refs: list = []          # (reference, inside the dropdown, tag, class)
        self.code_text: list = []     # text inside <pre> outside exempt elements
        self.code_any: list = []      # text inside <pre> or <code>, exempt elements included (the code a page shows)
        self.notice = None
        self.menu = None
        self.edit: list = []
        self._nav = False
        self._group = None
        self._item = None
        self._h2 = False
        self._note = False
        self._notice = False
        self._badge = False
        self._skip = 0
        self._pre = 0
        self._code = 0
        self._stack: list = []
        self._exempt = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = a.get("class") or ""
        if tag not in _VOID:
            ex = bool(self.exempt_attr) and self.exempt_attr in a
            self._stack.append((tag, ex))
            if ex:
                self._exempt += 1
        if tag in ("script", "style"):
            self._skip += 1
        if tag == "pre":
            self._pre += 1
        if tag == "code":
            self._code += 1
        if tag == "link" and a.get("rel") == "canonical":
            self.canonical = a.get("href")
        if tag == "meta" and a.get("name"):
            self.meta[a["name"]] = a.get("content")
        if tag == "aside" and ("prerelease-notice" in cls or "archive-notice" in cls):
            self._notice = True
            self.notice = {"kind": cls, "channel": a.get("data-channel"), "text": "", "links": []}
        if tag == "nav" and a.get("aria-label") == NAV_LABEL:
            self._nav = True
            self.menu = {"note": None, "groups": [], "allReleases": None}
        if self._nav:
            if tag == "p" and "release-menu__note" in cls:
                self._note = True
            if tag == "h2":
                self._h2 = True
                self._group = {"heading": "", "items": []}
                self.menu["groups"].append(self._group)
            if tag == "span" and "release-menu__badge" in cls:
                self._badge = True
            if tag == "a" and a.get("data-kind") == "all":
                self.menu["allReleases"] = {"label": "", "href": a.get("href")}
                self._item = self.menu["allReleases"]
            elif tag == "a" and self._group is not None:
                self._item = {"kind": a.get("data-kind"), "label": "", "href": a.get("href"), "accessibleName": a.get("aria-label"),
                              "current": a.get("aria-current") == "page", "badge": None, "latest": a.get("data-latest") == "true",
                              "candidateId": a.get("data-candidate-id")}
                self._group["items"].append(self._item)
        if not (tag == "link" and a.get("rel") == "canonical"):      # every href or src of any element (a, link, img, script, iframe, video, ...)
            for k in ("href", "src"):
                if k in a:
                    self.refs.append((a[k] or "", self._nav, tag, cls))  # minified <img src=""> parses as None
        if self._notice and tag == "a":
            self.notice["links"].append(a.get("href"))
        if tag == "a" and "edit-link" in cls:
            self.edit.append(a.get("href"))

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
        if tag == "pre":
            self._pre = max(0, self._pre - 1)
        if tag == "code":
            self._code = max(0, self._code - 1)
        if tag in ("pre", "code") and not (self._pre or self._code):
            self.code_any.append("\n")       # the end of one code element: spans of a highlighted block join, blocks do not
        while self._stack:
            t, ex = self._stack.pop()
            if ex:
                self._exempt -= 1
            if t == tag:
                break
        if tag == "nav":
            self._nav = False
        if tag == "h2":
            self._h2 = False
        if tag == "p":
            self._note = False
        if tag == "span":
            self._badge = False
        if tag == "a":
            self._item = None
        if tag == "aside":
            self._notice = False

    def handle_data(self, d):
        if self._skip:
            return
        if self._pre or self._code:
            self.code_any.append(d)
        if self._pre and not self._exempt:
            self.code_text.append(d)
        if self._notice:
            self.notice["text"] += d
        if self._note:
            self.menu["note"] = (self.menu["note"] or "") + d
        elif self._h2 and self._nav:
            self._group["heading"] += d
        elif self._badge and self._item is not None:
            self._item["badge"] = d
        elif self._item is not None:
            self._item["label"] += d


def parse_page(text: str, exempt_attr=None) -> Page:
    p = Page(exempt_attr)
    p.feed(text)
    p.close()
    return p


def menu_of(page: Page):
    """The dropdown of a parsed page as the menu model, or None when the page has none."""
    mn = page.menu
    if mn is None:
        return None
    mn["note"] = (mn["note"] or "").strip()
    for g in mn["groups"]:
        g["heading"] = g["heading"].strip()
        for i in g["items"]:
            i["label"] = i["label"].strip()
    if mn["allReleases"]:
        mn["allReleases"]["label"] = mn["allReleases"]["label"].strip()
    return mn


def extract_menu(text: str):
    return menu_of(parse_page(text))
