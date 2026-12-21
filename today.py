"""Render dark/light split-pane terminal profile SVGs from template.svg using live GitHub stats."""
import os
import re
import datetime
import requests
from dateutil.relativedelta import relativedelta

USERNAME = os.environ.get("USER_NAME", "SHoussam")
TOKEN = os.environ.get("ACCESS_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
HEADERS = {"Authorization": f"Bearer {TOKEN}"} if TOKEN else {}
GRAPHQL = "https://api.github.com/graphql"

# Languages excluded from the top-languages bar (markup/config noise)
EXCLUDED_LANGS = {"HTML", "CSS", "SCSS", "Makefile", "Shell", "Dockerfile", "Batchfile"}

PALETTES = {
    "dark_mode.svg": {
        "bg": "#16161e",
        "panel": "#1f2335",
        "border": "#3b4261",
        "pill_bg": "#292e42",
        "pill_border": "#414868",
        "bar_bg": "#292e42",
        "fg": "#c0caf5",
        "fg_soft": "#a9b1d6",
        "muted": "#737aa2",
        "accent": "#bb9af7",
        "key": "#7aa2f7",
        "str": "#9ece6a",
        "num": "#ff9e64",
        "green": "#9ece6a",
        "cyan": "#7dcfff",
        "punct": "#565f89",
        "lang_colors": ["#7aa2f7", "#9ece6a", "#bb9af7", "#ff9e64"],
    },
    "light_mode.svg": {
        "bg": "#f4f5f8",
        "panel": "#e9ecf3",
        "border": "#c5cad9",
        "pill_bg": "#dfe3ee",
        "pill_border": "#b7bdd0",
        "bar_bg": "#dfe3ee",
        "fg": "#1f2335",
        "fg_soft": "#343b58",
        "muted": "#616885",
        "accent": "#7847bd",
        "key": "#2e7de9",
        "str": "#485e30",
        "num": "#b15c00",
        "green": "#387068",
        "cyan": "#007197",
        "punct": "#8990b3",
        "lang_colors": ["#2e7de9", "#387068", "#7847bd", "#b15c00"],
    },
}


def query(gql, variables):
    resp = requests.post(GRAPHQL, json={"query": gql, "variables": variables}, headers=HEADERS, timeout=20)
    resp.raise_for_status()
    data = resp.json()
    if "errors" in data:
        raise RuntimeError(data["errors"])
    return data["data"]


def fetch_profile_base():
    gql = """
    query($login: String!) {
      user(login: $login) {
        createdAt
        repositories(first: 100, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
          totalCount
          nodes {
            languages(first: 6, orderBy: {field: SIZE, direction: DESC}) {
              edges {
                size
                node { name }
              }
            }
          }
        }
      }
    }"""
    user = query(gql, {"login": USERNAME})["user"]
    lang_totals = {}
    for repo in user["repositories"]["nodes"]:
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            if name in EXCLUDED_LANGS:
                continue
            lang_totals[name] = lang_totals.get(name, 0) + edge["size"]

    top_raw = sorted(lang_totals.items(), key=lambda kv: kv[1], reverse=True)[:4]
    total_bytes = sum(size for _, size in top_raw) or 1
    top_langs = [
        {"name": name, "pct": round(size * 100 / total_bytes)}
        for name, size in top_raw
    ]
    # Ensure displayed percentages sum to 100
    if top_langs:
        diff = 100 - sum(l["pct"] for l in top_langs)
        top_langs[0]["pct"] += diff

    return {
        "createdAt": user["createdAt"],
        "repoCount": user["repositories"]["totalCount"],
        "topLangs": top_langs,
    }


def total_commits(created_at_str):
    gql = """
    query($login: String!, $from: DateTime!, $to: DateTime!) {
      user(login: $login) {
        contributionsCollection(from: $from, to: $to) {
          totalCommitContributions
          restrictedContributionsCount
        }
      }
    }"""
    start = datetime.datetime.strptime(created_at_str, "%Y-%m-%dT%H:%M:%SZ")
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    total = 0
    for year in range(start.year, now.year + 1):
        frm = max(start, datetime.datetime(year, 1, 1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        to = min(now, datetime.datetime(year, 12, 31, 23, 59, 59)).strftime("%Y-%m-%dT%H:%M:%SZ")
        contrib = query(gql, {"login": USERNAME, "from": frm, "to": to})["user"]["contributionsCollection"]
        total += contrib["totalCommitContributions"] + contrib["restrictedContributionsCount"]
    return total


def account_years(created):
    start = datetime.datetime.strptime(created, "%Y-%m-%dT%H:%M:%SZ")
    delta = relativedelta(datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None), start)
    if delta.years > 0 and delta.months > 0 and delta.years < 2:
        return f"{delta.years}y {delta.months}m"
    if delta.years > 0:
        return f"{delta.years}y"
    return f"{max(delta.months, 1)}m"


def build_lang_svg(top_langs, colors):
    excluded = {"Jupyter Notebook", "QML"}

    # Remove unwanted languages
    top_langs = [
        lang.copy()
        for lang in top_langs
        if lang["name"] not in excluded
    ]

    # Recalculate percentages so the remaining languages fill 100%
    total_pct = sum(float(lang["pct"]) for lang in top_langs)

    if total_pct > 0:
        for lang in top_langs:
            lang["pct"] = float(lang["pct"]) * 100 / total_pct

    bar_x = 28.0
    bar_w = 286.0
    rects = []
    cur_x = bar_x

    # Language distribution bar
    for i, lang in enumerate(top_langs):
        if i == len(top_langs) - 1:
            seg_w = (bar_x + bar_w) - cur_x
        else:
            seg_w = bar_w * (lang["pct"] / 100.0)

        color = colors[i % len(colors)]

        rects.append(
            f'<rect x="{cur_x:.2f}" y="346" '
            f'width="{max(seg_w, 0):.2f}" height="7" '
            f'fill="{color}"/>'
        )

        cur_x += seg_w

    # 2x2 legend grid
    positions = [(28, 376), (176, 376), (28, 398), (176, 398)]
    legend = []

    for i, lang in enumerate(top_langs[:4]):
        lx, ly = positions[i]
        color = colors[i % len(colors)]

        legend.append(
            f'<circle cx="{lx + 4}" cy="{ly - 4}" r="3.5" fill="{color}"/>'
            f'<text x="{lx + 14}" y="{ly}">'
            f'<tspan class="lang_lbl">{lang["name"]}</tspan>'
            f'<tspan class="lang_pct"> {lang["pct"]:.1f}%</tspan>'
            f'</text>'
        )

    # Keep the rest of your existing SVG construction here.

    return "\n      ".join(rects), "\n    ".join(legend)


def render(template, mapping):
    return re.sub(r"\{\{(\w+)\}\}", lambda m: str(mapping[m.group(1)]), template)


def main():
    base = fetch_profile_base()
    commits = total_commits(base["createdAt"])
    now_str = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    common = {
        "commits": f"{commits:,}",
        "repos": str(base["repoCount"]),
        "years": account_years(base["createdAt"]),
        "updated_date": now_str,
    }
    with open("template.svg", encoding="utf-8") as f:
        template = f.read()
    for filename, palette in PALETTES.items():
        bar_rects, legend = build_lang_svg(base["topLangs"], palette["lang_colors"])
        mapping = {
            **palette,
            **common,
            "lang_bar_rects": bar_rects,
            "lang_legend": legend,
        }
        with open(filename, "w", encoding="utf-8") as f:
            f.write(render(template, mapping))
    print("Generated:", ", ".join(PALETTES), "|", common, "| langs:", base["topLangs"])


if __name__ == "__main__":
    main()
