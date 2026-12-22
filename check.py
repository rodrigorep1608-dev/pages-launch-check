#!/usr/bin/env python3
"""Offline preflight checks for a Cloudflare Pages static build."""
import argparse
from collections import deque
from html.parser import HTMLParser
from itertools import combinations
import json
from pathlib import Path
import sys
from urllib.parse import unquote, urljoin, urlsplit
import xml.etree.ElementTree as ET


def routes_intersect(left, right):
    """Whether two globs share a path, with * matching zero or more characters."""
    pending = deque([(0, 0)])
    seen = {(0, 0)}

    def push(i, j):
        if (i, j) not in seen:
            seen.add((i, j))
            pending.append((i, j))

    while pending:
        i, j = pending.popleft()
        if i == len(left) and j == len(right):
            return True
        a = left[i] if i < len(left) else None
        b = right[j] if j < len(right) else None
        if a == "*":
            push(i + 1, j)
        if b == "*":
            push(i, j + 1)
        if a is not None and b is not None and (a == b or a == "*" or b == "*"):
            push(i + (a != "*"), j + (b != "*"))
    return False


def check_routes(root, report):
    file = root / "_routes.json"
    if not file.exists():
        return
    try:
        if not within(root, file):
            raise ValueError("file points outside the build directory")
        data = json.loads(file.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as err:
        report("routes", file.name, f"Could not read rules: {err}")
        return
    if not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1:
        report("routes", file.name, "Expected a JSON object with version 1.")
        return
    lists = {}
    for key in ("include", "exclude"):
        rules = data.get(key)
        if not isinstance(rules, list) or (key == "include" and not rules):
            report("routes", file.name, f"Expected an array for {key} (include must not be empty).")
            continue
        lists[key] = rules
    if sum(map(len, lists.values())) > 100:
        report("routes", file.name, "More than 100 combined include and exclude entries.")
        return
    for key, rules in lists.items():
        valid = []
        for i, rule in enumerate(rules):
            if (not isinstance(rule, str) or not rule.startswith("/") or len(rule) > 100
                    or any(ch.isspace() or ch in "?#" for ch in rule)):
                report("routes", file.name, f"Invalid {key}[{i}]: expected a path of at most 100 characters.")
                continue
            valid.append((i, rule))
        for (i, left), (j, right) in combinations(valid, 2):
            if routes_intersect(left, right):
                report("routes", file.name, f"{key}[{i}] {left!r} overlaps {key}[{j}] {right!r}.")


def web_parts(url):
    if any(ch.isspace() or ch == "\\" for ch in url):
        raise ValueError("URL contains whitespace or a backslash")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None:
        raise ValueError("expected an absolute HTTP(S) URL with no credentials")
    # Accessing port also validates it, e.g. rejects an out-of-range value.
    _ = parts.port
    return parts


def site_key(parts):
    port = parts.port or (443 if parts.scheme == "https" else 80)
    return (parts.scheme, parts.hostname.rstrip(".").lower(), port)


def deployment_hint(hostname):
    host = hostname.rstrip(".").lower()
    if host in {"localhost", "127.0.0.1", "0.0.0.0", "::1"} or host.endswith(".localhost"):
        return "local development"
    if host.endswith(".pages.dev"):
        return "Cloudflare Pages default/preview"
    return None


class Canonicals(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == "link":
            attrs = dict(attrs)
            if "canonical" in (attrs.get("rel") or "").lower().split():
                self.links.append((self.getpos()[0], attrs.get("href")))


def within(root, file):
    # Refuse symlinks out of the selected build without reading their content.
    try:
        return file.resolve().is_relative_to(root)
    except (OSError, RuntimeError):
        return False


def check_canonicals(root, origin, report):
    for file in sorted(root.rglob("*.html")):
        name = file.relative_to(root).as_posix()
        if not within(root, file):
            report("canonical", name, "File points outside the build directory.")
            continue
        parser = Canonicals()
        try:
            parser.feed(file.read_text(encoding="utf-8-sig"))
            parser.close()
        except (OSError, UnicodeError) as err:
            report("canonical", name, f"Could not read HTML: {err}")
            continue
        for line, href in parser.links:
            label = f"{name}:{line}"
            if not href or not href.strip():
                report("canonical", label, "Missing canonical href.")
                continue
            try:
                # The check only compares origins, so file-vs-directory URL
                # resolution does not affect a relative canonical's result.
                parts = web_parts(urljoin(origin.geturl(), href.strip()))
            except ValueError as err:
                report("canonical", label, f"Invalid canonical {href!r}: {err}.")
                continue
            if site_key(parts) != site_key(origin):
                hint = deployment_hint(parts.hostname)
                detail = f" ({hint} hostname)" if hint else ""
                report("canonical", label, f"Canonical {href!r} points outside the production origin{detail}.")


def local_path(root, url_path):
    path = unquote(url_path or "/", errors="strict")
    if "\\" in path or "\0" in path or {"..", "."} & set(path.split("/")):
        raise ValueError("URL path contains unsafe segments")
    file = root / path.lstrip("/")
    if not within(root, file):
        raise ValueError("URL path points outside the build directory")
    return file, path.endswith("/")


def has_page(root, file, trailing_slash):
    if trailing_slash:
        candidates = [file / "index.html"]
    else:
        candidates = [file, file / "index.html"]
        if not file.suffix:
            candidates.append(file.with_suffix(".html"))
    return any(within(root, path) and path.is_file() for path in candidates)


def local_name(element):
    return element.tag.rsplit("}", 1)[-1]


def check_sitemap(root, origin, report):
    entry = root / "sitemap.xml"
    if not entry.exists():
        return
    finished = set()
    active = set()

    def walk(file, depth=0):
        name = file.relative_to(root).as_posix()
        if depth > 25:
            report("sitemap", name, "Sitemap index nesting exceeds 25 levels.")
            return
        if not within(root, file):
            report("sitemap", name, "File points outside the build directory.")
            return
        physical = file.resolve()
        if physical in active:
            report("sitemap", name, "Sitemap index cycle.")
            return
        if physical in finished:
            return

        active.add(physical)
        try:
            try:
                document = ET.parse(file).getroot()
            except (OSError, ET.ParseError) as err:
                report("sitemap", name, f"Could not read XML: {err}")
                return

            kind = local_name(document)
            if kind not in {"urlset", "sitemapindex"}:
                report("sitemap", name, "Expected <urlset> or <sitemapindex>.")
                return
            child_name = "url" if kind == "urlset" else "sitemap"
            for item in document:
                if local_name(item) != child_name:
                    continue
                loc = next((node for node in item if local_name(node) == "loc"), None)
                value = ((loc.text or "") if loc is not None else "").strip()
                try:
                    parts = web_parts(value)
                    if site_key(parts) != site_key(origin):
                        report("sitemap", name, f"URL {value!r} points outside the production origin.")
                        continue
                    target, trailing_slash = local_path(root, parts.path)
                    if kind == "sitemapindex":
                        if not target.is_file() or trailing_slash:
                            report("sitemap", name, f"Child sitemap {value!r} has no matching build file.")
                        else:
                            walk(target, depth + 1)
                    elif not has_page(root, target, trailing_slash):
                        report("sitemap", name, f"URL {value!r} has no matching build file.")
                except ValueError as err:
                    report("sitemap", name, f"Invalid URL {value!r}: {err}.")
        finally:
            active.remove(physical)
            finished.add(physical)

    walk(entry)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build_dir", type=Path, help="directory that Pages will publish")
    parser.add_argument("--origin", required=True, help="public site origin, e.g. https://example.com")
    options = parser.parse_args(argv)
    try:
        origin = web_parts(options.origin)
        if origin.path not in ("", "/") or origin.query or origin.fragment:
            raise ValueError("must include only scheme, hostname and optional port")
    except ValueError as err:
        parser.error(f"invalid --origin: {err}")
    root = options.build_dir.resolve()
    if not root.is_dir():
        parser.error("build directory does not exist or is not a directory")

    issues = []

    def report(group, location, message):
        issues.append(f"{group} | {location} | {message}")

    check_routes(root, report)
    check_canonicals(root, origin, report)
    check_sitemap(root, origin, report)
    for issue in issues:
        print(issue)
    if issues:
        print(f"Found {len(issues)} issue(s).")
        return 1
    print("No issues found by the offline Pages launch checks.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
