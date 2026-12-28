"""Refresh the public activity list and cached stats using Python, gh and curl."""

import json
import os
import re
import subprocess
import time
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path
from urllib.parse import quote
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[2]
OWNER = os.environ.get("GITHUB_REPOSITORY_OWNER", "AkkunYo")
START = "<!--RECENT_ACTIVITY:start-->"
END = "<!--RECENT_ACTIVITY:end-->"
SHANGHAI = timezone(timedelta(hours=8))
STREAK_URL = f"https://streak-stats.demolab.com/?user={OWNER}"


def github(path):
    for attempt in range(3):
        try:
            return json.loads(subprocess.check_output(["gh", "api", path], timeout=25))
        except subprocess.SubprocessError:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def describe(event):
    """Use only public GitHub identifiers, never interpolate issue titles or bodies."""
    repo = event["repo"]["name"]
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo, flags=re.ASCII):
        return None
    url = f"https://github.com/{repo}"
    link = f"[{repo}]({url})"
    kind, payload = event["type"], event["payload"]
    action = payload.get("action")

    if kind == "ReleaseEvent" and action == "published":
        tag = payload["release"]["tag_name"]
        # Tags may contain Markdown punctuation or HTML.
        label = re.sub(r"([\\\[\]*_~\x60])", r"\\\1", escape(tag))
        return f"在 {link} 发布了 [{label}]({url}/releases/tag/{quote(tag, safe='')})"

    if kind in ("IssuesEvent", "PullRequestEvent", "PullRequestReviewEvent"):
        verb = {"opened": "创建", "closed": "关闭", "reopened": "重新打开"}.get(action)
        if kind == "IssuesEvent":
            item, path, name = payload["issue"], "issues", "议题"
        else:
            item, path, name = payload["pull_request"], "pull", "拉取请求"
            if kind == "PullRequestReviewEvent":
                verb = "评审"
            elif action == "closed" and item.get("merged"):
                verb = "合并"
        if verb:
            number = int(item.get("number") or payload["number"])
            return f"在 {link} {verb}了{name} [#{number}]({url}/{path}/{number})"

    if kind == "WatchEvent" and action == "started":
        return f"收藏了 {link}"
    if kind == "CreateEvent" and payload.get("ref_type") == "repository":
        return f"创建了仓库 {link}"
    if kind == "ForkEvent":
        return f"派生了仓库 {link}"
    if kind == "GollumEvent":
        return f"更新了 {link} 的 Wiki"
    if kind == "MemberEvent" and action == "added":
        return f"为 {link} 添加了协作者"
    return None


def update_activity(readme, events):
    if readme.count(START) != 1 or readme.count(END) != 1 or readme.index(START) > readme.index(END):
        raise ValueError("README activity markers are missing, duplicated or reversed")

    lines = []
    for event in sorted(events, key=lambda e: e["created_at"], reverse=True):
        line = describe(event)
        if line:
            lines.append(f"{len(lines) + 1}. {line}")
        if len(lines) == 5:
            break
    if not lines:
        return readme

    before, rest = readme.split(START)
    old, after = rest.split(END)
    listing = "\n".join(lines)
    if old.strip().startswith(listing + "\n\n<sub>最后更新"):
        return readme
    stamp = datetime.now(SHANGHAI).strftime("%Y-%m-%d %H:%M")
    return f"{before}{START}\n\n{listing}\n\n<sub>最后更新于 {stamp}（北京时间）</sub>\n\n{END}{after}"


def render_stats(svg, followers):
    # Never publish remote XML. Read only three integers from the expected card.
    root = ElementTree.fromstring(svg)
    texts = [(item.text or "").strip() for item in root.iter("{http://www.w3.org/2000/svg}text")]
    labels = ["Total Contributions", "Current Streak", "Longest Streak"]
    values = [int(s.replace(",", "")) for s in texts if re.fullmatch(r"\d{1,3}(?:,\d{3})*|\d+", s)]
    if [s for s in texts if s in labels] != labels or len(values) != 3:
        raise ValueError("Unexpected streak card format")
    if not isinstance(followers, int) or followers < 0 or values[1] > values[2]:
        raise ValueError("Invalid GitHub statistics")

    total, current, longest = values
    metrics = [
        ("累计贡献", f"{total:,}"),
        ("当前连续", f"{current:,} 天"),
        ("最长连续", f"{longest:,} 天"),
        ("关注者", f"{followers:,}"),
    ]
    columns = []
    for index, (label, value) in enumerate(metrics):
        x = 90 + index * 180
        columns.append(f'  <text x="{x}" y="52" class="value">{value}</text>\n'
                       f'  <text x="{x}" y="95">{label}</text>')
    content = "\n".join(columns)
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="720" height="126" viewBox="0 0 720 126" role="img" aria-label="GitHub 统计">
  <style>
    text {{ font: 24px system-ui, sans-serif; text-anchor: middle; fill: #bfdbf3; }}
    .value {{ font-size: 36px; font-weight: 700; fill: #67c2ff; }}
  </style>
  <rect width="720" height="126" rx="14" fill="#0d1c2e"/>
  <path d="M180 24v78M360 24v78M540 24v78" stroke="#284969"/>
{content}
</svg>
'''


def main():
    readme = ROOT / "README.md"
    old = readme.read_text(encoding="utf-8")
    events = github(f"users/{OWNER}/events/public?per_page=100")
    updated = update_activity(old, events)
    if updated != old:
        readme.write_text(updated, encoding="utf-8")

    try:
        followers = github(f"users/{OWNER}")["followers"]
        svg = subprocess.check_output([
            "curl", "-fsSL", "--max-time", "20", "--retry", "2", "--max-filesize", "131072", STREAK_URL
        ])
        stats = render_stats(svg, followers)
    except (subprocess.SubprocessError, ElementTree.ParseError, ValueError, KeyError) as error:
        if not (ROOT / "assets/stats.svg").is_file():
            raise
        print(f"::warning::统计服务不可用，保留上一版统计卡 ({type(error).__name__})")
    else:
        (ROOT / "assets/stats.svg").write_text(stats, encoding="utf-8")


if __name__ == "__main__":
    main()
