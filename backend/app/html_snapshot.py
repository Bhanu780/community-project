"""Build a PageSnapshot from static HTML (same schema the extension produces from the live DOM).

Used by the eval script and tests, so grounding can be measured offline without a browser.
It can't know layout or JS-driven visibility, so it treats `hidden`/`display:none` inline styles as invisible.
"""
from __future__ import annotations

import re
from html.parser import HTMLParser

from .models import DomElement, PageSnapshot

_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
_INTERACTIVE = {"a", "button", "input", "select", "textarea", "summary", "option"}
_ROLES = {"button", "link", "tab", "menuitem", "checkbox", "radio", "option", "combobox", "textbox", "switch", "searchbox"}
_SKIP = {"script", "style", "noscript", "template", "svg"}


class _Node:
    __slots__ = ("tag", "attrs", "children", "parent", "text")

    def __init__(self, tag, attrs, parent):
        self.tag, self.attrs, self.parent = tag, dict(attrs), parent
        self.children: list = []
        self.text = ""


class _Builder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _Node("#root", [], None)
        self.cur = self.root
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        n = _Node(tag, attrs, self.cur)
        self.cur.children.append(n)
        if tag == "title":
            self._in_title = True
        if tag not in _VOID:
            self.cur = n

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        n = self.cur
        while n is not None and n.tag != tag:
            n = n.parent
        if n is not None and n.parent is not None:
            self.cur = n.parent

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        self.cur.children.append(data)


def _text(n) -> str:
    if isinstance(n, str):
        return n
    if n.tag in _SKIP:
        return ""
    return " ".join(_text(c) for c in n.children)


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def _hidden(n: _Node) -> bool:
    while n is not None and n.tag != "#root":
        a = n.attrs
        style = (a.get("style") or "").replace(" ", "").lower()
        if "hidden" in a or a.get("aria-hidden") == "true" or "display:none" in style or (n.tag == "input" and a.get("type") == "hidden"):
            return True
        n = n.parent
    return False


def snapshot_html(html: str, url: str = "") -> PageSnapshot:
    b = _Builder()
    b.feed(html)
    labels_for: dict[str, str] = {}
    flat: list[_Node] = []

    def walk(n):
        for c in n.children:
            if isinstance(c, _Node):
                flat.append(c)
                walk(c)

    walk(b.root)
    for n in flat:
        if n.tag == "label" and n.attrs.get("for"):
            labels_for[n.attrs["for"]] = _clean(_text(n))

    elements: list[DomElement] = []
    headings: list[str] = []
    section = ""
    last_text = ""
    for n in flat:
        a = n.attrs
        if n.tag in {"h1", "h2", "h3", "legend"}:
            section = _clean(_text(n))[:100]
            headings.append(section)
        if n.tag in {"p", "span", "div", "h4", "strong", "small"} and not any(isinstance(c, _Node) for c in n.children):
            t = _clean(_text(n))
            if t:
                last_text = t[:120]
        role = (a.get("role") or "").lower()
        interactive = n.tag in _INTERACTIVE or role in _ROLES or "onclick" in a
        if not interactive or n.tag == "option":
            continue
        if n.tag == "input" and a.get("type") == "hidden":
            continue
        label = a.get("aria-label") or labels_for.get(a.get("id", ""), "")
        if not label:
            p = n.parent
            while p is not None and p.tag != "#root":
                if p.tag == "label":
                    label = _clean(_text(p))
                    break
                p = p.parent
        text = _clean(_text(n))
        if n.tag == "input" and a.get("type") in {"submit", "button"}:
            text = a.get("value", "")
        if n.tag == "select":
            opts = [_clean(_text(c)) for c in n.children if isinstance(c, _Node) and c.tag == "option"]
            text = ""
            nearby = "options: " + ", ".join(o for o in opts if o)[:200]
        else:
            nearby = last_text
        elements.append(
            DomElement(
                id=f"e{len(elements)}",
                tag=n.tag,
                role=role,
                text=text[:200],
                label=_clean(label)[:120],
                placeholder=a.get("placeholder", "")[:80],
                name=a.get("name", "") or a.get("id", ""),
                type=(a.get("type") or "").lower(),
                href=a.get("href", "")[:200],
                section=section,
                nearby=nearby,
                visible=not _hidden(n),
                disabled="disabled" in a,
            )
        )
    return PageSnapshot(url=url, title=_clean(b.title), headings=headings[:20], elements=elements)
