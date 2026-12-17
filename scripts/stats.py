#!/usr/bin/env python3
"""Draws the header card of the profile README: who I am on the right, and on
the left a small neural network with one node per month of my GitHub activity.

The numbers come from GitHub's contribution calendar (the green graph on the
profile), fetched through the GraphQL API, so the card agrees with it.
.github/workflows/profile.yml runs this every 3 hours and publishes dist/ to
the `output` branch. To try it locally:

    GITHUB_TOKEN=$(gh auth token) python3 scripts/stats.py

The card is written twice, hero-dark.svg and hero-light.svg, in GitHub's own
colors (Primer tokens).
"""

import datetime as dt
import json
import os
import random
import urllib.request
from collections import defaultdict
from pathlib import Path
from xml.sax.saxutils import escape

LOGIN = os.environ.get("PROFILE_LOGIN", "shiv4006")
OUT = Path(os.environ.get("OUT_DIR", "dist"))
W = 840

THEMES = {
    "dark": {
        "bg": "#0d1117", "border": "#3d444d", "fg": "#f0f6fc", "muted": "#9198a1",
        "key": "#79c0ff", "live": "#56d364", "dots": "#3d444d", "accent": "#2ea043",
        "levels": ["#151b23", "#033a16", "#196c2e", "#2ea043", "#56d364"],
    },
    "light": {
        "bg": "#ffffff", "border": "#d1d9e0", "fg": "#1f2328", "muted": "#59636e",
        "key": "#0550ae", "live": "#1a7f37", "dots": "#c8d1da", "accent": "#2da44e",
        "levels": ["#eff2f5", "#aceebb", "#4ac26b", "#2da44e", "#116329"],
    },
}

# ------------------------------------------------------------------ words (edit these)

HERO = [
    ("Role", "SDE"),
    ("Company", "CypherSOL Fintech"),
    ("Building", "LLM apps · RAG · voice AI"),
    ("Learning", "AI agents · fine-tuning · evals"),
    ("AI tools", "Claude · ChatGPT · Codex · Hugging Face"),
]

CSS = (
    "text{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','Noto Sans',Helvetica,Arial,sans-serif}"
    ".mono{font-family:ui-monospace,SFMono-Regular,'SF Mono',Menlo,Consolas,'Liberation Mono',monospace;white-space:pre}"
    ".rise{animation:rise .6s ease-out backwards}"
    ".pulse{animation:pulse 2s ease-in-out infinite}"
    "@keyframes rise{from{opacity:0;transform:translateY(4px)}}"
    "@keyframes pulse{50%{opacity:.35}}"
    "@media (prefers-reduced-motion:reduce){.rise,.pulse{animation:none}}"
)


# ------------------------------------------------------------------ data

def graphql(query, **variables):
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query, "variables": variables}).encode(),
        headers={"Authorization": f"bearer {os.environ['GITHUB_TOKEN']}",
                 "Content-Type": "application/json", "User-Agent": f"{LOGIN}-profile"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        body = json.load(resp)
    if body.get("errors"):
        raise RuntimeError(body["errors"])
    return body["data"]["user"]


def fetch():
    user = graphql("""query($login: String!) { user(login: $login) {
        contributionsCollection {
          contributionYears
          contributionCalendar { totalContributions weeks { contributionDays { date } } }
        } } }""", login=LOGIN)
    year = user["contributionsCollection"]
    calendar = year["contributionCalendar"]

    # every day since the account was created, one calendar year at a time
    daily = {}
    for y in year["contributionYears"]:
        past = graphql("""query($login: String!, $from: DateTime!, $to: DateTime!) { user(login: $login) {
            contributionsCollection(from: $from, to: $to) {
              contributionCalendar { weeks { contributionDays { date contributionCount } } } } } }""",
                       login=LOGIN, **{"from": f"{y}-01-01T00:00:00Z", "to": f"{y}-12-31T23:59:59Z"})
        for w in past["contributionsCollection"]["contributionCalendar"]["weeks"]:
            for d in w["contributionDays"]:
                if d["date"].startswith(str(y)):
                    daily[dt.date.fromisoformat(d["date"])] = d["contributionCount"]

    return {
        "today": dt.date.fromisoformat(calendar["weeks"][-1]["contributionDays"][-1]["date"]),
        "year_total": calendar["totalContributions"],
        "daily": daily,
    }


def summarize(data):
    daily, today = data["daily"], data["today"]
    start = min(daily)
    span = [start + dt.timedelta(days=i) for i in range((today - start).days + 1)]

    runs, run_start = [], None
    for d in span:
        if daily.get(d, 0) and run_start is None:
            run_start = d
        if not daily.get(d, 0) and run_start is not None:
            runs.append((run_start, d - dt.timedelta(days=1)))
            run_start = None
    if run_start is not None:
        runs.append((run_start, today))
    length = lambda r: (r[1] - r[0]).days + 1 if r else 0
    # like GitHub's streaks: a day without contributions *yet* doesn't break it
    current = next((r for r in runs if r[1] >= today - dt.timedelta(days=1)), None)

    # the last 12 months, oldest first; this month counts so far
    months = []
    y, m = today.year, today.month
    for _ in range(12):
        months.append((y, m))
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    months.reverse()
    per_month = defaultdict(int)
    for d, c in daily.items():
        per_month[(d.year, d.month)] += c

    return {
        "year_total": data["year_total"],
        "current": length(current),
        "longest": max((length(r) for r in runs), default=0),
        "months": [per_month[ym] for ym in months],
    }


def month_levels(counts):
    """GitHub-style levels: 0 for an empty month, then 1-4 by quartile among the busy months."""
    busy = sorted(c for c in counts if c)
    return [1 + min(3, 4 * busy.index(c) // len(busy)) if c else 0 for c in counts]


# ------------------------------------------------------------------ drawing

def days(n):
    return f"{n} day" if n == 1 else f"{n} days"


class Svg:
    def __init__(self, t, height):
        self.t, self.h, self.parts = t, height, []

    def add(self, markup):
        self.parts.append(markup)

    def text(self, x, y, content, size=12, color="muted", weight=400, anchor="start", cls="", attrs=""):
        """content: a string, or (text, color key, size, weight) runs."""
        if isinstance(content, str):
            content = [(content, color, size, weight)]
        spans = "".join(f'<tspan fill="{self.t[c]}" font-size="{s}" font-weight="{wt}">{escape(tx)}</tspan>'
                        for tx, c, s, wt in content)
        cls = f' class="{cls}"' if cls else ""
        anchor = f' text-anchor="{anchor}"' if anchor != "start" else ""
        self.add(f'<text x="{x:.1f}" y="{y:.1f}"{anchor}{cls}{attrs}>{spans}</text>')

    def render(self, label):
        t = self.t
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{self.h}" viewBox="0 0 {W} {self.h}" '
                f'role="img" aria-label="{escape(label)}"><style>{CSS}</style>'
                f'<rect x=".5" y=".5" width="{W - 1}" height="{self.h - 1}" rx="12" fill="{t["bg"]}" stroke="{t["border"]}"/>'
                f'{"".join(self.parts)}</svg>')


def hero(s, t):
    g = Svg(t, 294)
    # left: a small neural network, one node per month from top-left (a year ago) to
    # bottom-right (this month), brighter for busier months, with signals running through it
    layers, xs = [2, 4, 4, 2], [70, 132, 194, 256]
    nodes = [[(x, 148 + (j - (n - 1) / 2) * 40) for j in range(n)] for x, n in zip(xs, layers)]
    for a, b in zip(nodes, nodes[1:]):
        for x1, y1 in a:
            for x2, y2 in b:
                g.add(f'<path d="M{x1} {y1:.1f}L{x2} {y2:.1f}" stroke="{t["border"]}" stroke-opacity=".7"/>')
    rnd = random.Random(LOGIN)
    for i in range(10):
        path = "M" + "L".join(f"{x} {y:.1f}" for x, y in (rnd.choice(layer) for layer in nodes))
        timing = f'dur="2.4s" begin="{i * 0.48:.2f}s" repeatCount="indefinite"'
        g.add(f'<circle r="3" fill="{t["live"]}" opacity="0"><animateMotion path="{path}" {timing}/>'
              f'<animate attributeName="opacity" values="0;1;1;0" keyTimes="0;.15;.85;1" {timing}/></circle>')
    points = [p for layer in nodes for p in layer]
    for (x, y), level in zip(points, month_levels(s["months"])):
        g.add(f'<circle cx="{x}" cy="{y:.1f}" r="10" fill="{t["levels"][level]}" stroke="{t["accent"]}" '
              f'stroke-width="1.5"/>')
    x, y = points[-1]
    g.add(f'<circle class="pulse" cx="{x}" cy="{y:.1f}" r="15" fill="none" stroke="{t["live"]}" stroke-width="1.5"/>')
    g.text(163, 266, "// 12 months · brighter = busier", 11, cls="mono", anchor="middle")

    # right: a neofetch-style readout, the GitHub half live
    width = 56

    def row(key, value, live=False):
        dots = "." * max(2, width - len(key) - len(value) - 2)
        return [(key, "key", 14, 400), (f" {dots} ", "dots", 14, 400),
                (value, "live" if live else "fg", 14, 600 if live else 400)]

    cur, best = s["current"], s["longest"]
    streak = f"{days(cur)} · longest yet" if cur and cur == best else f"{days(cur)} now · {days(best)} best"
    rows = [
        [("shivam", "live", 14, 700), ("@", "muted", 14, 400), ("github", "live", 14, 700)],
        [("─" * width, "dots", 14, 400)],
        *[row(k, v) for k, v in HERO],
        None,
        [("— GitHub ", "muted", 14, 600), ("─" * (width - 9), "dots", 14, 400)],
        row("Contributions", f"{s['year_total']:,} in the last year", True),
        row("Streak", streak, True),
    ]
    for i, runs in enumerate(rows):
        if runs:
            g.text(312, 46 + i * 22, runs, cls="mono rise", attrs=f' style="animation-delay:{i * 0.05:.2f}s"')
    return g.render(f"Shivam Kumar, SDE at CypherSOL Fintech, building LLM apps, RAG and voice AI, always learning new AI tools. "
                    f"{s['year_total']:,} contributions in the last year; current streak {days(s['current'])}.")


def main():
    s = summarize(fetch())
    OUT.mkdir(parents=True, exist_ok=True)
    for theme, t in THEMES.items():
        (OUT / f"hero-{theme}.svg").write_text(hero(s, t))
    print(f"{s['year_total']} contributions in the last year, streak {s['current']} now, "
          f"{s['longest']} best, months {s['months']}")


if __name__ == "__main__":
    main()
