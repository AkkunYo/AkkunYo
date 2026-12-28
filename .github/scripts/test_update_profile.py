import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import update_profile as profile


README = f"介绍\n{profile.START}\n旧动态\n{profile.END}\n联系方式\n"


def event(kind, day=1, **payload):
    return {
        "type": kind,
        "created_at": f"2026-01-{day:02}T10:00:00Z",
        "repo": {"name": "example/project"},
        "payload": payload,
    }


class ProfileTest(unittest.TestCase):
    def test_github_recovers_after_timeout(self):
        responses = [subprocess.TimeoutExpired("gh", 25), b'{"followers": 3}']
        with patch("subprocess.check_output", side_effect=responses), patch("time.sleep"):
            self.assertEqual(profile.github("users/example"), {"followers": 3})

    def test_only_five_latest_supported_events_are_written(self):
        events = [event("IssuesEvent", i, action="closed", issue={"number": i})
                  for i in range(1, 7)]
        events.append(event("PushEvent", 7))
        result = profile.update_activity(README, events)
        self.assertIn(f"介绍\n{profile.START}\n\n1. ", result)
        self.assertIn("关闭了议题 [#6]", result)
        self.assertIn("5. 在 ", result)
        self.assertNotIn("[#1]", result)
        self.assertTrue(result.endswith(f"{profile.END}\n联系方式\n"))

        # A later run with unchanged events must preserve the existing timestamp.
        older = re.sub(r"\d{4}-\d\d-\d\d \d\d:\d\d", "2000-01-01 00:00", result)
        self.assertEqual(profile.update_activity(older, events), older)
        self.assertEqual(profile.update_activity(older, []), older)

    def test_bad_markers_fail_before_editing(self):
        for text in ("", README + README, profile.END + profile.START):
            with self.assertRaises(ValueError):
                profile.update_activity(text, [])

    def test_release_tag_cannot_create_a_new_link(self):
        line = profile.describe(event("ReleaseEvent", action="published",
                                      release={"tag_name": "v2](link)/<tag>"}))
        self.assertIn(r"[v2\](link)/&lt;tag&gt;](https://github.com/", line)
        self.assertNotIn("<tag>", line)
        self.assertIn("/releases/tag/v2%5D%28link%29%2F%3Ctag%3E", line)

    def test_stats_use_only_numbers_from_the_source(self):
        svg = """<svg xmlns="http://www.w3.org/2000/svg">
          <text>1,234</text><text>Total Contributions</text>
          <text>Current Streak</text><text>2</text>
          <text>12</text><text>Longest Streak</text>
          <metadata>remote content</metadata>
        </svg>"""
        result = profile.render_stats(svg, 32)
        self.assertIn(">1,234<", result)
        self.assertIn(">12 天<", result)
        self.assertNotIn("remote content", result)
        with self.assertRaises(ValueError):
            profile.render_stats(svg.replace("Longest Streak", "Error"), 32)

    def test_unavailable_stats_preserve_cache_and_allow_activity_update(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "assets").mkdir()
            readme, stats = root / "README.md", root / "assets/stats.svg"
            readme.write_text(README, encoding="utf-8")
            stats.write_bytes(b"previous stats")
            results = [[event("WatchEvent", action="started")], {"followers": 3}]
            with patch.object(profile, "ROOT", root), patch.object(profile, "github", side_effect=results):
                with patch("subprocess.check_output", return_value=b"<html>unavailable</html>"), \
                        patch("builtins.print") as warning:
                    profile.main()
                    warning.assert_called_once()
            self.assertEqual(stats.read_bytes(), b"previous stats")
            self.assertIn("收藏了", readme.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
