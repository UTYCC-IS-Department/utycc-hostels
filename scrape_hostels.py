#!/usr/bin/env python3
"""Scrape all hostel listing and detail data from synergy.serv00.net into hostels.json."""

from __future__ import annotations

import concurrent.futures
import html
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

LISTING_URL = "https://synergy.serv00.net/Main/Hostel_Pages/Hostels.html"
OUTPUT_PATH = Path(__file__).resolve().parent / "hostels.json"
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) SynergyHostelsScraper/1.0"


def normalize_url(base_url: str, raw_ref: str) -> str:
    """Resolve a possibly messy relative URL (with spaces/backslashes) against base_url."""
    cleaned = html.unescape(raw_ref).strip().replace("\\", "/")
    parsed = urllib.parse.urlsplit(cleaned)
    if parsed.scheme in ("http", "https"):
        encoded_path = urllib.parse.quote(parsed.path, safe="/%")
        return urllib.parse.urlunsplit(
            (parsed.scheme, parsed.netloc, encoded_path, parsed.query, parsed.fragment)
        )
    joined = urllib.parse.urljoin(base_url, cleaned)
    j_parsed = urllib.parse.urlsplit(joined)
    encoded_path = urllib.parse.quote(j_parsed.path, safe="/%")
    return urllib.parse.urlunsplit(
        (j_parsed.scheme, j_parsed.netloc, encoded_path, j_parsed.query, j_parsed.fragment)
    )


def fetch_html(url: str, timeout: int = 20) -> str:
    """Fetch UTF-8 HTML content from a URL."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        charset = resp.headers.get_content_charset() or "utf-8"
        return raw.decode(charset, errors="replace")


def clean_text(text: str) -> str:
    """Collapse whitespace and unescape HTML entities."""
    unescaped = html.unescape(text).replace("\xa0", " ")
    return re.sub(r"\s+", " ", unescaped).strip()


def parse_price_min_mmk(price_display: str) -> int | None:
    """Extract numeric MMK price if present (e.g. '35000~MMk' -> 35000)."""
    match = re.search(r"(\d[\d,]*)", price_display or "")
    if not match:
        return None
    return int(match.group(1).replace(",", ""))


def extract_coordinates(map_url: str | None) -> dict[str, float] | None:
    """Extract lat/lng from Google Maps embed URL (!2d<lng>!3d<lat>)."""
    if not map_url:
        return None
    lng_match = re.search(r"!2d(-?\d+(?:\.\d+)?)", map_url)
    lat_match = re.search(r"!3d(-?\d+(?:\.\d+)?)", map_url)
    if lat_match and lng_match:
        return {"lat": float(lat_match.group(1)), "lng": float(lng_match.group(1))}
    return None


class ListingParser(HTMLParser):
    """Parse hostel cards from Hostels.html."""

    def __init__(self, base_url: str) -> None:
        super().__init__()
        self.base_url = base_url
        self.hostels: list[dict[str, Any]] = []
        self._current_href: str | None = None
        self._in_card = False
        self._card_depth = 0
        self._in_h4 = False
        self._h4_buf: list[str] = []
        self._h4_values: list[str] = []
        self._in_p = False
        self._p_lines: list[str] = []
        self._p_buf: list[str] = []
        self._thumb_url: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        cls = attr_map.get("class") or ""

        if tag == "a" and "href" in attr_map and not self._in_card:
            self._current_href = attr_map["href"]
        elif tag == "div" and "popular__card" in cls.split():
            self._in_card = True
            self._card_depth = 1
            self._h4_values = []
            self._p_lines = []
            self._thumb_url = None
        elif self._in_card:
            if tag == "div":
                self._card_depth += 1
            elif tag == "img" and not self._thumb_url and attr_map.get("src"):
                self._thumb_url = normalize_url(self.base_url, attr_map["src"] or "")
            elif tag == "h4":
                self._in_h4 = True
                self._h4_buf = []
            elif tag == "p":
                self._in_p = True
                self._p_buf = []
            elif tag == "br" and self._in_p:
                line = clean_text("".join(self._p_buf))
                if line:
                    self._p_lines.append(line)
                self._p_buf = []

    def handle_endtag(self, tag: str) -> None:
        if not self._in_card:
            if tag == "a":
                self._current_href = None
            return

        if tag == "h4" and self._in_h4:
            self._in_h4 = False
            self._h4_values.append(clean_text("".join(self._h4_buf)))
        elif tag == "p" and self._in_p:
            self._in_p = False
            line = clean_text("".join(self._p_buf))
            if line:
                self._p_lines.append(line)
        elif tag == "div":
            self._card_depth -= 1
            if self._card_depth == 0:
                self._in_card = False
                name = self._h4_values[0] if len(self._h4_values) >= 1 else ""
                price_display = self._h4_values[1] if len(self._h4_values) >= 2 else ""
                gender = self._p_lines[0] if len(self._p_lines) >= 1 else ""
                location = self._p_lines[1] if len(self._p_lines) >= 2 else ""
                detail_url = (
                    normalize_url(self.base_url, self._current_href)
                    if self._current_href
                    else ""
                )
                self.hostels.append(
                    {
                        "name": name,
                        "gender": gender,
                        "price_display": price_display,
                        "price_min_mmk": parse_price_min_mmk(price_display),
                        "location": location,
                        "detail_url": detail_url,
                        "thumbnail_url": self._thumb_url,
                    }
                )

    def handle_data(self, data: str) -> None:
        if self._in_h4:
            self._h4_buf.append(data)
        elif self._in_p:
            self._p_buf.append(data)


class DetailParser(HTMLParser):
    """Parse benefits, services, rules, room prices, notes, gallery, and map from a detail page."""

    def __init__(self, page_url: str) -> None:
        super().__init__()
        self.page_url = page_url
        self.header_image_url: str | None = None
        self.benefits: list[dict[str, str]] = []
        self.services: list[str] = []
        self.rules: list[str] = []
        self.room_types_and_prices: list[str] = []
        self.notes: list[str] = []
        self.gallery_images: list[str] = []
        self.map_embed_url: str | None = None

        self._in_header = False
        self._in_benefit_card = False
        self._benefit_depth = 0
        self._in_benefit_h4 = False
        self._in_benefit_p = False
        self._benefit_title: list[str] = []
        self._benefit_desc: list[str] = []

        self._in_process_grid = False
        self._process_depth = 0
        self._current_section: str | None = None
        self._in_process_h4 = False
        self._process_h4_buf: list[str] = []
        self._in_li = False
        self._li_buf: list[str] = []
        self._in_process_p = False
        self._process_p_buf: list[str] = []

        self._in_gallery_list = False
        self._gallery_seen: set[str] = set()

    def _map_section_key(self, heading: str) -> str | None:
        low = heading.lower()
        if "service" in low:
            return "services"
        if "rule" in low:
            return "rules"
        if "room" in low or "price" in low:
            return "room_types_and_prices"
        if "note" in low:
            return "notes"
        return None

    def _append_section_item(self, text: str) -> None:
        cleaned = clean_text(text)
        if not cleaned or not self._current_section:
            return
        target = getattr(self, self._current_section)
        target.append(cleaned)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        cls_list = (attr_map.get("class") or "").split()

        if tag == "header":
            self._in_header = True
        elif self._in_header and tag == "img" and not self.header_image_url and attr_map.get("src"):
            self.header_image_url = normalize_url(self.page_url, attr_map["src"] or "")

        if tag == "div" and "benefits__card" in cls_list:
            self._in_benefit_card = True
            self._benefit_depth = 1
            self._benefit_title = []
            self._benefit_desc = []
        elif self._in_benefit_card:
            if tag == "div":
                self._benefit_depth += 1
            elif tag == "h4":
                self._in_benefit_h4 = True
            elif tag == "p":
                self._in_benefit_p = True

        if tag == "div" and "process__grid" in cls_list:
            self._in_process_grid = True
            self._process_depth = 1
        elif self._in_process_grid:
            if tag == "div":
                self._process_depth += 1
            elif tag == "h4":
                self._in_process_h4 = True
                self._process_h4_buf = []
            elif tag == "li":
                self._in_li = True
                self._li_buf = []
            elif tag == "p":
                self._in_process_p = True
                self._process_p_buf = []
            elif tag == "br":
                if self._in_process_p:
                    self._append_section_item("".join(self._process_p_buf))
                    self._process_p_buf = []
                elif self._in_li:
                    self._append_section_item("".join(self._li_buf))
                    self._li_buf = []

        if tag == "ul" and "image-list" in cls_list:
            self._in_gallery_list = True
        elif self._in_gallery_list and tag == "img" and attr_map.get("src"):
            img_url = normalize_url(self.page_url, attr_map["src"] or "")
            if img_url not in self._gallery_seen:
                self._gallery_seen.add(img_url)
                self.gallery_images.append(img_url)

        if tag == "iframe" and attr_map.get("src") and not self.map_embed_url:
            src = html.unescape(attr_map["src"] or "").strip()
            if "google.com/maps" in src:
                self.map_embed_url = src

    def handle_endtag(self, tag: str) -> None:
        if tag == "header":
            self._in_header = False

        if self._in_benefit_card:
            if tag == "h4":
                self._in_benefit_h4 = False
            elif tag == "p":
                self._in_benefit_p = False
            elif tag == "div":
                self._benefit_depth -= 1
                if self._benefit_depth == 0:
                    self._in_benefit_card = False
                    title = clean_text("".join(self._benefit_title))
                    desc = clean_text("".join(self._benefit_desc))
                    if title or desc:
                        self.benefits.append({"title": title, "description": desc})

        if self._in_process_grid:
            if tag == "h4" and self._in_process_h4:
                self._in_process_h4 = False
                heading = clean_text("".join(self._process_h4_buf))
                self._current_section = self._map_section_key(heading)
            elif tag == "li" and self._in_li:
                self._in_li = False
                self._append_section_item("".join(self._li_buf))
            elif tag == "p" and self._in_process_p:
                self._in_process_p = False
                self._append_section_item("".join(self._process_p_buf))
            elif tag == "div":
                self._process_depth -= 1
                if self._process_depth == 0:
                    self._in_process_grid = False

        if self._in_gallery_list and tag == "ul":
            self._in_gallery_list = False

    def handle_data(self, data: str) -> None:
        if self._in_benefit_h4:
            self._benefit_title.append(data)
        elif self._in_benefit_p:
            self._benefit_desc.append(data)

        if self._in_process_h4:
            self._process_h4_buf.append(data)
        elif self._in_li:
            self._li_buf.append(data)
        elif self._in_process_p:
            self._process_p_buf.append(data)


def enrich_hostel(hostel: dict[str, Any]) -> dict[str, Any]:
    """Fetch and parse detail page data for a single hostel record."""
    url = hostel["detail_url"]
    result = dict(hostel)
    try:
        page_html = fetch_html(url)
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        result["error"] = str(exc)
        return result

    parser = DetailParser(url)
    parser.feed(page_html)
    parser.close()

    result.update(
        {
            "header_image_url": parser.header_image_url,
            "services": parser.services,
            "rules": parser.rules,
            "room_types_and_prices": parser.room_types_and_prices,
            "notes": parser.notes,
            "benefits": parser.benefits,
            "gallery_images": parser.gallery_images,
            "map_embed_url": parser.map_embed_url,
            "coordinates": extract_coordinates(parser.map_embed_url),
        }
    )
    return result


def main() -> None:
    listing_html = fetch_html(LISTING_URL)
    listing_parser = ListingParser(LISTING_URL)
    listing_parser.feed(listing_html)
    listing_parser.close()

    hostels = listing_parser.hostels
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        enriched = list(pool.map(enrich_hostel, hostels))

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(
        json.dumps(enriched, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"Saved {len(enriched)} hostels to {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
