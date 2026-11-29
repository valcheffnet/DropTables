"""Opens an issue for each new day of WoW Forever hotfixes, so a drop change can get a loot reset.

Blizzard posts the hotfixes as news articles titled "WoW: Forever Hotfixes - <date>", and an article can grow a
section for each later day. The script reads the World of Warcraft news feed, takes every such article, splits it
into its dated sections and opens one issue per day that has none yet (label hotfix, open or closed). The issue links
the article and quotes the lines that mention drops or loot, but it's someone reading the article who decides whether
data/loot-resets.json needs an entry. A hidden note in the issue keeps the lines already seen, so lines Blizzard adds
to the day later come in as a comment, and a closed issue opens again when one of them mentions drops or loot.

    python tools/watch_hotfixes.py --since 2026-11-25 [--dry-run]

Needs GH_TOKEN and GITHUB_REPOSITORY. A dry run prints what it would do and changes nothing.
"""
import argparse
import hashlib
import html
import json
import os
import re
import subprocess
import sys
import urllib.request
from datetime import datetime

FEED = "https://news.blizzard.com/en-us/feed/world-of-warcraft"
ARTICLE = "https://worldofwarcraft.blizzard.com/en-us/news/{}"
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/124.0.0.0 Safari/537.36")
LABEL = "hotfix"
MONTHS = ("January|February|March|April|May|June|July|August|September|October|November|December")
DATE = re.compile(r"\b(?:%s) \d{1,2}, \d{4}\b" % MONTHS)
SEEN = re.compile(r"<!-- seen: ([0-9a-f,]*) -->")
LOOT_WORDS = re.compile(r"\b(drops?|dropped|dropping|loot|looted|lootable)\b", re.I)


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "en-US"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read().decode("utf-8", errors="replace")


def article_ids(feed):
    """The ids of the Forever hotfix articles in the feed, oldest first."""
    found = re.findall(r"Forever Hotfixes[^\"\\]*?:(\d{6,})", feed)
    return sorted(set(found), key=int)


def page_text(page):
    """The article body as lines of plain text, with each dated heading on a line of its own. Only what's inside
    <article> counts, so the page's footer doesn't end up in the last day."""
    match = re.search(r"<article\b.*?</article>", page, flags=re.S | re.I)
    body = match.group(0) if match else page
    body = re.sub(r"<(script|style)\b.*?</\1>", "", body, flags=re.S | re.I)
    body = re.sub(r"<(br|/p|/li|/h\d|/div|hr)[^>]*>", "\n", body, flags=re.I)
    body = html.unescape(re.sub(r"<[^>]+>", "", body))
    return [line.strip() for line in body.splitlines() if line.strip()]


def sections(page):
    """The article's days as (date, lines), where a day starts at a line that is only a date."""
    days, current = [], None
    for line in page_text(page):
        if DATE.fullmatch(line):
            current = (line, [])
            days.append(current)
        elif current:
            current[1].append(line)
    return days


def parse_date(text):
    return datetime.strptime(text, "%B %d, %Y").date()


def title_for(date):
    return "Forever hotfixes: %s" % date


def line_key(line):
    return hashlib.sha1(line.encode("utf-8")).hexdigest()[:10]


def marker(lines):
    """A hidden note of the lines already seen, kept at the end of the issue body."""
    return "<!-- seen: %s -->" % ",".join(sorted({line_key(line) for line in lines}))


def seen_keys(body):
    """The keys in the body's note, or None for an issue opened before the note existed."""
    match = SEEN.search(body or "")
    return set(filter(None, match.group(1).split(","))) if match else None


def loot_lines(lines):
    return [line for line in lines if LOOT_WORDS.search(line)]


def body_for(article_id, date, lines):
    url = ARTICLE.format(article_id)
    loot = loot_lines(lines)
    parts = ["Blizzard posted %d hotfix lines for %s: %s" % (len(lines), date, url), ""]
    if loot:
        parts.append("Lines that mention drops or loot:")
        parts.append("")
        parts.extend("- " + line for line in loot)
    else:
        parts.append("No line mentions drops or loot, but a loot change can hide under other words.")
    parts.append("")
    parts.append("If a mob's drops changed, add it to data/loot-resets.json with the date, then close this issue. "
                 "Lines Blizzard adds to this day later come in as comments.")
    parts.append("")
    parts.append(marker(lines))
    return "\n".join(parts)


def comment_for(article_id, date, new):
    url = ARTICLE.format(article_id)
    loot = loot_lines(new)
    other = [line for line in new if line not in loot]
    parts = ["Blizzard added %d hotfix lines to %s since the last check: %s" % (len(new), date, url), ""]
    if loot:
        parts += ["Lines that mention drops or loot:", ""] + ["- " + line for line in loot] + [""]
    if other:
        parts += ["Other new lines:" if loot else "None of them mentions drops or loot:", ""]
        parts += ["- " + line for line in other]
    return "\n".join(parts).rstrip()


def plan(articles, existing, since):
    """What to do on GitHub, a list of dicts:
    {"open": title, "body": ...} for a day after `since` without an issue,
    {"issue": number, "body": ..., "comment": ... or None, "reopen": bool} for a day whose issue lacks some lines.
    `existing` maps a title to {"number", "body", "state"}. An issue opened before the hidden note existed only gets
    the note, since there's no telling which of its lines were new."""
    actions, opened = [], set()
    for article_id, page in articles:
        for date, lines in sections(page):
            title = title_for(date)
            issue = existing.get(title)
            if not issue:
                if title in opened or parse_date(date) < since:
                    continue
                opened.add(title)
                actions.append({"open": title, "body": body_for(article_id, date, lines)})
                continue
            keys = seen_keys(issue["body"])
            new = [] if keys is None else [line for line in lines if line_key(line) not in keys]
            note = marker(lines)
            if keys is not None and not new:
                continue
            body = SEEN.sub(note, issue["body"]) if keys is not None else issue["body"].rstrip() + "\n\n" + note
            actions.append({
                "issue": issue["number"],
                "body": body,
                "comment": comment_for(article_id, date, new) if new else None,
                "reopen": bool(loot_lines(new)) and issue["state"].upper() == "CLOSED",
            })
    return actions


def gh(*args, run=subprocess.run):
    result = run(["gh", *args], capture_output=True, text=True, check=True)
    return result.stdout


def existing_issues(repo, run=subprocess.run):
    out = gh("issue", "list", "--repo", repo, "--label", LABEL, "--state", "all", "--limit", "500",
             "--json", "number,title,body,state", run=run)
    return {issue["title"]: issue for issue in json.loads(out or "[]")}


def main(argv=None, fetch=fetch, run=subprocess.run):
    parser = argparse.ArgumentParser()
    parser.add_argument("--since", required=True, help="first day to open an issue for, YYYY-MM-DD")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    since = datetime.strptime(args.since, "%Y-%m-%d").date()
    ids = article_ids(fetch(FEED))
    if not ids:
        # A feed without a single hotfix article means its layout changed, which should fail the run loudly.
        sys.exit("no Forever hotfix article in the news feed")
    articles = [(article_id, fetch(ARTICLE.format(article_id))) for article_id in ids]
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    existing = existing_issues(repo, run=run) if repo else {}
    actions = plan(articles, existing, since)
    for action in actions:
        if args.dry_run:
            print(json.dumps(action, indent=2))
            continue
        if "open" in action:
            gh("issue", "create", "--repo", repo, "--title", action["open"], "--body", action["body"],
               "--label", LABEL, run=run)
            print("opened: " + action["open"])
            continue
        number = str(action["issue"])
        gh("issue", "edit", number, "--repo", repo, "--body", action["body"], run=run)
        if action["comment"]:
            gh("issue", "comment", number, "--repo", repo, "--body", action["comment"], run=run)
        if action["reopen"]:
            gh("issue", "reopen", number, "--repo", repo, run=run)
        print("updated #%s%s%s" % (number, ", new lines" if action["comment"] else "",
                                    ", reopened" if action["reopen"] else ""))
    print("%d hotfix articles, %d actions" % (len(ids), len(actions)))


if __name__ == "__main__":
    main()
