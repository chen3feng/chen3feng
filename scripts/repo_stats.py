#!/usr/bin/env python3
"""Generate an animated SVG card listing a GitHub user's created repos.

Data source is the GitHub GraphQL API. Output is a single self-contained SVG
that can be embedded in a profile README, plus optional README marker updates.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any
from xml.sax.saxutils import escape

GRAPHQL_URL = "https://api.github.com/graphql"

README_START = "<!-- repo-stats:start -->"
README_END = "<!-- repo-stats:end -->"

REPO_QUERY = """
query($login: String!, $after: String) {
  user(login: $login) {
    login
    websiteUrl
    repositories(
      ownerAffiliations: OWNER
      isFork: false
      first: 100
      after: $after
      orderBy: {field: STARGAZERS, direction: DESC}
    ) {
      pageInfo { hasNextPage endCursor }
      nodes {
        nameWithOwner
        name
        description
        stargazerCount
        forkCount
        primaryLanguage { name }
        isArchived
        pushedAt
        url
      }
    }
  }
}
"""

SINGLE_REPO_QUERY = """
query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
    nameWithOwner
    name
    description
    stargazerCount
    forkCount
    primaryLanguage { name }
    isArchived
    pushedAt
    url
  }
}
"""

# GitHub linguist colors, plus a neutral fallback for repos without a language.
LANG_COLORS: dict[str, str] = {
    "Python": "#3572A5",
    "C++": "#F34B7D",
    "Go": "#00ADD8",
    "Shell": "#89E051",
    "Rust": "#DEA584",
    "Kotlin": "#A97BFF",
    "HTML": "#E34C26",
    "JavaScript": "#F1E05A",
    "TypeScript": "#3178C6",
    "C": "#555555",
    "Dart": "#00B4AB",
    "Swift": "#F05138",
    "Java": "#B07219",
    "Objective-C": "#438EFF",
    "Roff": "#ECDEBE",
    "Ruby": "#701516",
    "C#": "#178600",
    "CSS": "#663399",
    "Lua": "#000080",
    "Zig": "#EC915C",
    "Other": "#8B949E",
}
# Dark-theme overrides; other languages reuse LANG_COLORS.
LANG_COLORS_DARK: dict[str, str] = {
    "C": "#9CA3AF",
    "Java": "#D1903E",
    "Ruby": "#D95757",
    "C#": "#4CAF50",
    "CSS": "#A47BE0",
    "Lua": "#6C7BFF",
}

# token -> (dark, light) for CSS custom properties. Light values target
# GitHub's light theme (page #FFFFFF, repo tables #F6F8FA).
THEME_TOKENS: dict[str, tuple[str, str]] = {
    "bg-top": ("#0B1328", "#FFFFFF"),
    "bg-bottom": ("#070B16", "#F1F5FB"),
    "row-even": ("#0F1A2E", "#FFFFFF"),
    "row-odd": ("#0B1425", "#F6F8FA"),
    "header-bg": ("#15213A", "#E8EEF6"),
    "chip-bg": ("#111C33", "#F6F8FA"),
    "chip-border": ("#22314F", "#D0D7DE"),
    "border": ("#1E2A44", "#D0D7DE"),
    "text": ("#E6EDF7", "#1F2328"),
    "chip-text": ("#EDF3FC", "#0F172A"),
    "muted": ("#8DA2BF", "#57606A"),
    "faint": ("#5B6E8C", "#6E7781"),
    "desc": ("#7C8FA8", "#57606A"),
    "link": ("#7DD3FC", "#0969DA"),
    "accent": ("#38BDF8", "#0969DA"),
    "violet": ("#818CF8", "#4F46E5"),
    "pink": ("#F472B6", "#DB2777"),
    "gold": ("#FBBF24", "#9A6700"),
    "gold-soft": ("#FCD34D", "#7D4E00"),
    "emerald": ("#34D399", "#047857"),
    "emerald-soft": ("#6EE7B7", "#065F46"),
    "accent-soft": ("#93DDFD", "#0A5A8A"),
    "violet-soft": ("#C4B5FD", "#4338CA"),
    "medal-gold": ("#F59E0B", "#D97706"),
    "medal-silver": ("#94A3B8", "#64748B"),
    "medal-bronze": ("#B45309", "#92400E"),
    "medal-text": ("#0B1020", "#FFFFFF"),
    "grid": ("#FFFFFF", "#0F172A"),
    "grid-op": ("0.035", "0.045"),
    "halo-cyan": ("#38BDF8", "#38BDF8"),
    "halo-cyan-op": ("0.30", "0.10"),
    "halo-violet": ("#818CF8", "#818CF8"),
    "halo-violet-op": ("0.24", "0.09"),
}

STAR_PATH = (
    "M8 .25a.75.75 0 0 1 .673.418l1.882 3.815 4.21.612a.75.75 0 0 1 .416 1.279l-3.046 "
    "2.97.719 4.192a.751.751 0 0 1-1.088.791L8 12.347l-3.766 1.98a.75.75 0 0 1-1.088-.79"
    "l.72-4.194L.818 6.374a.75.75 0 0 1 .416-1.28l4.21-.611L7.327.668A.75.75 0 0 1 8 .25Z"
)
FORK_PATH = (
    "M5 5.372v.878c0 .414.336.75.75.75h4.5a.75.75 0 0 0 .75-.75v-.878a2.25 2.25 0 1 1 1.5 "
    "0v.878a2.25 2.25 0 0 1-2.25 2.25h-1.5v2.128a2.251 2.251 0 1 1-1.5 0V8.5h-1.5A2.25 2.25 "
    "0 0 1 3.5 6.25v-.878a2.25 2.25 0 1 1 1.5 0ZM5 3.25a.75.75 0 1 0-1.5 0 .75.75 0 0 0 "
    "1.5 0Zm6.75.75a.75.75 0 1 0 0-1.5.75.75 0 0 0 0 1.5Zm-3 8.75a.75.75 0 1 0-1.5 0 .75.75 "
    "0 0 0 1.5 0Z"
)
REPO_PATH = (
    "M2 2.5A2.5 2.5 0 0 1 4.5 0h8.75a.75.75 0 0 1 .75.75v12.5a.75.75 0 0 1-.75.75h-2.5a"
    ".75.75 0 0 1 0-1.5h1.75v-2h-8a1 1 0 0 0-.714 1.7.75.75 0 1 1-1.072 1.05A2.495 2.495 0 "
    "0 1 2 11.5Zm10.5-1h-8a1 1 0 0 0-1 1v6.708A2.486 2.486 0 0 1 4.5 9h8ZM5 12.25a.25.25 0 "
    "0 1 .25-.25h3.5a.25.25 0 0 1 .25.25v3.25a.25.25 0 0 1-.4.2l-1.45-1.087a.249.249 0 0 "
    "0-.3 0L5.4 15.7a.25.25 0 0 1-.4-.2Z"
)

FONT_SANS = (
    "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'Noto Sans SC', "
    "'PingFang SC', 'Helvetica Neue', Arial, sans-serif"
)
FONT_MONO = "'SF Mono', 'JetBrains Mono', Menlo, Consolas, monospace"


class StatsError(RuntimeError):
    """Raised when GitHub data cannot be fetched or parsed."""


@dataclass(frozen=True)
class Repo:
    name_with_owner: str
    name: str
    description: str
    stars: int
    forks: int
    language: str | None
    archived: bool
    pushed_at: str
    url: str


@dataclass(frozen=True)
class Profile:
    login: str
    website_url: str
    repos: list[Repo]


@dataclass(frozen=True)
class Summary:
    repo_count: int
    total_stars: int
    total_forks: int
    languages: list[tuple[str, int]]


def esc(value: str) -> str:
    return escape(value, {'"': "&quot;", "'": "&apos;"})


def lang_color(language: str | None, mode: str = "light") -> str:
    label = language or "Other"
    if mode == "dark":
        return LANG_COLORS_DARK.get(label, LANG_COLORS.get(label, LANG_COLORS["Other"]))
    return LANG_COLORS.get(label, LANG_COLORS["Other"])


def lang_label(language: str | None) -> str:
    return language or "Other"


def text_width(text: str, size: float, bold: bool = False) -> float:
    """Approximate rendered width; only used for layout padding, never asserted."""
    width = 0.0
    for ch in text:
        if ord(ch) > 0x2E80:
            width += size
        elif ch in "ilI.,:;'|!":
            width += size * 0.30
        elif ch in "mwMW@":
            width += size * 0.85
        elif ch.isupper():
            width += size * (0.68 if bold else 0.64)
        else:
            width += size * (0.60 if bold else 0.56)
    return width


def truncate_to_width(
    text: str, size: float, max_width: float, bold: bool = False
) -> str:
    if text_width(text, size, bold) <= max_width:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        candidate = text[:mid].rstrip() + "…"
        if text_width(candidate, size, bold) <= max_width:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + "…"


def select_repos(
    repos: Iterable[Repo],
    *,
    min_stars: int = 0,
    min_forks: int = 0,
    top: int | None = None,
) -> list[Repo]:
    """Keep repos with at least one star or fork, filter, then sort by impact."""
    kept = [
        r
        for r in repos
        if (r.stars > 0 or r.forks > 0)
        and r.stars >= min_stars
        and r.forks >= min_forks
    ]
    kept.sort(key=lambda r: (-r.stars, -r.forks, r.name.lower()))
    if top is not None:
        kept = kept[: max(top, 0)]
    return kept


def summarize(repos: Iterable[Repo]) -> Summary:
    repo_list = list(repos)
    counts: dict[str, int] = {}
    for repo in repo_list:
        label = lang_label(repo.language)
        counts[label] = counts.get(label, 0) + 1
    languages = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return Summary(
        repo_count=len(repo_list),
        total_stars=sum(r.stars for r in repo_list),
        total_forks=sum(r.forks for r in repo_list),
        languages=languages,
    )


def _repo_from_node(node: dict[str, Any]) -> Repo:
    primary = node.get("primaryLanguage") or {}
    return Repo(
        name_with_owner=node["nameWithOwner"],
        name=node.get("name") or node["nameWithOwner"].split("/")[-1],
        description=node.get("description") or "",
        stars=int(node.get("stargazerCount") or 0),
        forks=int(node.get("forkCount") or 0),
        language=primary.get("name"),
        archived=bool(node.get("isArchived")),
        pushed_at=node.get("pushedAt") or "",
        url=node.get("url") or f"https://github.com/{node['nameWithOwner']}",
    )


def _graphql_post(
    payload: dict[str, Any], token: str, opener: Callable[..., Any] | None
) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        GRAPHQL_URL,
        data=data,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "repo-stats",
        },
        method="POST",
    )
    open_fn = opener or urllib.request.urlopen
    try:
        with open_fn(request, timeout=30) as response:
            body = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        raise StatsError(f"GitHub API HTTP {exc.code}: {exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise StatsError(f"GitHub API unreachable: {exc.reason}") from exc
    try:
        result: dict[str, Any] = json.loads(body)
    except json.JSONDecodeError as exc:
        raise StatsError("GitHub API returned invalid JSON") from exc
    errors = result.get("errors")
    if errors:
        message = (
            errors[0].get("message", "unknown error")
            if isinstance(errors, list)
            else str(errors)
        )
        raise StatsError(f"GitHub GraphQL error: {message}")
    return result


def parse_profile(
    payload: dict[str, Any], fallback_login: str
) -> tuple[Profile, dict[str, Any]]:
    data = payload.get("data") or {}
    user = data.get("user")
    if not user:
        raise StatsError(f"GitHub user not found: {fallback_login}")
    repositories = user.get("repositories") or {}
    nodes = [n for n in repositories.get("nodes") or [] if n]
    profile = Profile(
        login=user.get("login") or fallback_login,
        website_url=user.get("websiteUrl") or "",
        repos=[_repo_from_node(node) for node in nodes],
    )
    return profile, repositories.get("pageInfo") or {}


def fetch_profile(
    login: str,
    token: str,
    *,
    opener: Callable[..., Any] | None = None,
) -> Profile:
    repos: list[Repo] = []
    website_url = ""
    after: str | None = None
    resolved_login = login
    while True:
        payload = _graphql_post(
            {"query": REPO_QUERY, "variables": {"login": login, "after": after}},
            token,
            opener,
        )
        profile, page_info = parse_profile(payload, login)
        resolved_login = profile.login
        website_url = profile.website_url or website_url
        repos.extend(profile.repos)
        if not page_info.get("hasNextPage"):
            break
        after = page_info.get("endCursor")
        if not after:
            break
    return Profile(login=resolved_login, website_url=website_url, repos=repos)


def parse_single_repo(payload: dict[str, Any], full_name: str) -> Repo:
    repository = (payload.get("data") or {}).get("repository")
    if not repository:
        raise StatsError(f"GitHub repository not found: {full_name}")
    return _repo_from_node(repository)


def fetch_repo(
    full_name: str,
    token: str,
    *,
    opener: Callable[..., Any] | None = None,
) -> Repo:
    owner, sep, name = full_name.partition("/")
    if not sep or not owner or not name:
        raise StatsError(f"Repository must be owner/name: {full_name}")
    payload = _graphql_post(
        {"query": SINGLE_REPO_QUERY, "variables": {"owner": owner, "name": name}},
        token,
        opener,
    )
    return parse_single_repo(payload, full_name)


def merge_repos(base: Iterable[Repo], extra: Iterable[Repo]) -> list[Repo]:
    """Append extra repos, skipping ones already present (case-insensitive)."""
    seen = {r.name_with_owner.lower() for r in base}
    merged = list(base)
    for repo in extra:
        key = repo.name_with_owner.lower()
        if key not in seen:
            seen.add(key)
            merged.append(repo)
    return merged


def _format_date(iso: str) -> str:
    return iso[:10] if len(iso) >= 10 else "N/A"


def _pill(
    x: int,
    cy: int,
    icon_path: str,
    value: int,
    color: str,
    soft_color: str,
) -> tuple[str, int]:
    value_text = str(value)
    width = 25 + text_width(value_text, 13, bold=True) + 12
    svg = (
        f'<g><rect x="{x}" y="{cy - 12}" width="{width:.0f}" height="24" rx="12" '
        f'style="fill:var(--{color});stroke:var(--{color})" '
        f'fill-opacity="0.12" stroke-opacity="0.35"/>'
        f'<path d="{icon_path}" transform="translate({x + 9},{cy - 5.5}) scale(0.6875)" '
        f'style="fill:var(--{color})"/>'
        f'<text x="{x + 24}" y="{cy}" dominant-baseline="central" font-family="{FONT_MONO}" '
        f'font-size="13" font-weight="700" style="fill:var(--{soft_color})">'
        f"{esc(value_text)}</text></g>"
    )
    return svg, round(width)


def theme_css(sorted_languages: list[str]) -> str:
    """CSS variables for both themes plus the prefers-color-scheme switch."""
    dark = "".join(f"--{name}:{d};" for name, (d, _) in THEME_TOKENS.items())
    light = "".join(f"--{name}:{v};" for name, (_, v) in THEME_TOKENS.items())
    for idx, lang in enumerate(sorted_languages):
        dark += f"--lang-{idx}:{lang_color(lang, 'dark')};"
        light += f"--lang-{idx}:{lang_color(lang, 'light')};"
    return f":root{{{dark}}}@media (prefers-color-scheme: light){{:root{{{light}}}}}"


def render_svg(
    repos: Iterable[Repo],
    user: str,
    updated: str,
    *,
    width: int = 880,
    website: str = "",
) -> str:
    repo_list = list(repos)
    summary = summarize(repo_list)
    pad = 24
    right = width - pad

    # --- vertical layout pass -------------------------------------------------
    chips_y = 66
    chip_h = 34
    divider_y = chips_y + chip_h + 16
    cursor_y = divider_y

    lang_title_y = 0
    lang_bar_y = 0
    legend_items: list[tuple[int, int, str, int]] = []
    legend_end_y = cursor_y
    if summary.languages:
        lang_title_y = cursor_y + 26
        lang_bar_y = lang_title_y + 10
        legend_y = lang_bar_y + 12 + 26
        lx = pad
        for lang, count in summary.languages:
            label = f"{lang} {count}"
            item_w = int(8 + 6 + text_width(label, 12) + 20)
            if lx + item_w > right and lx > pad:
                lx = pad
                legend_y += 22
            legend_items.append((lx, legend_y, lang, count))
            lx += item_w
        legend_end_y = legend_y + 6
        cursor_y = legend_end_y + 16
    else:
        cursor_y += 14

    table_header_y = cursor_y
    table_header_h = 38
    row_h = 54
    rows_y = table_header_y + table_header_h + 6
    height = rows_y + row_h * len(repo_list) + 44

    lang_order = sorted({lang_label(r.language) for r in repo_list})
    lang_index = {lang: idx for idx, lang in enumerate(lang_order)}

    # --- defs -----------------------------------------------------------------
    lang_clip = (
        f'<clipPath id="langbar-clip"><rect x="{pad}" y="{lang_bar_y}" width="{width - 2 * pad}" '
        f'height="12" rx="6"/></clipPath>'
        if summary.languages
        else ""
    )
    card_clip = f'<clipPath id="card-clip"><rect width="{width}" height="{height}" rx="16"/></clipPath>'
    defs = (
        "<defs>"
        '<linearGradient id="bg" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" style="stop-color:var(--bg-top)"/>'
        '<stop offset="1" style="stop-color:var(--bg-bottom)"/>'
        "</linearGradient>"
        '<linearGradient id="accent" x1="0" y1="0" x2="1" y2="0">'
        '<stop offset="0" style="stop-color:var(--accent)"/>'
        '<stop offset="0.5" style="stop-color:var(--violet)"/>'
        '<stop offset="1" style="stop-color:var(--pink)"/>'
        "</linearGradient>"
        '<pattern id="grid" width="32" height="32" patternUnits="userSpaceOnUse">'
        '<path d="M32 0H0V32" fill="none" '
        'style="stroke:var(--grid);stroke-opacity:var(--grid-op)"/></pattern>'
        f"{lang_clip}{card_clip}</defs>"
    )

    parts: list[str] = []
    parts.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc">'
    )
    parts.append(
        f'<title id="title">Repositories created by {esc(user)}</title>'
        f'<desc id="desc">{summary.repo_count} repositories, {summary.total_stars} stars, '
        f"{summary.total_forks} forks. Updated {esc(updated)}.</desc>"
    )
    parts.append(defs)
    parts.append(
        "<style>"
        "@keyframes rise{from{transform:translateY(5px)}to{transform:translateY(0)}}"
        "@keyframes shimmer{0%,100%{opacity:.7}50%{opacity:1}}"
        ".row{animation:rise .55s ease-out both}"
        ".shimmer{animation:shimmer 5s ease-in-out infinite}"
        "@media (prefers-reduced-motion: reduce){.row,.shimmer{animation:none}}"
        f"{theme_css(lang_order)}"
        "</style>"
    )
    parts.append('<g clip-path="url(#card-clip)">')
    parts.append(f'<rect width="{width}" height="{height}" fill="url(#bg)"/>')
    parts.append(f'<rect width="{width}" height="{height}" fill="url(#grid)"/>')
    parts.append(
        '<circle cx="120" cy="10" r="220" '
        'style="fill:var(--halo-cyan);opacity:var(--halo-cyan-op)"/>'
    )
    parts.append(
        f'<circle cx="{width - 140}" cy="40" r="240" '
        f'style="fill:var(--halo-violet);opacity:var(--halo-violet-op)"/>'
    )
    parts.append(
        f'<rect class="shimmer" width="{width}" height="3" fill="url(#accent)"/>'
    )

    # --- header ---------------------------------------------------------------
    parts.append(
        f'<path d="{REPO_PATH}" transform="translate({pad},29) scale(1.3)" '
        f'style="fill:var(--accent)"/>'
        f'<text x="{pad + 32}" y="49" font-family="{FONT_SANS}" font-size="22" font-weight="800" '
        f'style="fill:var(--text)">Repositories created '
        f'<tspan font-size="16" font-weight="400" style="fill:var(--muted)">by</tspan> '
        f'<tspan style="fill:var(--accent)" font-weight="600">{esc(user)}</tspan></text>'
    )
    parts.append(
        f'<text x="{right}" y="42" text-anchor="end" font-family="{FONT_SANS}" font-size="12" '
        f'style="fill:var(--muted)">Updated {esc(updated)}</text>'
    )
    if website:
        shown = website.replace("https://", "").replace("http://", "").rstrip("/")
        parts.append(
            f'<text x="{right}" y="60" text-anchor="end" font-family="{FONT_SANS}" font-size="11" '
            f'style="fill:var(--faint)">{esc(shown)}</text>'
        )

    # --- stat chips -----------------------------------------------------------
    chips: list[tuple[int, str, str]] = [
        (summary.total_stars, "stars", "gold"),
        (summary.total_forks, "forks", "emerald"),
        (summary.repo_count, "repos", "accent"),
        (len(summary.languages), "languages", "violet"),
    ]
    chip_x = pad
    for value, label, color in chips:
        value_text = str(value)
        chip_w = int(
            14
            + 14
            + 6
            + text_width(value_text, 15, bold=True)
            + 5
            + text_width(label, 12)
            + 16
        )
        parts.append(
            f'<g><rect x="{chip_x}" y="{chips_y}" width="{chip_w}" height="{chip_h}" rx="17" '
            f'style="fill:var(--chip-bg);stroke:var(--chip-border)"/>'
            f'<circle cx="{chip_x + 17}" cy="{chips_y + chip_h / 2:.0f}" r="4" '
            f'style="fill:var(--{color})"/>'
            f'<text x="{chip_x + 28}" y="{chips_y + chip_h / 2:.0f}" dominant-baseline="central" '
            f'font-family="{FONT_SANS}"><tspan font-size="15" font-weight="700" '
            f'style="fill:var(--chip-text)">{esc(value_text)}</tspan>'
            f'<tspan dx="5" font-size="12" style="fill:var(--muted)">{esc(label)}</tspan></text></g>'
        )
        chip_x += chip_w + 10

    parts.append(
        f'<line x1="{pad}" y1="{divider_y}" x2="{right}" y2="{divider_y}" '
        f'style="stroke:var(--border)"/>'
    )

    # --- language mix ---------------------------------------------------------
    if summary.languages and legend_items:
        parts.append(
            f'<text x="{pad}" y="{lang_title_y}" font-family="{FONT_SANS}" font-size="11" '
            f'font-weight="700" letter-spacing="1.5" style="fill:var(--faint)">LANGUAGE MIX</text>'
        )
        total = sum(count for _, count in summary.languages)
        bar_w = width - 2 * pad
        parts.append('<g clip-path="url(#langbar-clip)">')
        sx = float(pad)
        for idx, (lang, count) in enumerate(summary.languages):
            seg = bar_w * count / total
            if idx == len(summary.languages) - 1:
                seg = pad + bar_w - sx
            seg = max(seg, 2.0)
            parts.append(
                f'<rect x="{sx:.2f}" y="{lang_bar_y}" width="{seg:.2f}" height="12" '
                f'style="fill:var(--lang-{lang_index[lang]})"/>'
            )
            sx += seg
        parts.append("</g>")
        for lx, ly, lang, count in legend_items:
            parts.append(
                f'<circle cx="{lx + 4}" cy="{ly - 4}" r="4" '
                f'style="fill:var(--lang-{lang_index[lang]})"/>'
                f'<text x="{lx + 14}" y="{ly}" font-family="{FONT_SANS}" font-size="12" '
                f'style="fill:var(--muted)"><tspan style="fill:var(--text)" font-weight="600">'
                f"{esc(lang)}</tspan> {count}</text>"
            )

    # --- table header ---------------------------------------------------------
    parts.append(
        f'<rect x="{pad - 8}" y="{table_header_y}" width="{width - 2 * (pad - 8)}" '
        f'height="{table_header_h}" rx="10" '
        f'style="fill:var(--header-bg);stroke:var(--border)"/>'
    )
    header_style = (
        f'font-family="{FONT_SANS}" font-size="11" font-weight="700" letter-spacing="1.2" '
        f'style="fill:var(--muted)" dominant-baseline="central"'
    )
    header_cy = table_header_y + table_header_h // 2
    col_rank = 46
    col_repo = 72
    col_lang = 356
    col_stars = 486
    col_forks = 628
    parts.append(
        f'<text x="{col_rank}" y="{header_cy}" text-anchor="middle" {header_style}>#</text>'
    )
    parts.append(
        f'<text x="{col_repo}" y="{header_cy}" {header_style}>REPOSITORY</text>'
    )
    parts.append(f'<text x="{col_lang}" y="{header_cy}" {header_style}>LANGUAGE</text>')
    parts.append(f'<text x="{col_stars}" y="{header_cy}" {header_style}>STARS</text>')
    parts.append(f'<text x="{col_forks}" y="{header_cy}" {header_style}>FORKS</text>')
    parts.append(
        f'<text x="{right - 8}" y="{header_cy}" text-anchor="end" {header_style}>LAST UPDATE</text>'
    )

    # --- rows -----------------------------------------------------------------
    medals = ["medal-gold", "medal-silver", "medal-bronze"]
    for idx, repo in enumerate(repo_list):
        ry = rows_y + idx * row_h
        cy = ry + row_h // 2
        bg = "row-even" if idx % 2 == 0 else "row-odd"
        parts.append(
            f'<g class="row" style="animation-delay:{min(idx * 35, 700)}ms">'
            f'<rect x="{pad - 8}" y="{ry}" width="{width - 2 * (pad - 8)}" height="{row_h - 4}" '
            f'rx="10" style="fill:var(--{bg});stroke:var(--border)" stroke-opacity="0.55"/>'
        )
        rank = idx + 1
        if rank <= 3 and repo.stars > 0:
            parts.append(
                f'<circle cx="{col_rank}" cy="{cy - 2}" r="11" '
                f'style="fill:var(--{medals[rank - 1]})" fill-opacity="0.9"/>'
                f'<text x="{col_rank}" y="{cy - 2}" text-anchor="middle" dominant-baseline="central" '
                f'font-family="{FONT_SANS}" font-size="12" font-weight="800" '
                f'style="fill:var(--medal-text)">{rank}</text>'
            )
        else:
            parts.append(
                f'<text x="{col_rank}" y="{cy - 2}" text-anchor="middle" dominant-baseline="central" '
                f'font-family="{FONT_SANS}" font-size="13" font-weight="600" '
                f'style="fill:var(--muted)">{rank}</text>'
            )
        name = truncate_to_width(repo.name, 15, 255, bold=True)
        name_decoration = ' text-decoration="line-through"' if repo.archived else ""
        name_token = "faint" if repo.archived else "link"
        parts.append(
            f'<a href="{esc(repo.url)}" target="_blank">'
            f'<text x="{col_repo}" y="{ry + 21}" font-family="{FONT_SANS}" font-size="15" '
            f'font-weight="700" style="fill:var(--{name_token})"{name_decoration}>'
            f"{esc(name)}</text></a>"
        )
        if repo.description:
            desc = truncate_to_width(repo.description, 12, 268)
            parts.append(
                f'<text x="{col_repo}" y="{ry + 39}" font-family="{FONT_SANS}" font-size="12" '
                f'style="fill:var(--desc)">{esc(desc)}</text>'
            )
        lang_key = lang_label(repo.language)
        parts.append(
            f'<circle cx="{col_lang + 4}" cy="{cy - 2}" r="4.5" '
            f'style="fill:var(--lang-{lang_index[lang_key]})"/>'
            f'<text x="{col_lang + 16}" y="{cy - 2}" dominant-baseline="central" '
            f'font-family="{FONT_SANS}" font-size="12" style="fill:var(--text)">'
            f"{esc(lang_key)}</text>"
        )
        star_pill, _ = _pill(
            col_stars, cy - 2, STAR_PATH, repo.stars, "gold", "gold-soft"
        )
        fork_pill, _ = _pill(
            col_forks, cy - 2, FORK_PATH, repo.forks, "emerald", "emerald-soft"
        )
        parts.append(star_pill)
        parts.append(fork_pill)
        parts.append(
            f'<text x="{right - 8}" y="{cy - 2}" text-anchor="end" dominant-baseline="central" '
            f'font-family="{FONT_MONO}" font-size="12" style="fill:var(--muted)">'
            f"{esc(_format_date(repo.pushed_at))}</text></g>"
        )

    # --- footer ---------------------------------------------------------------
    footer_y = rows_y + row_h * len(repo_list) + 22
    parts.append(
        f'<text x="{pad}" y="{footer_y}" font-family="{FONT_SANS}" font-size="11" '
        f'style="fill:var(--faint)">Generated with repo-stats · refreshed daily via GitHub Actions</text>'
        f'<text x="{right}" y="{footer_y}" text-anchor="end" font-family="{FONT_SANS}" font-size="11" '
        f'style="fill:var(--faint)">github.com/{esc(user)}</text>'
    )
    parts.append("</g></svg>")
    return "".join(parts)


def readme_block(image_path: str, user: str) -> str:
    image = f"[![Repositories created by {user}]({image_path})](https://github.com/{user}?tab=repositories)"
    return f"{README_START}\n{image}\n{README_END}"


def update_readme(
    readme_text: str,
    block: str,
    after_heading: str = "",
    before_heading: str = "",
) -> str:
    """Replace the marker block, or append it when markers are missing.

    Existing blocks are always replaced in place. When absent, before_heading
    inserts the block just above that heading line, after_heading just below
    it, and neither appends it at the end of the file.
    """
    start = readme_text.find(README_START)
    end = readme_text.find(README_END)
    if start != -1 and end != -1 and end > start:
        before = readme_text[:start].rstrip("\n")
        after = readme_text[end + len(README_END) :].lstrip("\n")
        out = (before + "\n\n" if before else "") + block + "\n"
        return out + ("\n" + after if after else "")

    lines = readme_text.splitlines(keepends=True)
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if before_heading and stripped.startswith(before_heading.strip()):
            head = "".join(lines[:idx]).rstrip("\n")
            tail = "".join(lines[idx:])
            prefix = head + "\n\n" if head else ""
            return prefix + block + "\n\n" + tail
        if after_heading and stripped.startswith(after_heading.strip()):
            head = "".join(lines[: idx + 1]).rstrip("\n")
            tail = "".join(lines[idx + 1 :]).lstrip("\n")
            out = head + "\n\n" + block + "\n"
            return out + ("\n" + tail if tail else "")

    stripped_text = readme_text.rstrip("\n")
    return f"{stripped_text}\n\n{block}\n" if stripped_text else f"{block}\n"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Render a GitHub repos SVG card.")
    parser.add_argument("--user", default=os.environ.get("GITHUB_REPOSITORY_OWNER", ""))
    parser.add_argument(
        "--token",
        default=os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN", ""),
    )
    parser.add_argument(
        "--out", default="repo-stats.svg", help="SVG output path, or - for stdout"
    )
    parser.add_argument(
        "--readme", default="", help="README to update between repo-stats markers"
    )
    parser.add_argument(
        "--include",
        action="append",
        default=[],
        metavar="OWNER/NAME",
        help="Extra repository to include, repeatable (e.g. org/repo you created)",
    )
    parser.add_argument("--min-stars", type=int, default=0)
    parser.add_argument("--min-forks", type=int, default=0)
    parser.add_argument("--top", type=int, default=None)
    parser.add_argument("--width", type=int, default=880)
    parser.add_argument("--date", default="", help="Override Updated date (YYYY-MM-DD)")
    parser.add_argument(
        "--website", default="", help="Override website shown in the header"
    )
    parser.add_argument(
        "--readme-after",
        default="",
        help="Heading line; place a missing marker block right after it",
    )
    parser.add_argument(
        "--readme-before",
        default="",
        help="Heading line; place a missing marker block right before it",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not args.user:
        print("error: --user or GITHUB_REPOSITORY_OWNER is required", file=sys.stderr)
        return 2
    if not args.token:
        print("error: GITHUB_TOKEN is required", file=sys.stderr)
        return 2
    try:
        profile = fetch_profile(args.user, args.token)
        extras = [fetch_repo(name, args.token) for name in args.include]
    except StatsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    selected = select_repos(
        merge_repos(profile.repos, extras),
        min_stars=args.min_stars,
        min_forks=args.min_forks,
        top=args.top,
    )
    updated = args.date or time.strftime("%Y-%m-%d", time.gmtime())
    svg = render_svg(
        selected,
        profile.login,
        updated,
        width=args.width,
        website=args.website or profile.website_url,
    )
    if args.out == "-":
        sys.stdout.write(svg + "\n")
    else:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(svg + "\n")
    if args.readme:
        rel = os.path.relpath(
            args.out, os.path.dirname(os.path.abspath(args.readme)) or "."
        )
        block = readme_block(rel.replace(os.sep, "/"), profile.login)
        with open(args.readme, encoding="utf-8") as fh:
            current = fh.read()
        with open(args.readme, "w", encoding="utf-8") as fh:
            fh.write(
                update_readme(current, block, args.readme_after, args.readme_before)
            )
    print(f"wrote {args.out} ({len(selected)} repos)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
