"""Post this week's events to the UUEstrie Facebook Page.

    python3 facebook.py --dry-run            show what would be posted (no Facebook access needed)
    python3 facebook.py --dry-run 2026-12-13 show the post for the event on that date
    python3 facebook.py                      post (needs FB_PAGE_ID and FB_PAGE_TOKEN)

Runs from the GitHub deploy workflow after every deploy (each push, and every
Monday morning). It posts each event starting within the next DAYS_AHEAD days
that isn't on the Page yet. "Already posted" is recognised by the event's web
address, which ends every post, so a re-run or a later edit never posts twice.

Standard library only, like build.py.
"""
import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

import build

DAYS_AHEAD = 7
GRAPH = "https://graph.facebook.com"
DIVIDER = "~~~~~~~~~~~"
DEFAULT_LOCATION = "UUEstrie, 201 Main Street, North Hatley"


def plain(md):
    """Markdown paragraphs -> plain-text lines for a Facebook post."""
    md = re.sub(r"^:::\w*\s*$", "", md, flags=re.M)            # :::fr / ::: markers
    md = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1 (\2)", md)
    md = re.sub(r"\*\*(.+?)\*\*", r"\1", md)
    md = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"\1", md)
    md = re.sub(r"^#+\s*", "", md, flags=re.M)
    lines = [l.strip() for l in md.splitlines()]
    return "\n".join(l for l in lines if l)


def split_body(path):
    """English and French parts of an event file (split on the lone --- line)."""
    _, body = build.read_front_matter(path)
    parts = re.split(r"^---\s*$", body, maxsplit=1, flags=re.M)
    return plain(parts[0]), plain(parts[1]) if len(parts) > 1 else ""


def message(e):
    path = build.CONTENT / "events" / e["file"]
    meta, _ = build.read_front_matter(path)
    en, fr = split_body(path)
    s = e["start"]
    day = build.EN_DAYS[s.weekday()].upper()
    lines = [f"THIS {day} - {build.EN_MONTHS[s.month - 1][:3].upper()} {s.day}", e["title"]]
    details = meta.get("facebook_details", "yes").lower() not in ("no", "false", "0")
    where = e["location"] or DEFAULT_LOCATION
    if details:
        lines.append(f"{build.date_en(s)} at {build.time_en(s)} · {where}")
    lines.append(en)
    if fr:
        lines += [DIVIDER, e["title_fr"] or e["title"]]
        if details:
            lines.append(f"{build.date_fr(s).capitalize()} à {build.time_fr(s)} · {where}")
        lines.append(fr)
    lines += ["", build.SITE["base_url"].rstrip("/") + e["url"]]
    return "\n".join(lines)


def due(events, now, only_date=None):
    if only_date:
        return [e for e in events if e["start"].date() == only_date]
    horizon = now + dt.timedelta(days=DAYS_AHEAD)
    return [e for e in events if now < e["start"] <= horizon and not e["cancelled"]]


def graph(method, path, params):
    data = urllib.parse.urlencode(params).encode()
    url = f"{GRAPH}/{path}"
    if method == "GET":
        url, data = url + "?" + data.decode(), None
    req = urllib.request.Request(url, data=data, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as err:
        detail = err.read().decode(errors="replace")
        raise SystemExit(f"Facebook error {err.code} on {path}: {detail}")


def main(argv):
    dry = "--dry-run" in argv
    dates = [a for a in argv if re.fullmatch(r"\d{4}-\d{2}-\d{2}", a)]
    only = dt.date.fromisoformat(dates[0]) if dates else None
    events = build.load_events()
    if build.ERRORS:
        raise SystemExit("PROBLEMS:\n" + "\n".join(build.ERRORS))
    todo = due(events, build.NOW, only)
    if not todo:
        print("Facebook: nothing to post.")
        return

    if dry:
        for e in todo:
            img = build.SITE["base_url"] + e["image"] if e["image"] else "(no image)"
            print(f"===== {e['file']}  image: {img}\n{message(e)}\n")
        return

    page, token = os.environ.get("FB_PAGE_ID"), os.environ.get("FB_PAGE_TOKEN")
    if not page or not token:
        print("Facebook: FB_PAGE_ID / FB_PAGE_TOKEN not set, skipping.")
        return

    recent = graph("GET", f"{page}/posts", {"fields": "message", "limit": 50, "access_token": token})
    posted = " ".join(p.get("message", "") for p in recent.get("data", []))
    for e in todo:
        link = build.SITE["base_url"].rstrip("/") + e["url"]
        if link in posted:
            print(f"Facebook: already posted {e['file']}")
            continue
        msg = message(e)
        if e["image"]:
            res = graph("POST", f"{page}/photos",
                        {"url": build.SITE["base_url"] + e["image"], "message": msg, "access_token": token})
        else:
            res = graph("POST", f"{page}/feed", {"message": msg, "access_token": token})
        print(f"Facebook: posted {e['file']} -> {res.get('post_id') or res.get('id')}")


if __name__ == "__main__":
    main(sys.argv[1:])
