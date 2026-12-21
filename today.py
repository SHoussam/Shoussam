
"""Render dark/light split-pane terminal profile SVGs from template.svg using live GitHub stats."""
import datetime
import os
import re
from xml.sax.saxutils import escape

import requests
from dateutil.relativedelta import relativedelta

USERNAME = os.environ.get("USER_NAME", "SHoussam")
TOKEN = os.environ.get("ACCESS_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
HEADERS = {"Authorization": f"Bearer {TOKEN}"} if TOKEN else {}
GRAPHQL = "https://api.github.com/graphql"

# Exclude languages that you do not want represented in the profile language bar.
# The remaining languages are ranked across all owned, public, non-fork repositories.
EXCLUDED_LANGS = {
    "HTML",
    "CSS",
    "SCSS",
    "Makefile",
    "Shell",
    "Dockerfile",
    "Batchfile",
    "Jupyter Notebook",
    "QML",
    "javascript",
}

LANGUAGE_LIMIT = 4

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
    """Execute a GitHub GraphQL request and return its data object."""
    response = requests.post(
        GRAPHQL,
        json={"query": gql, "variables": variables},
        headers=HEADERS,
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()

    if payload.get("errors"):
        raise RuntimeError(f"GitHub GraphQL error: {payload['errors']}")

    if "data" not in payload:
        raise RuntimeError(f"GitHub GraphQL response did not contain data: {payload}")

    return payload["data"]


def fetch_profile_base():
    """Aggregate language bytes before selecting the four largest languages.

    Both repository and per-repository language connections are paged/requested
    with their maximum page size so lower-ranked languages are not silently
    omitted before aggregation.
    """
    gql = """
    query($login: String!, $after: String) {
      user(login: $login) {
        createdAt
        repositories(
          first: 100
          after: $after
          ownerAffiliations: OWNER
          isFork: false
          privacy: PUBLIC
        ) {
          totalCount
          pageInfo {
            hasNextPage
            endCursor
          }
          nodes {
            languages(first: 100, orderBy: {field: SIZE, direction: DESC}) {
              edges {
                size
                node {
                  name
                }
              }
            }
          }
        }
      }
    }
    """

    lang_totals = {}
    created_at = None
    repo_count = 0
    after = None

    while True:
        user = query(gql, {"login": USERNAME, "after": after})["user"]
        if user is None:
            raise RuntimeError(f"GitHub user '{USERNAME}' was not found.")

        created_at = user["createdAt"]
        repositories = user["repositories"]
        repo_count = repositories["totalCount"]

        for repo in repositories["nodes"]:
            for edge in repo["languages"]["edges"]:
                name = edge["node"]["name"]
                if name in EXCLUDED_LANGS:
                    continue

                lang_totals[name] = lang_totals.get(name, 0) + edge["size"]

        page_info = repositories["pageInfo"]
        if not page_info["hasNextPage"]:
            break

        after = page_info["endCursor"]
        if not after:
            raise RuntimeError(
                "GitHub indicated another repository page but returned no cursor."
            )

    # Filter first, aggregate second, and only then choose the top languages.
    top_raw = sorted(
        lang_totals.items(),
        key=lambda item: item[1],
        reverse=True,
    )[:LANGUAGE_LIMIT]

    total_bytes = sum(size for _, size in top_raw)

    if total_bytes:
        top_langs = [
            {"name": name, "pct": round(size * 100.0 / total_bytes, 1)}
            for name, size in top_raw
        ]

        # Correct rounding drift so the percentages add up to exactly 100.0.
        rounding_diff = round(
            100.0 - sum(lang["pct"] for lang in top_langs), 1
        )
        top_langs[0]["pct"] = round(
            top_langs[0]["pct"] + rounding_diff, 1
        )
    else:
        top_langs = []

    return {
        "createdAt": created_at,
        "repoCount": repo_count,
        "topLangs": top_langs,
    }


def total_commits(created_at_str):
    """Count public and private contribution commits, grouped by calendar year."""
    gql = """
    query($login: String!, $from: DateTime!, $to: DateTime!) {
      user(login: $login) {
        contributionsCollection(from: $from, to: $to) {
          totalCommitContributions
          restrictedContributionsCount
        }
      }
    }
    """

    start = datetime.datetime.strptime(
        created_at_str, "%Y-%m-%dT%H:%M:%SZ"
    )
    now = datetime.datetime.now(
        datetime.timezone.utc
    ).replace(tzinfo=None)

    total = 0

    for year in range(start.year, now.year + 1):
        year_start = datetime.datetime(year, 1, 1)
        year_end = datetime.datetime(year, 12, 31, 23, 59, 59)

        date_from = max(start, year_start).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        date_to = min(now, year_end).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )

        contributions = query(
            gql,
            {
                "login": USERNAME,
                "from": date_from,
                "to": date_to,
            },
        )["user"]["contributionsCollection"]

        total += (
            contributions["totalCommitContributions"]
            + contributions["restrictedContributionsCount"]
        )

    return total


def account_years(created):
    """Format the age of the GitHub account in years and months."""
    start = datetime.datetime.strptime(
        created, "%Y-%m-%dT%H:%M:%SZ"
    )
    now = datetime.datetime.now(
        datetime.timezone.utc
    ).replace(tzinfo=None)

    delta = relativedelta(now, start)

    if delta.years > 0 and delta.months > 0 and delta.years < 2:
        return f"{delta.years}y {delta.months}m"

    if delta.years > 0:
        return f"{delta.years}y"

    return f"{max(delta.months, 1)}m"


def build_lang_svg(top_langs, colors):
    """Build the language distribution bar and its 2x2 legend.

    top_langs must already be filtered and ranked by fetch_profile_base().
    This function only renders the supplied data; it does not select languages.
    """
    if top_langs and not colors:
        raise ValueError(
            "At least one language color is required to render the bar."
        )

    bar_x = 28.0
    bar_w = 286.0
    rects = []
    cur_x = bar_x

    for index, lang in enumerate(top_langs):
        if index == len(top_langs) - 1:
            # Use the remaining width on the final segment to avoid rounding gaps.
            segment_width = (bar_x + bar_w) - cur_x
        else:
            segment_width = bar_w * (
                float(lang["pct"]) / 100.0
            )

        color = colors[index % len(colors)]

        rects.append(
            f'<rect x="{cur_x:.2f}" y="346" '
            f'width="{max(segment_width, 0.0):.2f}" height="7" '
            f'fill="{color}"/>'
        )

        cur_x += segment_width

    # The card has room for four legend entries in a 2x2 grid.
    positions = [
        (28, 376),
        (176, 376),
        (28, 398),
        (176, 398),
    ]

    legend = []

    for index, lang in enumerate(top_langs[:4]):
        legend_x, legend_y = positions[index]
        color = colors[index % len(colors)]
        safe_name = escape(str(lang["name"]))

        legend.append(
            f'<circle cx="{legend_x + 4}" cy="{legend_y - 4}" '
            f'r="3.5" fill="{color}"/>'
            f'<text x="{legend_x + 14}" y="{legend_y}">'
            f'<tspan class="lang_lbl">{safe_name}</tspan>'
            f'<tspan class="lang_pct"> {float(lang["pct"]):.1f}%</tspan>'
            f'</text>'
        )

    return "\n      ".join(rects), "\n    ".join(legend)


def render(template, mapping):
    """Replace {{placeholder}} tokens in the SVG template."""
    return re.sub(
        r"\{\{(\w+)\}\}",
        lambda match: str(mapping[match.group(1)]),
        template,
    )


def main():
    base = fetch_profile_base()

    if not base["createdAt"]:
        raise RuntimeError(
            f"Could not retrieve creation date for GitHub user '{USERNAME}'."
        )

    commits = total_commits(base["createdAt"])
    now_str = datetime.datetime.now(
        datetime.timezone.utc
    ).strftime("%Y-%m-%d")

    common = {
        "commits": f"{commits:,}",
        "repos": str(base["repoCount"]),
        "years": account_years(base["createdAt"]),
        "updated_date": now_str,
    }

    with open("template.svg", encoding="utf-8") as template_file:
        template = template_file.read()

    for filename, palette in PALETTES.items():
        bar_rects, legend = build_lang_svg(
            base["topLangs"],
            palette["lang_colors"],
        )

        mapping = {
            **palette,
            **common,
            "lang_bar_rects": bar_rects,
            "lang_legend": legend,
        }

        with open(filename, "w", encoding="utf-8") as output_file:
            output_file.write(render(template, mapping))

    print(
        "Generated:",
        ", ".join(PALETTES),
        "|",
        common,
        "| langs:",
        base["topLangs"],
    )


if __name__ == "__main__":
    main()
