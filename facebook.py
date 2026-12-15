"""Post this week's events to the UUEstrie Facebook Page and Instagram account.

    python3 facebook.py --dry-run            show what would be posted (no Facebook access needed)
    python3 facebook.py --dry-run 2026-12-13 show the post for the event on that date
    python3 facebook.py                      post (needs FB_PAGE_ID and FB_PAGE_TOKEN)
    python3 facebook.py --check              test the Page/Instagram connection, post nothing

Runs from the GitHub deploy workflow after every deploy (each push, and every
Monday morning). It posts each event starting within the next DAYS_AHEAD days
that isn't on the Page yet. "Already posted" is recognised by the event's web
address, which ends every post, so a re-run or a later edit never posts twice.

Instagram: if an Instagram professional account is linked to the Page and the
token has instagram_basic + instagram_content_publish, the same post (photo +
caption) goes there too. Events without an image are skipped on Instagram,
and captions over Instagram's 2,200-character limit keep only the first
paragraph in each language.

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
IG_MAX = 2200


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


def message(e, short=False):
    path = build.CONTENT / "events" / e["file"]
    meta, _ = build.read_front_matter(path)
    en, fr = split_body(path)
    if short:
        en, fr = en.split("\n")[0], fr.split("\n")[0]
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


def caption(e):
    """Instagram caption: the full message if it fits, else the short version."""
    msg = message(e)
    return msg if len(msg) <= IG_MAX else message(e, short=True)[:IG_MAX]


def wants(e, network):
    """False if the event's front matter says e.g. `facebook: no` (already posted by hand)."""
    meta, _ = build.read_front_matter(build.CONTENT / "events" / e["file"])
    return meta.get(network, "yes").lower() not in ("no", "false", "0")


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


def check(page, token):
    """Report what the token can see and do. Never posts."""
    try:
        dbg = graph("GET", "debug_token", {"input_token": token, "access_token": token}).get("data", {})
    except SystemExit as err:
        print(f"Token: FAILED to inspect, {err}")
        dbg = {}
    scopes = set(dbg.get("scopes", []))
    expires = dbg.get("expires_at", 0)
    print(f"Token type: {dbg.get('type')} (should be PAGE); valid: {dbg.get('is_valid')}; "
          f"expires: {'never' if not expires else dt.datetime.fromtimestamp(expires, dt.timezone.utc)}")
    if dbg.get("profile_id"):
        same = dbg["profile_id"] == page
        print(f"Token belongs to Page id ending ...{dbg['profile_id'][-4:]}; "
              f"FB_PAGE_ID ends ...{page[-4:]} -> {'match' if same else 'MISMATCH'}")
    print(f"Permissions granted: {', '.join(sorted(scopes)) or '(none listed)'}")
    for need in ("pages_show_list", "pages_manage_posts", "pages_read_engagement",
                 "instagram_basic", "instagram_content_publish"):
        print(f"  {need}: {'yes' if need in scopes else 'MISSING'}")
    try:
        p = graph("GET", page, {"fields": "name,instagram_business_account{username}", "access_token": token})
        print(f"Facebook Page: OK, '{p.get('name')}'")
    except SystemExit as err:
        print(f"Facebook Page: FAILED, {err}")
        return False
    ig = p.get("instagram_business_account")
    if ig:
        print(f"Instagram: linked, @{ig.get('username', '?')}")
        try:
            graph("GET", f"{ig['id']}/media", {"fields": "id", "limit": 1, "access_token": token})
            print("Instagram: can read posts, OK")
        except SystemExit as err:
            print(f"Instagram: FAILED reading posts, {err}")
    else:
        print("Instagram: NOT linked to this Page (or token lacks instagram_basic). Instagram posts will be skipped.")
    return True


def main(argv):
    if "--check" in argv:
        page, token = os.environ.get("FB_PAGE_ID"), os.environ.get("FB_PAGE_TOKEN")
        if not page or not token:
            raise SystemExit("FB_PAGE_ID / FB_PAGE_TOKEN not set.")
        raise SystemExit(0 if check(page, token) else 1)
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
            if e["image"] and len(message(e)) > IG_MAX:
                print(f"----- Instagram caption (shortened, {IG_MAX} max):\n{caption(e)}\n")
            elif not e["image"]:
                print("----- Instagram: skipped (no image)\n")
        return

    page, token = os.environ.get("FB_PAGE_ID"), os.environ.get("FB_PAGE_TOKEN")
    if not page or not token:
        print("Facebook: FB_PAGE_ID / FB_PAGE_TOKEN not set, skipping.")
        return

    recent = graph("GET", f"{page}/posts", {"fields": "message", "limit": 50, "access_token": token})
    posted = " ".join(p.get("message", "") for p in recent.get("data", []))
    for e in todo:
        link = build.SITE["base_url"].rstrip("/") + e["url"]
        if link in posted or not wants(e, "facebook"):
            print(f"Facebook: already posted {e['file']}")
            continue
        msg = message(e)
        if e["image"]:
            res = graph("POST", f"{page}/photos",
                        {"url": build.SITE["base_url"] + e["image"], "message": msg, "access_token": token})
        else:
            res = graph("POST", f"{page}/feed", {"message": msg, "access_token": token})
        print(f"Facebook: posted {e['file']} -> {res.get('post_id') or res.get('id')}")

    post_instagram(page, token, todo)


def wait_until_ready(container, token, tries=24, pause=5):
    """Instagram processes the photo before it can be published; wait up to ~2 minutes."""
    import time
    for _ in range(tries):
        st = graph("GET", container, {"fields": "status_code", "access_token": token}).get("status_code")
        if st == "FINISHED":
            return
        if st in ("ERROR", "EXPIRED"):
            raise SystemExit(f"Instagram could not process the image (status {st}).")
        time.sleep(pause)
    raise SystemExit("Instagram was still processing the image after 2 minutes.")


def post_instagram(page, token, todo):
    ig = graph("GET", page, {"fields": "instagram_business_account", "access_token": token})
    ig_id = (ig.get("instagram_business_account") or {}).get("id")
    if not ig_id:
        print("Instagram: no account linked to the Page, skipping.")
        return
    recent = graph("GET", f"{ig_id}/media", {"fields": "caption", "limit": 50, "access_token": token})
    posted = " ".join(m.get("caption", "") for m in recent.get("data", []))
    for e in todo:
        link = build.SITE["base_url"].rstrip("/") + e["url"]
        if link in posted or not wants(e, "instagram"):
            print(f"Instagram: already posted {e['file']}")
            continue
        if not e["image"]:
            print(f"Instagram: {e['file']} has no image, skipping.")
            continue
        box = graph("POST", f"{ig_id}/media", {"image_url": build.SITE["base_url"] + e["image"],
                                                "caption": caption(e), "access_token": token})
        wait_until_ready(box["id"], token)
        res = graph("POST", f"{ig_id}/media_publish", {"creation_id": box["id"], "access_token": token})
        print(f"Instagram: posted {e['file']} -> {res.get('id')}")


if __name__ == "__main__":
    main(sys.argv[1:])
