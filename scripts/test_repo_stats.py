#!/usr/bin/env python3
"""Known-answer tests for the repo-stats SVG generator."""

from __future__ import annotations

import io
import json
import unittest
import xml.etree.ElementTree as ET
from typing import Any

import repo_stats as rs

NS = "{http://www.w3.org/2000/svg}"


def make_repo(name: str, stars: int = 0, forks: int = 0, **kw: Any) -> rs.Repo:
    return rs.Repo(
        name_with_owner=f"u/{name}",
        name=name,
        description=kw.get("description", ""),
        stars=stars,
        forks=forks,
        language=kw.get("language"),
        archived=kw.get("archived", False),
        pushed_at=kw.get("pushed_at", "2026-01-02T03:04:05Z"),
        url=f"https://github.com/u/{name}",
    )


class SelectionTests(unittest.TestCase):
    def test_select_repos_keeps_starred_or_forked_and_sorts_by_stars(self) -> None:
        repos = [
            make_repo("zero"),
            make_repo("forked", forks=2),
            make_repo("popular", stars=10),
            make_repo("tie-b", stars=5, forks=1),
            make_repo("tie-a", stars=5, forks=3),
        ]
        got = [(r.name, r.stars, r.forks) for r in rs.select_repos(repos)]
        self.assertEqual(
            got,
            [("popular", 10, 0), ("tie-a", 5, 3), ("tie-b", 5, 1), ("forked", 0, 2)],
        )

    def test_select_repos_applies_thresholds_and_top(self) -> None:
        repos = [
            make_repo("a", stars=10, forks=1),
            make_repo("b", stars=5, forks=5),
            make_repo("c", stars=1, forks=9),
        ]
        got = [r.name for r in rs.select_repos(repos, min_stars=5, min_forks=1)]
        self.assertEqual(got, ["a", "b"])
        got = [r.name for r in rs.select_repos(repos, top=2)]
        self.assertEqual(got, ["a", "b"])


class SummaryTests(unittest.TestCase):
    def test_summary_counts_and_language_split_known_answer(self) -> None:
        repos = [
            make_repo("a", stars=10, forks=2, language="Python"),
            make_repo("b", stars=1, forks=1, language="Go"),
            make_repo("c", stars=0, forks=3, language="Python"),
            make_repo("d", stars=5, forks=0, language=None),
        ]
        summary = rs.summarize(repos)
        self.assertEqual(summary.repo_count, 4)
        self.assertEqual(summary.total_stars, 16)
        self.assertEqual(summary.total_forks, 6)
        self.assertEqual(summary.languages, [("Python", 2), ("Go", 1), ("Other", 1)])

    def test_unknown_language_uses_neutral_color_and_label(self) -> None:
        self.assertEqual(rs.lang_label(None), "Other")
        self.assertEqual(rs.lang_color(None), "#8B949E")
        self.assertEqual(rs.lang_color("Brainfuck"), "#8B949E")
        self.assertEqual(rs.lang_color("Go"), "#00ADD8")


class TruncateTests(unittest.TestCase):
    def test_truncate_to_width_short_text_untouched(self) -> None:
        self.assertEqual(rs.truncate_to_width("short", 12, 200), "short")

    def test_truncate_to_width_adds_ellipsis_under_limit(self) -> None:
        got = rs.truncate_to_width("a long repository description", 12, 100)
        self.assertTrue(got.endswith("…"))
        self.assertLessEqual(rs.text_width(got, 12), 100)
        self.assertGreaterEqual(rs.text_width(got + "x", 12), 100)

    def test_truncate_to_width_wide_cjk_counts_double(self) -> None:
        got = rs.truncate_to_width("中文描述中文描述中文描述", 12, 100)
        self.assertLessEqual(rs.text_width(got, 12), 100)
        self.assertTrue(got.endswith("…"))


class RenderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repos = [
            make_repo(
                "alpha", stars=100, forks=20, language="Python", description="Fast tool"
            ),
            make_repo("beta", stars=7, forks=1, language="Go", description=""),
            make_repo("gamma", stars=3, forks=0, language=None, archived=True),
        ]

    def test_svg_is_valid_xml_with_expected_structure(self) -> None:
        svg = rs.render_svg(self.repos, "alice", "2026-12-28")
        root = ET.fromstring(svg)
        self.assertEqual(root.tag, NS + "svg")
        self.assertEqual(root.attrib["width"], "880")
        height = int(root.attrib["height"])
        self.assertGreater(height, 400)
        self.assertEqual(root.attrib["viewBox"], f"0 0 880 {height}")
        texts = " ".join("".join(t.itertext()) for t in root.iter(NS + "text"))
        for expected in (
            "Repositories created",
            "alice",
            "Updated 2026-12-28",
            "100",
            "stars",
            "forks",
            "3",
            "repos",
            "LANGUAGE MIX",
            "Python",
            "Go",
            "Other",
            "alpha",
            "beta",
            "gamma",
            "2026-01-02",
            "Fast tool",
        ):
            self.assertIn(expected, texts)
        anchors = [a.attrib.get("href") for a in root.iter(NS + "a")]
        self.assertIn("https://github.com/u/alpha", anchors)
        self.assertEqual(len(list(root.iter(NS + "a"))), 3)

    def test_row_order_matches_rank_order_and_archived_strike(self) -> None:
        svg = rs.render_svg(self.repos, "alice", "2026-12-28")
        root = ET.fromstring(svg)
        names = [
            t.text for a in root.iter(NS + "a") for t in a.iter(NS + "text") if t.text
        ]
        self.assertEqual(names, ["alpha", "beta", "gamma"])
        archived_text = next(
            t
            for a in root.iter(NS + "a")
            for t in a.iter(NS + "text")
            if t.text == "gamma"
        )
        self.assertEqual(archived_text.attrib.get("text-decoration"), "line-through")

    def test_escapes_user_and_repo_content(self) -> None:
        evil = make_repo(
            "bad",
            stars=1,
            description='<script>"x" & y</script>',
            language="C++",
        )
        svg = rs.render_svg(
            [evil], 'a<b>&"c"', "2026-12-28", website="https://x.test/?a=1&b=2"
        )
        root = ET.fromstring(svg)
        self.assertNotIn("<script>", svg)
        self.assertIn("&lt;script&gt;", svg)
        texts = " ".join("".join(t.itertext()) for t in root.iter(NS + "text"))
        self.assertIn('a<b>&"c"', texts)
        self.assertIn("x.test/?a=1&b=2", texts)

    def test_empty_repo_list_renders_without_language_section(self) -> None:
        svg = rs.render_svg([], "alice", "2026-12-28")
        root = ET.fromstring(svg)
        texts = " ".join("".join(t.itertext()) for t in root.iter(NS + "text"))
        self.assertNotIn("LANGUAGE MIX", texts)
        self.assertIn("0", texts)
        self.assertEqual(len(list(root.iter(NS + "a"))), 0)

    def test_width_parameter_scales_canvas(self) -> None:
        svg = rs.render_svg(self.repos, "alice", "2026-12-28", width=640)
        root = ET.fromstring(svg)
        self.assertEqual(root.attrib["width"], "640")
        self.assertTrue(root.attrib["viewBox"].startswith("0 0 640 "))

    def test_animation_is_safe_for_static_renderers(self) -> None:
        svg = rs.render_svg(self.repos, "alice", "2026-12-28")
        self.assertIn('class="row"', svg)
        self.assertIn("prefers-reduced-motion", svg)
        self.assertNotIn("<script", svg)
        # Keyframes must not hide rows at t=0: static renderers show the first frame.
        self.assertNotIn("opacity:0", svg)


class ThemeTests(unittest.TestCase):
    def test_svg_declares_dark_and_light_variables(self) -> None:
        svg = rs.render_svg(
            [make_repo("alpha", stars=3, language="Python")],
            "alice",
            "2026-12-28",
        )
        self.assertIn("prefers-color-scheme: light", svg)
        self.assertIn("--bg-top:#0B1328", svg)
        self.assertIn("--bg-top:#FFFFFF", svg)
        self.assertIn("--text:#E6EDF7", svg)
        self.assertIn("--text:#1F2328", svg)

    def test_language_color_has_dark_and_light_variants(self) -> None:
        self.assertEqual(rs.lang_color("Python", "light"), "#3572A5")
        self.assertEqual(rs.lang_color("Python", "dark"), "#3572A5")
        self.assertEqual(rs.lang_color("C", "light"), "#555555")
        self.assertEqual(rs.lang_color("C", "dark"), "#9CA3AF")
        self.assertEqual(rs.lang_color(None, "dark"), "#8B949E")

    def test_language_variables_match_row_language_indexes(self) -> None:
        repos = [
            make_repo("a", stars=2, language="Go"),
            make_repo("b", stars=1, language="Python"),
            make_repo("c", stars=1, language=None),
        ]
        svg = rs.render_svg(repos, "alice", "2026-12-28")
        lang_order = sorted({"Go", "Python", "Other"})
        for idx, lang in enumerate(lang_order):
            self.assertIn(f"--lang-{idx}:{rs.lang_color(lang, 'dark')}", svg)
            self.assertIn(f"--lang-{idx}:{rs.lang_color(lang, 'light')}", svg)
        self.assertIn("fill:var(--lang-2)", svg)


class SingleRepoTests(unittest.TestCase):
    def test_single_repo_query_returns_repo(self) -> None:
        page = {
            "data": {
                "repository": {
                    "nameWithOwner": "blade-build/blade-build",
                    "name": "blade-build",
                    "description": "Blade is a build system",
                    "stargazerCount": 2113,
                    "forkCount": 480,
                    "primaryLanguage": {"name": "Python"},
                    "isArchived": False,
                    "pushedAt": "2026-08-13T14:17:42Z",
                    "url": "https://github.com/blade-build/blade-build",
                }
            }
        }
        seen: list[dict[str, Any]] = []
        repo = rs.fetch_repo(
            "blade-build/blade-build", "tok", opener=fake_opener([page], seen)
        )
        self.assertEqual(repo.name_with_owner, "blade-build/blade-build")
        self.assertEqual((repo.stars, repo.forks, repo.language), (2113, 480, "Python"))
        self.assertEqual(
            seen[0]["variables"], {"owner": "blade-build", "name": "blade-build"}
        )

    def test_missing_repo_raises_stats_error(self) -> None:
        with self.assertRaises(rs.StatsError):
            rs.fetch_repo(
                "a/b", "tok", opener=fake_opener([{"data": {"repository": None}}], [])
            )

    def test_merge_repos_skips_duplicates_case_insensitive(self) -> None:
        base = [make_repo("alpha", stars=1)]
        dup = rs.Repo(
            name_with_owner="U/ALPHA",
            name="alpha",
            description="",
            stars=99,
            forks=0,
            language=None,
            archived=False,
            pushed_at="",
            url="https://github.com/u/alpha",
        )
        extra = [dup, make_repo("beta", stars=2)]
        merged = rs.merge_repos(base, extra)
        self.assertEqual([r.name for r in merged], ["alpha", "beta"])
        self.assertEqual(merged[0].stars, 1)

    def test_included_org_repo_ranks_first(self) -> None:
        owned = [make_repo("toft", stars=349)]
        blade = rs.Repo(
            name_with_owner="blade-build/blade-build",
            name="blade-build",
            description="Blade is a build system",
            stars=2113,
            forks=480,
            language="Python",
            archived=False,
            pushed_at="2026-08-13T14:17:42Z",
            url="https://github.com/blade-build/blade-build",
        )
        selected = rs.select_repos(rs.merge_repos(owned, [blade]))
        self.assertEqual([r.name for r in selected], ["blade-build", "toft"])


class FakeResponse(io.BytesIO):
    def __enter__(self) -> Any:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()


def fake_opener(pages: list[dict[str, Any]], seen: list[dict[str, Any]]):
    def opener(request: Any, timeout: float = 0) -> FakeResponse:
        payload = json.loads(request.data.decode("utf-8"))
        seen.append(payload)
        return FakeResponse(json.dumps(pages[len(seen) - 1]).encode("utf-8"))

    return opener


def node(name: str, stars: int, lang: str | None = "Python") -> dict[str, Any]:
    return {
        "nameWithOwner": f"u/{name}",
        "name": name,
        "description": "",
        "stargazerCount": stars,
        "forkCount": 0,
        "primaryLanguage": {"name": lang} if lang else None,
        "isArchived": False,
        "pushedAt": "2026-02-03T00:00:00Z",
        "url": f"https://github.com/u/{name}",
    }


class FetchProfileTests(unittest.TestCase):
    def test_fetch_profile_paginates(self) -> None:
        pages = [
            {
                "data": {
                    "user": {
                        "login": "alice",
                        "websiteUrl": "https://alice.test",
                        "repositories": {
                            "pageInfo": {"hasNextPage": True, "endCursor": "c1"},
                            "nodes": [node("a", 5), None],
                        },
                    }
                }
            },
            {
                "data": {
                    "user": {
                        "login": "alice",
                        "websiteUrl": "https://alice.test",
                        "repositories": {
                            "pageInfo": {"hasNextPage": False, "endCursor": None},
                            "nodes": [node("b", 9, None)],
                        },
                    }
                }
            },
        ]
        seen: list[dict[str, Any]] = []
        profile = rs.fetch_profile("alice", "tok", opener=fake_opener(pages, seen))
        self.assertEqual([r.name for r in profile.repos], ["a", "b"])
        self.assertEqual(profile.website_url, "https://alice.test")
        self.assertEqual(len(seen), 2)
        self.assertIsNone(seen[0]["variables"]["after"])
        self.assertEqual(seen[1]["variables"]["after"], "c1")

    def test_graphql_error_becomes_stats_error(self) -> None:
        page = {"errors": [{"message": "Bad credentials"}]}
        with self.assertRaises(rs.StatsError) as ctx:
            rs.fetch_profile("alice", "tok", opener=fake_opener([page], []))
        self.assertIn("Bad credentials", str(ctx.exception))

    def test_missing_user_becomes_stats_error(self) -> None:
        page = {"data": {"user": None}}
        with self.assertRaises(rs.StatsError):
            rs.fetch_profile("nobody", "tok", opener=fake_opener([page], []))


class ReadmeTests(unittest.TestCase):
    def test_update_readme_appends_block_when_missing(self) -> None:
        block = rs.readme_block("repo-stats.svg", "alice")
        out = rs.update_readme("Hello\n\nWorld\n", block)
        self.assertEqual(out, f"Hello\n\nWorld\n\n{block}\n")

    def test_update_readme_replaces_existing_block_idempotently(self) -> None:
        block1 = rs.readme_block("repo-stats.svg", "alice")
        block2 = rs.readme_block("assets/x.svg", "alice")
        once = rs.update_readme("Before\n", block1)
        twice = rs.update_readme(once, block2)
        self.assertIn("Before", twice)
        self.assertNotIn("repo-stats.svg", twice)
        self.assertEqual(twice.count(rs.README_START), 1)
        self.assertEqual(rs.update_readme(twice, block2), twice)

    def test_update_readme_ignores_reversed_markers(self) -> None:
        text = f"{rs.README_END}\nbody\n{rs.README_START}\n"
        block = rs.readme_block("repo-stats.svg", "alice")
        out = rs.update_readme(text, block)
        self.assertTrue(out.endswith(block + "\n"))
        self.assertEqual(out.count(rs.README_START), 2)


class ReadmePlacementTests(unittest.TestCase):
    def test_update_readme_inserts_after_matching_heading(self) -> None:
        text = "## About\n\nIntro line.\n\n## Projects\n\nrest\n"
        block = rs.readme_block("repo-stats.svg", "alice")
        out = rs.update_readme(text, block, after_heading="## About")
        self.assertEqual(
            out,
            f"## About\n\n{block}\n\nIntro line.\n\n## Projects\n\nrest\n",
        )

    def test_update_readme_heading_prefix_matches_emoji_heading(self) -> None:
        text = "## About Me 👋\nintro\n"
        block = rs.readme_block("repo-stats.svg", "alice")
        out = rs.update_readme(text, block, after_heading="## About Me")
        self.assertEqual(out, f"## About Me 👋\n\n{block}\n\nintro\n")

    def test_update_readme_existing_block_still_replaced_in_place(self) -> None:
        block = rs.readme_block("repo-stats.svg", "alice")
        text = f"## About Me 👋\nintro\n\n{block}\n\nrest\n"
        out = rs.update_readme(text, rs.readme_block("new.svg", "alice"), "## About Me")
        self.assertTrue(out.startswith("## About Me 👋\nintro\n"))
        self.assertNotIn("repo-stats.svg", out)
        self.assertIn("new.svg", out)


class ReadmeBeforeHeadingTests(unittest.TestCase):
    def test_inserts_block_before_heading(self) -> None:
        text = "## Intro\n\nHere are some of my personal profile:\n\n- line\n"
        block = rs.readme_block("repo-stats.svg", "alice")
        out = rs.update_readme(
            text, block, before_heading="Here are some of my personal profile:"
        )
        self.assertEqual(
            out,
            "## Intro\n\n"
            + block
            + "\n\nHere are some of my personal profile:\n\n- line\n",
        )


if __name__ == "__main__":
    unittest.main()
