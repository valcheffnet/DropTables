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


LATER = ARTICLE.replace("more often.</li></ul>", "more often.</li>\n<li>Murlocs no longer drop Crawler Legs.</li>\n"
                        "<li>Fixed a camera issue.</li></ul>")


def opened(actions):
    return [a["open"] for a in actions if "open" in a]


def planning():
    articles = [("24315281", ARTICLE)]
    actions = watch_hotfixes.plan(articles, {}, date(2026, 11, 1))
    expect("an issue for each day", opened(actions),
           ["Forever hotfixes: November 25, 2026", "Forever hotfixes: November 23, 2026"])
    body = actions[0]["body"]
    expect("the body links the article", "https://worldofwarcraft.blizzard.com/en-us/news/24315281" in body, True)
    expect("and quotes the drop line only", ("- Defias Pillagers now drop" in body, "Hurricane" in body), (True, False))
    expect("with a note of the lines seen", len(watch_hotfixes.seen_keys(body)), 2)
    expect("a day without drop lines says so", "No line mentions drops or loot" in actions[1]["body"], True)
    expect("days before --since are skipped", opened(watch_hotfixes.plan(articles, {}, date(2026, 11, 24))),
           ["Forever hotfixes: November 25, 2026"])

    def issue(number, body, state="OPEN"):
        return {"number": number, "body": body, "state": state}

    existing = {"Forever hotfixes: November 25, 2026": issue(19, body),
                "Forever hotfixes: November 23, 2026": issue(20, actions[1]["body"])}
    expect("nothing to do while the days are the same", watch_hotfixes.plan(articles, existing, date(2026, 11, 1)), [])

    # Blizzard adds two lines to the 25th, one about drops.
    later = watch_hotfixes.plan([("24315281", LATER)], existing, date(2026, 11, 1))
    expect("one update, for the 25th", [(a.get("issue"), a["reopen"]) for a in later], [(19, False)])
    comment = later[0]["comment"]
    expect("the comment lists only the new lines, drops first",
           (comment.count("\n- "), comment.index("Crawler Legs") < comment.index("camera"), "Hurricane" in comment),
           (2, True, False))
    expect("and the note now holds every line", len(watch_hotfixes.seen_keys(later[0]["body"])), 4)
    expect("the rest of the body stays", later[0]["body"].split("<!--")[0], body.split("<!--")[0])
    existing["Forever hotfixes: November 25, 2026"] = issue(19, body, "CLOSED")
    reopened = watch_hotfixes.plan([("24315281", LATER)], existing, date(2026, 11, 1))
    expect("a closed issue opens again for a new drop line", reopened[0]["reopen"], True)
    camera_only = ARTICLE.replace("more often.</li></ul>", "more often.</li>\n<li>Fixed a camera issue.</li></ul>")
    quiet = watch_hotfixes.plan([("24315281", camera_only)], existing, date(2026, 11, 1))
    expect("but stays closed for other lines", (quiet[0]["reopen"], "None of them mentions" in quiet[0]["comment"]),
           (False, True))
    # An issue from before the note only gets the note.
    old = watch_hotfixes.plan(articles, {"Forever hotfixes: November 25, 2026": issue(19, "old body"),
                                         "Forever hotfixes: November 23, 2026": issue(20, actions[1]["body"])},
                              date(2026, 11, 1))
    expect("an issue without the note gets it, without a comment",
           [(a["issue"], a["comment"], a["body"].startswith("old body")) for a in old], [(19, None, True)])


def running():
    calls = []
    first = watch_hotfixes.plan([("24315281", ARTICLE)], {}, date(2026, 11, 1))

    class Result:
        def __init__(self, stdout=""):
            self.stdout = stdout

    def run(args, **_):
        calls.append(args)
        if args[1:3] == ["issue", "list"]:
            return Result(json.dumps([{"number": 20, "title": "Forever hotfixes: November 23, 2026",
                                       "body": first[1]["body"], "state": "OPEN"},
                                      {"number": 19, "title": "Forever hotfixes: November 25, 2026",
                                       "body": first[0]["body"], "state": "CLOSED"}]))
        return Result()

    def fetch(url):
        return FEED if url == watch_hotfixes.FEED else LATER

    import os
    os.environ["GITHUB_REPOSITORY"] = "owner/repo"
    watch_hotfixes.main(["--since", "2026-11-20"], fetch=fetch, run=run)
    expect("the grown day gets its body, a comment and a reopen",
           [c[1:4] for c in calls if c[1] == "issue" and c[2] != "list"],
           [["issue", "edit", "19"], ["issue", "comment", "19"], ["issue", "reopen", "19"]])
    calls.clear()
    watch_hotfixes.main(["--since", "2026-11-20"], fetch=lambda url: FEED if url == watch_hotfixes.FEED else
                        ARTICLE.replace("November 23", "November 24"), run=run)
    created = [c for c in calls if c[1:3] == ["issue", "create"]]
    expect("a new day opens an issue with the hotfix label",
           [(c[c.index("--title") + 1], c[c.index("--label") + 1]) for c in created],
           [("Forever hotfixes: November 24, 2026", "hotfix")])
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
