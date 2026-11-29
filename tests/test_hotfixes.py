"""The hotfix watcher (tools/watch_hotfixes.py): finding the articles in the feed, splitting them into days and
opening one issue per new day, against a stand-in for the feed, the article and gh.

Requires: pip install lupa
Run: python tests/test_hotfixes.py
"""
import json
import pathlib
import sys
from datetime import date

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "tools"))
from wowsim import expect, report  # noqa: E402
import watch_hotfixes  # noqa: E402

FEED = ('{"title":"WoW: Forever Hotfixes - November 25, 2026","internalTitle":"WoW: Forever Hotfixes - November 25, '
        '2026:24315281"} {\\"internalTitle\\":\\"WoW: Forever Hotfixes - November 25, 2026:24315281\\"}'
        ' {"internalTitle":"Patch Notes - Season 2:24300000"}')

ARTICLE = """<html><head><title>WoW: Forever Hotfixes</title></head><body><nav>November 30, 2026</nav>
<article><h1>WoW: Forever Hotfixes - November 25, 2026</h1>
<h2><strong>Hotfixes</strong></h2><hr />
<p><strong><span style="color: #daa520;">November 25, 2026</span></strong></p>
<ul><li>Hurricane now correctly lands its final hit.</li>
<li>Defias Pillagers now drop Red Linen Bandanas more often.</li></ul>
<p><strong><span style="color: #daa520;">November 23, 2026</span></strong></p>
<ul><li>Fixed a typo in &quot;The Sisterhood of Elune&quot;.</li></ul>
</article><h2>Follow Warcraft</h2></body></html>"""


def parsing():
    expect("the feed gives each hotfix article once", watch_hotfixes.article_ids(FEED), ["24315281"])
    days = watch_hotfixes.sections(ARTICLE)
    expect("one section per dated heading, inside the article only", [(d, len(lines)) for d, lines in days],
           [("November 25, 2026", 2), ("November 23, 2026", 1)])
    expect("entities are decoded", days[1][1], ['Fixed a typo in "The Sisterhood of Elune".'])


def planning():
    articles = [("24315281", ARTICLE)]
    issues = watch_hotfixes.plan(articles, [], date(2026, 11, 1))
    expect("an issue for each day", [title for title, _ in issues],
           ["Forever hotfixes: November 25, 2026", "Forever hotfixes: November 23, 2026"])
    body = issues[0][1]
    expect("the body links the article", "https://worldofwarcraft.blizzard.com/en-us/news/24315281" in body, True)
    expect("and quotes the drop line only", ("- Defias Pillagers now drop" in body, "Hurricane" in body), (True, False))
    expect("a day without drop lines says so", "No line mentions drops or loot" in issues[1][1], True)
    expect("days with an issue are skipped",
           [t for t, _ in watch_hotfixes.plan(articles, ["Forever hotfixes: November 25, 2026"], date(2026, 11, 1))],
           ["Forever hotfixes: November 23, 2026"])
    expect("days before --since are skipped",
           [t for t, _ in watch_hotfixes.plan(articles, [], date(2026, 11, 24))],
           ["Forever hotfixes: November 25, 2026"])


def running():
    calls = []

    class Result:
        def __init__(self, stdout=""):
            self.stdout = stdout

    def run(args, **_):
        calls.append(args)
        if args[1:3] == ["issue", "list"]:
            return Result(json.dumps([{"title": "Forever hotfixes: November 23, 2026"}]))
        return Result()

    def fetch(url):
        return FEED if url == watch_hotfixes.FEED else ARTICLE

    import os
    os.environ["GITHUB_REPOSITORY"] = "owner/repo"
    watch_hotfixes.main(["--since", "2026-11-20"], fetch=fetch, run=run)
    created = [c for c in calls if c[1:3] == ["issue", "create"]]
    expect("one issue opened, for the day without one", len(created), 1)
    expect("with the title and the hotfix label",
           (created[0][created[0].index("--title") + 1], created[0][created[0].index("--label") + 1]),
           ("Forever hotfixes: November 25, 2026", "hotfix"))
    try:
        watch_hotfixes.main(["--since", "2026-11-20"], fetch=lambda url: "<html></html>", run=run)
        stopped = False
    except SystemExit:
        stopped = True
    expect("a feed without hotfix articles fails the run", stopped, True)


def main():
    parsing()
    planning()
    running()
    report("hotfix watcher")


if __name__ == "__main__":
    main()
