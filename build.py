#!/usr/bin/env python3
"""Build the ChanaUnleashed static site from 11 podcast RSS feeds.

Stdlib only. Output: dist/
Config: SITE_URL env var (no trailing slash), e.g.
  SITE_URL=https://chanaunleashed.com python3 build.py
"""
import hashlib
import html
import json
import os
import re
import shutil
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import format_datetime, parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, quote_plus, urljoin, urlparse

SITE_URL = os.environ.get(
    "SITE_URL", "https://chanaunleashed.com"
).rstrip("/")
OUT = Path(__file__).parent / "dist"
LINKTREE = "https://linktr.ee/chanaunleashed"
ICON_URL = os.environ.get("ICON_URL", "https://d3t3ozftmdmh3i.cloudfront.net/staging/podcast_uploaded_nologo/47256364/47256364-1795454586241-b61be1ef892cd.jpg")
FAVICON_SRC = Path(__file__).parent / "favicon.png"  # gold King, 512x512, in repo root
HAS_FAVICON = FAVICON_SRC.exists()
KING_GOLD_SRC = Path(__file__).parent / "king-gold.jpg"  # gold King hero background, repo root
QUEEN_SRC = Path(__file__).parent / "queen.jpg"  # small Queen portrait, repo root
ROYAL_IMGS = ["king-royal.webp", "queen-royal.webp",
              "king-beach.webp", "queen-beach.webp",
              "king-evening.webp", "queen-evening.webp",
              "king-picnic.webp", "queen-picnic.webp",
              "king-queen-bike.webp", "king-queen-car.webp"]  # repo root
ITUNES = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"
DISCLOSURE = (
    "Some links on this site are affiliate links. If you buy through them, "
    "ChanaUnleashed may earn a small commission at no extra cost to you. "
    "We only recommend products our episodes honestly teach about."
)
APPLE_IDS = {
    "fat-loss-healthy-food-and-fasting": "6835947799",
    "bedtime-stories": "6836126546",
    "night-mysteries": "6847715771",
    "mindunleashed": "6847715983",
    "one-minute-wonder": "6847716591",
    "money-in-one-minute": "6847705853",
    "buddhism-for-modern-life": "6847705980",
    "someone-to-talk-to": "6850282015",
    # spot-the-danger, spiritual-signs, daily-guided-meditation:
    # Apple IDs unknown, buttons omitted
}
SPOTIFY_IDS = {
    "fat-loss-healthy-food-and-fasting": "0gpdIvAui3qqjxr01gPNBS",
    "bedtime-stories": "4jfnwTtZHekOXLLHjoIiEr",
    "night-mysteries": "7jfqFFyT4Tch1IVZFFGstK",
    "mindunleashed": "5aVV2eG9YZNkPIK54cXZy7",
    "one-minute-wonder": "6I0yHT0Gcf83jB7POacbxy",
    "money-in-one-minute": "2BnfmwqF1zMUPdQ1R1dHkk",
    "buddhism-for-modern-life": "4SjbqRYfo3BEzN6onZIzcw",
    "someone-to-talk-to": "6vMxa3J76gRIh8bT6atIut",
    "spot-the-danger": "50t9lwiNNPb4Id8yskRqOO",
    "spiritual-signs": "0AMwBvzEw0rtNpCbNsuAjL",
    "daily-guided-meditation": "04Oc8NNUfe3cps23xyi1tH",
}
# YouTube podcast playlists (RSS-imported). Episodes are matched to videos
# by normalised title at build time for the lazy YouTube player. Shows
# without a known playlist ID fall back to the channel button.
YOUTUBE_CHANNEL = "https://www.youtube.com/@ChanaUnleashed"
# Permanent cache of known episode->video matches, repo root. Playlist
# RSS only returns ~15 newest videos, so without this older episodes
# lose their player. Build merges cache + fresh full fetch; the cache
# never loses IDs, and if every fetch fails the cache still gives
# players. GitHub Actions cannot commit the cache back, so the seeded
# file must stay complete and each build also tries a full fetch.
YOUTUBE_CACHE = Path(__file__).parent / "youtube-ids.json"
YOUTUBE_PLAYLISTS = {
    "fat-loss-healthy-food-and-fasting": "PLFfVxeZKe4KM",
    "bedtime-stories": "PLU7dNkqEG-I0",
    "night-mysteries": "PLeJdel7hBTM0",
    "mindunleashed": "PLPMM5CtkHTG4",
    "one-minute-wonder": "PLelp6Pk6Kr74",
    "money-in-one-minute": "PLGNKfMaR0U4w",
    "buddhism-for-modern-life": "PLRHpb510csTE",
    "someone-to-talk-to": "PLT1lgcYVnnug",
    "spot-the-danger": "PLRFSKsINsG7w",
}

# Soft accent colour per show: light shade only, dark eco kept, so visitors
# can tell shows apart at a glance. Key = short class suffix.
SHOW_ACCENTS = {
    "fat-loss-healthy-food-and-fasting": "health",      # light green
    "bedtime-stories": "bedtime",                       # light purple
    "night-mysteries": "night",                         # dark blue
    "mindunleashed": "mind",                            # teal
    "one-minute-wonder": "wonder",                      # orange
    "money-in-one-minute": "money",                     # gold-green
    "buddhism-for-modern-life": "buddhism",             # saffron
    "someone-to-talk-to": "someone",                    # soft pink
    "spot-the-danger": "spot",                          # red-grey
    "spiritual-signs": "spiritual",                     # soft violet
    "daily-guided-meditation": "meditation",            # calm aqua
}


def accent_class(slug):
    key = SHOW_ACCENTS.get(slug)
    return f" show-{key}" if key else ""


SOCIALS = [
    ("YouTube", "https://www.youtube.com/@ChanaUnleashed"),
    ("Instagram", "https://www.instagram.com/chanaunleashed"),
    ("TikTok", "https://www.tiktok.com/@chanaunleashed"),
    ("Pinterest", "https://www.pinterest.com/chanaunleashed"),
    ("Medium", "https://medium.com/@chanaunleashed"),
    ("More from ChanaUnleashed", LINKTREE),
]


def youtube_btn():
    """Big prominent YouTube button: YouTube is the growth platform, so it
    leads every button row; Spotify/Apple stay normal outline buttons."""
    return ('<a class="btn btn-youtube" href="https://www.youtube.com/@ChanaUnleashed" '
            'target="_blank" rel="noopener" aria-label="Watch ChanaUnleashed on YouTube">'
            '&#9654; Watch on YouTube</a>')


def spotify_show_btn(slug):
    spotify_id = SPOTIFY_IDS.get(slug)
    if not spotify_id:
        return ""
    return (f'<a class="btn btn-outline" href="https://open.spotify.com/show/{spotify_id}" '
            'target="_blank" rel="noopener">&#9654; Listen on Spotify</a>')


def google_btn(topic=""):
    """Normal outline button: searching the brand + topic on Google helps
    people find (and signals) ChanaUnleashed. Clearly labelled."""
    query = "ChanaUnleashed" + (f" {topic}" if topic else "")
    return (f'<a class="btn btn-outline btn-google" href="https://www.google.com/search?q={quote_plus(query)}" '
            'target="_blank" rel="noopener" aria-label="Search ChanaUnleashed on Google">'
            '&#128269; Search on Google</a>')


def apple_btn(slug):
    apple_id = APPLE_IDS.get(slug)
    if not apple_id:
        return ""
    return (f'<a class="btn btn-outline" href="https://podcasts.apple.com/us/podcast/id{apple_id}" '
            'target="_blank" rel="noopener">&#9654; Apple Podcasts</a>')



def top_actions(google_topic="", below=""):
    """Top line half-half: Watch on YouTube + Search on Google, each 50%.
    Other buttons (Spotify/Apple/more links) sit compact in the row below."""
    below_row = f'<div class="actions">{below}</div>' if below else ""
    return (f'<div class="actions-top">{youtube_btn()}{google_btn(google_topic)}</div>'
            + below_row)

def youtube_music_btn(ep_title, video_id=""):
    """YouTube Music button: direct video when matched, else a search for
    the episode so the button always lands somewhere useful."""
    if video_id:
        href = f"https://music.youtube.com/watch?v={video_id}"
    else:
        href = ("https://music.youtube.com/search?q="
                + quote_plus(f"{ep_title} ChanaUnleashed"))
    return (f'<a class="btn btn-outline btn-ytmusic" href="{html.escape(href, quote=True)}" '
            'target="_blank" rel="noopener" aria-label="Listen on YouTube Music">'
            '&#9654; YouTube Music</a>')


def watch_row(slug, ep_title, video_id, spotify_btn):
    """First-row play/listen/watch buttons. YouTube leads (it gives the
    channel more chances than Spotify/Amazon), then YouTube Music,
    Spotify, Apple where available."""
    playlist_id = YOUTUBE_PLAYLISTS.get(slug, "")
    if video_id:
        yt_href = f"https://www.youtube.com/watch?v={video_id}"
        yt_label = "&#9654; Watch on YouTube"
    elif playlist_id:
        yt_href = f"https://www.youtube.com/playlist?list={playlist_id}"
        yt_label = "&#9654; Watch on YouTube"
    else:
        yt_href = YOUTUBE_CHANNEL
        yt_label = "&#9654; Watch on YouTube"
    yt_btn = (f'<a class="btn btn-youtube" href="{html.escape(yt_href, quote=True)}" '
              'target="_blank" rel="noopener" aria-label="Watch this episode on YouTube">'
              f'{yt_label}</a>')
    return ('<div class="actions watch-row">' + yt_btn
            + youtube_music_btn(ep_title, video_id)
            + spotify_btn + apple_btn(slug) + "</div>")


# Click-to-load YouTube facade: no iframe (and no YouTube cookies/tracking)
# until the visitor presses play. Embed uses youtube-nocookie, no autoplay.
YT_LAZY_SCRIPT = r"""<script>(function(){document.querySelectorAll(".yt-lazy").forEach(function(box){var btn=box.querySelector(".yt-play");if(!btn)return;btn.addEventListener("click",function(){var id=box.getAttribute("data-video-id");var f=document.createElement("iframe");f.src="https://www.youtube-nocookie.com/embed/"+id+"?rel=0";f.title=box.getAttribute("data-title")||"YouTube video";f.allow="accelerometer; encrypted-media; picture-in-picture";f.allowFullscreen=true;f.setAttribute("frameborder","0");box.innerHTML="";box.appendChild(f);box.classList.add("yt-loaded")})})})();</script>"""


def yt_lazy_player(video_id, ep_title, cover=""):
    thumb = cover or f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"
    return (
        f'<div class="yt-lazy" data-video-id="{html.escape(video_id, quote=True)}" '
        f'data-title="{html.escape(ep_title, quote=True)}">'
        f'<img src="{html.escape(thumb, quote=True)}" alt="{html.escape(ep_title, quote=True)} on YouTube" loading="lazy">'
        f'<button type="button" class="yt-play" aria-label="Play {html.escape(ep_title, quote=True)} on YouTube">'
        '&#9654;<span>Play episode</span></button></div>'
    )


def normalize_title(text):
    text = html.unescape(text or "").lower()
    text = text.replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"')
    text = re.sub(r"\s*[|\u2013\u2014-]\s*chanaunleashed\s*$", "", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


YT_UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
         "(KHTML, like Gecko) Chrome/120.0 Safari/537.36",
         "Accept-Language": "en-US", "Cookie": "CONSENT=YES+1"}


def _yt_collect(obj, videos, tokens):
    """Walk parsed YouTube JSON: collect {normalised_title: video_id}
    from lockupViewModel / playlistVideoRenderer items and any
    continuation tokens for the next playlist page."""
    if isinstance(obj, dict):
        lv = obj.get("lockupViewModel")
        if isinstance(lv, dict) and lv.get("contentId"):
            title = _yt_find_title(lv)
            if title:
                videos.setdefault(normalize_title(title), lv["contentId"])
        pvr = obj.get("playlistVideoRenderer")
        if isinstance(pvr, dict) and pvr.get("videoId"):
            t = pvr.get("title") or {}
            title = t.get("simpleText") or "".join(
                r.get("text", "") for r in t.get("runs", []))
            if title:
                videos.setdefault(normalize_title(title), pvr["videoId"])
        cc = obj.get("continuationCommand")
        if isinstance(cc, dict) and cc.get("token"):
            tokens.append(cc["token"])
        for v in obj.values():
            _yt_collect(v, videos, tokens)
    elif isinstance(obj, list):
        for v in obj:
            _yt_collect(v, videos, tokens)


def _yt_find_title(obj):
    if isinstance(obj, dict):
        t = obj.get("title")
        if isinstance(t, dict) and t.get("content"):
            return t["content"]
        for v in obj.values():
            found = _yt_find_title(v)
            if found:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = _yt_find_title(v)
            if found:
                return found
    return ""


def fetch_youtube_videos(playlist_id):
    """{normalised_title: video_id} for a YouTube playlist, FULL list.

    Merges three sources (never returns early on the small one):
    1) playlist RSS (only ~15 newest, but fast/fresh),
    2) public playlist page ytInitialData (all videos on first page),
    3) Innertube continuation pages until no new videos appear
       (playlists longer than one page, future-proof).
    Returns whatever was found; {} only if everything failed."""
    from urllib.parse import unquote
    videos = {}
    # 1) Playlist RSS (newest ~15)
    try:
        url = f"https://www.youtube.com/feeds/videos.xml?playlist_id={playlist_id}"
        req = urllib.request.Request(url, headers=BROWSER_UA)
        with urllib.request.urlopen(req, timeout=20) as resp:
            root = ET.fromstring(resp.read())
        ns = {"a": "http://www.w3.org/2005/Atom",
              "yt": "http://www.youtube.com/xml/schemas/2015"}
        for entry in root.findall("a:entry", ns):
            vid = entry.findtext("yt:videoId", default="", namespaces=ns)
            title = entry.findtext("a:title", default="", namespaces=ns)
            if vid and title:
                videos.setdefault(normalize_title(title), vid)
    except Exception as exc:
        print(f"WARNING YouTube playlist RSS failed {playlist_id}: {exc}")
    # 2) Playlist page, full first page + continuation pagination
    try:
        url = f"https://www.youtube.com/playlist?list={playlist_id}&hl=en&gl=US"
        req = urllib.request.Request(url, headers=YT_UA)
        with urllib.request.urlopen(req, timeout=25) as resp:
            page = resp.read().decode("utf-8", "ignore")
        tokens = []
        idx = page.find("ytInitialData")
        brace = page.find("{", idx) if idx >= 0 else -1
        if brace >= 0:
            try:
                data, _ = json.JSONDecoder().raw_decode(page[brace:])
                _yt_collect(data, videos, tokens)
            except Exception as exc:
                print(f"WARNING YouTube ytInitialData parse {playlist_id}: {exc}")
        if not videos:  # regex fallback if JSON shape ever changes
            pairs = re.findall(
                r'"playlistVideoRenderer":\{"videoId":"([A-Za-z0-9_-]{6,})"'
                r'.*?"title":\{"runs":\[\{"text":"((?:[^"\\]|\\.)*)"', page)
            for chunk in page.split('"lockupViewModel"')[1:]:
                vid_m = re.search(r'"contentId":"([A-Za-z0-9_-]{6,})"', chunk)
                title_m = re.search(
                    r'"title":\{"content":"((?:[^"\\]|\\.)*)"', chunk)
                if vid_m and title_m:
                    pairs.append((vid_m.group(1), title_m.group(1)))
            for vid, raw_title in pairs:
                try:
                    title = json.loads(f'"{raw_title}"')
                except Exception:
                    title = raw_title
                if vid and title:
                    videos.setdefault(normalize_title(title), vid)
        # 3) Continuation pages (only adds videos; stops when a page
        # brings nothing new, a token repeats, or after 12 pages)
        key_m = re.search(r'"INNERTUBE_API_KEY":"([^"]+)"', page)
        ver_m = re.search(r'"INNERTUBE_CLIENT_VERSION":"([^"]+)"', page)
        if key_m and ver_m:
            seen_tokens = set()
            queue = list(tokens)
            for _ in range(12):
                token = next((t for t in queue if t not in seen_tokens), "")
                if not token:
                    break
                seen_tokens.add(token)
                before = len(videos)
                body = json.dumps({
                    "context": {"client": {
                        "clientName": "WEB",
                        "clientVersion": ver_m.group(1),
                        "hl": "en", "gl": "US"}},
                    "continuation": unquote(token)}).encode("utf-8")
                req = urllib.request.Request(
                    "https://www.youtube.com/youtubei/v1/browse?key="
                    + key_m.group(1), data=body,
                    headers={**YT_UA, "Content-Type": "application/json"})
                try:
                    with urllib.request.urlopen(req, timeout=25) as resp:
                        payload = json.loads(resp.read().decode("utf-8", "ignore"))
                except Exception as exc:
                    print(f"WARNING YouTube continuation {playlist_id}: {exc}")
                    break
                new_tokens = []
                _yt_collect(payload, videos, new_tokens)
                queue.extend(new_tokens)
                if len(videos) == before:
                    break
    except Exception as exc:
        print(f"WARNING YouTube playlist page failed {playlist_id}: {exc}")
    return videos


def load_youtube_cache():
    """{show_slug: {normalised_title: video_id}} from youtube-ids.json.
    Bad/missing file -> {} so the build never breaks."""
    try:
        data = json.loads(YOUTUBE_CACHE.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    cache = {}
    for slug, mapping in data.items():
        if isinstance(mapping, dict):
            cache[slug] = {
                normalize_title(t): v for t, v in mapping.items()
                if isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9_-]{6,}", v)
                and normalize_title(t)}
    return cache


def match_youtube_id(ep_title, yt_videos):
    """Exact normalised-title match first; then a careful unique
    near-match (YouTube title = episode title + extra words, or the
    reverse) so a suffix difference never costs the player. Ambiguous
    near-matches are refused: wrong player is worse than none."""
    key = normalize_title(ep_title)
    if key in yt_videos:
        return yt_videos[key]
    if len(key) < 12:
        return ""
    near = [vid for t, vid in yt_videos.items()
            if t.startswith(key + " ") or key.startswith(t + " ")]
    return near[0] if len(near) == 1 else ""

HASHTAG_RE = re.compile(r"(?<![\w/&#])#[A-Za-z][A-Za-z0-9_]*")


def strip_hashtags_html(desc_html):
    """Remove hashtags from website episode pages (they stay on Spotify
    and on the Topics page). Cleans up paragraphs left empty."""
    cleaned = HASHTAG_RE.sub("", desc_html)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"<p>\s*</p>", "", cleaned)
    cleaned = re.sub(r"<p>\s*<br>\s*</p>", "", cleaned)
    return cleaned.strip()


def strip_hashtags_text(text):
    return re.sub(r"\s+", " ", HASHTAG_RE.sub("", text or "")).strip()


def add_note_headings(desc_html):
    """Safe automatic headings: a short standalone paragraph that reads
    like a label (no sentence-ending punctuation, or bold-only) becomes
    an <h3>. Everything else is left untouched."""
    def repl(m):
        inner = m.group(1).strip()
        plain = re.sub(r"<[^>]+>", "", inner).strip()
        bold_only = bool(re.fullmatch(r"<(strong|b)>.*</\1>", inner, re.S))
        label_like = (
            3 <= len(plain) <= 60
            and not plain.endswith((".", "!", "?", ",", ";"))
            and "http" not in plain
            and len(plain.split()) <= 8
        )
        if bold_only or label_like:
            return f"<h3>{plain}</h3>"
        return m.group(0)
    return re.sub(r"<p>(.*?)</p>", repl, desc_html, flags=re.S)


def key_takeaways(raw_desc, limit=3):
    """Three main points from the description's own first sentences.
    Nothing invented: sentences are lifted as written, skipping links,
    hashtags, affiliate/rights lines and calls to action."""
    text = plain_text(raw_desc, limit=6000)
    sentences = re.split(r"(?<=[.!?])\s+", text)
    skip = ("http", "our pick", "affiliate", "disclosure", "follow us",
            "subscribe", "share this", "rights reserved", "copyright",
            "link in", "check the link", "amazon")
    picks = []
    for s in sentences:
        s = strip_hashtags_text(s).strip(" \u2022-")
        low = s.lower()
        if not (40 <= len(s) <= 230):
            continue
        if any(k in low for k in skip):
            continue
        if s in picks:
            continue
        picks.append(s)
        if len(picks) >= limit:
            break
    return picks


def takeaways_box(raw_desc):
    points = key_takeaways(raw_desc)
    if not points:
        return ""
    items = "".join(f"<li>{html.escape(p)}</li>" for p in points)
    return (f'<section class="takeaways" aria-label="Key takeaways">'
            f"<h2>Key takeaways</h2><ul>{items}</ul></section>")


def split_picks(desc_html):
    """Split show notes at the affiliate 'Our picks' block so the
    disclosure can sit directly above the product links at the bottom.
    Returns (notes_html, picks_html)."""
    m = re.search(r"our picks", desc_html, re.I)
    if not m:
        return desc_html, ""
    start = desc_html.rfind("<p", 0, m.start())
    h_start = desc_html.rfind("<h3", 0, m.start())
    start = max(start, h_start)
    if start <= 0:
        return desc_html, ""
    return desc_html[:start].strip(), desc_html[start:].strip()


# One script wires up every big share row on a page; include it once only,
# after the last share row, else handlers would attach twice.
SHARE_SCRIPT = """<script>(function(){function copyLink(b,u,msg){var old=b.textContent;function done(){b.textContent=msg||"Copied!";setTimeout(function(){b.textContent=old},msg?3500:2000)}function fallback(){try{var ta=document.createElement("textarea");ta.value=u;ta.style.position="fixed";ta.style.opacity="0";document.body.appendChild(ta);ta.select();var ok=document.execCommand("copy");document.body.removeChild(ta);if(ok){done();return}}catch(e){}window.prompt("Copy this link:",u)}if(navigator.clipboard&&navigator.clipboard.writeText){navigator.clipboard.writeText(u).then(done,fallback)}else{fallback()}}document.querySelectorAll("[data-copy]").forEach(function(b){b.addEventListener("click",function(){copyLink(b,b.getAttribute("data-copy"),b.getAttribute("data-copy-msg"));var open=b.getAttribute("data-copy-open");if(open){setTimeout(function(){window.open(open,"_blank","noopener")},900)}})});document.querySelectorAll("[data-share-main]").forEach(function(b){b.addEventListener("click",function(){var u=b.getAttribute("data-share-url"),t=b.getAttribute("data-share-title");if(navigator.share){navigator.share({title:t,text:t,url:u}).catch(function(){})}else{copyLink(b,u)}})});})();</script>"""


SHOW_SHORT = {
    "fat-loss-healthy-food-and-fasting": ("Health", "&#129367;"),
    "bedtime-stories": ("Bedtime", "&#127769;"),
    "night-mysteries": ("Night Mysteries", "&#128269;"),
    "mindunleashed": ("MindUnleashed", "&#129504;"),
    "one-minute-wonder": ("One Minute Wonder", "&#10024;"),
    "money-in-one-minute": ("Money", "&#128176;"),
    "buddhism-for-modern-life": ("Buddhism", "&#129710;"),
    "someone-to-talk-to": ("Someone to Talk To", "&#128172;"),
    "spot-the-danger": ("Spot the Danger", "&#128737;&#65039;"),
}


def passport_html(feeds, root="", full=False):
    """Listening passport: one stamp per show, earned on the visitor's
    device when that show's audio plays (episode page or mood radio).
    Stamps link to each show; earned/locked painted by BATCH4_SCRIPT."""
    stamps = "".join(
        f'<a class="stamp" data-stamp="{html.escape(s["slug"], quote=True)}" '
        f'href="{root}shows/{s["slug"]}/index.html">'
        f'<span class="stamp-crown" aria-hidden="true">&#128081;</span>'
        f'<span class="stamp-icon" aria-hidden="true">'
        f'{SHOW_SHORT.get(s["slug"], (s["title"], "&#127911;"))[1]}</span>'
        f'<span class="stamp-name">'
        f'{html.escape(SHOW_SHORT.get(s["slug"], (s["title"],))[0])}</span>'
        f'<span class="stamp-status">Locked</span></a>'
        for s in feeds)
    heading = ("<h2>&#128081; Listening Passport</h2>" if full else
               "<h2>&#128081; Listening Passport</h2>")
    more = ("" if full else
            f'<p style="margin-top:.7rem"><a class="btn" href="{root}passport.html">'
            "Open my passport</a></p>")
    return (
        '<section class="passport" aria-label="Listening passport">'
        + heading
        + '<p class="card-meta">Play any episode and earn that show\'s crown '
          'stamp. Stamps live on your own device. '
          '<strong data-passport-count></strong></p>'
        + f'<div class="stamps">{stamps}</div>'
        + '<p class="crown-hunt-line">&#128081; Hidden crowns found: '
          '<strong data-crown-count>0</strong> &middot; small crowns hide '
          'in corners on the home and episode pages. Tap one to collect it.</p>'
        + more + "</section>")


def share_row(page_url, share_title, button_label, extra_class="", quote_card=None):
    """Big share row for ALL Chanaka's platforms: main native share/copy
    + WhatsApp/Facebook/Instagram/TikTok/Pinterest/X/Threads/Bluesky/
    Reddit/Medium/Telegram/LinkedIn/Email/Copy link. Instagram, TikTok
    and Medium have no reliable web share URL, so those buttons copy
    title+link, show paste feedback, then open the platform."""
    text_q = quote(share_title, safe="")
    url_q = quote(page_url, safe="")
    full_q = quote(f"{share_title} {page_url}", safe="")
    title_attr = html.escape(share_title, quote=True)
    url_attr = html.escape(page_url, quote=True)
    copy_attr = html.escape(f"{share_title} {page_url}", quote=True)
    quote_btn = ""
    if quote_card:
        quote_btn = (
            '<button type="button" class="quote-btn" data-quote '
            f'data-quote-text="{html.escape(quote_card.get("text", ""), quote=True)}" '
            f'data-quote-title="{html.escape(quote_card.get("title", ""), quote=True)}" '
            f'data-quote-show="{html.escape(quote_card.get("show", ""), quote=True)}">'
            "&#128081; Quote card</button>")
    return f"""
<div class="share-big{extra_class}" aria-label="{html.escape(button_label, quote=True)}">
<button type="button" class="share-main" data-share-main data-share-title="{title_attr}" data-share-url="{url_attr}">&#128279; {html.escape(button_label)}</button>
<a class="share-whatsapp" href="https://wa.me/?text={text_q}%20{url_q}" target="_blank" rel="noopener">WhatsApp</a>
<a class="share-facebook" href="https://www.facebook.com/sharer/sharer.php?u={url_q}" target="_blank" rel="noopener">Facebook</a>
<button type="button" class="share-copy share-instagram" data-copy="{copy_attr}" data-copy-msg="Link copied — paste in Instagram" data-copy-open="https://www.instagram.com/">Instagram</button>
<button type="button" class="share-copy share-tiktok" data-copy="{copy_attr}" data-copy-msg="Link copied — paste in TikTok" data-copy-open="https://www.tiktok.com/">TikTok</button>
<a class="share-pinterest" href="https://pinterest.com/pin/create/button/?url={url_q}&amp;description={text_q}" target="_blank" rel="noopener">Pinterest</a>
<a class="share-x" href="https://twitter.com/intent/tweet?text={text_q}&amp;url={url_q}" target="_blank" rel="noopener">X</a>
<a class="share-threads" href="https://www.threads.net/intent/post?text={full_q}" target="_blank" rel="noopener">Threads</a>
<a class="share-bluesky" href="https://bsky.app/intent/compose?text={full_q}" target="_blank" rel="noopener">Bluesky</a>
<a class="share-reddit" href="https://www.reddit.com/submit?url={url_q}&amp;title={text_q}" target="_blank" rel="noopener">Reddit</a>
<button type="button" class="share-copy share-medium" data-copy="{copy_attr}" data-copy-msg="Link copied — paste in Medium" data-copy-open="https://medium.com/">Medium</button>
<a class="share-telegram" href="https://t.me/share/url?url={url_q}&amp;text={text_q}" target="_blank" rel="noopener">Telegram</a>
<a class="share-linkedin" href="https://www.linkedin.com/sharing/share-offsite/?url={url_q}" target="_blank" rel="noopener">LinkedIn</a>
<a class="share-email" href="mailto:?subject={text_q}&amp;body={text_q}%0A{url_q}">Email</a>
{quote_btn}
<button type="button" class="share-copy share-copylink" data-copy="{url_attr}">Copy link</button>
</div>"""


def fav_btn(ep, href, hero=False):
    """Heart favorite button. Data carries everything the visitor-side
    script needs to save/render the favorite from localStorage."""
    label = "&#9825; Favorite" if hero else "&#9825;"
    cls = "fav-btn fav-hero" if hero else "fav-btn"
    return (
        f'<button type="button" class="{cls}" data-fav '
        f'data-key="{html.escape(ep.get("show_slug", "") + "/" + ep.get("slug", ""), quote=True)}" '
        f'data-title="{html.escape(ep.get("title", ""), quote=True)}" '
        f'data-show="{html.escape(ep.get("show_title", ""), quote=True)}" '
        f'data-href="{html.escape(href, quote=True)}" '
        f'data-cover="{html.escape(ep.get("cover", ""), quote=True)}" '
        f'aria-pressed="false" aria-label="Save {html.escape(ep.get("title", ""), quote=True)} to favorites">'
        f'{label}</button>'
    )


# Visitor-side Batch 2 features, one small script on every page:
# favorites heart (localStorage), continue listening (position per
# episode + home strip), sleep timer with fade-out on episode audio.
# Everything is tap-only; nothing autoplays.
BATCH2_SCRIPT = """<script>(function(){
function load(k,d){try{var v=JSON.parse(localStorage.getItem(k));return v==null?d:v}catch(e){return d}}
function save(k,v){try{localStorage.setItem(k,JSON.stringify(v))}catch(e){}}
function fmt(sec){sec=Math.max(0,Math.floor(sec||0));var m=Math.floor(sec/60),s=sec%60;
return m+":"+(s<10?"0":"")+s}
/* ---- Favorites ---- */
var FAV="cu-favorites";
function favs(){return load(FAV,{})}
function paintFavs(){var f=favs();
document.querySelectorAll("[data-fav]").forEach(function(b){
var on=!!f[b.getAttribute("data-key")];
b.setAttribute("aria-pressed",on?"true":"false");
if(b.classList.contains("fav-hero"))b.innerHTML=on?"&#10084; Favorited":"&#9825; Favorite";
else b.innerHTML=on?"&#10084;":"&#9825;";});}
function favCard(item){
var wrap=document.createElement("div");wrap.className="card ep-card";
var a=document.createElement("a");a.className="card-link";a.href=item.href;
if(item.cover){var img=document.createElement("img");img.className="cover";
img.src=item.cover;img.alt=item.title+" cover art";img.loading="lazy";a.appendChild(img)}
var t=document.createElement("span");t.className="card-title";t.textContent=item.title;a.appendChild(t);
var m=document.createElement("span");m.className="card-meta";m.textContent=item.show;a.appendChild(m);
wrap.appendChild(a);
var b=document.createElement("button");b.type="button";b.className="fav-btn";
b.setAttribute("data-fav","");b.setAttribute("data-key",item.key);
b.setAttribute("data-title",item.title);b.setAttribute("data-show",item.show);
b.setAttribute("data-href",item.href);b.setAttribute("data-cover",item.cover||"");
b.setAttribute("aria-label","Remove "+item.title+" from favorites");
wrap.appendChild(b);return wrap}
function renderFavPage(){var grid=document.getElementById("favGrid");if(!grid)return;
var items=Object.keys(favs()).map(function(k){return favs()[k]})
.sort(function(a,b){return (b.ts||0)-(a.ts||0)});
grid.innerHTML="";items.forEach(function(it){grid.appendChild(favCard(it))});
var empty=document.getElementById("favEmpty");if(empty)empty.hidden=items.length>0;
var clear=document.getElementById("favClear");if(clear)clear.hidden=items.length===0;
paintFavs()}
function renderFavStrip(){var strip=document.getElementById("favStrip");if(!strip)return;
var items=Object.keys(favs()).map(function(k){return favs()[k]})
.sort(function(a,b){return (b.ts||0)-(a.ts||0)}).slice(0,6);
if(!items.length){strip.hidden=true;return}
var row=strip.querySelector(".strip-row");row.innerHTML="";
items.forEach(function(it){var a=document.createElement("a");
a.className="btn btn-outline";a.href=it.href;a.textContent="\u2764 "+it.title;row.appendChild(a)});
var all=document.createElement("a");all.className="btn";all.href="favorites.html";
all.textContent="All favorites";row.appendChild(all);strip.hidden=false}
document.addEventListener("click",function(e){
var b=e.target.closest?e.target.closest("[data-fav]"):null;
if(b){var f=favs(),key=b.getAttribute("data-key");
if(f[key]){delete f[key]}else{
var href=b.getAttribute("data-href")||"";
try{href=new URL(href,window.location.href).pathname}catch(err){}
f[key]={key:key,title:b.getAttribute("data-title")||"",
show:b.getAttribute("data-show")||"",href:href,
cover:b.getAttribute("data-cover")||"",ts:Date.now()}}
save(FAV,f);paintFavs();renderFavPage();renderFavStrip();return}
if(e.target.id==="favClear"){save(FAV,{});paintFavs();renderFavPage();renderFavStrip()}});
paintFavs();renderFavPage();renderFavStrip();
/* ---- Continue listening + sleep timer (episode audio) ---- */
var POS="cu-positions",CONT="cu-continue";
function renderContinue(){var strip=document.getElementById("continueStrip");if(!strip)return;
var c=load(CONT,null);
if(!c||!c.href||!(c.pos>5)){strip.hidden=true;return}
strip.innerHTML="";
var h=document.createElement("h2");h.textContent="\u25B6 Continue listening";strip.appendChild(h);
var row=document.createElement("div");row.className="continue-now";
if(c.cover){var img=document.createElement("img");img.src=c.cover;img.alt="";img.loading="lazy";row.appendChild(img)}
var info=document.createElement("div");
var t=document.createElement("div");t.className="card-title";t.textContent=c.title;info.appendChild(t);
var m=document.createElement("div");m.className="card-meta";
m.textContent=c.show+" \u00B7 stopped at "+fmt(c.pos);info.appendChild(m);row.appendChild(info);
var go=document.createElement("a");go.className="continue-btn";go.href=c.href;
go.textContent="\u25B6 Continue at "+fmt(c.pos);row.appendChild(go);
var x=document.createElement("button");x.type="button";x.className="fav-clear";
x.textContent="Dismiss";x.addEventListener("click",function(){
try{localStorage.removeItem(CONT)}catch(e){}strip.hidden=true});
row.appendChild(x);strip.appendChild(row);strip.hidden=false}
renderContinue();
var audio=document.querySelector("audio[data-ep-key]");
if(audio){var key=audio.getAttribute("data-ep-key"),lastSave=0;
function remember(){if(!audio.duration||audio.currentTime<5)return;
var pos=load(POS,{});pos[key]=audio.currentTime;save(POS,pos);
var href=audio.getAttribute("data-href")||"";
try{href=new URL(href,window.location.href).pathname}catch(err){}
save(CONT,{key:key,title:audio.getAttribute("data-title")||"",
show:audio.getAttribute("data-show")||"",href:href,
cover:audio.getAttribute("data-cover")||"",
pos:audio.currentTime,dur:audio.duration,ts:Date.now()})}
audio.addEventListener("loadedmetadata",function(){
var pos=load(POS,{})[key];
if(pos>5&&audio.duration&&pos<audio.duration-10){
audio.currentTime=pos;
var note=document.getElementById("resumeNote");
if(note){note.textContent="Resumed where you stopped: "+fmt(pos);note.hidden=false}}});
audio.addEventListener("timeupdate",function(){
var now=Date.now();if(now-lastSave>5000){lastSave=now;remember()}});
audio.addEventListener("pause",remember);
audio.addEventListener("ended",function(){
var pos=load(POS,{});delete pos[key];save(POS,pos);
var c=load(CONT,null);if(c&&c.key===key){try{localStorage.removeItem(CONT)}catch(e){}}});
/* Sleep timer: fade volume over the last 30s, then pause. */
var sleepTimer=null,fadeTimer=null;
var status=document.getElementById("sleepStatus");
function clearSleep(){if(sleepTimer)clearTimeout(sleepTimer);
if(fadeTimer)clearInterval(fadeTimer);sleepTimer=fadeTimer=null;
audio.volume=1;
document.querySelectorAll("[data-sleep]").forEach(function(b){
b.setAttribute("aria-pressed",b.getAttribute("data-sleep")==="0"?"true":"false")})}
document.querySelectorAll("[data-sleep]").forEach(function(b){
b.addEventListener("click",function(){
var mins=parseInt(b.getAttribute("data-sleep"),10)||0;
clearSleep();
document.querySelectorAll("[data-sleep]").forEach(function(x){
x.setAttribute("aria-pressed",x===b?"true":"false")});
if(!mins){if(status)status.textContent="Sleep timer off.";return}
if(status)status.textContent="Sleep timer: pause in "+mins+" min, gentle fade at the end.";
var totalMs=mins*60000,fadeMs=Math.min(30000,totalMs/2);
sleepTimer=setTimeout(function(){
var steps=30,step=0,startVol=audio.volume;
fadeTimer=setInterval(function(){step++;
audio.volume=Math.max(0,startVol*(1-step/steps));
if(step>=steps){clearInterval(fadeTimer);fadeTimer=null;
audio.pause();audio.volume=startVol;
if(status)status.textContent="Sleep timer finished. Sleep well.";
clearSleep()}},fadeMs/steps);
},totalMs-fadeMs);
});});
}
})();</script>"""

# Visitor-side Batch 3 features, one small script on every page:
# crown scroll progress along the top bar + tap sakura/dollar burst.
# Both pointer-events:none / passive; burst never touches interactive
# elements, so button/link taps are never blocked or delayed.
BATCH3_SCRIPT = """<script>(function(){
var reduced=window.matchMedia("(prefers-reduced-motion: reduce)").matches;
/* Crown scroll progress */
var fill=document.getElementById("scrollFill"),
crown=document.getElementById("scrollCrown"),ticking=false;
function paint(){
ticking=false;
var max=document.documentElement.scrollHeight-window.innerHeight;
var pct=max>0?Math.min(100,Math.max(0,window.scrollY/max*100)):0;
if(fill)fill.style.width=pct+"%";
if(crown&&!reduced)crown.style.left=pct+"%";}
function onScroll(){if(!ticking){ticking=true;requestAnimationFrame(paint);}}
window.addEventListener("scroll",onScroll,{passive:true});
window.addEventListener("resize",onScroll,{passive:true});
paint();
/* Tap burst: a few sakura petals + tiny dollar notes from the tap
   point, fade fast. Empty areas only; capped particles; pooled by
   removal. Reduced-motion: off. */
if(reduced)return;
var active=0;
document.addEventListener("pointerdown",function(e){
if(e.button&&e.button!==0)return;
if(active>36)return;
var t=e.target;
if(t&&t.closest&&t.closest("a,button,input,textarea,select,label,audio,video,iframe,.yt-lazy"))return;
var n=window.innerWidth<640?6:9;
for(var i=0;i<n;i++){
var el=document.createElement("span");
el.className="burst-p";
el.textContent=(i%3===2)?"💵":"🌸";
el.style.left=e.clientX+"px";el.style.top=e.clientY+"px";
el.style.fontSize=(13+Math.random()*10)+"px";
document.body.appendChild(el);active++;
var ang=Math.random()*6.283,dist=34+Math.random()*58;
var dx=Math.cos(ang)*dist,dy=Math.sin(ang)*dist-26;
var rot=(Math.random()*2-1)*160;
var anim=el.animate([
{transform:"translate(-50%,-50%) scale(.6) rotate(0deg)",opacity:1},
{transform:"translate(calc(-50% + "+dx+"px),calc(-50% + "+dy+"px)) scale(1.05) rotate("+rot+"deg)",opacity:0}
],{duration:650+Math.random()*350,easing:"cubic-bezier(.17,.67,.35,1)"});
(function(node,a){a.onfinish=function(){node.remove();active--;};})(el,anim);
}
},{passive:true});
})();</script>"""

# Visitor-side Batch 4 features, one small script on every page:
# daily streak crown, listening passport stamps (earned when a show's
# audio plays: episode page or mood radio), quote card maker (canvas
# image, native share or save), Daily Wonder quiz. localStorage only,
# tap-only, nothing autoplays, nothing leaves the visitor's device.
BATCH4_SCRIPT = """<script>(function(){
function load(k,d){try{var v=JSON.parse(localStorage.getItem(k));return v==null?d:v}catch(e){return d}}
function save(k,v){try{localStorage.setItem(k,JSON.stringify(v))}catch(e){}}
function dayStr(d){return d.getFullYear()+"-"+(d.getMonth()+1)+"-"+d.getDate()}
function yesterdayStr(){var d=new Date();d.setDate(d.getDate()-1);return dayStr(d)}
/* ---- Daily streak crown: gentle, no guilt. Crown grows at
   1 / 3 / 7 / 14 / 30 consecutive visit days. ---- */
var STREAK="cu-streak",today=dayStr(new Date());
var st=load(STREAK,{last:"",count:0,best:0});
if(st.last!==today){
st.count=(st.last===yesterdayStr())?(st.count||0)+1:1;
st.last=today;st.best=Math.max(st.best||0,st.count);save(STREAK,st);}
var tier=st.count>=30?30:st.count>=14?14:st.count>=7?7:st.count>=3?3:1;
document.querySelectorAll("[data-streak]").forEach(function(el){
el.setAttribute("data-tier",tier);
var label=st.count===1?"Day 1 crown \\u00B7 welcome, friend":
"Day "+st.count+" crown \\u00B7 glad you are here";
if(st.best>st.count)label+=" \\u00B7 best "+st.best+" days";
el.innerHTML='<span class="crown" aria-hidden="true">\\uD83D\\uDC51</span> '+
'<span>'+label+'</span>';});
/* ---- Listening passport stamps ---- */
var PASS="cu-passport";
function paintPassport(){
var p=load(PASS,{}),earned=0,total=0;
document.querySelectorAll("[data-stamp]").forEach(function(el){
total++;var on=!!p[el.getAttribute("data-stamp")];
if(on)earned++;el.classList.toggle("earned",on);
var s=el.querySelector(".stamp-status");
if(s)s.textContent=on?"Stamp earned":"Play to earn";});
document.querySelectorAll("[data-passport-count]").forEach(function(el){
el.textContent=total?(earned+" / "+total+" stamps earned"+
(earned===total&&total?" \\u00B7 full passport, royal listener!":"")):"";});}
function toast(msg){
var t=document.createElement("div");t.className="stamp-toast";
t.textContent=msg;document.body.appendChild(t);
setTimeout(function(){t.remove()},3600);}
function stamp(slug){
if(!slug)return;var p=load(PASS,{}),isNew=!p[slug];
p[slug]={ts:Date.now(),count:((p[slug]||{}).count||0)+1};
save(PASS,p);paintPassport();
if(isNew)toast("\\uD83D\\uDC51 New passport stamp earned!");}
document.addEventListener("play",function(e){
var a=e.target;
if(a&&a.tagName==="AUDIO")stamp(a.getAttribute("data-show-slug"));
},true);
paintPassport();
/* ---- Quote card maker: canvas King-gold card, share or save ---- */
function wrapText(ctx,text,x,y,maxW,lh,maxLines){
var words=String(text||"").split(/\\s+/),lines=[],line="";
words.forEach(function(w){
var test=line?line+" "+w:w;
if(ctx.measureText(test).width>maxW&&line){lines.push(line);line=w}
else line=test;});
if(line)lines.push(line);
if(lines.length>maxLines){lines=lines.slice(0,maxLines);
lines[maxLines-1]=lines[maxLines-1].replace(/\\s+\\S*$/,"")+"\\u2026";}
lines.forEach(function(l,i){ctx.fillText(l,x,y+i*lh)});
return y+lines.length*lh;}
function drawCrown(ctx,cx,cy,w){
var h=w*0.62,x=cx-w/2,y=cy-h/2;
ctx.beginPath();
ctx.moveTo(x,y+h);ctx.lineTo(x,y+h*0.28);ctx.lineTo(x+w*0.25,y+h*0.62);
ctx.lineTo(cx,y);ctx.lineTo(x+w*0.75,y+h*0.62);ctx.lineTo(x+w,y+h*0.28);
ctx.lineTo(x+w,y+h);ctx.closePath();
var g=ctx.createLinearGradient(0,y,0,y+h);
g.addColorStop(0,"#ffe98a");g.addColorStop(0.55,"#f2c94c");
g.addColorStop(1,"#b8860b");ctx.fillStyle=g;ctx.fill();
ctx.lineWidth=5;ctx.strokeStyle="#8a6208";ctx.stroke();
[[x,y+h*0.2],[cx,y-8],[x+w,y+h*0.2]].forEach(function(p){
ctx.beginPath();ctx.arc(p[0],p[1],13,0,6.283);
ctx.fillStyle="#f2c94c";ctx.fill();ctx.stroke();});
ctx.fillStyle="#8a6208";ctx.fillRect(x,y+h-16,w,16);}
function makeCard(btn){
var quote=btn.getAttribute("data-quote-text")||"",
title=btn.getAttribute("data-quote-title")||"",
show=btn.getAttribute("data-quote-show")||"";
var cv=document.createElement("canvas");cv.width=1080;cv.height=1080;
var ctx=cv.getContext("2d");
var bg=ctx.createLinearGradient(0,0,0,1080);
bg.addColorStop(0,"#241a08");bg.addColorStop(0.6,"#171106");
bg.addColorStop(1,"#0d0b08");ctx.fillStyle=bg;ctx.fillRect(0,0,1080,1080);
ctx.strokeStyle="#d4a72c";ctx.lineWidth=10;ctx.strokeRect(36,36,1008,1008);
ctx.strokeStyle="rgba(242,201,76,.45)";ctx.lineWidth=3;
ctx.strokeRect(62,62,956,956);
drawCrown(ctx,540,205,230);
ctx.textAlign="center";ctx.fillStyle="#f5efe3";
ctx.font="700 56px Georgia, 'Times New Roman', serif";
var endY=wrapText(ctx,"\\u201C"+quote+"\\u201D",540,400,880,74,6);
ctx.fillStyle="#f2c94c";ctx.font="800 38px system-ui, sans-serif";
wrapText(ctx,title,540,Math.max(endY+56,760),880,48,2);
ctx.fillStyle="#c9b995";ctx.font="600 32px system-ui, sans-serif";
if(show)ctx.fillText(show,540,905);
ctx.fillStyle="#f2c94c";ctx.font="900 40px system-ui, sans-serif";
ctx.fillText("ChanaUnleashed",540,968);
ctx.fillStyle="#c9b995";ctx.font="600 30px system-ui, sans-serif";
ctx.fillText("chanaunleashed.com",540,1012);
var old=btn.textContent;
function done(msg){btn.textContent=msg;
setTimeout(function(){btn.textContent=old},2600);}
function saveCard(blob){
var a=document.createElement("a");
a.href=URL.createObjectURL(blob);a.download="chanaunleashed-quote.png";
document.body.appendChild(a);a.click();a.remove();
setTimeout(function(){URL.revokeObjectURL(a.href)},4000);
done("\\u2713 Card saved");}
if(cv.toBlob){cv.toBlob(function(blob){
if(!blob){done("Card failed, try again");return}
try{
var file=new File([blob],"chanaunleashed-quote.png",{type:"image/png"});
if(navigator.canShare&&navigator.canShare({files:[file]})){
navigator.share({files:[file],title:title||"ChanaUnleashed",
text:quote}).then(function(){done("\\u2713 Card shared")},
function(){saveCard(blob)});return;}
}catch(e){}
saveCard(blob);
},"image/png");}
else done("Card not supported here");}
document.addEventListener("click",function(e){
var b=e.target.closest?e.target.closest("[data-quote]"):null;
if(b)makeCard(b);});
/* ---- Daily Wonder quiz: one question a day, inside the Daily
   Wonder box. Clue from the episode's own description; choices are
   wonder titles. Gentle streak: only grows, never shames. ---- */
var dataEl=document.getElementById("wonderData");
var clueEl=document.getElementById("quizClue"),
choicesEl=document.getElementById("quizChoices"),
feedEl=document.getElementById("quizFeedback");
if(dataEl&&clueEl&&choicesEl&&feedEl){
try{
var wonders=JSON.parse(dataEl.textContent);
if(wonders.length>=3){
var now=new Date();
var day=Math.floor(Date.UTC(now.getFullYear(),now.getMonth(),
now.getDate())/86400000);
var idx=((day%wonders.length)+wonders.length)%wonders.length;
var answer=wonders[idx];
var picks=[answer,wonders[(idx+7)%wonders.length],
wonders[(idx+13)%wonders.length]];
var seen={},uniq=[];
picks.forEach(function(w){if(!seen[w.title]){seen[w.title]=1;uniq.push(w)}});
var rot=((day%uniq.length)+uniq.length)%uniq.length;
var choices=uniq.slice(rot).concat(uniq.slice(0,rot));
clueEl.textContent="Clue: "+(answer.clue||"One minute, one wonder.");
var QUIZ="cu-quiz",qz=load(QUIZ,{date:"",correct:false,streak:0,best:0,lastCorrect:""});
function quizDone(correct){
choicesEl.querySelectorAll("button").forEach(function(b){
b.disabled=true;
if(b.getAttribute("data-title")===answer.title)b.classList.add("correct");
else if(b.getAttribute("data-picked")==="1")b.classList.add("wrong");});
var streakTxt=qz.streak>1?" Quiz crown streak: "+qz.streak+" days.":"";
feedEl.innerHTML=(correct?"\\uD83D\\uDC51 Correct, friend!":
"Good try, friend. The wonder is: <strong></strong>")+
streakTxt+' <a href="">Listen to today\\u2019s wonder</a>';
var strong=feedEl.querySelector("strong");
if(strong)strong.textContent=answer.title;
var link=feedEl.querySelector("a");if(link)link.href=answer.href;}
choices.forEach(function(w){
var b=document.createElement("button");b.type="button";
b.className="quiz-btn";b.textContent=w.title;
b.setAttribute("data-title",w.title);
b.addEventListener("click",function(){
if(qz.date===today)return;
b.setAttribute("data-picked","1");
var correct=w.title===answer.title;
qz.date=today;qz.correct=correct;
if(correct){
qz.streak=(qz.lastCorrect===yesterdayStr())?(qz.streak||0)+1:1;
qz.lastCorrect=today;qz.best=Math.max(qz.best||0,qz.streak);}
save(QUIZ,qz);quizDone(correct);});
choicesEl.appendChild(b);});
if(qz.date===today)quizDone(!!qz.correct);
}
}catch(e){}
}
})();</script>"""

# Visitor-side Batch 5: hidden crown hunt. A few small crowns hide in
# section corners on home + episode pages; tap to collect, count kept
# in localStorage and shown in the passport (related together).
# Confetti on collect; reduced-motion: no confetti animation.
BATCH5_SCRIPT = """<script>(function(){
function load(k,d){try{var v=JSON.parse(localStorage.getItem(k));return v==null?d:v}catch(e){return d}}
function save(k,v){try{localStorage.setItem(k,JSON.stringify(v))}catch(e){}}
var KEY="cu-crowns";
var reduced=window.matchMedia("(prefers-reduced-motion: reduce)").matches;
function paintCount(){
var c=load(KEY,{count:0,ids:{}});
document.querySelectorAll("[data-crown-count]").forEach(function(el){
el.textContent=c.count||0;});}
function toast(msg){
var t=document.createElement("div");t.className="stamp-toast";
t.textContent=msg;document.body.appendChild(t);
setTimeout(function(){t.remove()},3600);}
function confetti(x,y){
if(reduced)return;
var icons=["\\uD83D\\uDC51","\\uD83C\\uDF38","\\u2728","\\uD83C\\uDF38"];
for(var i=0;i<16;i++){
var el=document.createElement("span");el.className="confetti-p";
el.textContent=icons[i%icons.length];
el.style.left=x+"px";el.style.top=y+"px";
el.style.fontSize=(14+Math.random()*12)+"px";
document.body.appendChild(el);
var ang=Math.random()*6.283,dist=46+Math.random()*86;
var dx=Math.cos(ang)*dist,dy=Math.sin(ang)*dist-34;
var rot=(Math.random()*2-1)*220;
var anim=el.animate([
{transform:"translate(-50%,-50%) scale(.6) rotate(0deg)",opacity:1},
{transform:"translate(calc(-50% + "+dx+"px),calc(-50% + "+dy+"px)) scale(1.1) rotate("+rot+"deg)",opacity:0}
],{duration:750+Math.random()*450,easing:"cubic-bezier(.17,.67,.35,1)"});
(function(node,a){a.onfinish=function(){node.remove();};})(el,anim);
}}
var path=window.location.pathname;
var isHome=/(^|\\/)index\\.html$/.test(path)||path==="/"||path==="";
var isEpisode=/\\/shows\\/[^/]+\\/[^/]+\\.html$/.test(path)&&
!/\\/index\\.html$/.test(path);
var spots=isHome?[
{sel:".home-hero",pos:"top:8px;right:8px"},
{sel:".passport",pos:"top:6px;right:8px"},
{sel:".daily-wonder",pos:"bottom:6px;right:8px"}]:
isEpisode?[
{sel:".hero.page-head",pos:"top:6px;right:6px"},
{sel:".audio-bottom",pos:"top:6px;right:8px"},
{sel:".notes",pos:"bottom:2px;right:2px"}]:[];
spots.forEach(function(spot,i){
var host=document.querySelector(spot.sel);
if(!host)return;
var id=path+"#crown"+i;
var c=load(KEY,{count:0,ids:{}});
if(c.ids&&c.ids[id])return;
host.classList.add("hunt-host");
var b=document.createElement("button");b.type="button";
b.className="hunt-crown";b.setAttribute("style",spot.pos);
b.setAttribute("aria-label","Hidden crown, tap to collect");
b.title="Hidden crown";
b.textContent="\\uD83D\\uDC51";
b.addEventListener("click",function(e){
var cur=load(KEY,{count:0,ids:{}});
if(cur.ids[id]){b.remove();return;}
cur.ids[id]=1;cur.count=(cur.count||0)+1;save(KEY,cur);
paintCount();
var r=b.getBoundingClientRect();
confetti(r.left+r.width/2,r.top+r.height/2);
toast("\\uD83D\\uDC51 Crown found! "+cur.count+" collected");
b.remove();});
host.appendChild(b);});
paintCount();
})();</script>"""



# Visitor-side Batch 6: mini player across pages + install/offline.
# Mini player: same-page audio keeps playing in its own element; the
# mini bar appears when that player scrolls off screen. State persists
# in sessionStorage, so the next page shows a paused resume mini
# player (tap to play; browsers block autoplay, and we never try).
# Install: button only when the browser says installable, dismissible
# forever. Service worker registered relative to the manifest path.
BATCH6_SCRIPT = """<script>(function(){
function sload(k){try{return JSON.parse(sessionStorage.getItem(k))}catch(e){return null}}
function ssave(k,v){try{sessionStorage.setItem(k,JSON.stringify(v))}catch(e){}}
function sclear(k){try{sessionStorage.removeItem(k)}catch(e){}}
var root="./";
var man=document.querySelector('link[rel="manifest"]');
if(man){var mh=man.getAttribute("href")||"./manifest.webmanifest";
root=mh.replace(/manifest\\.webmanifest$/,"")||"./";}
/* ---- Mini player ---- */
var KEY="cu-mini",bar=document.getElementById("miniPlayer"),
miniAudio=document.getElementById("miniAudio"),
mCover=document.getElementById("miniCover"),mTitle=document.getElementById("miniTitle"),
mShow=document.getElementById("miniShow"),mToggle=document.getElementById("miniToggle"),
mClose=document.getElementById("miniClose");
var state=sload(KEY),sourceEl=null,sourceVisible=true,observer=null,lastSave=0,endTimer=null;
function abs(u){try{return new URL(u,window.location.href).href}catch(e){return u||""}}
function describe(a){
if(a.hasAttribute("data-ep-key"))return{src:abs(a.currentSrc||a.src),
title:a.getAttribute("data-title")||document.title,
show:a.getAttribute("data-show")||"",
cover:a.getAttribute("data-cover")||"",
href:abs(a.getAttribute("data-href")||window.location.pathname),
pos:a.currentTime||0};
if(a.id==="moodAudio"){var t=document.getElementById("moodTitle"),
sh=document.getElementById("moodShow"),cv=document.getElementById("moodCover"),
op=document.getElementById("moodOpen");
return{src:abs(a.currentSrc||a.src),title:t?t.textContent:document.title,
show:sh?sh.textContent.split(" \\u00B7 ")[0]:"Mood radio",
cover:cv?cv.src:"",href:op?abs(op.getAttribute("href")):window.location.href,
pos:a.currentTime||0};}
return{src:abs(a.currentSrc||a.src),title:document.title,show:"",
cover:"",href:window.location.href,pos:a.currentTime||0};}
function playingEl(){if(miniAudio&&!miniAudio.paused)return miniAudio;
if(sourceEl&&!sourceEl.paused)return sourceEl;return null}
function paint(){
if(!bar)return;
var show=!!(state&&state.src)&&(!sourceEl||!sourceVisible||!!playingEl()&&sourceEl===miniAudio);
bar.hidden=!show;document.body.classList.toggle("mini-on",show);
if(!show)return;
mCover.src=state.cover||(root+"favicon.png");mCover.alt="";
mTitle.textContent=state.title||"ChanaUnleashed";mTitle.href=state.href||"#";
mShow.textContent=state.show||"";
var on=!!playingEl();
mToggle.innerHTML=on?"&#10073;&#10073;":"&#9654;";
mToggle.setAttribute("aria-label",on?"Pause":"Play / resume");
mToggle.setAttribute("aria-pressed",on?"true":"false");}
function watch(el){
if(observer)observer.disconnect();
sourceEl=el;sourceVisible=true;
if(el&&"IntersectionObserver" in window){
observer=new IntersectionObserver(function(es){es.forEach(function(e){
sourceVisible=e.isIntersecting;paint();});},{threshold:0.12});
observer.observe(el);}paint();}
function remember(a){
if(!state)return;state.pos=a.currentTime||state.pos||0;state.ts=Date.now();
ssave(KEY,state);}
document.addEventListener("play",function(e){
var a=e.target;if(!a||a.tagName!=="AUDIO"||a===miniAudio)return;
if(endTimer){clearTimeout(endTimer);endTimer=null;}
state=describe(a);ssave(KEY,state);watch(a);paint();
},true);
document.addEventListener("pause",function(e){
var a=e.target;if(!a||a.tagName!=="AUDIO")return;
if(state&&abs(a.currentSrc||a.src)===state.src){remember(a);paint();}
},true);
document.addEventListener("timeupdate",function(e){
var a=e.target;if(!a||a.tagName!=="AUDIO"||!state)return;
if(abs(a.currentSrc||a.src)!==state.src)return;
var now=Date.now();if(now-lastSave>3000){lastSave=now;remember(a);}
},true);
document.addEventListener("ended",function(e){
var a=e.target;if(!a||a.tagName!=="AUDIO")return;
if(state&&abs(a.currentSrc||a.src)===state.src){
endTimer=setTimeout(function(){state=null;sclear(KEY);
if(miniAudio){miniAudio.pause();miniAudio.removeAttribute("src");}
watch(null);paint();},900);}
},true);
if(mToggle)mToggle.addEventListener("click",function(){
if(!state)return;
var on=playingEl();
if(on){on.pause();remember(on);paint();return;}
if(sourceEl&&sourceEl!==miniAudio&&abs(sourceEl.currentSrc||sourceEl.src)===state.src){
var p=sourceEl.play();if(p&&p.catch)p.catch(function(){});
setTimeout(paint,60);return;}
if(abs(miniAudio.currentSrc||miniAudio.src)!==state.src){
miniAudio.src=state.src;
miniAudio.addEventListener("loadedmetadata",function once(){
miniAudio.removeEventListener("loadedmetadata",once);
if(state.pos>3&&miniAudio.duration&&state.pos<miniAudio.duration-5)
miniAudio.currentTime=state.pos;});}
var pr=miniAudio.play();if(pr&&pr.catch)pr.catch(function(){});
watch(miniAudio);sourceVisible=false;setTimeout(paint,60);});
if(mClose)mClose.addEventListener("click",function(){
if(sourceEl&&sourceEl!==miniAudio)sourceEl.pause();
if(miniAudio)miniAudio.pause();
state=null;sclear(KEY);watch(null);paint();});
window.addEventListener("pagehide",function(){
var on=playingEl()||sourceEl;if(on&&state)remember(on);});
/* Restore after navigation: paused resume bar, no autoplay. If this
   page already holds the same episode player, stay hidden until it
   scrolls away. */
if(state&&state.src){
var match=null;
document.querySelectorAll("audio").forEach(function(a){
if(a!==miniAudio&&abs(a.currentSrc||a.src)===state.src)match=a;});
if(match)watch(match);else{sourceEl=null;sourceVisible=false;paint();}
}else paint();
/* ---- Install app (only when browser offers it) + offline ---- */
var installBtn=document.getElementById("installBtn"),
installDismiss=document.getElementById("installDismiss"),deferred=null;
var dismissed=false;
try{dismissed=!!localStorage.getItem("cu-install-dismissed")}catch(e){}
window.addEventListener("beforeinstallprompt",function(e){
e.preventDefault();deferred=e;
if(!dismissed&&installBtn){installBtn.hidden=false;
if(installDismiss)installDismiss.hidden=false;}});
if(installBtn)installBtn.addEventListener("click",function(){
if(!deferred)return;deferred.prompt();
if(deferred.userChoice)deferred.userChoice.then(function(){
deferred=null;installBtn.hidden=true;
if(installDismiss)installDismiss.hidden=true;});});
if(installDismiss)installDismiss.addEventListener("click",function(){
try{localStorage.setItem("cu-install-dismissed","1")}catch(e){}
installBtn.hidden=true;installDismiss.hidden=true;});
window.addEventListener("appinstalled",function(){
if(installBtn)installBtn.hidden=true;
if(installDismiss)installDismiss.hidden=true;});
var offBar=document.getElementById("offlineBar");
function paintOnline(){if(offBar)offBar.hidden=navigator.onLine;}
window.addEventListener("online",paintOnline);
window.addEventListener("offline",paintOnline);paintOnline();
if("serviceWorker" in navigator&&
(window.location.protocol==="https:"||window.location.hostname==="localhost")){
window.addEventListener("load",function(){
navigator.serviceWorker.register(root+"sw.js",{scope:root})
.catch(function(){});});}
})();</script>"""

CSS = """
:root{--bg:#0d0b08;--card:#1a160f;--card2:#221c12;--text:#f5efe3;--muted:#c9b995;
--gold:#d4a72c;--gold2:#f2c94c;--border:#3a2f1a}
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;background:var(--bg);
color:var(--text);line-height:1.65}
a{color:var(--gold2)}
a:focus-visible{outline:3px solid var(--gold2);outline-offset:2px}
@media(pointer:fine){body,a,button,label,select{cursor:url("data:image/webp;base64,UklGRg4LAABXRUJQVlA4TAELAAAvJIAHEDVRzv5/ceNow8zMjCdmZmbmLO+aLYpxxNJYGuGgWCMGMzOEmZnTyFwMLXwLkEoJ9OK7CpujO03FC0d1krvqyTlNuAfKAgCWEaysbWvQQRu3QZM0STF+tm1bx93r+zQbR+Nmm5KtbWsbSUXN3SPGWQ9pyt2rqC30NuI1hCz8QfpJn5gVScYwp5mZmRloQZJt2rbu5rVt28+2bdu2bdv8sm3btm37YI85cgKwUglcqiAOl8NT0/ZAlpb9oQBaBYtXsMLKMmK4HxOcFuf6smQg5CVWKm25VJGAVpUXywGooRvnC/di/6cCRJNl4pJWXUx+20H33E1QW2wdgAz3yWwoM863gryIBFaq6IPyuq8hleFwIUqLSECrgDbZXp6iHgzF/1oFQA5cr6ECAMQAd0uk4dW/DNaHEWBUlQHISCd0yptT+cWHI1Gmp/DBaJaMgwygVH2nmE8XWXOzAIwGAFQRzl6ejUUzSn4+J+0TIYGVOoAikim+7rMJacuMZcdnGW/PY3EZZsFKHYAErtcwgKor4iz5GGUACKTRkhFanfjuuO5TlmXUeDlCaOinoeD8whE0F+tApezGxhgRukd1S4eYs32IFg8rV4AS4tBcWhTjP0LSekvJx0Owtl5eiGhwUInTE8w9qZfKXfDHWlW5gvFC414XCfRJ5WmvZ7kCoAi/jPZO1TqfN7ZAEUC1HMAwICzpK15JLyU0HlaRwKXKLJjVEbPsQDbyI0IS78gr/HEkx/1k7ALbsm0LFflOZJtDCKBVSwDk7yerXflCvZWoKTa6z/y/BqBUfgfL6Xnn/tMR0aooVhAwYqhHk+9shm3EhWhJr6UdNrM6CnKxYpjjQ1OtbgCKI7EL2IWwWF17iEKMFWXJWGj3C2tpFIESCtK7zD+zGFp9KxTX4It0iseQf7uiNUeBtGY6Zg+/paLtseupm7QaLI1+lT/i7GH599FpORIydgnyxQannbsWWOu94X7bDAxwYvUaeS9K6KXTBRMq/58KKK3BPApP3QS1Ij7MksPjJroTcIrmqjFefoz1v+EU3nPDLPAhboh061II4KRBtLM60pPNpbOEtr856GL8wqzM9/KSJt4/EYTngWhndaLV6sin/d0fZ4M+7tMrfgOKf0tA6zqTJz8YeHkm0BzzI3pL8FuvWhcS0CqhAga7pfwhS0PjWRHDKvg3TfByEB42GggRdfM89LzVO43W+gPvpi+3BsuIS8krQdz0WhP9ON4gB+McHDUtEcVIHr+3+g++TSc75SpQG4JdgZYr/J0zLc3pPHp6UvZ9y24JK3MO2vtFmhOTNL4fO/qsfM226PtCqKolsjpuhXRdrr7tV5c9cqfr7/83mfWQQsfa3IbMwZcnqmG9KPv8g6GfE1kWPazh49Vf7Q5mlybLYeAIT98JtiJrr8MbAy5GtuGUyGRUPmOwE3QxPr7H9ejkrMVeOPJOCpGrqJlSXQqOsLs+IAV9/W4c9/AVR758p/0ev8TqX4lZETBJdu1s+0J9osxvFkplLo2DGpyxwNciaqfZGtQueK/gh8Y6B7V029o3ag0g2Pc35GAclhmYEfxLCRz0oeb5TQR7zYn7/m+9su9PZnxorCxyRoTt3RN1W4RGfw+xIR3d245+QbP/q/c55JVbMdWr2QNlugr7z7hS9xWqLAZEU4jk1MbdfzrpyH8tm9jnivgCCRwOnMjpb47gJKmjf82iXRog/+mWfWzf7H8zjDMuqXwwbrUv0/efSH527Z+Plot+e8SDySfyxZ4Aa0wRIaNqY3oq4fec/cQ3FBevOePZS6Lx0AilsnTVsNLRupKDR24+8pXLfnrYI/8+UGqStzgb6+2cHj8UpJRxAJ7ZNf1zcOfxLMD1er/q0+/1HZ0/5RnJvPRvNvCtb2Pyt6u2POfSX590y7HPDCX7piZtMoS3IkWc76HWGJx6ZXXqsWte8dTmVSl3bo5GaGKkF7HWxHgweO7U9Xu/cf5PT3jw7/tpz76KcQTbrqGnbmn4o/XSe7t/9L12MEMBtC7o+WC+uOq15p+WT0OmVCS5dkpQM+HswFXHLjt53x2aB7smxplCWoiwUE40xnBtfJpJ20HQd2K6NZjP5VEjiYAXMbFRYqTfqTt74YQ9N7vnxFdCPOMxNNvnVjGNeb76TU/15vEvsx+9Ogl4G8wmNXxX/133a8AJVdpbV7SwiMiln05p0JEIA28RwBSxgQK8LSpRUcrkoT7X40OnRxVElmBJbAEpecKQLPF2WhDSkra3jUKtuMcCfhPZjTmRl3X/5Wp/2vnVB94YAQKMqqvk+eYJwyBB8rCQlvCqDUGMCZRLWo73giMk+DIwmWMD3JfVMU+doBYzLywOOJsZR6lEmSXFkSEZoNQWe+jkq1D/cEMAejgLnHGNp9GZnBvGXDJNqnvwd+4mqMFp25P4mDM1ebTUwO4xm9EFcaV5esTkY+YF4/VMT86M55mRMsJ3XMu1Exfc8Ja2K2uxzpZvhFQoxFwmIEHKplpNrabfYGmsvQnpTEC7ShivioJfcLSODsSu/+DWyxW1ZqDssqJeBHxeioR1TgGeJTsoFxjRUsj5eCmIMtVjlHHt4NaVmqs6zDw0oqiCjYSrnN35Ckp4Lwd6mHsh6ZFSYWohIGKtc5/qijA1vkqOTxYBcWlU3Qv7+fnqmnROUydFuZR0TYCKm2xxHV07QhYbzkG2jBSMEigBU0qCFcjZhH69zdz1HCxFZ4Eo50IlkrBcD1PCKcPiTXZtcThXlyZ0M1PjTJYmvqN5+MrK2EuAURWOc8vRNGu/IHxOuSqL5qpU+4ywOQtbEiZF0RpJa2I6l7ql4tIhczPxyE0fuO2uLzxzw+tsvtOpIhEhDOVI2JkoixAF5eBjFDe8rqjmBtO1rOi7FKv2P2m98MlIrCn+1yrI3fRqM+7zh9165ll1FJ2x462pzBlm52+ltn9SyT7yjjS9Q4Q84QIy8vL62AmP/OXIF2508v3f2rpcoEJC1IHZXOprDHQmNf7T2/pXJHTWYTOY1hY20r3oUktsWz8+2866oSqBSxXc2TsbQQ2aT/X90zz1/KdFNbnAe4XbL21/q/PiBw3iMDdqbWFMxKEUUJmXrzp28HNX7H/xboc+8bct64VgFfrXr4Tggth2ovDEe4d2fNJzH/Zw3leDz51+6vPS2X8NQba+3nhsZwTkv/EsuFiU+LdD7zksFx391FMXPtIei4z1aSq/VeWVr+KiO+uXUU9iBtrhgTKMKg3VlYs4+enfQ/HcjXHugz9G/byPjjIIh+TRUxoRm7NoPV3EK5+3RfN9WkIDkbpQ5gOTt51//LskT7yhec+ORz9/ezoIMKrKqE/yofozwSeeXlI2omnnZj4LrZcpSAOb6FqHhFdi6eiYtIhYeWwtsK5SG6/e9dw1JzZdNmevA3rPhS0xWtnEBiMl0TalPNhBOUoZQi/ILrbBRacHDqWzX7/9EhgGogqindUhTtVJvGJaAiCiz2hRh9ONf4/7jW9Dwfw0ba13Bi16fcS5L45Y9mwihk86ffKEy6aPRHT6sF3CI27tPxK18omsY0/3l95z/Za8HI32m9zC+CC01L+yd+iXjtpv0weltfIxlc8rw6MgAKMBzIJZHd2TfFexyO6v8fmeag/rEMZajDP63KAeT+2143EfZsbwhTEa/MkA93szdXp/eCbvIYFZNwlAU5AnDQmcNCTwavP3C9D9U+72fNOnvd92MGDKiKHpiEbnmvVJvgWbbQnhok4Da6p1vAdv0ruyebY5VgEA") 18 1,auto}
input,textarea{cursor:text}}
.king-greeting{color:var(--gold2);font-weight:800;letter-spacing:.04em;margin-bottom:.4rem}
.king-vision{color:var(--gold2);font-style:italic;font-weight:700;margin-top:.9rem}
.mood-picker{background:var(--card);border:1px solid var(--border);
border-top:4px solid var(--gold);border-radius:16px;padding:1rem 1.15rem 1.1rem;
margin:0 0 1.4rem}
.mood-picker h2{margin:0 0 .15rem;font-size:1.25rem;color:var(--text)}
.mood-picker .mood-choose{font-weight:800;color:var(--gold2);margin:0 0 .7rem}
.mood-chips{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center}
.mood-chip{background:var(--card);border:1px solid var(--border);border-radius:999px;
padding:.32rem .85rem;color:var(--text);text-decoration:none;font-weight:700;font-size:.92rem}
.mood-chip:hover{border-color:var(--gold);color:var(--gold2)}
.daily-wonder{display:grid;grid-template-columns:110px 1fr;gap:1.1rem;align-items:center;
background:var(--card);border:1px solid var(--border);border-radius:14px;padding:1rem;margin-bottom:1.6rem}
.daily-wonder .cover{border-radius:10px}
.daily-wonder h2{margin:0 0 .25rem;font-size:1.05rem}
.daily-wonder .feat-title{font-size:1.2rem;font-weight:900;line-height:1.25}
.daily-wonder .feat-title a{color:var(--text);text-decoration:none}
.daily-wonder .feat-title a:hover{color:var(--gold2)}
@media(max-width:640px){.daily-wonder{grid-template-columns:84px 1fr}}
header{border-bottom:1px solid var(--border);background:#120e07}
.bar{max-width:1100px;margin:0 auto;padding:1rem 1.25rem;display:flex;flex-wrap:wrap;
gap:.75rem;justify-content:space-between;align-items:center}
.brand{font-weight:900;font-size:1.35rem;color:var(--gold2);text-decoration:none;letter-spacing:.02em}
nav a{margin-left:1.25rem;color:var(--muted);text-decoration:none;font-weight:600}
nav a:hover{color:var(--text)}
main{max-width:1100px;margin:0 auto;padding:2.25rem 1.25rem 3rem}
h1{font-size:clamp(1.8rem,5vw,2.6rem);line-height:1.15;margin-bottom:.6rem}
h2{font-size:1.45rem;margin:2.25rem 0 1rem;color:var(--gold2)}
.subtitle{color:var(--muted);max-width:760px;margin-bottom:1.75rem}
.home-hero{position:relative;border:1px solid var(--border);border-radius:18px;overflow:hidden;
padding:2.2rem 2rem;margin-bottom:1.75rem;
background:radial-gradient(rgba(212,175,55,.14) 1px,transparent 1.6px) 0 0/22px 22px,#14100a}
.home-hero::before{content:"";position:absolute;inset:0;
background:url("king-gold.jpg") right center/cover no-repeat;opacity:.55}
.home-hero::after{content:"";position:absolute;inset:0;
background:linear-gradient(90deg,rgba(13,11,8,.96) 0%,rgba(13,11,8,.88) 45%,rgba(13,11,8,.25) 75%,rgba(13,11,8,.05) 100%)}
.home-hero>*{position:relative;z-index:1;max-width:640px}
.home-hero .subtitle{color:#e9e0cd}
.home-hero .notes{margin-bottom:0}
@media(max-width:640px){.home-hero{padding:1.5rem 1.1rem}
.home-hero::before{background-position:center top;background-size:cover;opacity:.4}
.home-hero::after{background:linear-gradient(180deg,rgba(13,11,8,.55) 0%,rgba(13,11,8,.94) 55%)}}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:1.1rem}
.card{background:var(--card);border:1px solid var(--border);border-radius:14px;
padding:1rem;display:flex;flex-direction:column;gap:.6rem;text-decoration:none;color:var(--text)}
.card:hover{border-color:var(--gold)}
.cover{width:100%;aspect-ratio:1/1;object-fit:cover;border-radius:10px;background:#000}
.card-title{font-weight:800;font-size:1.02rem;line-height:1.3}
.card-meta{font-size:.88rem;color:var(--muted)}
.hero{display:grid;grid-template-columns:minmax(180px,300px) 1fr;gap:1.75rem;align-items:start}
@media(max-width:640px){.hero{grid-template-columns:1fr}.grid{grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:.8rem}.card{padding:.7rem}}
audio{width:100%;margin:1.25rem 0}
.notes{max-width:760px;color:#e9e0cd}
.notes p{margin:0 0 1rem}
.notes ul,.notes ol{margin:0 0 1rem 1.4rem}
.back{color:var(--muted);text-decoration:none;display:inline-block;margin-bottom:1.1rem}
.btn{display:inline-block;background:var(--gold);color:#171106;font-weight:800;
padding:.65rem 1.3rem;border-radius:10px;text-decoration:none;border:1px solid var(--gold)}
.btn:hover{background:var(--gold2)}
.btn-outline{background:transparent;color:var(--gold2)}
.btn-outline:hover{background:var(--card2);color:var(--gold2)}
.btn-youtube{background:linear-gradient(180deg,#b30000,#7a0000);color:#ffe600;
border:3px solid #ffe600;padding:1rem 2rem;font-size:1.22rem;font-weight:900;
border-radius:14px;box-shadow:0 8px 24px rgba(200,0,0,.45);letter-spacing:.01em;
text-decoration:underline;text-underline-offset:4px;text-decoration-thickness:2px}
.btn-youtube:hover{background:linear-gradient(180deg,#990000,#660000);color:#ffe600}
.actions{display:flex;flex-wrap:wrap;gap:.55rem;margin:.55rem 0 1rem;align-items:stretch}
.actions .btn{flex:1 1 auto;text-align:center;padding:.6rem .9rem}
.actions-top{display:flex;gap:.7rem;margin:1rem 0 .55rem;align-items:stretch}
.actions-top .btn{flex:1 1 0;display:inline-flex;align-items:center;justify-content:center;
text-align:center;padding:1rem .6rem;font-size:1.22rem;font-weight:900;border-radius:14px}
.actions-top .btn-google{border:3px solid var(--gold);color:var(--gold2)}
.actions-top .btn-google:hover{background:var(--card2);color:#ffe08a}
@media(max-width:640px){.actions-top{gap:.5rem}
.actions-top .btn{font-size:1.02rem;padding:.95rem .35rem}}
.share{display:flex;flex-wrap:wrap;gap:.55rem;align-items:center;margin:1.5rem 0}
.share span{color:var(--muted);font-weight:700;margin-right:.2rem}
.share a,.share button{background:var(--card);color:var(--text);border:1px solid var(--border);
border-radius:999px;padding:.45rem .95rem;text-decoration:none;font-weight:700;font-size:.92rem;cursor:pointer;font-family:inherit}
.share a:hover,.share button:hover{border-color:var(--gold);color:var(--gold2)}
.share-big{display:flex;flex-wrap:wrap;gap:.45rem;align-items:stretch;margin:.25rem 0 1rem}
.share-big .share-main{flex:1.6 1 170px;background:var(--gold);color:#171106;border:2px solid var(--gold);
border-radius:12px;padding:.7rem 1.1rem;font-weight:900;font-size:1.02rem;cursor:pointer;
font-family:inherit;box-shadow:0 6px 20px rgba(0,0,0,.35)}
.share-big .share-main:hover{background:var(--gold2)}
.share-big a,.share-big .share-copy{flex:1 1 104px;background:transparent;color:var(--gold2);
border:2px solid var(--gold);border-radius:12px;padding:.6rem .8rem;text-decoration:none;
font-weight:800;font-size:.94rem;cursor:pointer;font-family:inherit;display:inline-flex;align-items:center;justify-content:center;text-align:center}
.share-big a:hover,.share-big .share-copy:hover{background:var(--card2);color:#ffe08a}
@media(max-width:640px){.share-big .share-main{flex:1 1 100%;font-size:1.08rem;padding:.85rem}
.share-big a,.share-big .share-copy{flex:1 1 21%;padding:.55rem .2rem;font-size:.84rem}}
.notes a{color:var(--gold2);font-weight:700;text-decoration:underline;text-underline-offset:3px;overflow-wrap:anywhere}
.notes a:hover{color:#ffe08a}
.prevnext{display:grid;grid-template-columns:1fr 1fr;gap:1rem;margin:2.5rem 0 0;max-width:900px}
.prevnext a{background:var(--card);border:1px solid var(--border);border-radius:12px;padding:1rem;
text-decoration:none;color:var(--text);display:flex;flex-direction:column;gap:.35rem}
.prevnext a:hover{border-color:var(--gold)}
.prevnext .pn-label{color:var(--gold2);font-weight:800;font-size:.88rem;text-transform:uppercase;letter-spacing:.04em}
.prevnext .pn-title{font-weight:700;line-height:1.35}
.prevnext .pn-next{text-align:right}
@media(max-width:640px){.prevnext{grid-template-columns:1fr}.prevnext .pn-next{text-align:left}}
.disclosure{background:var(--card2);border:1px solid var(--border);border-radius:12px;
padding:1rem 1.15rem;max-width:760px;margin:1.5rem 0;color:var(--muted);font-size:.93rem}
footer{border-top:1px solid var(--border);color:var(--muted);font-size:.88rem;
padding:2rem 1.25rem;text-align:center}
footer p{max-width:820px;margin:0 auto .6rem}
.toolbar{display:flex;flex-wrap:wrap;gap:.7rem;align-items:center;margin:1.25rem 0 1.75rem}
.searchbox{flex:1 1 260px;background:var(--card);border:1px solid var(--border);border-radius:12px;
color:var(--text);padding:.8rem 1rem;font-size:1rem;font-family:inherit}
.searchbox::placeholder{color:var(--muted)}
.searchbox:focus{outline:3px solid var(--gold2);outline-offset:1px;border-color:var(--gold)}
.sortbtn{background:var(--card);color:var(--gold2);border:1px solid var(--border);border-radius:12px;
padding:.8rem 1.1rem;font-weight:800;cursor:pointer;font-family:inherit;font-size:.95rem}
.sortbtn:hover{border-color:var(--gold)}
#toTop{position:fixed;right:1rem;bottom:calc(78px + env(safe-area-inset-bottom));z-index:20;background:var(--gold);color:#171106;
border:1px solid var(--gold);border-radius:999px;padding:.7rem 1rem;font-weight:900;cursor:pointer;
font-family:inherit;display:none;box-shadow:0 6px 20px rgba(0,0,0,.45)}
#toTop:hover{background:var(--gold2)}
[hidden]{display:none!important}
.badges{display:flex;flex-wrap:wrap;gap:.45rem}
.badge{background:var(--card2);border:1px solid var(--border);color:var(--gold2);border-radius:999px;
padding:.18rem .65rem;font-size:.8rem;font-weight:800}
.pick{background:var(--card);border:1px solid var(--border);border-radius:14px;padding:1.1rem;
display:flex;flex-direction:column;gap:.55rem}
.pick:hover{border-color:var(--gold)}
.pick-img{display:block;width:100%;height:180px;object-fit:contain;background:#fff;
border-radius:10px;padding:.5rem;box-sizing:border-box}
.topic{display:inline-block;background:var(--card);border:1px solid var(--border);border-radius:999px;
padding:.5rem 1rem;margin:0 .45rem .7rem 0;text-decoration:none;font-weight:800}
.topic:hover{border-color:var(--gold)}
/* Soft light brand tints for share buttons: less yellow overall, labels
   stay on every button so colour is never the only cue. Dark text on the
   light tints keeps contrast high. Main Share stays gold; YouTube red/
   yellow stays the only strong button. */
.share-big a.share-whatsapp{background:#d9f2df;border-color:#7fc98f;color:#14532d}
.share-big a.share-facebook{background:#dbeafe;border-color:#8db4ec;color:#123a6e}
.share-big a.share-x{background:#e9e9e9;border-color:#b5b5b5;color:#161616}
.share-big a.share-threads{background:#ececec;border-color:#bcbcbc;color:#262626}
.share-big .share-tiktok{background:linear-gradient(120deg,#d7f4f6,#fde3ec);
border-color:#9fd3d8;color:#274046}
.share-big .share-instagram{background:linear-gradient(120deg,#fde2f0,#e6dcfb);
border-color:#e3a8c8;color:#6d214f}
.share-big .share-copylink{background:#f7e7bd;border-color:#d9b95c;color:#5c4300}
.share-big a.share-whatsapp:hover,.share-big a.share-facebook:hover,
.share-big a.share-x:hover,.share-big a.share-threads:hover,
.share-big .share-tiktok:hover,.share-big .share-instagram:hover,
.share-big .share-copylink:hover{filter:brightness(1.06);color:inherit}
.share-big a.share-pinterest{background:#fde3e6;border-color:#e8a0ab;color:#7a1220}
.share-big a.share-bluesky{background:#e0efff;border-color:#93c2f2;color:#0b4a8a}
.share-big a.share-reddit{background:#ffe8db;border-color:#f0b48f;color:#7a2e08}
.share-big .share-medium{background:#e6e6e6;border-color:#b0b0b0;color:#1a1a1a}
.share-big a.share-telegram{background:#e1f3fb;border-color:#93cfe8;color:#0b4a63}
.share-big a.share-linkedin{background:#e3edf7;border-color:#9db9d4;color:#0a3a5c}
.share-big a.share-email{background:#efe7fb;border-color:#c4aee0;color:#45256e}
.share-big a.share-pinterest:hover,.share-big a.share-bluesky:hover,
.share-big a.share-reddit:hover,.share-big .share-medium:hover,
.share-big a.share-telegram:hover,.share-big a.share-linkedin:hover,
.share-big a.share-email:hover{filter:brightness(1.06);color:inherit}
/* Per-show soft accent shades (light tint only, dark background kept) */
.show-health{--accent:#7fd08a;--accent-soft:rgba(80,180,100,.15);--accent-text:#bdeec4}
.show-bedtime{--accent:#b79ced;--accent-soft:rgba(140,110,220,.17);--accent-text:#ddd0ff}
.show-night{--accent:#7aa7e8;--accent-soft:rgba(50,90,180,.22);--accent-text:#c3d9ff}
.show-mind{--accent:#5fc9c0;--accent-soft:rgba(50,170,160,.15);--accent-text:#b8efe9}
.show-wonder{--accent:#f2a65a;--accent-soft:rgba(230,140,50,.15);--accent-text:#ffd9ae}
.show-money{--accent:#c9d66b;--accent-soft:rgba(170,190,70,.15);--accent-text:#e6efb0}
.show-buddhism{--accent:#eda04b;--accent-soft:rgba(220,140,40,.16);--accent-text:#ffd6a3}
.show-someone{--accent:#f2a7c3;--accent-soft:rgba(230,130,170,.15);--accent-text:#ffd3e2}
.show-spot{--accent:#d98a8a;--accent-soft:rgba(180,85,85,.16);--accent-text:#f2c9c9}
.show-spiritual{--accent:#c4a6e8;--accent-soft:rgba(160,120,220,.16);--accent-text:#e6d7ff}
.show-meditation{--accent:#7fd4d9;--accent-soft:rgba(90,190,200,.15);--accent-text:#c8f2f4}
.card[class*="show-"],.pick[class*="show-"]{border-top:4px solid var(--accent);
background:linear-gradient(180deg,var(--accent-soft),var(--card) 55%)}
.card[class*="show-"]:hover,.pick[class*="show-"]:hover{border-color:var(--accent)}
.card[class*="show-"] .card-title{color:var(--accent-text)}
[class*="show-"] .badge{background:var(--accent-soft);border-color:var(--accent);
color:var(--accent-text)}
.page-head{border:1px solid var(--accent,var(--border));border-top:5px solid var(--accent,var(--gold));
border-radius:16px;padding:1.4rem 1.4rem .6rem;margin-bottom:1.6rem;
background:linear-gradient(180deg,var(--accent-soft,transparent),rgba(0,0,0,0) 75%)}
.page-head h1{color:var(--accent-text,var(--text))}
.page-head .subtitle{margin-bottom:1rem}
.hero.page-head{align-items:start}
.prevnext[class*="show-"] a{border-top:3px solid var(--accent)}
.prevnext[class*="show-"] .pn-label{color:var(--accent-text)}
@media(max-width:640px){.page-head{padding:1rem 1rem .4rem}}
/* Watch/listen first row, lazy YouTube player, takeaways, featured */
.watch-row{align-items:stretch;gap:.45rem;margin:.6rem 0 .45rem}
.watch-row .btn{flex:1 1 0;display:inline-flex;align-items:center;justify-content:center;
text-align:center;padding:.5rem .35rem;font-size:.92rem;border-radius:11px;line-height:1.25}
.watch-row .btn-youtube{flex:1.3 1 0;border-width:2px;padding:.5rem .35rem;font-size:.96rem}
.ep-links{display:flex;gap:.45rem;margin:0 0 1rem;align-items:stretch}
.ep-links .btn{flex:1 1 0;display:inline-flex;align-items:center;justify-content:center;
text-align:center;padding:.5rem .35rem;font-size:.92rem;border-radius:11px;line-height:1.25}
.ep-links .btn-google{border:2px solid var(--gold);color:var(--gold2)}
.ep-links .btn-google:hover{background:var(--card2);color:#ffe08a}
.share-compact{gap:.4rem;margin:.7rem 0 .2rem}
.share-compact .share-main{flex:1.5 1 130px;padding:.48rem .6rem;font-size:.92rem;border-radius:11px}
.share-compact a,.share-compact .share-copy{flex:1 1 76px;padding:.48rem .35rem;
font-size:.88rem;border-radius:11px}
@media(max-width:640px){.watch-row .btn{flex:1 1 42%}
.share-compact .share-main{flex:1 1 100%}
.share-compact a,.share-compact .share-copy{flex:1 1 21%}}
.btn-ytmusic{border:3px solid #ff4e45;color:#ffb3ad}
.btn-ytmusic:hover{background:var(--card2);color:#ffd0cc}
.yt-section{max-width:900px;margin:0 auto 1.5rem}
.yt-lazy{position:relative;aspect-ratio:16/9;background:#000;border:1px solid var(--border);
border-radius:16px;overflow:hidden}
.yt-lazy img{width:100%;height:100%;object-fit:cover;display:block;opacity:.92}
.yt-lazy iframe{width:100%;height:100%;border:0;display:block}
.yt-play{position:absolute;inset:0;width:100%;height:100%;background:rgba(0,0,0,.28);
border:0;color:#ffe600;font-size:3.2rem;font-weight:900;cursor:pointer;font-family:inherit;
display:flex;flex-direction:column;align-items:center;justify-content:center;gap:.4rem;
text-shadow:0 2px 14px rgba(0,0,0,.8)}
.yt-play span{font-size:1.15rem;text-decoration:underline;text-underline-offset:4px}
.yt-play:hover{background:rgba(0,0,0,.15)}
.takeaways{background:var(--card2);border:1px solid var(--border);border-left:5px solid var(--gold);
border-radius:14px;padding:1.1rem 1.3rem;max-width:760px;margin:1.75rem 0}
.takeaways h2{margin:0 0 .6rem;font-size:1.2rem}
.takeaways ul{margin:0 0 0 1.3rem}
.takeaways li{margin:.35rem 0}
.notes h3{color:var(--gold2);font-size:1.12rem;margin:1.6rem 0 .6rem}
.audio-bottom{max-width:760px;margin:2.25rem 0 0}
.audio-bottom h2{margin-bottom:.4rem}
.featured{display:grid;grid-template-columns:minmax(200px,340px) 1fr;gap:1.6rem;align-items:center;
background:linear-gradient(180deg,var(--accent-soft,rgba(212,167,44,.14)),var(--card) 70%);
border:1px solid var(--accent,var(--gold));border-top:5px solid var(--accent,var(--gold));
border-radius:18px;padding:1.4rem;margin:1.75rem 0}
.featured .cover{border-radius:14px}
.featured h2{margin:0 0 .5rem}
.featured .feat-title{font-size:clamp(1.35rem,3.5vw,1.9rem);font-weight:900;line-height:1.2;margin-bottom:.5rem}
.featured .feat-title a{color:var(--text);text-decoration:none}
.featured .feat-title a:hover{color:var(--gold2)}
@media(max-width:640px){.featured{grid-template-columns:1fr;padding:1rem}}
/* Dark/light theme: BOTH sun + moon buttons, active highlighted */
.theme-switch{margin-left:1.25rem;display:inline-flex;gap:.35rem;vertical-align:middle}
.theme-switch button{background:var(--card);border:1px solid var(--border);
border-radius:999px;width:2.4rem;height:2.4rem;font-size:1.05rem;line-height:1;
cursor:pointer;font-family:inherit;opacity:.55;transition:opacity .25s,border-color .25s,box-shadow .25s}
.theme-switch button:hover{border-color:var(--gold);opacity:.9}
.theme-switch button.active{opacity:1;border-color:var(--gold);
box-shadow:0 0 0 2px rgba(212,167,44,.35),0 0 14px rgba(242,201,76,.45)}
#themeSun{animation:sunBlink 3.2s ease-in-out infinite}
#themeMoon{animation:moonDarken 4.4s ease-in-out infinite}
@keyframes sunBlink{0%,100%{filter:brightness(1)}50%{filter:brightness(1.35) drop-shadow(0 0 5px rgba(242,201,76,.8))}}
@keyframes moonDarken{0%,100%{filter:brightness(1)}50%{filter:brightness(.55)}}
html[data-theme="light"]{--bg:#faf6ec;--card:#ffffff;--card2:#f3ead6;--text:#241c0e;
--muted:#6b5a38;--gold:#c9971c;--gold2:#8a6208;--border:#ddd0ae}
html[data-theme="light"] header{background:#fff8ea}
html[data-theme="light"] .notes{color:#3a2f1c}
html[data-theme="light"] .home-hero h1,html[data-theme="light"] .home-hero .subtitle,
html[data-theme="light"] .home-hero .notes{color:#f5efe3}
html[data-theme="light"] .home-hero .notes a{color:#f2c94c}
html[data-theme="light"] .btn-ytmusic{color:#b3261e}
html[data-theme="light"] .btn-ytmusic:hover{color:#8f1d17}
html[data-theme="light"] .topic{color:var(--text)}
html[data-theme="light"] .show-health{--accent-text:#1e6b2e}
html[data-theme="light"] .show-bedtime{--accent-text:#5b3fa8}
html[data-theme="light"] .show-night{--accent-text:#2456a6}
html[data-theme="light"] .show-mind{--accent-text:#0f6f66}
html[data-theme="light"] .show-wonder{--accent-text:#a85a10}
html[data-theme="light"] .show-money{--accent-text:#5f6d14}
html[data-theme="light"] .show-buddhism{--accent-text:#9c5a0e}
html[data-theme="light"] .show-someone{--accent-text:#a83a63}
html[data-theme="light"] .show-spot{--accent-text:#9c3a3a}
html[data-theme="light"] .show-spiritual{--accent-text:#6b3fa0}
html[data-theme="light"] .show-meditation{--accent-text:#0e6b73}
html[data-theme="light"] .share-big a:hover,html[data-theme="light"] .share-big .share-copy:hover,
html[data-theme="light"] .notes a:hover,html[data-theme="light"] .actions-top .btn-google:hover{color:#6d4d05}
html[data-theme="light"] .mood-chip:hover,html[data-theme="light"] .daily-wonder .feat-title a:hover,
html[data-theme="light"] .daily-wonder h2{color:#8a6208}
/* Sakura rain + pile (canvas overlay, never blocks clicks) */
header,main,footer{position:relative;z-index:2}
#sakura{position:fixed;inset:0;width:100%;height:100%;pointer-events:none;z-index:1;opacity:.55}
/* King + Queen matched pairs, divided by person (8 transparent images).
   One random pair per visit; each pair does its own small story with
   still images moving + a prop appearing. Never blocks clicks. */
#royalWalk{position:fixed;left:0;right:0;bottom:80px;height:118px;z-index:14;
pointer-events:none;overflow:visible;transition:opacity .6s}
#royalWalk.near-footer{opacity:.1}
.royal{position:absolute;bottom:0;height:104px;z-index:2;pointer-events:none}
.royal img{height:100%;width:auto;display:block;transform-origin:50% 100%;
transition:transform .35s ease;animation:royalBob .55s ease-in-out infinite alternate;
filter:drop-shadow(0 4px 8px rgba(0,0,0,.45))}
#royalWalk.royal-big .royal img{transform:scale(1.32)}
@keyframes royalBob{from{transform:translateY(0) rotate(-1.5deg)}
to{transform:translateY(-4px) rotate(1.5deg)}}
#royalHeart{position:absolute;bottom:100px;left:calc(50% - 11px);z-index:3;font-size:22px;
color:#e75480;opacity:0;text-shadow:0 2px 8px rgba(0,0,0,.35);
animation:heartPop 26s linear infinite}
.royal-prop{position:absolute;bottom:0;left:50%;z-index:1;opacity:0;pointer-events:none;
transform:translateX(-50%) translateY(14px) scale(.7);transform-origin:50% 100%;
animation:propStory 26s ease-in-out infinite;filter:drop-shadow(0 4px 8px rgba(0,0,0,.4))}
.royal-prop svg{display:block}
.story-royal .prop-royal,.story-beach .prop-beach,
.story-evening .prop-evening,.story-picnic .prop-picnic{animation-name:propStory}
.royal-prop:not(.prop-royal):not(.prop-beach):not(.prop-evening):not(.prop-picnic){display:none}
#royalWalk:not(.story-royal) .prop-royal,#royalWalk:not(.story-beach) .prop-beach,
#royalWalk:not(.story-evening) .prop-evening,#royalWalk:not(.story-picnic) .prop-picnic{display:none}
#royalKing{animation:kingStory 26s linear infinite}
#royalQueen{animation:queenStory 26s linear infinite}
@keyframes kingStory{0%{left:-90px;opacity:0}4%{opacity:1}
34%,68%{left:calc(50% - 118px);opacity:1}
78%{left:calc(50% - 96px)}96%,100%{left:calc(100% + 12px);opacity:1}}
@keyframes queenStory{0%{left:calc(100% + 12px);opacity:0}4%{opacity:1}
34%,68%{left:calc(50% + 30px);opacity:1}
78%{left:calc(50% + 52px)}96%,100%{left:calc(100% + 110px);opacity:1}}
@keyframes propStory{0%,30%{opacity:0;transform:translateX(-50%) translateY(14px) scale(.7)}
40%,68%{opacity:1;transform:translateX(-50%) translateY(0) scale(1)}
78%,100%{opacity:0;transform:translateX(-50%) translateY(10px) scale(.85)}}
@keyframes heartPop{0%,40%{opacity:0;transform:scale(.4) translateY(6px)}
47%,62%{opacity:1;transform:scale(1.15) translateY(0)}
70%,100%{opacity:0;transform:scale(.6) translateY(-10px)}}
/* Home road-divider strip: vehicle drives across ONCE when scrolled into
   view, front-first in whichever direction it travels. Car art faces
   LEFT, bike art faces RIGHT; JS adds .flip when needed. */
.road-strip{position:relative;height:88px;margin:0 0 1.6rem;overflow:hidden;
border-top:1px solid var(--border);border-bottom:1px solid var(--border);
background:linear-gradient(180deg,transparent 62%,rgba(212,167,44,.08) 62%)}
.road-strip::after{content:"";position:absolute;left:0;right:0;bottom:16px;
border-top:3px dashed rgba(212,167,44,.55)}
.road-strip img{position:absolute;bottom:4px;left:-270px;height:76px;width:auto;
max-width:240px;object-fit:contain;pointer-events:none;
filter:drop-shadow(0 4px 8px rgba(0,0,0,.45))}
.road-strip img.flip{transform:scaleX(-1)}
.road-strip.drive-ltr img{animation:roadDriveLTR 7.5s linear forwards}
.road-strip.drive-rtl img{animation:roadDriveRTL 7.5s linear forwards}
@keyframes roadDriveLTR{from{left:-270px}to{left:calc(100% + 20px)}}
@keyframes roadDriveRTL{from{left:calc(100% + 20px)}to{left:-270px}}
/* Guestbook (HTML Comment Box) theme fit */
#HCB_comment_box{color:var(--text)}
#HCB_comment_box textarea,#HCB_comment_box input[type="text"]{
background:var(--card);color:var(--text);border:1px solid var(--border);
border-radius:8px;padding:.45rem .6rem;font-family:inherit}
#HCB_comment_box a{color:var(--gold2)}
@media(max-width:640px){.royal{height:80px}
#royalWalk{bottom:76px;height:94px}#royalHeart{bottom:78px;font-size:18px}
.royal-prop svg{transform:scale(.78);transform-origin:50% 100%}
.road-strip{height:76px}.road-strip img{height:64px;max-width:200px}
@keyframes kingStory{0%{left:-70px;opacity:0}4%{opacity:1}
34%,68%{left:calc(50% - 92px);opacity:1}
78%{left:calc(50% - 74px)}96%,100%{left:calc(100% + 10px);opacity:1}}
@keyframes queenStory{0%{left:calc(100% + 10px);opacity:0}4%{opacity:1}
34%,68%{left:calc(50% + 22px);opacity:1}
78%{left:calc(50% + 40px)}96%,100%{left:calc(100% + 86px);opacity:1}}}
/* King parachute (occasional, once per load, 50% chance): King sways
   down from the top, Queen waits at the bottom, heart on landing.
   Overlay only, never blocks clicks/player/buttons. */
#paraKing{position:fixed;inset:0;z-index:15;pointer-events:none;opacity:0;
visibility:hidden;transition:opacity .8s ease}
#paraKing.para-go{opacity:1;visibility:visible}
#royalWalk.para-hide{opacity:0}
.para-king-wrap{position:absolute;top:0;left:60%;width:158px;text-align:center;
transform:translateY(-240px)}
#paraKing.para-go .para-king-wrap{animation:paraDrop 9s ease-in-out forwards}
.para-sway{animation:paraSway 2.6s ease-in-out infinite alternate;
transform-origin:50% 0}
.para-sway svg{display:block;margin:0 auto}
.para-sway img{height:98px;width:auto;display:block;margin:-14px auto 0;
filter:drop-shadow(0 4px 8px rgba(0,0,0,.45))}
.para-queen{position:absolute;bottom:80px;right:9%;height:96px;width:auto;
filter:drop-shadow(0 4px 8px rgba(0,0,0,.45))}
.para-heart{position:absolute;bottom:104px;right:calc(9% + 34px);font-size:26px;
color:#e75480;opacity:0;text-shadow:0 2px 8px rgba(0,0,0,.35)}
#paraKing.para-go .para-heart{animation:paraHeart 9s linear forwards}
@keyframes paraDrop{0%{transform:translate(0,-240px)}
88%,100%{transform:translate(-7vw,calc(100vh - 222px))}}
@keyframes paraSway{from{transform:rotate(-6deg) translateX(-9px)}
to{transform:rotate(6deg) translateX(9px)}}
@keyframes paraHeart{0%,86%{opacity:0;transform:scale(.4) translateY(8px)}
93%,100%{opacity:1;transform:scale(1.2) translateY(0)}}
@media(max-width:640px){.para-king-wrap{left:52%;width:128px}
.para-sway svg{width:128px;height:auto}.para-sway img{height:80px}
.para-queen{right:5%;height:80px}.para-heart{right:calc(5% + 26px);bottom:88px}
@keyframes paraDrop{0%{transform:translate(0,-210px)}
88%,100%{transform:translate(-9vw,calc(100vh - 192px))}}}
@media(prefers-reduced-motion:reduce){#sakura,#royalWalk,.road-strip,#paraKing{display:none}
#themeSun,#themeMoon{animation:none}}
/* ===== ONE BUTTON SYSTEM (Chanaka rule Dec 30): every button same
   shape, same tech. One shared shape/size/tap-target; only colours
   differ per purpose. All option rows auto-arrange by browser width
   (responsive grid, compact). Share-button pastel grid is the model.
   YouTube red/yellow prominence re-asserted after the shared rules. */
:root{--btn-radius:12px;--btn-min-h:44px;--btn-pad:.55rem .9rem}
.btn,.share-big a,.share-big button,.mood-chip,nav.main-nav a,.bottom-menu a,
.sortbtn,.topic,.fav-btn,.sleep-btn,.radio-btn,.back,#toTop,
.theme-switch button,.continue-btn,.fav-clear,.quiz-btn,.quote-btn,.mini-btn,.install-btn,
.translate-btn,.translate-lang{
border-radius:var(--btn-radius);min-height:var(--btn-min-h);
display:inline-flex;align-items:center;justify-content:center;gap:.4rem;
padding:var(--btn-pad);font-family:inherit;font-weight:800;font-size:.95rem;
line-height:1.25;text-align:center;text-decoration:none;cursor:pointer;
border:2px solid var(--border);transition:filter .15s,border-color .15s,background .15s}
.btn:hover,.share-big a:hover,.share-big button:hover,.mood-chip:hover,
nav.main-nav a:hover,.bottom-menu a:hover,.sortbtn:hover,.topic:hover,.translate-btn:hover,.translate-lang:hover,
.fav-btn:hover,.sleep-btn:hover,.radio-btn:hover,.back:hover,
.quiz-btn:hover,.quote-btn:hover,.mini-btn:hover,.install-btn:hover{filter:brightness(1.07)}
button:focus-visible,a:focus-visible{outline:3px solid var(--gold2);outline-offset:2px}
/* Top nav: real pill buttons, easy clicking, wrap by width */
.bar nav.main-nav{display:flex;flex-wrap:wrap;gap:.45rem;align-items:center;justify-content:flex-end}
nav.main-nav a{margin-left:0;background:var(--card);color:var(--text);padding:.5rem .85rem}
.bar-top .translate-btn{background:var(--card);color:var(--text);padding:.35rem .6rem;border-color:var(--gold)}
.bar-top .translate-btn:hover{border-color:var(--gold);color:var(--gold2)}
nav.main-nav a:hover{border-color:var(--gold);color:var(--gold2)}
.theme-switch{margin-left:0}
.theme-switch button{width:44px;height:44px;padding:0;font-size:1.05rem;background:var(--card)}
/* Option rows: responsive equal grid, compact at every width */
.share-big{display:grid;grid-template-columns:repeat(auto-fit,minmax(104px,1fr));gap:.45rem}
.share-big .share-main{grid-column:span 2}
.share-compact{grid-template-columns:repeat(auto-fit,minmax(82px,1fr))}
.actions,.watch-row,.ep-links{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:.45rem}
.actions .btn,.watch-row .btn,.ep-links .btn{width:100%}
.actions-top{display:grid;grid-template-columns:1fr 1fr;gap:.55rem}
.actions-top .btn{width:100%}
.mood-chips{display:grid;grid-template-columns:repeat(auto-fit,minmax(108px,1fr));gap:.45rem}
.mood-chip{width:100%;color:#241c0e}
.mood-tired{background:#e3defc;border-color:#b3a6e8}
.mood-stressed{background:#d9f2df;border-color:#7fc98f}
.mood-curious{background:#fdeeda;border-color:#f0bd85}
.mood-sad{background:#dbeafe;border-color:#8db4ec}
.mood-happy{background:#fdf3c4;border-color:#e3cf6b}
.mood-chip.active{outline:3px solid var(--gold);outline-offset:1px}
@media(max-width:640px){nav.main-nav a{padding:.45rem .65rem;font-size:.88rem}
.actions-top .btn{font-size:1rem;padding:.8rem .35rem}
.share-big{grid-template-columns:repeat(auto-fit,minmax(82px,1fr))}
.share-big .share-main{grid-column:1/-1}
.actions,.watch-row,.ep-links{grid-template-columns:repeat(auto-fit,minmax(138px,1fr))}
.mood-chips{grid-template-columns:repeat(auto-fit,minmax(96px,1fr))}
.bar nav.main-nav{justify-content:flex-start}}
/* YouTube prominence kept: big, red/yellow, bold underlined label,
   thick border, never colour-only */
.btn-youtube{background:linear-gradient(180deg,#b30000,#7a0000);color:#ffe600;
border:3px solid #ffe600;padding:.7rem 1rem;font-size:1.08rem;font-weight:900;
text-decoration:underline;text-underline-offset:4px;text-decoration-thickness:2px;
box-shadow:0 8px 24px rgba(200,0,0,.45)}
.btn-youtube:hover{background:linear-gradient(180deg,#990000,#660000);color:#ffe600}
.actions-top .btn{font-size:1.15rem;padding:.95rem .6rem}
.actions-top .btn-google{border:3px solid var(--gold)}
.btn-ytmusic{border:3px solid #ff4e45}
.ep-links .btn-google{border:2px solid var(--gold)}
/* Compact mood box: title + Choose same line, tight padding.
   Mood radio player lives INSIDE this box. */
.mood-picker{padding:.85rem 1rem .95rem;margin:0 0 1.2rem}
.mood-picker h2{margin:0 0 .65rem;font-size:1.18rem;display:flex;flex-wrap:wrap;gap:.5rem;align-items:baseline}
.mood-picker .mood-choose{color:var(--gold2);font-weight:800;font-size:1rem;margin:0}
.mood-radio{margin-top:.8rem;background:var(--card2);border:1px solid var(--border);
border-radius:14px;padding:.8rem}
.mood-radio[hidden]{display:none}
.mood-now{display:flex;gap:.8rem;align-items:center;margin-bottom:.6rem}
.mood-now img{width:64px;height:64px;object-fit:cover;border-radius:10px;flex:0 0 auto}
.mood-now .mood-title{font-weight:900;line-height:1.3}
.mood-now .mood-show{color:var(--muted);font-size:.9rem}
.mood-radio audio{width:100%;margin:.2rem 0 .6rem}
.radio-row{display:grid;grid-template-columns:repeat(auto-fit,minmax(110px,1fr));gap:.45rem}
.radio-btn{background:#f7e7bd;border-color:#d9b95c;color:#5c4300;width:100%}
.radio-open{background:var(--card);color:var(--gold2);border-color:var(--gold)}
/* Favorites heart on tiles + episode page */
.ep-card{position:relative}
.card-link{display:flex;flex-direction:column;gap:.6rem;text-decoration:none;color:var(--text);flex:1}
.fav-btn{background:#fde3ec;border-color:#e8a8c4;color:#8a2450}
.ep-card .fav-btn{position:absolute;top:.55rem;right:.55rem;width:44px;height:44px;
padding:0;font-size:1.25rem;z-index:3;box-shadow:0 3px 10px rgba(0,0,0,.35)}
.fav-btn[aria-pressed="true"]{background:#e75480;border-color:#e75480;color:#fff}
.fav-hero{margin:.2rem 0 .7rem}
.fav-strip,.continue-strip{background:var(--card);border:1px solid var(--border);
border-top:4px solid #e75480;border-radius:14px;padding:.85rem 1rem;margin:0 0 1.2rem}
.continue-strip{border-top-color:var(--gold)}
.fav-strip[hidden],.continue-strip[hidden]{display:none}
.fav-strip h2,.continue-strip h2{margin:0 0 .6rem;font-size:1.1rem}
.strip-row{display:flex;flex-wrap:wrap;gap:.45rem;align-items:center}
.continue-now{display:flex;gap:.8rem;align-items:center;flex-wrap:wrap}
.continue-now img{width:56px;height:56px;object-fit:cover;border-radius:10px}
.continue-btn{background:var(--gold);border-color:var(--gold);color:#171106}
.fav-clear{background:var(--card);color:var(--text)}
/* Sleep timer + resume note on episode audio */
.sleep-timer{display:flex;flex-wrap:wrap;gap:.45rem;align-items:center;margin:.4rem 0 0}
.sleep-timer .sleep-label{font-weight:800;color:var(--gold2)}
.sleep-btn{background:#e3defc;border-color:#b3a6e8;color:#352a6e;min-height:44px}
.sleep-btn[aria-pressed="true"]{background:#6d5bd0;border-color:#6d5bd0;color:#fff}
.sleep-status{color:var(--muted);font-size:.92rem}
.resume-note{color:var(--gold2);font-weight:700;margin:.3rem 0 0}
.back{background:var(--card);color:var(--text);margin-bottom:1.1rem}
html[data-theme="light"] nav.main-nav a{color:var(--text)}
html[data-theme="light"] .radio-open{color:#8a6208}
@media(prefers-reduced-motion:reduce){.btn,.share-big a,.share-big button,
.mood-chip,nav.main-nav a,.bottom-menu a,.fav-btn,.sleep-btn,.radio-btn{transition:none}}

/* ===== BATCH 3 ===== */
/* Night sky (dark: stars + moon glow) / soft sun rays (light).
   Behind sakura canvas (z1) and content (z2); never blocks taps. */
#sky{position:fixed;inset:0;z-index:0;pointer-events:none;overflow:hidden}
#sky::before{content:"";position:absolute;inset:0;opacity:.55;
background-image:
radial-gradient(1.6px 1.6px at 24px 38px,rgba(255,244,200,.95) 50%,transparent 52%),
radial-gradient(1.2px 1.2px at 130px 90px,rgba(255,255,255,.8) 50%,transparent 52%),
radial-gradient(1.8px 1.8px at 210px 160px,rgba(255,230,170,.9) 50%,transparent 52%),
radial-gradient(1.1px 1.1px at 70px 200px,rgba(255,255,255,.7) 50%,transparent 52%),
radial-gradient(1.4px 1.4px at 170px 30px,rgba(220,232,255,.85) 50%,transparent 52%);
background-size:260px 260px,340px 340px,300px 300px,220px 220px,380px 380px}
#sky::after{content:"";position:absolute;top:56px;right:6%;width:54px;height:54px;
border-radius:50%;opacity:.85;
background:radial-gradient(circle at 38% 38%,#fffbe8,#f2e3ae 55%,#d9c27a);
box-shadow:0 0 42px 18px rgba(242,227,174,.26),inset -12px -6px 0 rgba(180,150,80,.35)}
html[data-theme="light"] #sky::before{opacity:.6;
background-image:repeating-conic-gradient(from -20deg at 94% -12%,
rgba(255,190,60,.17) 0deg 6deg,transparent 6deg 15deg);
background-size:auto;
-webkit-mask-image:radial-gradient(75% 62% at 94% 0,#000 25%,transparent 78%);
mask-image:radial-gradient(75% 62% at 94% 0,#000 25%,transparent 78%)}
html[data-theme="light"] #sky::after{top:44px;right:5%;width:62px;height:62px;opacity:.9;
background:radial-gradient(circle at 42% 42%,#fff8d6,#ffd94d 58%,#f5a623);
box-shadow:0 0 52px 24px rgba(255,205,70,.38)}
@media(max-width:640px){#sky::after{width:38px;height:38px;top:118px;right:5%}
html[data-theme="light"] #sky::after{width:44px;height:44px;top:108px}}
/* Crown scroll progress: gold bar + small crown riding it */
#scrollProgress{position:fixed;top:0;left:0;right:0;height:4px;z-index:40;
pointer-events:none;background:rgba(212,167,44,.16)}
#scrollFill{height:100%;width:0;border-radius:0 4px 4px 0;
background:linear-gradient(90deg,var(--gold),var(--gold2))}
/* Exactly ONE crown: fixed-size clipped box, no filter/shadow
   (drop-shadow on a fixed element smears into a crown trail on iOS). */
#scrollCrown{position:absolute;top:5px;left:0;width:22px;height:22px;
font-size:17px;line-height:22px;text-align:center;overflow:hidden;
white-space:nowrap;contain:layout paint;pointer-events:none;
transform:translateX(-50%)}
/* Tap burst particles */
.burst-p{position:fixed;z-index:35;pointer-events:none;line-height:1;
will-change:transform,opacity}
/* Breathing circle inside the mood box (related items together) */
.breathe{display:flex;gap:1rem;align-items:center;margin-top:.9rem;
background:var(--card2);border:1px solid var(--border);border-radius:14px;padding:.85rem}
.breathe-circle{width:74px;height:74px;flex:0 0 auto;border-radius:50%;
display:flex;align-items:center;justify-content:center;
background:radial-gradient(circle at 35% 35%,#fde7ef,#f4a9c4 60%,#e56b93);
box-shadow:0 0 0 6px rgba(244,169,196,.18),0 6px 18px rgba(0,0,0,.3);
transition:transform 4s ease-in-out;will-change:transform}
.breathe-circle span{font-weight:900;color:#6e1738;font-size:1.15rem}
.breathe-side{flex:1;min-width:0}
.breathe-title{font-weight:900}
.breathe-text{color:var(--muted);margin:.15rem 0 .55rem}
.breathe .breathe-btn{width:auto;min-width:180px;background:#d9f2df;
border-color:#7fc98f;color:#174d24}
@media(max-width:640px){.breathe{gap:.8rem;padding:.75rem}
.breathe-circle{width:62px;height:62px}
.breathe .breathe-btn{width:100%;min-width:0}}
@media(prefers-reduced-motion:reduce){#scrollCrown{display:none}
.breathe-circle{transition:none}}

/* ===== BATCH 4 ===== */
/* Daily streak crown near the greeting; crown grows with the streak */
.streak-crown{display:flex;align-items:center;gap:.5rem;flex-wrap:wrap;
color:var(--gold2);font-weight:800;margin:.1rem 0 .6rem;min-height:44px}
.streak-crown .crown{font-size:1.35rem;line-height:1}
.streak-crown[data-tier="3"] .crown{font-size:1.65rem}
.streak-crown[data-tier="7"] .crown{font-size:1.95rem}
.streak-crown[data-tier="14"] .crown{font-size:2.25rem}
.streak-crown[data-tier="30"] .crown{font-size:2.6rem;
filter:drop-shadow(0 3px 8px rgba(242,201,76,.65))}
/* Listening passport stamps: locked grey dashed, earned gold crown */
.passport{background:var(--card);border:1px solid var(--border);
border-top:4px solid var(--gold);border-radius:14px;
padding:.85rem 1rem;margin:0 0 1.2rem}
.passport h2{margin:0 0 .35rem;font-size:1.12rem}
.stamps{display:grid;grid-template-columns:repeat(auto-fit,minmax(118px,1fr));
gap:.55rem;margin-top:.7rem}
.stamp{display:flex;flex-direction:column;align-items:center;justify-content:center;
gap:.15rem;min-height:112px;padding:.7rem .45rem;text-align:center;
border:2px dashed var(--border);border-radius:14px;color:var(--muted);
text-decoration:none;background:var(--card2)}
.stamp .stamp-crown{font-size:1.55rem;line-height:1;
filter:grayscale(1);opacity:.32}
.stamp .stamp-icon{font-size:1.2rem;line-height:1.2}
.stamp .stamp-name{font-weight:900;line-height:1.25;font-size:.92rem}
.stamp .stamp-status{font-size:.8rem;font-weight:700}
.stamp.earned{border:2px solid var(--gold);color:var(--text);
background:linear-gradient(180deg,rgba(242,201,76,.22),rgba(242,201,76,.07));
transform:rotate(-2deg)}
.stamp.earned .stamp-crown{filter:none;opacity:1}
.stamp.earned .stamp-status{color:var(--gold2)}
.stamp-toast{position:fixed;bottom:18px;left:50%;transform:translateX(-50%);
z-index:60;pointer-events:none;background:var(--gold);color:#171106;
padding:.65rem 1.1rem;border-radius:999px;font-weight:900;
box-shadow:0 8px 24px rgba(0,0,0,.45);max-width:92vw;text-align:center}
/* Quote card button lives inside the share row (related together) */
.quote-btn{background:#f7e7bd;border-color:#d9b95c;color:#5c4300;width:100%}
/* Daily Wonder quiz inside the Daily Wonder box */
.quiz{margin-top:.85rem;border-top:1px solid var(--border);padding-top:.75rem}
.quiz-title{font-weight:900;color:var(--gold2);margin:0 0 .3rem}
.quiz-clue{margin:0 0 .6rem}
.quiz-choices{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:.45rem}
.quiz-btn{background:#fdeeda;border-color:#f0bd85;color:#5c3a00;width:100%}
.quiz-btn.correct{background:#bfe8c8;border-color:#3f9e57;color:#123d1e}
.quiz-btn.wrong{background:#fbd3dc;border-color:#d96b84;color:#5e1224}
.quiz-btn:disabled{opacity:.85;cursor:default}
.quiz-feedback{margin:.6rem 0 0;font-weight:700}
@media(max-width:640px){.stamps{grid-template-columns:repeat(auto-fit,minmax(96px,1fr))}
.stamp{min-height:102px}}
@media(prefers-reduced-motion:reduce){.stamp.earned{transform:none}
.quiz-btn,.quote-btn{transition:none}}

/* ===== BATCH 5 ===== */
/* Seasonal King+Queen accent: badge + gentle tint by visitor date.
   Same 4 matched pairs, never mixed; overlay only, no new images. */
.season-badge{position:absolute;top:-14px;right:-10px;z-index:4;font-size:24px;
line-height:1;pointer-events:none;filter:drop-shadow(0 2px 5px rgba(0,0,0,.5))}
#royalWalk.season-spring .royal img{filter:drop-shadow(0 4px 8px rgba(0,0,0,.45)) drop-shadow(0 0 10px rgba(244,169,196,.55))}
#royalWalk.season-summer .royal img{filter:drop-shadow(0 4px 8px rgba(0,0,0,.45)) saturate(1.18) brightness(1.05)}
#royalWalk.season-autumn .royal img{filter:drop-shadow(0 4px 8px rgba(0,0,0,.45)) sepia(.32) saturate(1.12)}
#royalWalk.season-winter .royal img{filter:drop-shadow(0 4px 8px rgba(0,0,0,.45)) brightness(1.04)}
#royalWalk.season-winter::before{content:"";position:absolute;inset:-26px 0 0;
pointer-events:none;opacity:.8;background-image:
radial-gradient(2.4px 2.4px at 40px 18px,#fff 50%,transparent 52%),
radial-gradient(1.8px 1.8px at 150px 44px,#fff 50%,transparent 52%),
radial-gradient(2.8px 2.8px at 260px 12px,#fff 50%,transparent 52%),
radial-gradient(1.6px 1.6px at 360px 52px,#fff 50%,transparent 52%),
radial-gradient(2.2px 2.2px at 480px 26px,#fff 50%,transparent 52%);
background-size:560px 84px}
/* More road vehicles: train, boat, plane, balloon (inline SVG).
   Same strip, same front-first travel; JS flips when needed. */
.road-strip .road-veh{position:absolute;bottom:4px;left:-270px;height:76px;
width:auto;max-width:240px;object-fit:contain;pointer-events:none;
filter:drop-shadow(0 4px 8px rgba(0,0,0,.45))}
.road-strip svg.road-veh{width:190px}
.road-strip .road-veh.veh-air{bottom:26px;height:58px}
.road-strip .road-veh.flip{transform:scaleX(-1)}
.road-strip.drive-ltr .road-veh{animation:roadDriveLTR 8.5s linear forwards}
.road-strip.drive-rtl .road-veh{animation:roadDriveRTL 8.5s linear forwards}
@media(max-width:640px){.road-strip .road-veh{height:64px;max-width:200px}
.road-strip svg.road-veh{width:158px}
.road-strip .road-veh.veh-air{height:50px;bottom:22px}
.season-badge{font-size:20px;top:-10px;right:-6px}}
/* Hidden crown hunt: small subtle crowns, tap to collect.
   Count lives in the passport (related items together). */
.hunt-host{position:relative}
.hunt-crown{position:absolute;z-index:6;width:38px;height:38px;padding:0;
border:none;background:transparent;font-size:21px;line-height:1;cursor:pointer;
opacity:.5;filter:grayscale(.35) drop-shadow(0 2px 4px rgba(0,0,0,.5));
transition:opacity .2s,transform .2s}
.hunt-crown:hover,.hunt-crown:focus-visible{opacity:1;transform:scale(1.18);
filter:none;outline:3px solid var(--gold2);outline-offset:2px;border-radius:10px}
.crown-hunt-line{margin:.55rem 0 0;color:var(--muted);font-weight:700}
.crown-hunt-line strong{color:var(--gold2)}
.confetti-p{position:fixed;z-index:65;pointer-events:none;line-height:1;
will-change:transform,opacity}
@media(prefers-reduced-motion:reduce){.hunt-crown{transition:none}
.hunt-crown:hover{transform:none}}

/* ===== BATCH 6: mini player + install/offline ===== */
.mini-player{position:fixed;left:50%;transform:translateX(-50%);
bottom:calc(70px + env(safe-area-inset-bottom));z-index:60;
width:min(560px,calc(100vw - 1rem));display:flex;gap:.65rem;align-items:center;
background:var(--card);border:2px solid var(--gold);border-radius:16px;
padding:.5rem .6rem;box-shadow:0 12px 34px rgba(0,0,0,.5)}
.mini-player[hidden]{display:none}
.mini-player img{width:48px;height:48px;object-fit:cover;border-radius:10px;flex:0 0 auto}
.mini-info{flex:1;min-width:0}
.mini-title{display:block;font-weight:900;color:var(--text);text-decoration:none;
white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.mini-title:hover{color:var(--gold2)}
.mini-show{display:block;color:var(--muted);font-size:.85rem;
white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.mini-btn{background:#f7e7bd;border-color:#d9b95c;color:#5c4300;flex:0 0 auto}
.mini-close{background:var(--card);color:var(--text);width:44px;padding:0}
body{padding-bottom:calc(78px + env(safe-area-inset-bottom))}
body.mini-on{padding-bottom:calc(78px + 92px + env(safe-area-inset-bottom))}
body.mini-on #toTop{bottom:calc(78px + 92px + env(safe-area-inset-bottom))}
.install-row{display:flex;flex-wrap:wrap;gap:.45rem;justify-content:center}
.install-btn{background:#d9f2df;border-color:#7fc98f;color:#14532d}
.install-btn[hidden]{display:none}
.offline-bar{position:fixed;top:0;left:0;right:0;z-index:70;text-align:center;
background:#7a1f2b;color:#fff;font-weight:800;padding:.45rem .8rem}
.offline-bar[hidden]{display:none}
@media(max-width:640px){.mini-player img{width:42px;height:42px}
.mini-btn{padding:.5rem .65rem}}
@media(prefers-reduced-motion:reduce){.mini-btn,.install-btn{transition:none}}
/* ===== FIX BATCH 7: bottom menu on every page (thumb easy).
   Same one-button system; mini player + Top sit above it. ===== */
.bottom-menu{position:fixed;left:50%;transform:translateX(-50%);bottom:0;
z-index:55;width:min(640px,100%);display:grid;grid-template-columns:repeat(4,1fr);
gap:.45rem;padding:.5rem .5rem calc(.5rem + env(safe-area-inset-bottom));
background:var(--card);border-top:2px solid var(--gold);
box-shadow:0 -8px 28px rgba(0,0,0,.45)}
.bottom-menu a{background:var(--card2);color:var(--text);width:100%;
padding:.5rem .25rem;font-size:.92rem}
.bottom-menu a:hover{border-color:var(--gold);color:var(--gold2)}
.bottom-menu a.active{background:var(--gold);border-color:var(--gold);color:#171106}
#mood,#latest,#podcasts{scroll-margin-top:90px}
@media(max-width:640px){.bottom-menu a{font-size:.86rem;padding:.5rem .1rem}}
@media(prefers-reduced-motion:reduce){.bottom-menu a{transition:none}}
/* ===== TRANSLATE (Chanaka Dec 31): one button, lazy Google Translate.
   No Google script on first load; it loads only after a language tap
   (or on later pages if the visitor already chose a language).
   Audio stays English; page text changes. Brand words protected. */
.translate-panel{max-width:1100px;margin:.6rem auto 0;padding:.8rem;
background:var(--card);border:2px solid var(--gold);border-radius:16px;
max-height:min(72vh,640px);overflow-y:auto}
.translate-panel[hidden]{display:none}
.translate-panel h2{margin:.1rem 0 .6rem;font-size:1.15rem;display:flex;align-items:center;gap:.55rem}
.translate-head-icon{font-size:.95rem;color:var(--gold2);letter-spacing:.02em}
.translate-head-icon sup{font-size:.62em}
.translate-langs{display:grid;grid-template-columns:1fr 1fr;gap:.45rem;padding:.15rem}
.translate-more{display:flex;align-items:center;justify-content:center;gap:.5rem;width:100%;min-height:52px;margin:.7rem 0 .2rem;padding:.55rem .75rem;border-radius:999px;border:2px solid var(--gold);background:linear-gradient(135deg,#fff7dd,#ffe9a8);color:#4a3500;font-size:1.15rem;font-weight:800;cursor:pointer}
.translate-more:hover{filter:brightness(1.03)}
.translate-full[hidden]{display:none}
.translate-search{width:100%;box-sizing:border-box;margin:.55rem 0;padding:.65rem .8rem;border-radius:999px;border:2px solid var(--gold);background:var(--card2);color:var(--text);font-size:1rem}
.translate-loading{margin:.5rem 0;opacity:.85}
.translate-lang{background:var(--card2);color:var(--text);width:100%;justify-content:flex-start;text-align:left;gap:.6rem;padding:.55rem .75rem}
.translate-lang:hover{border-color:var(--gold);color:var(--gold2)}
.translate-flag{font-size:1.3rem;line-height:1;flex:0 0 auto}
.translate-name{overflow-wrap:anywhere}
@media(max-width:480px){.translate-lang{padding:.5rem .55rem;gap:.45rem;font-size:.94rem}.translate-flag{font-size:1.15rem}}
.translate-note{margin:.6rem 0 0;font-size:.88rem;opacity:.85}
#google_translate_element{display:none}
/* Final placement (Chanaka Dec 31): toppest row, right of logo,
   button same height as logo row (44px), no visible word: globe
   icon + small open window of flags moving slowly right to left.
   Click globe or any flag opens the language list. */
.bar-top{display:flex;align-items:center;justify-content:space-between;
gap:.75rem;width:100%;min-height:44px}
.bar-top .brand{display:inline-flex;align-items:center;min-height:44px;line-height:1.15}
.bar nav.main-nav{flex:1 1 100%}
.bar-top .translate-btn{display:inline-flex;align-items:center;gap:.5rem;
height:44px;min-height:44px;flex:0 0 auto;overflow:hidden}
.translate-flags{display:block;width:92px;overflow:hidden;pointer-events:none;
-webkit-mask-image:linear-gradient(90deg,transparent,#000 14%,#000 86%,transparent);
mask-image:linear-gradient(90deg,transparent,#000 14%,#000 86%,transparent)}
.translate-flags-track{display:inline-flex;white-space:nowrap;line-height:1;
font-size:1.15rem;animation:translateFlags 18s linear infinite;will-change:transform}
.translate-flags-track>span{display:inline-flex;gap:.45rem;padding-right:.45rem}
.translate-btn:hover .translate-flags-track,
.translate-btn:focus-visible .translate-flags-track{animation-play-state:paused}
@keyframes translateFlags{from{transform:translateX(0)}to{transform:translateX(-50%)}}
@media(max-width:640px){.bar-top{gap:.5rem}.bar-top .brand{font-size:1.22rem}
.bar-top .translate-btn{gap:.35rem;padding:.3rem .45rem}
.translate-flags{width:58px}.translate-flags-track{font-size:1.05rem}}
@media(max-width:380px){.bar-top .brand{font-size:1.12rem}.translate-flags{width:44px}}
.translate-icon{width:28px;height:28px;flex:0 0 auto;overflow:visible;
animation:translatePulse 2.4s ease-in-out infinite;transform-origin:50% 50%}
.translate-icon .ti-bubble-a{animation:translateBlink 2.4s ease-in-out infinite}
.translate-icon .ti-bubble-b{animation:translateBlink 2.4s ease-in-out -1.2s infinite}
@keyframes translatePulse{0%,100%{transform:scale(1);
filter:drop-shadow(0 0 0 rgba(242,201,76,0))}
50%{transform:scale(1.09);filter:drop-shadow(0 0 6px rgba(242,201,76,.85))}}
@keyframes translateBlink{0%,100%{opacity:1}50%{opacity:.55}}
@media(prefers-reduced-motion:reduce){
.translate-icon,.translate-icon .ti-bubble-a,.translate-icon .ti-bubble-b,.translate-flags-track{animation:none}}
.goog-te-banner-frame{display:none!important}
body{top:0!important}
.goog-text-highlight{background:none!important;box-shadow:none!important}

"""


ALLOWED_TAGS = {"p", "br", "a", "strong", "b", "em", "i", "ul", "ol", "li", "blockquote"}
URL_RE = re.compile(r"(https?://[^\s<\"')]+)")


def is_amazon(url):
    host = (urlparse(url).hostname or "").lower()
    return (
        host == "link.amazon"
        or host == "amzn.to"
        or host == "a.co"
        or "amazon." in host
    )


def link_attrs(url):
    if is_amazon(url):
        return ' target="_blank" rel="sponsored nofollow noopener"'
    return ' target="_blank" rel="noopener"'


def linkify(escaped_text):
    def repl(m):
        url = m.group(1)
        trail = ""
        while url and url[-1] in ".,;:!?":
            trail = url[-1] + trail
            url = url[:-1]
        return f'<a href="{url}"{link_attrs(html.unescape(url))}>{url}</a>{trail}'

    return URL_RE.sub(repl, escaped_text)


class Sanitizer(HTMLParser):
    """Keep a small safe tag set; drop everything else, keep its text."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self.in_link = False

    def handle_starttag(self, tag, attrs):
        if tag == "br":
            self.out.append("<br>")
        elif tag == "a":
            href = dict(attrs).get("href", "")
            if href.startswith(("https://", "http://")):
                self.out.append(f'<a href="{html.escape(href, quote=True)}"{link_attrs(href)}>')
                self.in_link = True
            else:
                self.in_link = False
        elif tag in ALLOWED_TAGS:
            self.out.append(f"<{tag}>")

    def handle_endtag(self, tag):
        if tag == "a" and self.in_link:
            self.out.append("</a>")
            self.in_link = False
        elif tag in ALLOWED_TAGS and tag != "br":
            self.out.append(f"</{tag}>")

    def handle_data(self, data):
        text = html.escape(data)
        self.out.append(text if self.in_link else linkify(text))


def sanitize(raw):
    if not raw:
        return ""
    # RSS descriptions are often entity-escaped HTML; unescape once if needed.
    if "&lt;" in raw and "<p" not in raw:
        raw = html.unescape(raw)
    if "<" not in raw:
        paras = [p.strip() for p in re.split(r"\n\s*\n", raw) if p.strip()]
        return "".join(f"<p>{linkify(html.escape(p))}</p>" for p in paras)
    s = Sanitizer()
    s.feed(raw)
    result = "".join(s.out).strip()
    if "<p" not in result:
        result = f"<p>{result}</p>"
    return result


def plain_text(raw, limit=300):
    text = re.sub(r"<[^>]+>", " ", html.unescape(raw or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit].rsplit(" ", 1)[0] if len(text) > limit else text


def slugify(text):
    text = text.lower().replace("'", "").replace("\u2019", "")
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text[:70].strip("-")


def unique_slug(title, guid, date_iso, used):
    base = slugify(title)
    if len(base) < 3:  # non-Latin / very short titles
        digest = hashlib.sha1((guid or title).encode("utf-8")).hexdigest()[:8]
        base = f"episode-{date_iso[:10] if date_iso else 'undated'}-{digest}"
    slug, n = base, 2
    while slug in used:
        slug = f"{base}-{n}"
        n += 1
    used.add(slug)
    return slug



# One Translate button (Chanaka Dec 31, 2026): tap -> language panel ->
# Google Translate element script loads LAZILY (never on first load for
# English visitors). If the visitor already picked a language, the
# googtrans cookie makes later pages load it so the choice persists.
# Global list (Chanaka Dec 31, 2026): no South Asia targeting;
# world-large Hindi/Bengali/Urdu/Marathi kept; Sinhala + Tamil
# bottom (home rule). Codes are Google Translate element codes
# (Hebrew = iw, Filipino = tl, Chinese zh-CN / zh-TW).
TRANSLATE_FIRST = [
    ("en", "🇬🇧", "English (original)"), ("es", "🇪🇸", "Español"),
    ("zh-CN", "🇨🇳", "简体中文"), ("hi", "🇮🇳", "हिन्दी"),
    ("fr", "🇫🇷", "Français"), ("ar", "🇸🇦", "العربية"),
    ("pt", "🇧🇷", "Português"), ("id", "🇮🇩", "Indonesia"),
    ("bn", "🇧🇩", "বাংলা"), ("ru", "🇷🇺", "Русский"),
    ("ur", "🇵🇰", "اردو"), ("de", "🇩🇪", "Deutsch"),
    ("ja", "🇯🇵", "日本語"), ("vi", "🇻🇳", "Tiếng Việt"),
    ("ko", "🇰🇷", "한국어"), ("it", "🇮🇹", "Italiano"),
    ("tr", "🇹🇷", "Türkçe"), ("th", "🇹🇭", "ไทย"),
    ("fa", "🇮🇷", "فارسی"), ("nl", "🇳🇱", "Nederlands"),
    ("ms", "🇲🇾", "Bahasa Melayu"), ("iw", "🇮🇱", "עברית"),
]
# Full list (Chanaka Dec 31, 2026): long flags button opens ALL
# languages, hardcoded in the page (no waiting for Google's combo,
# which could stay on "Loading..." forever). 133 languages: the
# Google Translate set the website element supports, codes exactly
# as the element uses them (iw, tl, jw, zh-CN, zh-TW, mni-Mtei).
# (code, flag, native name, English name for search)
TRANSLATE_ALL = [
    ("af", "🇿🇦", "Afrikaans", "Afrikaans"), ("sq", "🇦🇱", "Shqip", "Albanian"),
    ("am", "🇪🇹", "አማርኛ", "Amharic"), ("ar", "🇸🇦", "العربية", "Arabic"),
    ("hy", "🇦🇲", "Հայերեն", "Armenian"), ("as", "🇮🇳", "অসমীয়া", "Assamese"),
    ("ay", "🇧🇴", "Aymara", "Aymara"), ("az", "🇦🇿", "Azərbaycan", "Azerbaijani"),
    ("bm", "🇲🇱", "Bamanakan", "Bambara"), ("eu", "🇪🇸", "Euskara", "Basque"),
    ("be", "🇧🇾", "Беларуская", "Belarusian"), ("bn", "🇧🇩", "বাংলা", "Bengali"),
    ("bho", "🇮🇳", "भोजपुरी", "Bhojpuri"), ("bs", "🇧🇦", "Bosanski", "Bosnian"),
    ("bg", "🇧🇬", "Български", "Bulgarian"), ("ca", "🇪🇸", "Català", "Catalan"),
    ("ceb", "🇵🇭", "Cebuano", "Cebuano"), ("ny", "🇲🇼", "Chichewa", "Chichewa Nyanja"),
    ("zh-CN", "🇨🇳", "简体中文", "Chinese Simplified"), ("zh-TW", "🇹🇼", "繁體中文", "Chinese Traditional"),
    ("co", "🇫🇷", "Corsu", "Corsican"), ("hr", "🇭🇷", "Hrvatski", "Croatian"),
    ("cs", "🇨🇿", "Čeština", "Czech"), ("da", "🇩🇰", "Dansk", "Danish"),
    ("dv", "🇲🇻", "ދިވެހި", "Dhivehi"), ("doi", "🇮🇳", "डोगरी", "Dogri"),
    ("nl", "🇳🇱", "Nederlands", "Dutch"), ("en", "🇬🇧", "English (original)", "English"),
    ("eo", "🌐", "Esperanto", "Esperanto"), ("et", "🇪🇪", "Eesti", "Estonian"),
    ("ee", "🇬🇭", "Eʋegbe", "Ewe"), ("tl", "🇵🇭", "Filipino", "Filipino Tagalog"),
    ("fi", "🇫🇮", "Suomi", "Finnish"), ("fr", "🇫🇷", "Français", "French"),
    ("fy", "🇳🇱", "Frysk", "Frisian"), ("gl", "🇪🇸", "Galego", "Galician"),
    ("ka", "🇬🇪", "ქართული", "Georgian"), ("de", "🇩🇪", "Deutsch", "German"),
    ("el", "🇬🇷", "Ελληνικά", "Greek"), ("gn", "🇵🇾", "Guarani", "Guarani"),
    ("gu", "🇮🇳", "ગુજરાતી", "Gujarati"), ("ht", "🇭🇹", "Kreyòl ayisyen", "Haitian Creole"),
    ("ha", "🇳🇬", "Hausa", "Hausa"), ("haw", "🇺🇸", "ʻŌlelo Hawaiʻi", "Hawaiian"),
    ("iw", "🇮🇱", "עברית", "Hebrew"), ("hi", "🇮🇳", "हिन्दी", "Hindi"),
    ("hmn", "🌐", "Hmong", "Hmong"), ("hu", "🇭🇺", "Magyar", "Hungarian"),
    ("is", "🇮🇸", "Íslenska", "Icelandic"), ("ig", "🇳🇬", "Igbo", "Igbo"),
    ("ilo", "🇵🇭", "Ilokano", "Ilocano"), ("id", "🇮🇩", "Indonesia", "Indonesian"),
    ("ga", "🇮🇪", "Gaeilge", "Irish"), ("it", "🇮🇹", "Italiano", "Italian"),
    ("ja", "🇯🇵", "日本語", "Japanese"), ("jw", "🇮🇩", "Basa Jawa", "Javanese"),
    ("kn", "🇮🇳", "ಕನ್ನಡ", "Kannada"), ("kk", "🇰🇿", "Қазақша", "Kazakh"),
    ("km", "🇰🇭", "ខ្មែរ", "Khmer"), ("rw", "🇷🇼", "Ikinyarwanda", "Kinyarwanda"),
    ("gom", "🇮🇳", "कोंकणी", "Konkani"), ("ko", "🇰🇷", "한국어", "Korean"),
    ("kri", "🇸🇱", "Krio", "Krio"), ("ku", "🌐", "Kurdî", "Kurdish Kurmanji"),
    ("ckb", "🇮🇶", "کوردیی ناوەندی", "Kurdish Sorani"), ("ky", "🇰🇬", "Кыргызча", "Kyrgyz"),
    ("lo", "🇱🇦", "ລາວ", "Lao"), ("la", "🌐", "Latina", "Latin"),
    ("lv", "🇱🇻", "Latviešu", "Latvian"), ("ln", "🇨🇩", "Lingála", "Lingala"),
    ("lt", "🇱🇹", "Lietuvių", "Lithuanian"), ("lg", "🇺🇬", "Luganda", "Luganda"),
    ("lb", "🇱🇺", "Lëtzebuergesch", "Luxembourgish"), ("mk", "🇲🇰", "Македонски", "Macedonian"),
    ("mai", "🇮🇳", "मैथिली", "Maithili"), ("mg", "🇲🇬", "Malagasy", "Malagasy"),
    ("ms", "🇲🇾", "Bahasa Melayu", "Malay"), ("ml", "🇮🇳", "മലയാളം", "Malayalam"),
    ("mt", "🇲🇹", "Malti", "Maltese"), ("mi", "🇳🇿", "Te Reo Māori", "Maori"),
    ("mr", "🇮🇳", "मराठी", "Marathi"), ("mni-Mtei", "🇮🇳", "ꯃꯩꯇꯩꯂꯣꯟ", "Meiteilon Manipuri"),
    ("lus", "🇮🇳", "Mizo", "Mizo"), ("mn", "🇲🇳", "Монгол", "Mongolian"),
    ("my", "🇲🇲", "မြန်မာ", "Myanmar Burmese"), ("ne", "🇳🇵", "नेपाली", "Nepali"),
    ("no", "🇳🇴", "Norsk", "Norwegian"), ("or", "🇮🇳", "ଓଡ଼ିଆ", "Odia Oriya"),
    ("om", "🇪🇹", "Afaan Oromoo", "Oromo"), ("ps", "🇦🇫", "پښتو", "Pashto"),
    ("fa", "🇮🇷", "فارسی", "Persian"), ("pl", "🇵🇱", "Polski", "Polish"),
    ("pt", "🇧🇷", "Português", "Portuguese"), ("pa", "🇮🇳", "ਪੰਜਾਬੀ", "Punjabi"),
    ("qu", "🇵🇪", "Runasimi", "Quechua"), ("ro", "🇷🇴", "Română", "Romanian"),
    ("ru", "🇷🇺", "Русский", "Russian"), ("sm", "🇼🇸", "Gagana Samoa", "Samoan"),
    ("sa", "🇮🇳", "संस्कृतम्", "Sanskrit"), ("gd", "🏴󠁧󠁢󠁳󠁣󠁴󠁿", "Gàidhlig", "Scots Gaelic"),
    ("nso", "🇿🇦", "Sesotho sa Leboa", "Sepedi"), ("sr", "🇷🇸", "Српски", "Serbian"),
    ("st", "🇱🇸", "Sesotho", "Sesotho"), ("sn", "🇿🇼", "ChiShona", "Shona"),
    ("sd", "🇵🇰", "سنڌي", "Sindhi"), ("si", "🇱🇰", "සිංහල", "Sinhala"),
    ("sk", "🇸🇰", "Slovenčina", "Slovak"), ("sl", "🇸🇮", "Slovenščina", "Slovenian"),
    ("so", "🇸🇴", "Soomaali", "Somali"), ("es", "🇪🇸", "Español", "Spanish"),
    ("su", "🇮🇩", "Basa Sunda", "Sundanese"), ("sw", "🇰🇪", "Kiswahili", "Swahili"),
    ("sv", "🇸🇪", "Svenska", "Swedish"), ("tg", "🇹🇯", "Тоҷикӣ", "Tajik"),
    ("ta", "🇱🇰", "தமிழ்", "Tamil"), ("tt", "🌐", "Татарча", "Tatar"),
    ("te", "🇮🇳", "తెలుగు", "Telugu"), ("th", "🇹🇭", "ไทย", "Thai"),
    ("ti", "🇪🇷", "ትግርኛ", "Tigrinya"), ("ts", "🇿🇦", "Xitsonga", "Tsonga"),
    ("tr", "🇹🇷", "Türkçe", "Turkish"), ("tk", "🇹🇲", "Türkmençe", "Turkmen"),
    ("ak", "🇬🇭", "Akan", "Twi Akan"), ("uk", "🇺🇦", "Українська", "Ukrainian"),
    ("ur", "🇵🇰", "اردو", "Urdu"), ("ug", "🌐", "ئۇيغۇرچە", "Uyghur"),
    ("uz", "🇺🇿", "Oʻzbek", "Uzbek"), ("vi", "🇻🇳", "Tiếng Việt", "Vietnamese"),
    ("cy", "🏴󠁧󠁢󠁷󠁬󠁳󠁿", "Cymraeg", "Welsh"), ("xh", "🇿🇦", "IsiXhosa", "Xhosa"),
    ("yi", "🌐", "ייִדיש", "Yiddish"), ("yo", "🇳🇬", "Èdè Yorùbá", "Yoruba"),
    ("zu", "🇿🇦", "IsiZulu", "Zulu"),
]
def _translate_buttons(langs):
    out = []
    for item in langs:
        code, flag, name = item[0], item[1], item[2]
        search = f' data-search="{item[3].lower()}"' if len(item) > 3 else ""
        out.append(
            f'<button type="button" class="translate-lang notranslate" '
            f'translate="no" data-lang="{code}"{search}>'
            f'<span class="translate-flag" aria-hidden="true">{flag}</span>'
            f'<span class="translate-name">{name}</span></button>')
    return "".join(out)
TRANSLATE_HTML = (
    '<div id="translatePanel" class="translate-panel" role="region" '
    'aria-label="Translate this page" hidden>'
    '<h2><span class="translate-head-icon" aria-hidden="true">'
    '&#25991;<sup>A</sup></span> Select your language</h2>'
    '<div class="translate-langs" id="translateLangs">'
    + _translate_buttons(TRANSLATE_FIRST) + '</div>'
    '<button type="button" class="translate-more notranslate" translate="no" '
    'id="translateMore" aria-expanded="false" aria-controls="translateFull" '
    'aria-label="View all languages">'
    '&#127760; &#127477;&#127473; &#127481;&#127484; &#127482;&#127462; '
    '&#127480;&#127466; &#127472;&#127466; + ? <span aria-hidden="true">&#8595;</span></button>'
    '<div class="translate-full" id="translateFull" hidden>'
    '<input type="search" class="translate-search notranslate" translate="no" '
    'id="translateSearch" placeholder="&#128269; Search language" '
    'aria-label="Search language">'
    f'<p class="translate-loading" id="translateCount">{len(TRANSLATE_ALL)} languages</p>'
    '<div class="translate-langs" id="translateAll">'
    + _translate_buttons(TRANSLATE_ALL) + '</div></div>'
    '<p class="translate-note">Audio stays English; page text changes. '
    'Machine translation is good for reading, not perfect. '
    '<span class="notranslate" translate="no">ChanaUnleashed</span> '
    'names stay as they are.</p></div>'
    '<div id="google_translate_element" aria-hidden="true"></div>'
    r"""<script>(function(){
var btn=document.getElementById("translateBtn"),
panel=document.getElementById("translatePanel"),loaded=false,want="";
if(!btn||!panel)return;
btn.addEventListener("click",function(){
var open=panel.hidden;panel.hidden=!open;
btn.setAttribute("aria-expanded",open?"true":"false");
if(open)panel.scrollIntoView({behavior:"smooth",block:"nearest"});});
function combo(){return document.querySelector(".goog-te-combo")}
function apply(lang){var c=combo();if(!c)return false;
c.value=lang;c.dispatchEvent(new Event("change"));return c.value===lang}
var waiters=[];
function ensure(done){
if(combo()){done();return}
waiters.push(done);
if(loaded)return;
loaded=true;
window.cuTranslateInit=function(){
new google.translate.TranslateElement({pageLanguage:"en",
includedLanguages:""" + json.dumps(",".join(c for c, *_ in TRANSLATE_ALL)) + r""",
autoDisplay:false},"google_translate_element");
var n=0,t=setInterval(function(){n++;
if(combo()||n>75){clearInterval(t);
var w=waiters;waiters=[];for(var i=0;i<w.length;i++)w[i]()}},200);};
var sc=document.createElement("script");
sc.src="https://translate.google.com/translate_a/element.js?cb=cuTranslateInit";
sc.async=true;document.body.appendChild(sc);}
function load(lang){want=lang;ensure(function(){
var n=0,t=setInterval(function(){n++;
if(apply(want)||n>25)clearInterval(t)},200);});}
var more=document.getElementById("translateMore"),
full=document.getElementById("translateFull"),
all=document.getElementById("translateAll"),
search=document.getElementById("translateSearch");
if(more&&full)more.addEventListener("click",function(){
var open=full.hidden;full.hidden=!open;
more.setAttribute("aria-expanded",open?"true":"false");
more.querySelector("span").innerHTML=open?"&#8593;":"&#8595;";
if(open&&search)search.focus({preventScroll:true});});
if(search)search.addEventListener("input",function(){
var q=search.value.toLowerCase(),
bs=all.querySelectorAll("[data-lang]");
for(var i=0;i<bs.length;i++){
var hit=bs[i].textContent.toLowerCase().indexOf(q)>-1
||bs[i].getAttribute("data-lang").toLowerCase().indexOf(q)>-1
||(bs[i].getAttribute("data-search")||"").indexOf(q)>-1;
bs[i].style.display=hit?"":"none";}});
panel.addEventListener("click",function(e){
var b=e.target.closest("[data-lang]");if(!b)return;
var lang=b.getAttribute("data-lang");
panel.hidden=true;btn.setAttribute("aria-expanded","false");
if(lang==="en"){
document.cookie="googtrans=;expires=Thu, 01 Jan 1970 00:00:00 GMT;path=/";
document.cookie="googtrans=;expires=Thu, 01 Jan 1970 00:00:00 GMT;path=/;domain=."+location.hostname;
location.reload();return}
load(lang);});
var m=document.cookie.match(/googtrans=\/en\/([a-zA-Z-]+)/);
if(m&&m[1]&&m[1]!=="en")load(m[1]);
})();</script>"""
)


def shell(title, description, path, body, og_image="", json_ld=None):
    canonical = f"{SITE_URL}/{path}" if path else f"{SITE_URL}/"
    depth = path.count("/") if path else 0
    root = "../" * depth if depth else "./"
    # Link-preview thumbnail: episode/show cover when given, else gold King.
    # Must be absolute or chat apps show a generic (green) icon.
    preview_image = og_image or f"{SITE_URL}/favicon.png"
    if preview_image.startswith("//"):
        preview_image = "https:" + preview_image
    elif preview_image.startswith("/"):
        preview_image = SITE_URL + preview_image
    esc_img = html.escape(preview_image, quote=True)
    og = (f'<meta property="og:image" content="{esc_img}">\n'
          f'<meta property="og:image:alt" content="{html.escape(title, quote=True)} — ChanaUnleashed">\n'
          f'<meta name="twitter:card" content="summary_large_image">\n'
          f'<meta name="twitter:title" content="{html.escape(title, quote=True)}">\n'
          f'<meta name="twitter:description" content="{html.escape(description, quote=True)}">\n'
          f'<meta name="twitter:image" content="{esc_img}">')
    # Bottom menu (every page): Podcasts / Latest / Mood / Favorites.
    _active = ("favorites" if path == "favorites.html"
               else "podcasts" if path in ("", "index.html")
               or path.startswith("shows/") else "")
    def _bm(key, href, label):
        cls = ' class="active"' if _active == key else ""
        cur = ' aria-current="page"' if _active == key else ""
        return f'<a href="{href}"{cls}{cur}>{label}</a>'
    bottom_menu = (
        '<nav class="bottom-menu" aria-label="Bottom menu">'
        + _bm("podcasts", f"{root}index.html#podcasts", "&#127911; Podcasts")
        + _bm("latest", f"{root}index.html#latest", "&#10024; Latest")
        + _bm("mood", f"{root}index.html#mood", "&#128150; Mood")
        + _bm("favorites", f"{root}favorites.html", "&#10084; Favorites")
        + "</nav>")
    icon_href = f"{root}favicon.png" if HAS_FAVICON else ICON_URL
    icon_type = ' type="image/png"' if HAS_FAVICON else ""
    ld = ""
    if json_ld:
        ld = f'<script type="application/ld+json">{json.dumps(json_ld, ensure_ascii=False)}</script>'
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{html.escape(title)} | ChanaUnleashed</title>
<meta name="description" content="{html.escape(description, quote=True)}">
<meta name="theme-color" content="#0d0b08">
<meta name="naver-site-verification" content="a365f8ba667070a3484da182072222af3ae747bc">
<script>(function(){{try{{var t=localStorage.getItem("cu-theme");
if(t==="light"||t==="dark")document.documentElement.setAttribute("data-theme",t);
}}catch(e){{}}}})();</script>
<link rel="manifest" href="{root}manifest.webmanifest">
<link rel="apple-touch-icon" href="{icon_href}">
<link rel="icon"{icon_type} href="{icon_href}">
<link rel="alternate" type="application/rss+xml" title="ChanaUnleashed latest episodes" href="{root}feed.xml">
<link rel="search" type="application/opensearchdescription+xml" title="ChanaUnleashed" href="{root}opensearch.xml">
<link rel="canonical" href="{html.escape(canonical, quote=True)}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="ChanaUnleashed">
<meta property="og:title" content="{html.escape(title, quote=True)}">
<meta property="og:description" content="{html.escape(description, quote=True)}">
<meta property="og:url" content="{html.escape(canonical, quote=True)}">
{og}
{ld}
<style>{CSS}</style>
</head>
<body>
<div id="offlineBar" class="offline-bar" role="status" hidden>You are offline — saved pages still open. &#128081;</div>
<div id="sky" aria-hidden="true"></div>
<div id="scrollProgress" aria-hidden="true"><div id="scrollFill"></div><span id="scrollCrown">&#128081;</span></div>
<header><div class="bar">
<div class="bar-top">
<a class="brand notranslate" translate="no" href="{root}index.html">ChanaUnleashed</a>
<button type="button" class="translate-btn notranslate" translate="no" id="translateBtn" aria-expanded="false" aria-controls="translatePanel" aria-label="Translate this page" title="Translate this page"><svg class="translate-icon" viewBox="0 0 48 48" aria-hidden="true" focusable="false"><circle cx="20" cy="25" r="15" fill="#7fd4d9" stroke="#d4a72c" stroke-width="2.6"/><path d="M5.5 25h29M20 10c-4.2 4.4-6.3 9.4-6.3 15S15.8 35.6 20 40c4.2-4.4 6.3-9.4 6.3-15S24.2 14.4 20 10Z" fill="none" stroke="#14666b" stroke-width="1.9"/><path d="M8 16.5c3.8 2 7.8 3 12 3s8.2-1 12-3M8 33.5c3.8-2 7.8-3 12-3s8.2 1 12 3" fill="none" stroke="#14666b" stroke-width="1.9"/><g class="ti-bubble-a"><path d="M29 3h13a4 4 0 0 1 4 4v9a4 4 0 0 1-4 4h-6l-5 5v-5h-2a4 4 0 0 1-4-4V7a4 4 0 0 1 4-4Z" fill="#fff8e6" stroke="#d4a72c" stroke-width="2.2"/><text x="35.5" y="17" text-anchor="middle" font-size="12" font-weight="800" fill="#14666b" font-family="Arial,sans-serif">A</text></g><g class="ti-bubble-b"><path d="M31 29h12a4 4 0 0 1 4 4v8a4 4 0 0 1-4 4h-5l-4.5 4v-4H31a4 4 0 0 1-4-4v-8a4 4 0 0 1 4-4Z" fill="#f2c94c" stroke="#8a6410" stroke-width="2.2"/><text x="37" y="42" text-anchor="middle" font-size="11" font-weight="800" fill="#3a2a05" font-family="Arial,sans-serif">&#25991;</text></g></svg><span class="translate-flags" aria-hidden="true"><span class="translate-flags-track"><span>&#127464;&#127475; &#127471;&#127477; &#127480;&#127462; &#127470;&#127475; &#127466;&#127480; &#127467;&#127479; &#127465;&#127466; &#127472;&#127479; &#127463;&#127479; &#127470;&#127481; &#127481;&#127469; &#127483;&#127475;</span><span>&#127464;&#127475; &#127471;&#127477; &#127480;&#127462; &#127470;&#127475; &#127466;&#127480; &#127467;&#127479; &#127465;&#127466; &#127472;&#127479; &#127463;&#127479; &#127470;&#127481; &#127481;&#127469; &#127483;&#127475;</span></span></span></button>
</div>
<nav class="main-nav" aria-label="Main">
<a href="{root}index.html">Podcasts</a>
<a href="{root}health-picks.html">Health Picks</a>
<a href="{root}topics.html"># Hashtags</a>
<a href="{root}music.html">Music</a>
<a href="{root}about.html">About Me</a>
<a href="{root}guestbook.html">Guestbook</a>
<a href="{root}favorites.html">&#10084; Favorites</a>
<a href="{root}passport.html">&#128081; Passport</a>
<a href="{LINKTREE}" target="_blank" rel="noopener">More from <span class="notranslate" translate="no">ChanaUnleashed</span></a>
<span class="theme-switch" role="group" aria-label="Theme">
<button id="themeSun" type="button" aria-label="Light theme" title="Light theme">&#9728;&#65039;</button>
<button id="themeMoon" type="button" aria-label="Dark theme" title="Dark theme">&#127769;</button></span>
</nav></div></header>
{TRANSLATE_HTML}
<main>
{body}
</main>
<footer>
<p>{html.escape(DISCLOSURE)}</p>
<p>&copy; 2007 - 2026 <span class="notranslate" translate="no">ChanaUnleashed</span> &middot; Podcasts for outwork the algorithm! &middot;
<a href="{LINKTREE}" target="_blank" rel="noopener" class="notranslate" translate="no">linktr.ee/chanaunleashed</a></p>
<p class="install-row"><button type="button" class="install-btn" id="installBtn" hidden>&#128242; Install <span class="notranslate" translate="no">ChanaUnleashed</span> app</button><button type="button" class="install-btn" id="installDismiss" hidden>Not now</button></p>
<p>Say hello in our <a href="{root}guestbook.html">Guestbook</a> — no email needed, tell us your country and your favourite episode.</p>
</footer>
{bottom_menu}
<div id="miniPlayer" class="mini-player" role="region" aria-label="Mini player" hidden>
<img id="miniCover" src="{root}favicon.png" alt="" loading="lazy">
<div class="mini-info"><a class="mini-title notranslate" translate="no" id="miniTitle" href="#">ChanaUnleashed</a>
<span class="mini-show" id="miniShow"></span></div>
<button type="button" class="mini-btn" id="miniToggle" aria-label="Play / resume" aria-pressed="false">&#9654;</button>
<button type="button" class="mini-btn mini-close" id="miniClose" aria-label="Close mini player">&times;</button>
<audio id="miniAudio" preload="none"></audio></div>
<button id="toTop" type="button" aria-label="Back to top">&uarr; Top</button>
<script>(function(){{var b=document.getElementById("toTop");function t(){{b.style.display=(window.scrollY>600)?"block":"none"}}window.addEventListener("scroll",t,{{passive:true}});t();b.addEventListener("click",function(){{window.scrollTo({{top:0,behavior:"smooth"}})}})}})();</script>
<canvas id="sakura" aria-hidden="true"></canvas>
<div id="royalWalk" class="story-royal" aria-hidden="true">
<div class="royal-prop prop-royal"><svg width="168" height="118" viewBox="0 0 168 118" role="presentation"><rect x="18" y="34" width="26" height="84" rx="4" fill="#8a6a3b"/><rect x="124" y="34" width="26" height="84" rx="4" fill="#8a6a3b"/><path d="M12 36 L31 10 L50 36 Z" fill="#7a1f2b"/><path d="M118 36 L137 10 L156 36 Z" fill="#7a1f2b"/><rect x="44" y="48" width="80" height="70" fill="#c9a35f"/><path d="M40 50 Q84 12 128 50 Z" fill="#7a1f2b"/><circle cx="84" cy="26" r="6" fill="#f2c94c"/><path d="M68 118 V82 Q68 64 84 64 Q100 64 100 82 V118 Z" fill="#4a2c14"/><path d="M68 118 V82 Q68 64 84 64 Q100 64 100 82 V118" fill="none" stroke="#f2c94c" stroke-width="3"/><rect x="26" y="52" width="10" height="16" rx="5" fill="#ffe9a8"/><rect x="132" y="52" width="10" height="16" rx="5" fill="#ffe9a8"/></svg></div>
<div class="royal-prop prop-beach"><svg width="168" height="118" viewBox="0 0 168 118" role="presentation"><path d="M84 8 Q150 22 162 58 Q140 44 124 56 Q106 42 84 54 Q62 42 44 56 Q28 44 6 58 Q18 22 84 8Z" fill="#ff7a59"/><path d="M84 8 Q112 16 124 56 Q106 42 84 54Z" fill="#ffd166"/><path d="M84 8 Q56 16 44 56 Q62 42 84 54Z" fill="#ffd166"/><rect x="81" y="50" width="6" height="62" rx="3" fill="#8a6a3b" transform="rotate(7 84 80)"/><ellipse cx="84" cy="112" rx="58" ry="7" fill="#e8cf9a"/><circle cx="118" cy="98" r="15" fill="#7a4a21"/><ellipse cx="118" cy="86" rx="12" ry="5" fill="#f3e2c2"/><path d="M122 84 L134 62" stroke="#e75480" stroke-width="4" stroke-linecap="round"/></svg></div>
<div class="royal-prop prop-evening"><svg width="150" height="112" viewBox="0 0 150 112" role="presentation"><ellipse cx="75" cy="62" rx="62" ry="13" fill="#f5efe3"/><path d="M20 62 L34 112 H116 L130 62 Q75 76 20 62Z" fill="#7a1f2b"/><rect x="70" y="34" width="10" height="26" rx="2" fill="#fff6dd"/><path d="M75 14 Q84 26 75 36 Q66 26 75 14Z" fill="#ffb703"/><circle cx="75" cy="27" r="4" fill="#fff3b0"/><path d="M38 44 h16 l-3 14 h-10Z" fill="#cfe8ff" opacity=".85"/><path d="M96 44 h16 l-3 14 h-10Z" fill="#cfe8ff" opacity=".85"/><circle cx="46" cy="58" r="7" fill="#e75480"/><circle cx="104" cy="58" r="7" fill="#e75480"/></svg></div>
<div class="royal-prop prop-picnic"><svg width="168" height="104" viewBox="0 0 168 104" role="presentation"><path d="M14 66 L84 48 L154 66 L138 100 H30Z" fill="#fff"/><path d="M14 66 L84 48 L154 66 L146 82 L84 66 L22 82Z" fill="#e63946" opacity=".75"/><path d="M48 58 L84 50 L120 58 L112 92 H56Z" fill="#e63946" opacity=".45"/><rect x="58" y="58" width="52" height="34" rx="6" fill="#b07a3f"/><path d="M58 68 H110 M58 78 H110 M70 58 V92 M84 58 V92 M98 58 V92" stroke="#7a4a21" stroke-width="3"/><path d="M64 58 Q84 34 104 58" fill="none" stroke="#7a4a21" stroke-width="6"/><circle cx="126" cy="76" r="10" fill="#ffb703"/><circle cx="42" cy="80" r="8" fill="#e63946"/></svg></div>
<div class="royal" id="royalKing"><img id="royalKingImg" src="{root}king-royal.webp" alt="" loading="lazy"><span class="season-badge" data-season-badge aria-hidden="true"></span></div>
<div class="royal" id="royalQueen"><img id="royalQueenImg" src="{root}queen-royal.webp" alt="" loading="lazy"><span class="season-badge" data-season-badge aria-hidden="true"></span></div>
<div id="royalHeart">&#10084;</div>
</div>
<div id="paraKing" aria-hidden="true">
<div class="para-king-wrap"><div class="para-sway">
<svg width="158" height="86" viewBox="0 0 158 86" role="presentation"><path d="M6 52 Q10 8 79 6 Q148 8 152 52 Q134 40 118 50 Q99 38 79 48 Q59 38 40 50 Q24 40 6 52Z" fill="#e63946"/><path d="M40 50 Q46 16 79 6 Q59 38 40 50Z" fill="#ffd166"/><path d="M118 50 Q112 16 79 6 Q99 38 118 50Z" fill="#ffd166"/><path d="M12 52 L62 84 M146 52 L96 84 M79 48 L79 84" stroke="#f5efe3" stroke-width="2.5" fill="none"/></svg>
<img id="paraKingImg" src="{root}king-royal.webp" alt="" loading="lazy">
</div></div>
<img class="para-queen" id="paraQueenImg" src="{root}queen-royal.webp" alt="" loading="lazy">
<div class="para-heart">&#10084;</div>
</div>
<script>(function(){{/* Seasonal outfits by visitor date: same 4 matched
pairs (never mixed), season weights the pick + badge/tint accent.
Spring sakura, summer beach+sun, autumn warm leaves, winter scarf+snow. */
var month=new Date().getMonth()+1;
var season=month>=3&&month<=5?"spring":month>=6&&month<=8?"summer":
month>=9&&month<=11?"autumn":"winter";
var weights={{spring:["picnic","picnic","royal","evening","beach"],
summer:["beach","beach","beach","picnic","royal","evening"],
autumn:["picnic","evening","evening","royal","beach"],
winter:["royal","royal","evening","picnic","beach"]}};
var pairs=weights[season];
var pick=pairs[Math.floor(Math.random()*pairs.length)];
var box=document.getElementById("royalWalk");
box.className="story-"+pick+" season-"+season;
var badge={{spring:"\\uD83C\\uDF38",summer:"\\u2600\\uFE0F",
autumn:"\\uD83C\\uDF42",winter:"\\uD83E\\uDDE3"}}[season];
document.querySelectorAll("[data-season-badge]").forEach(function(el){{
el.textContent=badge;}});
var k=document.getElementById("royalKingImg"),q=document.getElementById("royalQueenImg");
var root=k.getAttribute("src").replace(/king-royal[.]webp$/,"");
k.src=root+"king-"+pick+".webp";q.src=root+"queen-"+pick+".webp";
var pk=document.getElementById("paraKingImg"),pq=document.getElementById("paraQueenImg");
pk.src=root+"king-"+pick+".webp";pq.src=root+"queen-"+pick+".webp";}})();</script>
<script>(function(){{
/* King parachute: occasional treat, once per load, 50% chance, after
   7-10s. Queen waits at bottom, heart on landing, then both fade and
   the normal bottom story returns. Never blocks clicks. */
if(window.matchMedia("(prefers-reduced-motion: reduce)").matches)return;
if(Math.random()<0.5)return;
var para=document.getElementById("paraKing"),walk=document.getElementById("royalWalk");
if(!para)return;
setTimeout(function(){{
para.classList.add("para-go");
if(walk)walk.classList.add("para-hide");
setTimeout(function(){{para.classList.remove("para-go");
if(walk)walk.classList.remove("para-hide");}},11500);
}},7000+Math.random()*3000);
}})();</script>
<script>
(function(){{
var sun=document.getElementById("themeSun"),moon=document.getElementById("themeMoon");
function paint(){{var light=document.documentElement.getAttribute("data-theme")==="light";
sun.classList.toggle("active",light);moon.classList.toggle("active",!light);
sun.setAttribute("aria-pressed",light?"true":"false");
moon.setAttribute("aria-pressed",light?"false":"true");}}
function setTheme(t){{document.documentElement.setAttribute("data-theme",t);
try{{localStorage.setItem("cu-theme",t);}}catch(e){{}}paint();}}
paint();
sun.addEventListener("click",function(){{setTheme("light");}});
moon.addEventListener("click",function(){{setTheme("dark");}});
}})();
(function(){{
var box=document.getElementById("royalWalk");
var reduced=window.matchMedia("(prefers-reduced-motion: reduce)").matches;
if(reduced){{box.style.display="none";}}
/* Hover/tap enlarge without ever blocking clicks: figures are
   pointer-events:none; proximity to bottom centre grows them. */
function royalNear(x,y){{box.classList.toggle("royal-big",
y>window.innerHeight-150&&Math.abs(x-window.innerWidth/2)<190);}}
window.addEventListener("mousemove",function(e){{royalNear(e.clientX,e.clientY);}},{{passive:true}});
window.addEventListener("touchstart",function(e){{var t=e.touches[0];
if(t)royalNear(t.clientX,t.clientY);}},{{passive:true}});
var footer=document.querySelector("footer");
if(footer&&"IntersectionObserver" in window){{
new IntersectionObserver(function(es){{es.forEach(function(e){{
box.classList.toggle("near-footer",e.isIntersecting);}});}},
{{rootMargin:"0px 0px -40px 0px"}}).observe(footer);}}
var strip=document.getElementById("roadStrip");
if(strip){{
/* Vehicles: car, bike, train, boat, plane, balloon. Car art faces
   LEFT; bike + train/boat/plane art face RIGHT (front at right);
   balloon is symmetric. Pick vehicle + direction, flip when needed
   so every vehicle always travels front-first. */
var vehs=[{{el:document.getElementById("roadVehicle"),car:true,facesRight:false}},
{{el:document.getElementById("roadVehicle"),car:false,facesRight:true}},
{{el:document.getElementById("vehTrain"),facesRight:true}},
{{el:document.getElementById("vehBoat"),facesRight:true}},
{{el:document.getElementById("vehPlane"),facesRight:true}},
{{el:document.getElementById("vehBalloon"),facesRight:true}}]
.filter(function(v){{return v.el;}});
var pickV=vehs[Math.floor(Math.random()*vehs.length)],ltr=Math.random()<0.5;
vehs.forEach(function(v){{v.el.hidden=true;}});pickV.el.hidden=false;
if(pickV.car!==undefined)pickV.el.src=pickV.car?
"king-queen-car.webp":"king-queen-bike.webp";
if(pickV.facesRight!==ltr)pickV.el.classList.add("flip");
var driveClass=ltr?"drive-ltr":"drive-rtl";
if(reduced){{strip.style.display="none";}}
else if("IntersectionObserver" in window){{
var io=new IntersectionObserver(function(es){{es.forEach(function(e){{
if(e.isIntersecting){{strip.classList.add(driveClass);io.disconnect();}}}});}},
{{threshold:0.4}});
io.observe(strip);}}
else{{strip.classList.add(driveClass);}}}}
}})();
(function(){{
if(window.matchMedia("(prefers-reduced-motion: reduce)").matches)return;
var cv=document.getElementById("sakura"),ctx=cv.getContext("2d");
var W=0,H=0,parts=[],pile=[],wind=0,windTarget=0,raf=0,last=0;
var N=window.innerWidth<640?12:18,PILE_MAX=130;
var mode="sakura";
function size(){{W=cv.width=window.innerWidth;H=cv.height=window.innerHeight;}}
size();window.addEventListener("resize",size);
function newWind(){{windTarget=(Math.random()*2-1)*0.55;
if(Math.random()<0.22)windTarget+=(Math.random()<0.5?-1:1)*0.8;
setTimeout(newWind,6000+Math.random()*6000);}}
newWind();
/* Sakura most of the time, realistic USD notes sometimes, then sakura. */
function cycleMode(){{mode=(mode==="sakura")?"dollars":"sakura";
setTimeout(cycleMode,mode==="dollars"?16000:38000);}}
setTimeout(cycleMode,34000);
/* Detailed USD banknote sprite, drawn once: pale green paper, engraved
   border, portrait oval, seals, 100 corners, serial detail. */
var bill=(function(){{
var c=document.createElement("canvas");c.width=248;c.height=110;
var b=c.getContext("2d");
var g=b.createLinearGradient(0,0,248,110);
g.addColorStop(0,"#eef0dc");g.addColorStop(.5,"#dde3c4");g.addColorStop(1,"#c9d3ab");
b.fillStyle=g;b.fillRect(2,2,244,106);
b.strokeStyle="#3d5231";b.lineWidth=3;b.strokeRect(4,4,240,102);
b.lineWidth=1;b.strokeRect(10,10,228,90);
b.strokeStyle="rgba(61,82,49,.55)";
for(var i=0;i<9;i++){{b.beginPath();b.arc(124,55,18+i*7,0,6.29);b.stroke();}}
b.fillStyle="#2e4423";b.font="bold 21px Georgia,serif";b.textAlign="center";
b.fillText("100",27,32);b.fillText("100",221,32);
b.fillText("100",27,97);b.fillText("100",221,97);
b.font="bold 10px Georgia,serif";
b.fillText("THE UNITED STATES OF AMERICA",124,22);
b.font="bold 11px Georgia,serif";b.fillText("ONE HUNDRED DOLLARS",124,100);
b.font="8px Georgia,serif";b.fillText("FEDERAL RESERVE NOTE",124,33);
/* portrait oval */
b.save();b.beginPath();b.ellipse(124,58,27,34,0,0,6.29);b.clip();
b.fillStyle="#e3e6cf";b.fillRect(97,24,54,68);
b.fillStyle="#44543a";b.beginPath();b.ellipse(124,92,24,20,0,0,6.29);b.fill();
b.fillStyle="#cdb894";b.beginPath();b.ellipse(124,52,13,17,0,0,6.29);b.fill();
b.fillStyle="#e8e4da";b.beginPath();b.ellipse(111,50,6,16,.25,0,6.29);b.fill();
b.beginPath();b.ellipse(137,50,6,16,-.25,0,6.29);b.fill();
b.fillStyle="#3a3a32";b.fillRect(114,50,4,2);b.fillRect(130,50,4,2);
b.strokeStyle="#8a6a4a";b.lineWidth=1.4;b.beginPath();
b.moveTo(124,54);b.lineTo(122,61);b.moveTo(118,66);b.quadraticCurveTo(124,69,130,66);b.stroke();
b.fillStyle="#f2efe2";b.beginPath();b.moveTo(116,74);b.lineTo(124,88);b.lineTo(132,74);b.closePath();b.fill();
b.restore();
b.strokeStyle="#3d5231";b.lineWidth=2;b.beginPath();b.ellipse(124,58,27,34,0,0,6.29);b.stroke();
/* seals + serial */
function seal(x,col){{b.fillStyle=col;b.beginPath();b.arc(x,58,15,0,6.29);b.fill();
b.strokeStyle="#eef0dc";b.lineWidth=1.4;b.beginPath();b.arc(x,58,11,0,6.29);b.stroke();
b.fillStyle="#eef0dc";b.font="bold 13px Georgia,serif";b.fillText("$",x,63);}}
seal(58,"#2e6b34");seal(190,"#37402e");
b.fillStyle="#2e6b34";b.font="bold 10px monospace";
b.fillText("LB 48291037 A",58,88);b.fillText("LB 48291037 A",190,36);
return c;}})();
function spawn(top){{
var kind,type=0;
if(mode==="dollars"&&Math.random()<0.78)kind="bill";
else if(Math.random()<0.45)kind="petal";
else{{kind="flower";type=Math.floor(Math.random()*4);}}
return{{kind:kind,type:type,x:Math.random()*W,y:top?-30:Math.random()*H,
r:kind==="bill"?30+Math.random()*9:(kind==="flower"?8+Math.random()*6:5+Math.random()*6),
vy:kind==="bill"?0.55+Math.random()*0.5:0.45+Math.random()*0.65,
ph:Math.random()*6.28,rot:Math.random()*6.28,
vr:(Math.random()-0.5)*(kind==="bill"?0.016:0.03),
hue:335+Math.random()*14,li:76+Math.random()*10}};}}
for(var k=0;k<N;k++)parts.push(spawn(false));
function drawPetal(x,y,r,rot,hue,li,alpha){{
ctx.save();ctx.translate(x,y);ctx.rotate(rot);ctx.globalAlpha=alpha;
ctx.fillStyle="hsl("+hue+",82%,"+li+"%)";
ctx.beginPath();ctx.moveTo(0,-r);
ctx.bezierCurveTo(r*0.9,-r*0.7,r*0.75,r*0.65,0,r);
ctx.bezierCurveTo(-r*0.75,r*0.65,-r*0.9,-r*0.7,0,-r);
ctx.fill();ctx.restore();}}
/* Whole sakura flowers, 4 types: light pink, deep pink, white-pink,
   double-layer fuller blossom. 5 notched petals + centre stamens. */
var FLOWER=[["#f9c5d5","#ef8fb0"],["#f2789f","#d94f7e"],
["#fff0f3","#f4b8c9"],["#f7a8bf","#e56b93"]];
function drawFlower(x,y,r,rot,type,alpha){{
var cols=FLOWER[type],layers=(type===3)?2:1;
ctx.save();ctx.translate(x,y);ctx.rotate(rot);ctx.globalAlpha=alpha;
for(var L=layers-1;L>=0;L--){{
var pr=r*(L?0.72:1),off=L?0.63:0;
for(var i=0;i<5;i++){{ctx.save();ctx.rotate(off+i*1.2566);
ctx.fillStyle=cols[L?1:0];ctx.strokeStyle=cols[1];ctx.lineWidth=0.7;
ctx.beginPath();ctx.moveTo(0,0);
ctx.bezierCurveTo(pr*0.55,-pr*0.25,pr*0.5,-pr*0.85,pr*0.16,-pr);
ctx.lineTo(0,-pr*0.82);ctx.lineTo(-pr*0.16,-pr);
ctx.bezierCurveTo(-pr*0.5,-pr*0.85,-pr*0.55,-pr*0.25,0,0);
ctx.fill();ctx.stroke();ctx.restore();}}}}
ctx.strokeStyle="#d94f7e";ctx.lineWidth=0.8;
for(var j=0;j<7;j++){{var a=j*0.9+0.4;
ctx.beginPath();ctx.moveTo(0,0);
ctx.lineTo(Math.cos(a)*r*0.34,Math.sin(a)*r*0.34);ctx.stroke();
ctx.fillStyle="#f6c453";ctx.beginPath();
ctx.arc(Math.cos(a)*r*0.38,Math.sin(a)*r*0.38,Math.max(1,r*0.09),0,6.29);ctx.fill();}}
ctx.fillStyle="#e56b93";ctx.beginPath();ctx.arc(0,0,r*0.14,0,6.29);ctx.fill();
ctx.restore();}}
function drawBill(x,y,r,rot,flutter,alpha,flat){{
ctx.save();ctx.translate(x,y);ctx.rotate(rot);
ctx.scale(Math.max(0.25,Math.abs(flutter))*(flutter<0?-1:1),flat?0.55:1);
ctx.globalAlpha=alpha;
ctx.drawImage(bill,-r,-r*0.44,r*2,r*0.89);ctx.restore();}}
function drawPart(q,alpha,flat){{
if(q.kind==="bill")drawBill(q.x,q.y,q.r,q.rot,flat?1:Math.cos(q.ph*1.7),alpha,flat);
else if(q.kind==="flower")drawFlower(q.x,q.y,q.r,q.rot,q.type,alpha);
else drawPetal(q.x,q.y,q.r,q.rot,q.hue,q.li,alpha);}}
function frame(t){{
raf=requestAnimationFrame(frame);
if(document.hidden)return;
var dt=Math.min(50,t-(last||t));last=t;var s=dt/16.7;
wind+=(windTarget-wind)*0.008*s;
ctx.clearRect(0,0,W,H);
/* Mixed money + flower pile at the bottom, behind content. */
for(var j=pile.length-1;j>=0;j--){{var q=pile[j];
if(q.fade){{q.alpha-=0.008*s;if(q.alpha<=0){{pile.splice(j,1);continue;}}}}
drawPart(q,q.alpha,true);}}
for(var m=0;m<parts.length;m++){{var p=parts[m];
p.ph+=0.02*s;p.rot+=p.vr*s;
p.x+=(wind+Math.sin(p.ph)*(p.kind==="bill"?0.85:0.45))*s;p.y+=p.vy*s;
if(p.x<-46)p.x=W+40;if(p.x>W+46)p.x=-40;
var ground=H-8-Math.random()*Math.min(30,pile.length*0.36);
if(p.y>=ground){{
pile.push({{kind:p.kind,type:p.type,
x:Math.max(16,Math.min(W-16,p.x)),y:ground,
r:p.kind==="bill"?p.r*0.92:p.r,
rot:p.kind==="bill"?(Math.random()-0.5)*0.5:p.rot,
hue:p.hue,li:p.li,ph:p.ph,alpha:0.94,fade:false}});
if(pile.length>PILE_MAX)pile[0].fade=true;
parts[m]=spawn(true);continue;}}
drawPart(p,0.94,false);}}
}}
raf=requestAnimationFrame(frame);
document.addEventListener("visibilitychange",function(){{
if(document.hidden){{cancelAnimationFrame(raf);}}
else{{last=0;raf=requestAnimationFrame(frame);}}}});
}})();
</script>
{BATCH2_SCRIPT}
{BATCH3_SCRIPT}
{BATCH4_SCRIPT}
{BATCH5_SCRIPT}
{BATCH6_SCRIPT}
<script data-goatcounter="https://chanaunleashed.goatcounter.com/count" async src="//gc.zgo.at/count.js"></script>
</body>
</html>
"""


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "ChanaUnleashedSiteBuilder/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return ET.fromstring(resp.read())


# --- Health Picks product images -------------------------------------------
# Resolve each affiliate link's redirect chain to its ASIN, then use
# Amazon's own product-image URL pattern. Results cache in products.json
# (repo root) so daily builds stay fast; build works fine without it.
# Disclosure stays on the page; images are Amazon's, via their pattern only.
PRODUCTS_CACHE = Path(__file__).parent / "products.json"
ASIN_RE = re.compile(r"(?:/dp/|/gp/product/|/gp/aw/d/)([A-Z0-9]{10})(?:[/?&#]|$)")
BROWSER_UA = {"User-Agent": "Mozilla/5.0 (compatible; ChanaUnleashedSiteBuilder/1.0)"}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def asin_from_url(url):
    m = ASIN_RE.search(url or "")
    return m.group(1) if m else ""


def resolve_asin(url):
    """Follow redirects manually, stopping as soon as an ASIN appears in a
    URL/Location — never fetch the Amazon product page itself."""
    asin = asin_from_url(url)
    if asin:
        return asin
    opener = urllib.request.build_opener(_NoRedirect)
    current = url
    for _ in range(6):
        try:
            with opener.open(urllib.request.Request(current, headers=BROWSER_UA), timeout=10) as resp:
                return asin_from_url(resp.geturl())
        except urllib.error.HTTPError as exc:
            location = exc.headers.get("Location", "") if exc.headers else ""
            if not location:
                return ""
            current = urljoin(current, location)
            asin = asin_from_url(current)
            if asin:
                return asin
        except Exception:
            return ""
    return asin_from_url(current)


def product_image_url(asin):
    """Amazon product image, verified real: the pattern returns a 43-byte
    1x1 GIF placeholder for some ASINs, which counts as no image.
    Returns (image_url, confirmed) — confirmed False on network errors so
    transient failures are not cached."""
    if not asin:
        return "", True
    url = f"https://images-na.ssl-images-amazon.com/images/P/{asin}.01.LZZZZZZZ.jpg"
    try:
        req = urllib.request.Request(url, method="HEAD", headers=BROWSER_UA)
        with urllib.request.urlopen(req, timeout=10) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            length = int(resp.headers.get("Content-Length") or 0)
            if ctype.startswith(("image/jpeg", "image/png", "image/webp")) and length != 43:
                return url, True
            return "", True  # placeholder / not a real product photo
    except urllib.error.HTTPError:
        return "", True
    except Exception:
        return "", False


def load_products_cache():
    try:
        data = json.loads(PRODUCTS_CACHE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def pick_image(pick, cache):
    """(image_url, is_product_image) for a Health Pick, using/updating cache."""
    url = pick["url"].strip()
    entry = cache.get(url)
    if not isinstance(entry, dict):
        asin = resolve_asin(url)
        image, confirmed = product_image_url(asin)
        entry = {"asin": asin, "image": image}
        if confirmed:
            cache[url] = entry
    if entry.get("image"):
        return entry["image"], True
    cover = pick["episodes"][0].get("cover", "") if pick["episodes"] else ""
    return cover, False


def child_text(elem, tag):
    node = elem.find(tag)
    return node.text.strip() if node is not None and node.text else ""


def parse_date(raw):
    try:
        dt = parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def ep_card(ep, href, show_title=False):
    cover_tag = (
        f'<img class="cover" src="{html.escape(ep["cover"], quote=True)}" '
        f'alt="{html.escape(ep["title"], quote=True)} cover art" loading="lazy">'
        if ep.get("cover") else ""
    )
    meta = html.escape(ep["date_label"])
    if show_title:
        meta = (f'<span class="notranslate" translate="no">'f'{html.escape(ep["show_title"])}</span><br>{meta}')
    badges = ""
    if ep.get("duration") or ep.get("date_label"):
        badges = '<span class="badges">' + "".join(
            f'<span class="badge">{html.escape(x)}</span>'
            for x in [ep.get("date_label", ""), ep.get("duration", "")] if x) + "</span>"
    search_text = html.escape(f'{ep["title"]} {ep["show_title"]}'.lower(), quote=True)
    return (
        f'<div class="card ep-card{accent_class(ep.get("show_slug", ""))}" data-date="{html.escape(ep["date_iso"], quote=True)}" '
        f'data-search="{search_text}">'
        f'<a class="card-link" href="{href}">{cover_tag}'
        f'<span class="card-title">{html.escape(ep["title"])}</span>'
        f'{badges}<span class="card-meta">{meta}</span></a>'
        f'{fav_btn(ep, href)}</div>'
    )


def build():
    feeds = json.loads((Path(__file__).parent / "feeds.json").read_text(encoding="utf-8"))
    if OUT.exists():
        for old in sorted(OUT.rglob("*"), reverse=True):
            if old.is_file():
                old.unlink()
            elif old.is_dir():
                try:
                    old.rmdir()
                except OSError:
                    pass
    OUT.mkdir(parents=True, exist_ok=True)
    if HAS_FAVICON:
        shutil.copyfile(FAVICON_SRC, OUT / "favicon.png")
    if KING_GOLD_SRC.exists():
        shutil.copyfile(KING_GOLD_SRC, OUT / "king-gold.jpg")
    if QUEEN_SRC.exists():
        shutil.copyfile(QUEEN_SRC, OUT / "queen.jpg")
    for _img in ROYAL_IMGS:
        _src = Path(__file__).parent / _img
        if _src.exists():
            shutil.copyfile(_src, OUT / _img)

    sitemap = ["", "music.html", "about.html"]
    show_cards = []
    latest = []
    search_index = []
    health_picks = {}
    topics = {}
    report = {}
    youtube_report = {}
    youtube_cache = load_youtube_cache()
    youtube_merged = {slug: dict(m) for slug, m in youtube_cache.items()}

    for show in feeds:
        slug, title = show["slug"], show["title"]
        show_dir = OUT / "shows" / slug
        show_dir.mkdir(parents=True, exist_ok=True)
        cover, episodes, error = "", [], ""
        try:
            channel = fetch(show["rss"]).find("channel")
            img = channel.find(f"{ITUNES}image")
            if img is not None:
                cover = img.attrib.get("href", "")
            if not cover:
                cover = child_text(channel, "image/url")
            used = set()
            for item in channel.findall("item"):
                ep_title = child_text(item, "title") or "Untitled episode"
                raw_desc = child_text(item, "description")
                dt = parse_date(child_text(item, "pubDate"))
                date_iso = dt.date().isoformat() if dt else ""
                date_label = dt.strftime("%d %b %Y") if dt else ""
                enc = item.find("enclosure")
                audio = enc.attrib.get("url", "") if enc is not None else ""
                ep_img = item.find(f"{ITUNES}image")
                ep_cover = ep_img.attrib.get("href", "") if ep_img is not None else cover
                ep_slug = unique_slug(ep_title, child_text(item, "guid"), date_iso, used)
                ep = {
                    "title": ep_title, "slug": ep_slug, "date_iso": date_iso,
                    "date_label": date_label, "dt": dt, "audio": audio,
                    "cover": ep_cover or cover, "desc_html": sanitize(raw_desc),
                    "desc_plain": strip_hashtags_text(plain_text(raw_desc)),
                    "raw_desc": raw_desc,
                    "duration": child_text(item, f"{ITUNES}duration"),
                    "link": child_text(item, "link"),
                    "show_slug": slug, "show_title": title,
                }
                episodes.append(ep)
                latest.append(ep)
        except Exception as exc:  # keep building other shows
            error = f"{type(exc).__name__}: {exc}"
            print(f"WARNING feed failed {slug}: {error}")

        episodes.sort(key=lambda e: e["dt"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
        report[slug] = {"episodes": len(episodes), "error": error}
        # Match episodes to YouTube videos by normalised title.
        # Cache (youtube-ids.json) + fresh FULL playlist fetch merged:
        # cache never loses IDs, fresh fetch adds new episodes, and if
        # fetching fails the cache alone still gives every player.
        playlist_id = YOUTUBE_PLAYLISTS.get(slug, "")
        cached = youtube_cache.get(slug, {})
        fresh = fetch_youtube_videos(playlist_id) if playlist_id else {}
        yt_videos = dict(cached)
        yt_videos.update(fresh)
        youtube_merged[slug] = yt_videos
        matched = 0
        unmatched = []
        for ep in episodes:
            ep["youtube_id"] = match_youtube_id(ep["title"], yt_videos)
            if ep["youtube_id"]:
                matched += 1
            else:
                unmatched.append(ep["title"])
        youtube_report[slug] = {
            "playlist_id": playlist_id, "videos_found": len(yt_videos),
            "cached": len(cached), "fresh": len(fresh),
            "matched": matched, "episodes": len(episodes),
            "unmatched": unmatched,
        }
        print(f"YouTube match {slug}: {matched}/{len(episodes)} episodes "
              f"({len(yt_videos)} videos: {len(cached)} cached + "
              f"{len(fresh)} fresh) unmatched={unmatched}")
        for ep in episodes:
            for tag in re.findall(r"#([A-Za-z][A-Za-z0-9_]*)", ep["raw_desc"]):
                topics.setdefault(tag, []).append(ep)
            if slug == "fat-loss-healthy-food-and-fasting":
                for url, text in re.findall(r'<a href="([^"]+)"[^>]*>(.*?)</a>', ep["desc_html"]):
                    url = html.unescape(url).strip()
                    if not is_amazon(url):
                        continue
                    name = re.sub(r"<[^>]+>", "", html.unescape(text)).strip(" \u2060\u2022:-")
                    cur = health_picks.setdefault(url, {"url": url, "name": "", "episodes": []})
                    if name and not name.startswith("http") and "our picks" not in name.lower() \
                            and "from this episode" not in name.lower() and len(name) > len(cur["name"]):
                        cur["name"] = name
                    if ep["title"] not in [e["title"] for e in cur["episodes"]]:
                        cur["episodes"].append(ep)
            search_index.append({
                "title": ep["title"], "show": title,
                "url": f"shows/{slug}/{ep['slug']}.html",
                "cover": ep["cover"], "date": ep["date_label"],
                "accent": SHOW_ACCENTS.get(slug, ""),
                "show_slug": slug, "slug": ep["slug"],
            })

        for idx, ep in enumerate(episodes):
            path = f"shows/{slug}/{ep['slug']}.html"
            sitemap.append(path)
            player = (
                f'<audio controls preload="metadata" src="{html.escape(ep["audio"], quote=True)}" '
                f'data-ep-key="{html.escape(slug + "/" + ep["slug"], quote=True)}" '
                f'data-title="{html.escape(ep["title"], quote=True)}" '
                f'data-show="{html.escape(title, quote=True)}" '
                f'data-href="{html.escape(ep["slug"] + ".html", quote=True)}" '
                f'data-cover="{html.escape(ep["cover"], quote=True)}" '
                f'data-show-slug="{html.escape(slug, quote=True)}"></audio>'
                if ep["audio"] else ""
            )
            sleep_controls = ""
            if ep["audio"]:
                sleep_controls = (
                    '<div class="sleep-timer" role="group" aria-label="Sleep timer">'
                    '<span class="sleep-label">&#127769; Sleep timer</span>'
                    + "".join(
                        f'<button type="button" class="sleep-btn" data-sleep="{m}" '
                        f'aria-pressed="{"true" if m == 0 else "false"}">'
                        f'{"Off" if m == 0 else str(m) + " min"}</button>'
                        for m in (0, 10, 20, 30, 60))
                    + '<span class="sleep-status" id="sleepStatus"></span></div>'
                    '<p class="resume-note" id="resumeNote" hidden></p>'
                )
            cover_tag = (
                f'<img class="cover" src="{html.escape(ep["cover"], quote=True)}" '
                f'alt="{html.escape(title, quote=True)} cover art" loading="lazy">'
                if ep["cover"] else ""
            )
            # Website notes: hashtags removed (Topics page keeps them),
            # safe headings added, affiliate block split to the bottom so
            # the disclosure sits directly above the product links.
            desc_clean = add_note_headings(strip_hashtags_html(ep["desc_html"]))
            notes_html, picks_html = split_picks(desc_clean)
            has_affiliate = bool(picks_html) or "link.amazon" in ep["desc_html"] \
                or slug == "fat-loss-healthy-food-and-fasting"
            disclosure_box = (
                f'<div class="disclosure"><strong>Affiliate disclosure:</strong> {html.escape(DISCLOSURE)}</div>'
                if has_affiliate else ""
            )
            picks_section = ""
            if picks_html:
                picks_section = (disclosure_box
                                 + f'<div class="notes picks-notes">{picks_html}</div>')
            elif disclosure_box:
                picks_section = disclosure_box
            yt_section = ""  # filled below, after spotify_btn is known
            audio_section = ""
            if player:
                audio_section = ('<section class="audio-bottom" aria-label="Listen to the episode">'
                                 "<h2>Listen to the episode</h2>" + player
                                 + sleep_controls + "</section>")
            meta_bits = " &middot; ".join(
                b for b in [html.escape(ep["date_label"]), html.escape(ep["duration"])] if b
            )
            page_url = f"{SITE_URL}/{path}"
            spotify_btn = ""
            link_host = (urlparse(ep.get("link", "")).hostname or "").lower()
            if link_host.endswith("spotify.com") and ("/episode" in ep["link"]):
                spotify_btn = (f'<a class="btn btn-outline" href="{html.escape(ep["link"], quote=True)}" '
                               'target="_blank" rel="noopener">&#9654; Listen on Spotify</a>')
            ep_badges = '<div class="badges" style="margin:.6rem 0">' + "".join(
                f'<span class="badge">{html.escape(x)}</span>'
                for x in [ep["date_label"], ep["duration"]] if x) + "</div>"
            quote_points = key_takeaways(ep["raw_desc"], limit=1)
            share_markup = share_row(
                page_url, f'{ep["title"]} \u2014 {title}',
                "Share this episode", " share-compact",
                quote_card={"text": quote_points[0] if quote_points else ep["title"],
                       "title": ep["title"], "show": title})
            share_row_top = share_markup
            # Flow: share (upper, stay here) -> watch player -> platform
            # buttons under the player (go only if you want) -> search/more.
            player_html = (yt_lazy_player(ep["youtube_id"], ep["title"], ep["cover"])
                           if ep.get("youtube_id") else "")
            yt_section = ('<section class="yt-section" aria-label="Episode video">'
                          + player_html
                          + watch_row(slug, ep["title"], ep.get("youtube_id", ""), spotify_btn)
                          + '<div class="ep-links">' + google_btn(ep["title"])
                          + f'<a class="btn btn-outline" href="{LINKTREE}" target="_blank" rel="noopener">More from <span class="notranslate" translate="no">ChanaUnleashed</span></a></div>'
                          + "</section>"
                          + (YT_LAZY_SCRIPT if ep.get("youtube_id") else ""))
            # Script goes after the bottom row so both rows exist in the DOM
            # when querySelectorAll wires up their buttons.
            share_row_bottom = ('<h2>Share this episode</h2>' + share_markup
                                + SHARE_SCRIPT)
            prev_ep = episodes[idx + 1] if idx + 1 < len(episodes) else None
            next_ep = episodes[idx - 1] if idx > 0 else None
            pn = ""
            if prev_ep or next_ep:
                pn_prev = (f'<a href="{prev_ep["slug"]}.html"><span class="pn-label">&larr; Previous episode</span>'
                           f'<span class="pn-title">{html.escape(prev_ep["title"])}</span></a>') if prev_ep else "<span></span>"
                pn_next = (f'<a class="pn-next" href="{next_ep["slug"]}.html"><span class="pn-label">Next episode &rarr;</span>'
                           f'<span class="pn-title">{html.escape(next_ep["title"])}</span></a>') if next_ep else "<span></span>"
                pn = f'<nav class="prevnext{accent_class(slug)}" aria-label="Episode navigation">{pn_prev}{pn_next}</nav>'
            more = ""
            if len(episodes) > 1:
                picks = [episodes[(idx + 1 + i) % len(episodes)] for i in range(min(6, len(episodes) - 1))]
                more = ('<h2>Related episodes</h2><div class="grid">'
                        + "".join(ep_card(m, f'{m["slug"]}.html') for m in picks) + "</div>")

            body = f"""
<a class="back" href="index.html">&larr; <span class="notranslate" translate="no">{html.escape(title)}</span></a>
<div class="hero page-head{accent_class(slug)}"><div>{cover_tag}</div><div>
<h1>{html.escape(ep['title'])}</h1>
<p class="subtitle"><span class="notranslate" translate="no">{html.escape(title)}</span>{' &middot; ' + meta_bits if meta_bits else ''}</p>
{ep_badges}
{fav_btn(ep, ep['slug'] + '.html', hero=True)}
{share_row_top}
</div></div>
{yt_section}
{takeaways_box(ep['raw_desc'])}
<div class="notes">{notes_html}</div>
{audio_section}
{picks_section}
<p style="margin-top:2rem"><a class="btn" href="{LINKTREE}" target="_blank" rel="noopener">Follow <span class="notranslate" translate="no">ChanaUnleashed</span> everywhere</a></p>
{pn}
{more}
{share_row_bottom}
"""
            json_ld = {
                "@context": "https://schema.org",
                "@type": "PodcastEpisode",
                "name": ep["title"],
                "description": ep["desc_plain"],
                "url": f"{SITE_URL}/{path}",
                "datePublished": ep["date_iso"],
                "partOfSeries": {"@type": "PodcastSeries", "name": title},
                "author": {"@type": "Person", "name": "ChanaUnleashed"},
            }
            if ep["audio"]:
                json_ld["associatedMedia"] = {"@type": "MediaObject", "contentUrl": ep["audio"]}
            if ep["cover"]:
                json_ld["image"] = ep["cover"]
            json_ld = [json_ld, {
                "@context": "https://schema.org", "@type": "BreadcrumbList",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "Podcasts", "item": f"{SITE_URL}/"},
                    {"@type": "ListItem", "position": 2, "name": title,
                     "item": f"{SITE_URL}/shows/{slug}/index.html"},
                    {"@type": "ListItem", "position": 3, "name": ep["title"],
                     "item": f"{SITE_URL}/{path}"},
                ],
            }]
            (show_dir / f"{ep['slug']}.html").write_text(
                shell(ep["title"], ep["desc_plain"] or show["description"], path, body,
                      og_image=ep["cover"], json_ld=json_ld),
                encoding="utf-8",
            )

        sitemap.append(f"shows/{slug}/index.html")
        cards = "".join(
            ep_card(ep, f'{ep["slug"]}.html') for ep in episodes
        ) or '<p class="subtitle">Episodes are being synced. Please check back soon.</p>'
        show_body = f"""
<a class="back" href="../../index.html">&larr; All podcasts</a>
<div class="page-head{accent_class(slug)}">
<h1 class="notranslate" translate="no">{html.escape(title)}</h1>
<p class="subtitle">{html.escape(show['description'])}<br><span id="epCount">{len(episodes)}</span> episodes</p>
{top_actions(title, spotify_show_btn(slug) + apple_btn(slug))}
{share_row(f"{SITE_URL}/shows/{slug}/index.html", f"{title} — ChanaUnleashed", "Share this show")}
</div>
<div class="toolbar">
<input class="searchbox" id="epSearch" type="search" placeholder="Search episodes in this show..." aria-label="Search episodes in this show">
<button class="sortbtn" id="sortToggle" type="button">Sort: Newest first</button>
</div>
<p class="subtitle" id="noResults" hidden>No episodes match your search.</p>
<div class="grid" id="epGrid">{cards}</div>
{top_actions(title)}
<script>
(function(){{
var grid=document.getElementById("epGrid"),input=document.getElementById("epSearch"),
btn=document.getElementById("sortToggle"),none=document.getElementById("noResults"),
count=document.getElementById("epCount"),newest=true;
function cards(){{return Array.prototype.slice.call(grid.querySelectorAll(".ep-card"))}}
input.addEventListener("input",function(){{
var q=input.value.trim().toLowerCase(),shown=0;
cards().forEach(function(c){{var hit=!q||c.getAttribute("data-search").indexOf(q)>-1;
c.hidden=!hit;if(hit)shown++}});
count.textContent=shown;none.hidden=shown>0;
}});
btn.addEventListener("click",function(){{
newest=!newest;
cards().sort(function(a,b){{var d=a.getAttribute("data-date")<b.getAttribute("data-date")?-1:1;
return newest?-d:d}}).forEach(function(c){{grid.appendChild(c)}});
btn.textContent=newest?"Sort: Newest first":"Sort: Oldest first";
}});
}})();
</script>
{SHARE_SCRIPT}
"""
        (show_dir / "index.html").write_text(
            shell(title, show["description"], f"shows/{slug}/index.html", show_body, og_image=cover),
            encoding="utf-8",
        )
        cover_tag = (
            f'<img class="cover" src="{html.escape(cover, quote=True)}" '
            f'alt="{html.escape(title, quote=True)} cover art" loading="lazy">' if cover else ""
        )
        show_cards.append(f"""
<a class="card show-card{accent_class(slug)}" href="shows/{slug}/index.html">{cover_tag}
<span class="card-title notranslate" translate="no">{html.escape(title)}</span>
<span class="card-meta">{html.escape(show['description'])}</span>
<span class="card-meta">{len(episodes)} episodes</span></a>""")

    try:
        YOUTUBE_CACHE.write_text(
            json.dumps({slug: dict(sorted(m.items()))
                        for slug, m in sorted(youtube_merged.items())},
                       indent=1, ensure_ascii=False) + "\n",
            encoding="utf-8")
        print(f"YouTube cache saved: "
              f"{sum(len(m) for m in youtube_merged.values())} video IDs")
    except OSError as exc:
        print(f"WARNING YouTube cache not saved: {exc}")

    latest.sort(key=lambda e: e["dt"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    latest_cards = "".join(
        ep_card(ep, f'shows/{ep["show_slug"]}/{ep["slug"]}.html', show_title=True)
        for ep in latest[:12]
    )
    featured_html = ""
    if latest:
        f = latest[0]
        f_href = f'shows/{f["show_slug"]}/{f["slug"]}.html'
        f_cover = (
            f'<a href="{f_href}"><img class="cover" src="{html.escape(f["cover"], quote=True)}" '
            f'alt="{html.escape(f["title"], quote=True)} cover art" loading="lazy"></a>'
            if f.get("cover") else ""
        )
        f_badges = '<div class="badges" style="margin:.6rem 0">' + "".join(
            f'<span class="badge">{html.escape(x)}</span>'
            for x in [f["show_title"], f["date_label"], f["duration"]] if x) + "</div>"
        f_spotify = ""
        f_host = (urlparse(f.get("link", "")).hostname or "").lower()
        if f_host.endswith("spotify.com") and "/episode" in f["link"]:
            f_spotify = (f'<a class="btn btn-outline" href="{html.escape(f["link"], quote=True)}" '
                         'target="_blank" rel="noopener">&#9654; Listen on Spotify</a>')
        featured_html = f"""
<section class="featured{accent_class(f['show_slug'])}" aria-label="Featured episode">
<div>{f_cover}</div><div>
<h2>Featured episode</h2>
<p class="feat-title"><a href="{f_href}">{html.escape(f['title'])}</a></p>
{f_badges}
<p class="subtitle">{html.escape(strip_hashtags_text(plain_text(f['raw_desc'], limit=220)))}</p>
{watch_row(f['show_slug'], f['title'], f.get('youtube_id', ''), f_spotify)}
<p>{fav_btn(f, f_href, hero=True)} <a class="btn" href="{f_href}">Open episode page</a></p>
</div></section>"""
    # Daily wonder: rotates by date through One Minute Wonder episodes
    # already in build data. Server renders today's (UTC) pick as fallback;
    # JS re-picks by the visitor's local date. No extra fetch.
    wonder_eps = sorted(
        (e for e in latest if e["show_slug"] == "one-minute-wonder"),
        key=lambda e: (e["dt"] or datetime.min.replace(tzinfo=timezone.utc), e["slug"]),
    )
    wonder_html = ""
    wonder_json = "[]"
    if wonder_eps:
        w = wonder_eps[datetime.now(timezone.utc).date().toordinal() % len(wonder_eps)]
        w_href = f'shows/{w["show_slug"]}/{w["slug"]}.html'
        w_cover = (
            f'<a id="wonderCoverLink" href="{w_href}"><img class="cover" id="wonderCover" '
            f'src="{html.escape(w["cover"], quote=True)}" '
            f'alt="{html.escape(w["title"], quote=True)} cover art" loading="lazy"></a>'
            if w.get("cover") else ""
        )
        def wonder_clue(e):
            # Quiz clue: the episode description's own first sentence.
            text = e.get("desc_plain", "").strip()
            first = re.split(r"(?<=[.!?])\s+", text)[0].strip() if text else ""
            return first[:230] if len(first) >= 25 else "One minute, one wonder."
        wonder_json = json.dumps([
            {"title": e["title"], "href": f'shows/{e["show_slug"]}/{e["slug"]}.html',
             "cover": e.get("cover", ""), "clue": wonder_clue(e)}
            for e in wonder_eps
        ], ensure_ascii=False).replace("</", "<\\/")
        wonder_html = f"""
<section class="daily-wonder{accent_class('one-minute-wonder')}" aria-label="Daily wonder">
{w_cover}<div>
<h2>&#10024; Daily Wonder — one minute, one wonder</h2>
<p class="feat-title"><a id="wonderTitle" href="{w_href}">{html.escape(w['title'])}</a></p>
<p class="card-meta">A new wonder every day from One Minute Wonder with ChanaUnleashed.</p>
<p style="margin-top:.6rem"><button type="button" class="quote-btn" id="wonderQuote" data-quote data-quote-text="{html.escape(w['title'], quote=True)}" data-quote-title="{html.escape(w['title'], quote=True)}" data-quote-show="One Minute Wonder with ChanaUnleashed">&#128081; Quote card</button></p>
<div class="quiz" aria-label="Daily Wonder quiz">
<p class="quiz-title">&#129513; Daily Wonder quiz</p>
<p class="quiz-clue" id="quizClue"></p>
<div class="quiz-choices" id="quizChoices" role="group" aria-label="Quiz choices"></div>
<p class="quiz-feedback" id="quizFeedback" aria-live="polite"></p>
</div>
<script type="application/json" id="wonderData">{wonder_json}</script>
</div></section>"""

    # Mood radio: tap a mood chip -> radio plays INSIDE the mood box,
    # his own episode audio, one episode after another. Tap-only,
    # never autoplay. Mapping (Chanaka Dec 30): tired=Bedtime+Someone,
    # stressed=Mind+Buddhism, curious=Wonder+Night, sad=Someone+
    # Buddhism, happy=Money+Health. Dec 31: tired/stressed add
    # Daily Guided Meditation, sad adds Spiritual Signs.
    MOODS = [
        ("tired", "&#128564; tired", ["bedtime-stories", "daily-guided-meditation", "someone-to-talk-to"]),
        ("stressed", "&#129496; stressed", ["daily-guided-meditation", "mindunleashed", "buddhism-for-modern-life"]),
        ("curious", "&#129300; curious", ["one-minute-wonder", "night-mysteries"]),
        ("sad", "&#128153; sad", ["someone-to-talk-to", "spiritual-signs", "buddhism-for-modern-life"]),
        ("happy", "&#128522; happy", ["money-in-one-minute", "fat-loss-healthy-food-and-fasting"]),
    ]
    mood_queues = {}
    for mood_key, _label, mood_shows in MOODS:
        per_show = []
        for ms in mood_shows:
            eps = [e for e in latest if e["show_slug"] == ms and e.get("audio")]
            per_show.append(eps)  # latest is newest-first
        queue = []
        for i in range(max((len(x) for x in per_show), default=0)):
            for eps in per_show:
                if i < len(eps):
                    e = eps[i]
                    queue.append({
                        "title": e["title"], "show": e["show_title"],
                        "slug": e["show_slug"],
                        "audio": e["audio"], "cover": e.get("cover", ""),
                        "href": f'shows/{e["show_slug"]}/{e["slug"]}.html',
                    })
        mood_queues[mood_key] = queue[:30]
    mood_chips = "".join(
        f'<button type="button" class="mood-chip mood-{k}" data-mood="{k}" '
        f'aria-pressed="false">{label}</button>'
        for k, label, _shows in MOODS)
    mood_html = (
        '<section class="mood-picker" id="mood" aria-label="Pick a show by mood">'
        '<h2>How you feel today? <span class="mood-choose">Choose &#128071;</span></h2>'
        f'<div class="mood-chips" role="group" aria-label="Mood choices">{mood_chips}</div>'
        '<div class="mood-radio" id="moodRadio" hidden>'
        '<div class="mood-now"><img id="moodCover" src="" alt="" loading="lazy">'
        '<div><div class="mood-title" id="moodTitle"></div>'
        '<div class="mood-show" id="moodShow"></div></div></div>'
        '<audio id="moodAudio" controls preload="none"></audio>'
        '<div class="radio-row">'
        '<button type="button" class="radio-btn" id="moodToggle">&#10073;&#10073; Pause</button>'
        '<button type="button" class="radio-btn" id="moodNext">&#9197; Next episode</button>'
        '<button type="button" class="radio-btn" id="moodStop">&#9209; Stop</button>'
        '<a class="radio-btn radio-open" id="moodOpen" href="#">Open episode</a>'
        '</div></div>'
        '<div class="breathe" id="breatheBox">'
        '<div class="breathe-circle" id="breatheCircle" aria-hidden="true">'
        '<span id="breatheCount"></span></div>'
        '<div class="breathe-side">'
        '<p class="breathe-title">&#127788; One calm minute</p>'
        '<p class="breathe-text" id="breatheText" aria-live="polite">'
        'Breathe with the circle: in 4, hold 4, out 6.</p>'
        '<button type="button" class="radio-btn breathe-btn" id="breatheBtn" '
        'aria-pressed="false">&#9654; Start breathing</button>'
        '</div></div></section>'
        '<script>(function(){'
        'var btn=document.getElementById("breatheBtn"),'
        'circle=document.getElementById("breatheCircle"),'
        'text=document.getElementById("breatheText"),'
        'count=document.getElementById("breatheCount");'
        'if(!btn)return;'
        'var reduced=window.matchMedia("(prefers-reduced-motion: reduce)").matches;'
        'var phases=[{t:"Breathe in",d:4000,s:1.45},{t:"Hold",d:4000,s:1.45},'
        '{t:"Breathe out",d:6000,s:1}];'
        'var running=false,timer=null,tick=null,idx=0;'
        'function phase(){var ph=phases[idx%phases.length];idx++;'
        'text.textContent=ph.t+" · "+(ph.d/1000)+" seconds";'
        'if(!reduced){circle.style.transitionDuration=ph.d+"ms";'
        'circle.style.transform="scale("+ph.s+")";}'
        'var left=ph.d;count.textContent=Math.ceil(left/1000);'
        'clearInterval(tick);tick=setInterval(function(){left-=250;'
        'count.textContent=left>0?Math.ceil(left/1000):"";},250);'
        'timer=setTimeout(phase,ph.d);}'
        'function stop(){running=false;clearTimeout(timer);clearInterval(tick);'
        'idx=0;count.textContent="";'
        'circle.style.transitionDuration="400ms";circle.style.transform="scale(1)";'
        'text.textContent="Breathe with the circle: in 4, hold 4, out 6.";'
        'btn.innerHTML="&#9654; Start breathing";'
        'btn.setAttribute("aria-pressed","false");}'
        'btn.addEventListener("click",function(){'
        'if(running){stop();return;}'
        'running=true;btn.innerHTML="&#9209; Stop breathing";'
        'btn.setAttribute("aria-pressed","true");phase();});'
        'document.addEventListener("visibilitychange",function(){'
        'if(document.hidden&&running)stop();});'
        '})();</script>'
        '<script>(function(){'
        'var queues=' + json.dumps(mood_queues, ensure_ascii=False).replace("</", "<\\/") + ';'
        'var box=document.getElementById("moodRadio"),audio=document.getElementById("moodAudio"),'
        'cover=document.getElementById("moodCover"),title=document.getElementById("moodTitle"),'
        'show=document.getElementById("moodShow"),toggle=document.getElementById("moodToggle"),'
        'open=document.getElementById("moodOpen"),queue=[],idx=0,mood="";'
        'function paintChips(){document.querySelectorAll("[data-mood]").forEach(function(c){'
        'var on=c.getAttribute("data-mood")===mood;'
        'c.classList.toggle("active",on);c.setAttribute("aria-pressed",on?"true":"false")})}'
        'function play(i){if(!queue.length)return;idx=((i%queue.length)+queue.length)%queue.length;'
        'var ep=queue[idx];audio.src=ep.audio;cover.src=ep.cover||"";'
        'audio.setAttribute("data-show-slug",ep.slug||"");'
        'cover.alt=ep.title+" cover art";title.textContent=ep.title;'
        'show.textContent=ep.show+" · "+(idx+1)+" / "+queue.length;'
        'open.href=ep.href;box.hidden=false;'
        'var pr=audio.play();if(pr&&pr.catch)pr.catch(function(){});paintToggle()}'
        'function paintToggle(){toggle.innerHTML=audio.paused?'
        '"&#9654; Play":"&#10073;&#10073; Pause"}'
        'document.querySelectorAll("[data-mood]").forEach(function(c){'
        'c.addEventListener("click",function(){'
        'mood=c.getAttribute("data-mood");queue=queues[mood]||[];paintChips();play(0)})});'
        'toggle.addEventListener("click",function(){'
        'if(audio.paused){var pr=audio.play();if(pr&&pr.catch)pr.catch(function(){})}'
        'else audio.pause();setTimeout(paintToggle,50)});'
        'document.getElementById("moodNext").addEventListener("click",function(){play(idx+1)});'
        'document.getElementById("moodStop").addEventListener("click",function(){'
        'audio.pause();audio.removeAttribute("src");audio.load();'
        'box.hidden=true;mood="";paintChips()});'
        'audio.addEventListener("ended",function(){play(idx+1)});'
        'audio.addEventListener("play",paintToggle);'
        'audio.addEventListener("pause",paintToggle);'
        '})();</script>'
    )

    home_body = f"""
<section class="home-hero" aria-label="ChanaUnleashed">
<p class="king-greeting" id="kingGreeting">Welcome, friend &#128081;</p>
<p class="streak-crown" data-streak aria-live="polite"></p>
<h1>Podcasts for outwork the algorithm!</h1>
<p class="subtitle">Eleven original ChanaUnleashed shows: health, sleep, mystery, psychology,
wonders, money, Buddhism, friendly company, personal safety, spiritual signs, and
guided meditation. Every episode has its own
page here, updated automatically.</p>
<p class="notes">ChanaUnleashed is a podcaster, entrepreneur
and creator based in Tokyo, Japan, making honest, friendly podcasts for your day and your
night — plus daily media and original lo-fi and ambient music. Start with any show below,
or read <a href="about.html">more about ChanaUnleashed</a>.</p>
<p class="king-vision">A living reference for how creativity works with technology — daily podcasts, music and art, built and updated automatically.</p>
</section>
{mood_html}
<section class="continue-strip" id="continueStrip" aria-label="Continue listening" hidden></section>
<section class="fav-strip" id="favStrip" aria-label="Your favorites" hidden>
<h2>&#10084; Your favorites</h2><div class="strip-row"></div></section>
<div class="road-strip" id="roadStrip" aria-hidden="true"><img class="road-veh" id="roadVehicle" src="king-queen-bike.webp" alt="" loading="lazy"><svg class="road-veh" id="vehTrain" viewBox="0 0 220 84" hidden><circle cx="168" cy="10" r="7" fill="#cfd6dd" opacity=".85"/><circle cx="182" cy="6" r="9" fill="#e6ebef" opacity=".7"/><rect x="18" y="18" width="46" height="40" rx="5" fill="#7a1f2b"/><rect x="24" y="25" width="24" height="20" rx="3" fill="#ffe9a8"/><rect x="64" y="30" width="104" height="28" rx="13" fill="#2456a6"/><rect x="150" y="14" width="16" height="20" fill="#333"/><rect x="144" y="10" width="28" height="8" rx="3" fill="#333"/><circle cx="176" cy="44" r="11" fill="#f2c94c"/><path d="M182 52 L214 72 L176 72Z" fill="#d4a72c"/><rect x="14" y="56" width="172" height="7" rx="3" fill="#4a2c14"/><circle cx="42" cy="70" r="12" fill="#222"/><circle cx="42" cy="70" r="5" fill="#f2c94c"/><circle cx="96" cy="72" r="10" fill="#222"/><circle cx="96" cy="72" r="4" fill="#f2c94c"/><circle cx="146" cy="72" r="10" fill="#222"/><circle cx="146" cy="72" r="4" fill="#f2c94c"/><path d="M78 38 l6-9 6 9 6-11 6 11 6-9 5 9z" fill="#f2c94c"/></svg><svg class="road-veh" id="vehBoat" viewBox="0 0 220 84" hidden><path d="M104 6 L104 52 L150 52Z" fill="#fff6dd"/><path d="M98 14 L98 52 L62 52Z" fill="#f4a9c4"/><rect x="100" y="4" width="5" height="54" fill="#7a4a21"/><path d="M105 5 l26 6-26 7z" fill="#e63946"/><path d="M96 22 l4-7 4 7 4-8 4 8 4-7 3 7z" fill="#f2c94c"/><path d="M28 56 H196 L176 78 H52Z" fill="#7a1f2b"/><path d="M28 56 H196 L190 64 H36Z" fill="#d4a72c"/><circle cx="76" cy="70" r="5" fill="#ffe9a8"/><circle cx="110" cy="70" r="5" fill="#ffe9a8"/><circle cx="144" cy="70" r="5" fill="#ffe9a8"/><path d="M8 82 q14-8 28 0 t28 0 t28 0 t28 0 t28 0 t28 0 t28 0" fill="none" stroke="#4aa3df" stroke-width="4" stroke-linecap="round"/></svg><svg class="road-veh veh-air" id="vehPlane" viewBox="0 0 220 84" hidden><path d="M14 44 Q60 30 128 30 L188 38 Q212 42 212 50 Q212 58 186 60 L120 62 Q48 62 14 54Z" fill="#eef3f8"/><path d="M20 46 L4 22 L30 24 L44 42Z" fill="#2456a6"/><path d="M96 58 L74 82 L104 82 L126 60Z" fill="#e63946"/><path d="M104 32 L88 12 L112 12 L126 31Z" fill="#f2c94c"/><circle cx="70" cy="46" r="5" fill="#7fc4e8"/><circle cx="92" cy="45" r="5" fill="#7fc4e8"/><circle cx="114" cy="45" r="5" fill="#7fc4e8"/><circle cx="136" cy="46" r="5" fill="#7fc4e8"/><path d="M168 38 q18 4 24 12-14 6-28 4z" fill="#7fc4e8"/><path d="M44 52 l5-8 5 8 5-9 5 9 5-8 4 8z" fill="#d4a72c"/></svg><svg class="road-veh veh-air" id="vehBalloon" viewBox="0 0 220 84" hidden><path d="M110 2 Q152 2 152 34 Q152 56 124 66 H96 Q68 56 68 34 Q68 2 110 2Z" fill="#e63946"/><path d="M110 2 Q128 4 128 34 Q128 54 118 66 H102 Q92 54 92 34 Q92 4 110 2Z" fill="#ffd166"/><path d="M84 8 Q96 22 96 66 H90 Q74 48 76 26Z" fill="#4aa3df" opacity=".8"/><path d="M136 8 Q124 22 124 66 H130 Q146 48 144 26Z" fill="#4aa3df" opacity=".8"/><path d="M98 40 l5-9 5 9 5-11 5 11 5-9 4 9z" fill="#f2c94c"/><path d="M96 66 L100 76 M124 66 L120 76" stroke="#7a4a21" stroke-width="3"/><rect x="98" y="74" width="24" height="10" rx="2" fill="#b07a3f"/></svg></div>
{top_actions()}
{share_row(f"{SITE_URL}/", "ChanaUnleashed — Podcasts for outwork the algorithm!", "Share ChanaUnleashed")}
<div class="toolbar">
<input class="searchbox" id="siteSearch" type="search" placeholder="Search all episodes... try sleep, money, fasting" aria-label="Search all episodes">
<button class="sortbtn" id="randomEp" type="button">&#127922; Random episode</button>
</div>
<div id="searchWrap" hidden>
<h2>Search results</h2>
<p class="subtitle" id="searchCount"></p>
<div class="grid" id="searchGrid"></div>
</div>
{featured_html}
<div class="grid" id="podcasts">{''.join(show_cards)}</div>
<h2 id="latest">Latest episodes</h2>
<div class="grid">{latest_cards}</div>
{passport_html(feeds)}
{wonder_html}
<p style="margin-top:2rem"><a class="btn" href="{LINKTREE}" target="_blank" rel="noopener">More from ChanaUnleashed</a></p>
{top_actions()}
<h2>Share ChanaUnleashed</h2>
{share_row(f"{SITE_URL}/", "ChanaUnleashed — Podcasts for outwork the algorithm!", "Share ChanaUnleashed")}
<script>
(function(){{
var h=new Date().getHours(),g=document.getElementById("kingGreeting");
if(g){{/* Hello world: visitor language + visitor local time. */
var hello={{ja:"\\u3053\\u3093\\u306B\\u3061\\u306F",si:"\\u0D86\\u0DBA\\u0DD4\\u0DB6\\u0DDD\\u0DC0\\u0DB1\\u0DCA",
ta:"\\u0BB5\\u0BA3\\u0B95\\u0BCD\\u0B95\\u0BAE\\u0BCD",hi:"\\u0928\\u092E\\u0938\\u094D\\u0924\\u0947",
bn:"\\u09B9\\u09CD\\u09AF\\u09BE\\u09B2\\u09CB",ur:"\\u0633\\u0644\\u0627\\u0645",
ar:"\\u0645\\u0631\\u062D\\u0628\\u0627",fa:"\\u0633\\u0644\\u0627\\u0645",
es:"Hola",fr:"Bonjour",de:"Hallo",pt:"Ol\\u00E1",it:"Ciao",nl:"Hallo",
ko:"\\uC548\\uB155\\uD558\\uC138\\uC694",zh:"\\u4F60\\u597D",
ru:"\\u041F\\u0440\\u0438\\u0432\\u0435\\u0442",id:"Halo",ms:"Halo",
th:"\\u0E2A\\u0E27\\u0E31\\u0E2A\\u0E14\\u0E35",vi:"Xin ch\\u00E0o",
tr:"Merhaba",pl:"Cze\\u015B\\u0107",uk:"\\u041F\\u0440\\u0438\\u0432\\u0456\\u0442",
ml:"\\u0D28\\u0D2E\\u0D38\\u0D4D\\u0D15\\u0D3E\\u0D30\\u0D02",
my:"\\u1019\\u1004\\u103A\\u1039\\u1002\\u101C\\u102C\\u1015\\u102C",
km:"\\u179F\\u17BD\\u179A\\u179F\\u17D2\\u178F\\u17B8",
ne:"\\u0928\\u092E\\u0938\\u094D\\u0915\\u093E\\u0930"}};
var lang=(navigator.language||"en").toLowerCase().split("-")[0];
var msg=h<5?"Good night, friend":h<12?"Good morning, friend":
h<17?"Good afternoon, friend":h<21?"Good evening, friend":"Good night, friend";
g.textContent=(hello[lang]?hello[lang]+" \\u00B7 ":"")+msg+" \\uD83D\\uDC51";}}
var wonders={wonder_json};
if(wonders.length){{
var now=new Date();
var day=Math.floor(Date.UTC(now.getFullYear(),now.getMonth(),now.getDate())/86400000);
var w=wonders[((day%wonders.length)+wonders.length)%wonders.length];
var t=document.getElementById("wonderTitle");
if(t){{t.textContent=w.title;t.href=w.href;}}
var wq=document.getElementById("wonderQuote");
if(wq){{wq.setAttribute("data-quote-text",w.title);
wq.setAttribute("data-quote-title",w.title);}}
var cl=document.getElementById("wonderCoverLink"),ci=document.getElementById("wonderCover");
if(cl)cl.href=w.href;
if(ci&&w.cover){{ci.src=w.cover;ci.alt=w.title+" cover art";}}
}}
}})();
</script>
{SHARE_SCRIPT}
<script>
(function(){{
var input=document.getElementById("siteSearch"),wrap=document.getElementById("searchWrap"),
grid=document.getElementById("searchGrid"),count=document.getElementById("searchCount"),
index=null;
function load(){{if(index)return Promise.resolve(index);
return fetch("search.json").then(function(r){{return r.json()}}).then(function(d){{index=d;return d}})}}
function card(ep){{
var wrap=document.createElement("div");
wrap.className="card ep-card"+(ep.accent?" show-"+ep.accent:"");
var a=document.createElement("a");a.className="card-link";a.href=ep.url;
if(ep.cover){{var img=document.createElement("img");img.className="cover";img.src=ep.cover;
img.alt=ep.title+" cover art";img.loading="lazy";a.appendChild(img)}}
var t=document.createElement("span");t.className="card-title";t.textContent=ep.title;a.appendChild(t);
var m=document.createElement("span");m.className="card-meta";
m.textContent=ep.show+(ep.date?" \\u00b7 "+ep.date:"");a.appendChild(m);wrap.appendChild(a);
var key=(ep.show_slug||"")+"/"+(ep.slug||""),on=false;
try{{on=!!(JSON.parse(localStorage.getItem("cu-favorites")||"{{}}")[key])}}catch(e){{}}
var b=document.createElement("button");b.type="button";b.className="fav-btn";
b.setAttribute("data-fav","");b.setAttribute("data-key",key);
b.setAttribute("data-title",ep.title);b.setAttribute("data-show",ep.show);
b.setAttribute("data-href",ep.url);b.setAttribute("data-cover",ep.cover||"");
b.setAttribute("aria-pressed",on?"true":"false");
b.setAttribute("aria-label","Save "+ep.title+" to favorites");
b.innerHTML=on?"&#10084;":"&#9825;";wrap.appendChild(b);return wrap}}
input.addEventListener("input",function(){{
var q=input.value.trim().toLowerCase();
if(!q){{wrap.hidden=true;grid.innerHTML="";return}}
load().then(function(d){{
var hits=d.filter(function(ep){{return (ep.title+" "+ep.show).toLowerCase().indexOf(q)>-1}}).slice(0,60);
grid.innerHTML="";hits.forEach(function(ep){{grid.appendChild(card(ep))}});
count.textContent=hits.length?hits.length+" episode(s) found":"No episodes match your search.";
wrap.hidden=false;
}});
}});
var q0=new URLSearchParams(window.location.search).get("q");
if(q0){{input.value=q0;input.dispatchEvent(new Event("input"))}}
document.getElementById("randomEp").addEventListener("click",function(){{
load().then(function(d){{if(d.length)window.location.href=d[Math.floor(Math.random()*d.length)].url}});
}});
}})();
</script>
"""
    (OUT / "index.html").write_text(
        shell("ChanaUnleashed Podcast Network",
              "Eleven original podcasts by ChanaUnleashed: health, sleep, mystery, psychology, wonders, money, Buddhism, company, safety, spiritual signs and guided meditation. Podcasts for outwork the algorithm!",
              "", home_body, json_ld={
                  "@context": "https://schema.org", "@type": "WebSite",
                  "name": "ChanaUnleashed", "url": f"{SITE_URL}/",
                  "potentialAction": {"@type": "SearchAction",
                      "target": {"@type": "EntryPoint",
                                 "urlTemplate": f"{SITE_URL}/?q={{search_term_string}}"},
                      "query-input": "required name=search_term_string"}}),
        encoding="utf-8",
    )

    music_body = f"""
<h1>Music</h1>
<p class="subtitle">Original instrumental music by ChanaUnleashed — lo-fi, ambient and piano
for study, calm evenings and sleep. New releases are announced on our social pages first.</p>
{share_row(f"{SITE_URL}/music.html", "Music by ChanaUnleashed", "Share this page")}
<p><a class="btn" href="https://linktr.ee/chanaunleashed" target="_blank" rel="noopener">Follow for music releases</a></p>
{SHARE_SCRIPT}
"""
    (OUT / "music.html").write_text(
        shell("Music", "Original lo-fi, ambient and piano instrumental music by ChanaUnleashed.",
              "music.html", music_body),
        encoding="utf-8",
    )

    about_body = f"""
<h1>About Me</h1>
<div class="notes">
<p>ChanaUnleashed is a podcaster, entrepreneur and creator based in Tokyo, Japan.
He makes podcasts for your day and your night: honest, friendly shows you can
listen to while you work, walk, cook, rest, or fall asleep. Eleven original shows
are already here on this site, every episode with its own page, and new episodes
keep arriving — some every day, some through the week — so there is always
something fresh waiting for you, whenever in the world you press play.</p>
<p>For your health and your body, <strong>Fat Loss, Healthy Food and Fasting</strong>
teaches honestly: what works, what does not, and what is worth buying wisely.
No medical promises, no magic tricks — just clear education about food, fasting,
sleep, supplements and health technology, explained in simple words. When a
product is honestly taught in an episode, its link is shared openly with an
affiliate disclosure, because trust matters more than a quick sale.</p>
<p>For your night, <strong>Bedtime Stories with ChanaUnleashed</strong> retells calm
public-domain folk tales with Grandpa and Granny, for children and adults who
want to slow down and sleep well. <strong>Night Mysteries with ChanaUnleashed</strong>
tells true unsolved stories the honest way: what is known, what is unknown, and
nothing invented. And when the night feels long or lonely, <strong>Someone to
Talk To</strong> keeps you company with cozy, friendly conversation — a warm voice
beside you, like a friend sitting nearby.</p>
<p>For your mind, <strong>MindUnleashed with ChanaUnleashed</strong> explores psychology
for daily life: why we think, feel and act the way we do, graded honestly so you
know how sure we really are. <strong>One Minute Wonder with ChanaUnleashed</strong>
gives you one surprising true fact every day, in about one minute.
<strong>Money in One Minute with ChanaUnleashed</strong> shares simple money habits
and saving ideas, one small action at a time — education only, never financial
advice, and never profit promises.</p>
<p>For your heart, <strong>Buddhism for Modern Life with ChanaUnleashed</strong> shares
Buddhist wisdom for modern daily life: one Pali word, one teaching, and practical
steps you can use today. Teach, do not preach — all religions are respected here.
<strong>Spiritual Signs with ChanaUnleashed</strong> explores angel numbers, twin flame
signs, dreams and synchronicity gently and honestly, with no false promises, and
<strong>Daily Guided Meditation</strong> offers calm guided sessions for sleep, anxiety
and stress relief, one gentle session at a time.
And for your safety, <strong>Spot the Danger: Personal Safety &amp; Scam Prevention</strong>
teaches the warning signs to notice before trouble starts, so you can spot danger
and scams early and act safe in the first ten seconds.</p>
<p>Beyond the podcasts, ChanaUnleashed makes daily media for social platforms and
original lo-fi, ambient and piano music for study, calm evenings and sleep.
Everything here is made with care, one episode at a time, and spread to listeners
all over the world — because one honest episode, shared with one friend, can
travel further than any advertisement. If something here helps you, the kindest
thing you can do is share it with someone who needs it.</p>
<p>Podcasts for outwork the algorithm! Welcome to ChanaUnleashed — we are glad
you are here.</p>
</div>
{share_row(f"{SITE_URL}/about.html", "About ChanaUnleashed", "Share this page")}
<p style="margin-top:1.75rem"><a class="btn" href="https://linktr.ee/chanaunleashed" target="_blank" rel="noopener">More from ChanaUnleashed</a></p>
{SHARE_SCRIPT}
"""
    (OUT / "about.html").write_text(
        shell("About Me", "Podcaster, entrepreneur and creator covering health, sleep, mystery, psychology, wonders, money and Buddhism.",
              "about.html", about_body),
        encoding="utf-8",
    )



    # Favorites page: visitor's heart-saved episodes from localStorage,
    # rendered by BATCH2_SCRIPT. Nothing leaves the visitor's device.
    favorites_body = (
        "<h1>&#10084; Your Favorites</h1>"
        '<p class="subtitle">Episodes you saved with the heart button. '
        "They stay on your own device, ready whenever you come back.</p>"
        '<p class="subtitle" id="favEmpty" hidden>No favorites yet. '
        "Tap the heart on any episode and it will wait for you here.</p>"
        '<div class="grid" id="favGrid"></div>'
        '<p style="margin-top:1.75rem"><button type="button" class="fav-clear" '
        'id="favClear" hidden>Clear all favorites</button> '
        '<a class="btn" href="index.html">Browse podcasts</a></p>'
        + share_row(f"{SITE_URL}/favorites.html",
                    "My favorite ChanaUnleashed episodes", "Share ChanaUnleashed")
        + SHARE_SCRIPT
    )
    (OUT / "favorites.html").write_text(
        shell("Your Favorites",
              "Your heart-saved ChanaUnleashed podcast episodes, kept on your device.",
              "favorites.html", favorites_body),
        encoding="utf-8")
    sitemap.append("favorites.html")

    # Listening Passport page: stamps + streak crown together.
    # Earned on the visitor's device when a show's audio plays.
    passport_body = (
        "<h1>&#128081; Listening Passport</h1>"
        '<p class="streak-crown" data-streak aria-live="polite"></p>'
        '<p class="subtitle">Eleven shows, eleven crown stamps. Play any '
        "episode — on its page or in the mood radio — and that show's "
        "stamp is yours. Everything stays on your own device, no account, "
        "no pressure: come back whenever you like, your crown keeps "
        "growing day by day.</p>"
        + passport_html(feeds, full=True)
        + '<p><a class="btn" href="index.html">Browse podcasts</a> '
          '<a class="btn" href="favorites.html">&#10084; Your favorites</a></p>'
        + share_row(f"{SITE_URL}/passport.html",
                    "My ChanaUnleashed Listening Passport",
                    "Share ChanaUnleashed")
        + SHARE_SCRIPT
    )
    (OUT / "passport.html").write_text(
        shell("Listening Passport",
              "Earn crown stamps for all eleven ChanaUnleashed shows and grow your daily streak crown.",
              "passport.html", passport_body),
        encoding="utf-8")
    sitemap.append("passport.html")

    # Health Picks page: every affiliate product link from Health descriptions.
    # Each tile shows the product image on top (Amazon image pattern via
    # ASIN), falling back to the source episode cover when unavailable.
    products_cache = load_products_cache()
    cache_before = json.dumps(products_cache, sort_keys=True)
    pick_cards = []
    pick_img_stats = {"product": 0, "fallback": 0}
    for pick in sorted(health_picks.values(), key=lambda x: (x["name"] or x["url"]).lower()):
        name = pick["name"] or pick["episodes"][0]["title"]
        ep_links = "<br>".join(
            f'From: <a href="shows/{e["show_slug"]}/{e["slug"]}.html">{html.escape(e["title"])}</a>'
            for e in pick["episodes"])
        img_url, is_product = pick_image(pick, products_cache)
        pick_img_stats["product" if is_product else "fallback"] += 1
        img_tag = ""
        if img_url:
            cover = pick["episodes"][0].get("cover", "") if pick["episodes"] else ""
            onerror = ""
            if is_product and cover:
                onerror = (f' onerror="this.onerror=null;this.src='
                           f'&quot;{html.escape(cover, quote=True)}&quot;"')
            img_tag = (f'<a href="{html.escape(pick["url"], quote=True)}" target="_blank" '
                       f'rel="sponsored nofollow noopener" aria-label="{html.escape(name, quote=True)} on Amazon">'
                       f'<img class="pick-img" src="{html.escape(img_url, quote=True)}" '
                       f'alt="{html.escape(name, quote=True)}" loading="lazy"{onerror}></a>')
        pick_cards.append(f"""
<div class="pick show-health">{img_tag}<span class="card-title">{html.escape(name)}</span>
<span class="card-meta">{ep_links}</span>
<p><a class="btn" href="{html.escape(pick['url'], quote=True)}" target="_blank" rel="sponsored nofollow noopener">See it on Amazon</a></p></div>""")
    if json.dumps(products_cache, sort_keys=True) != cache_before:
        try:
            PRODUCTS_CACHE.write_text(
                json.dumps(products_cache, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        except OSError as exc:
            print(f"WARNING products cache not saved: {exc}")
    print(f"Health Picks images: {pick_img_stats['product']} product, "
          f"{pick_img_stats['fallback']} episode-cover fallback, {len(pick_cards)} tiles")
    picks_body = f"""
<h1>Health Picks</h1>
<p class="subtitle">Every product our Fat Loss, Healthy Food and Fasting episodes honestly
teach about, in one place. {len(pick_cards)} picks.</p>
{share_row(f"{SITE_URL}/health-picks.html", "Health Picks — ChanaUnleashed", "Share this page")}
<div class="disclosure"><strong>Affiliate disclosure:</strong> {html.escape(DISCLOSURE)}</div>
<div class="grid">{''.join(pick_cards)}</div>
{SHARE_SCRIPT}
"""
    (OUT / "health-picks.html").write_text(
        shell("Health Picks", "Products honestly taught in ChanaUnleashed health episodes, with affiliate disclosure.",
              "health-picks.html", picks_body), encoding="utf-8")
    sitemap.append("health-picks.html")

    # Topics page from description hashtags
    topic_blocks = []
    for tag, eps in sorted(topics.items(), key=lambda kv: (-len(kv[1]), kv[0].lower())):
        seen, uniq = set(), []
        for e in eps:
            key = (e["show_slug"], e["slug"])
            if key not in seen:
                seen.add(key); uniq.append(e)
        cards = "".join(ep_card(e, f'shows/{e["show_slug"]}/{e["slug"]}.html', show_title=True)
                        for e in uniq[:12])
        topic_blocks.append(f'<h2 id="{html.escape(tag, quote=True)}">#{html.escape(tag)} '
                            f'<span class="card-meta">({len(uniq)} episodes)</span></h2>'
                            f'<div class="grid">{cards}</div>')
    topic_cloud = "".join(
        f'<a class="topic" href="#{html.escape(t, quote=True)}">#{html.escape(t)}</a>'
        for t in sorted(topics, key=str.lower))
    topics_body = f"""
<h1>Topics</h1>
<p class="subtitle">Browse ChanaUnleashed episodes by topic.</p>
{share_row(f"{SITE_URL}/topics.html", "Topics — ChanaUnleashed podcasts", "Share this page")}
<p>{topic_cloud}</p>
{''.join(topic_blocks)}
{SHARE_SCRIPT}
"""
    (OUT / "topics.html").write_text(
        shell("Topics", "Browse all ChanaUnleashed podcast episodes by topic.",
              "topics.html", topics_body), encoding="utf-8")
    sitemap.append("topics.html")

    # Guestbook: HTML Comment Box — anyone can post, no email, anonymous
    # default. Moderation (delete/approve spam weekly) needs Chanaka's own
    # code: he signs in with Google at htmlcommentbox.com BEFORE copying
    # the code, then that code replaces the generic embed below.
    guestbook_body = f"""
<h1>Guestbook</h1>
<p class="subtitle">Say hello — no email needed, name optional.
Tell us your country and your favourite episode. Kind words only, please;
spam is cleaned every week.</p>
<div id="HCB_comment_box">Guestbook is loading&hellip;</div>
<script>
hcb_user = {{PAGE: "{SITE_URL}/guestbook.html",
comments_header: "Guestbook",
name_label: "Name (optional)",
content_label: "Say hello..."}};
(function(){{var s=document.createElement("script");
s.setAttribute("type","text/javascript");
s.setAttribute("src","https://www.htmlcommentbox.com/jread?page="+
encodeURIComponent(hcb_user.PAGE)+"&opts=16798&num=20");
document.getElementsByTagName("head")[0].appendChild(s);}})();
</script>
{share_row(f"{SITE_URL}/guestbook.html", "Guestbook — ChanaUnleashed", "Share this page")}
{SHARE_SCRIPT}
"""
    (OUT / "guestbook.html").write_text(
        shell("Guestbook", "Say hello to ChanaUnleashed — no email needed, name optional.",
              "guestbook.html", guestbook_body), encoding="utf-8")
    sitemap.append("guestbook.html")

    # Combined RSS feed, latest 50 across all shows
    feed_items = []
    for ep in latest[:50]:
        link = f"{SITE_URL}/shows/{ep['show_slug']}/{ep['slug']}.html"
        pub = format_datetime(ep["dt"]) if ep["dt"] else ""
        enc = (f'<enclosure url="{html.escape(ep["audio"], quote=True)}" type="audio/mpeg"/>'
               if ep["audio"] else "")
        feed_items.append(f"""<item><title>{html.escape(ep['title'])} — {html.escape(ep['show_title'])}</title>
<link>{link}</link><guid isPermaLink="true">{link}</guid><pubDate>{pub}</pubDate>
<description>{html.escape(ep['desc_plain'])}</description>{enc}</item>""")
    (OUT / "feed.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel>'
        "<title>ChanaUnleashed — Latest Episodes</title>"
        f"<link>{SITE_URL}/</link>"
        "<description>Eleven original podcasts: health, sleep, mystery, psychology, wonders, "
        "money, Buddhism, company, safety, spiritual signs and guided meditation.</description>"
        f"<language>en</language>{''.join(feed_items)}</channel></rss>\n", encoding="utf-8")

    (OUT / "404.html").write_text(shell(
        "Page not found", "This ChanaUnleashed page could not be found.", "404.html",
        '<h1>404 — Page not found</h1><p class="subtitle">This page wandered off. '
        'Try search on the home page, or browse all eleven shows.</p>'
        '<p><a class="btn" href="./index.html">Go to podcasts</a></p>'), encoding="utf-8")

    icon_src = "favicon.png" if HAS_FAVICON else ICON_URL
    icon_type_m = "image/png" if HAS_FAVICON else "image/jpeg"
    (OUT / "manifest.webmanifest").write_text(json.dumps({
        "name": "ChanaUnleashed Podcasts", "short_name": "ChanaUnleashed",
        "description": "Eleven original podcasts. Podcasts for outwork the algorithm!",
        "id": ".", "start_url": ".", "scope": ".", "display": "standalone",
        "orientation": "portrait", "lang": "en",
        "categories": ["entertainment", "music", "education"],
        "background_color": "#0d0b08", "theme_color": "#0d0b08",
        "icons": [
            {"src": icon_src, "sizes": "512x512", "type": icon_type_m,
             "purpose": "any"},
            {"src": icon_src, "sizes": "512x512", "type": icon_type_m,
             "purpose": "maskable"},
        ],
    }, indent=2), encoding="utf-8")

    # Offline fallback page (served by the service worker).
    (OUT / "offline.html").write_text(shell(
        "Offline", "You are offline. Saved ChanaUnleashed pages still open.",
        "offline.html",
        '<h1>You are offline &#128081;</h1>'
        '<p class="subtitle">No connection right now. Pages you already '
        'visited still open from your device, and everything returns '
        'when you are back online.</p>'
        '<p><a class="btn" href="./index.html">Open saved home</a> '
        '<a class="btn" href="./passport.html">My passport</a></p>'),
        encoding="utf-8")

    # Service worker, generated by the build into dist root (sw.js) so
    # only build.py needs uploading. Cache version = hash of the CSS +
    # scripts + newest episode, so every real update busts old caches.
    # Navigations: network-first (fresh pages), fallback to the cached
    # visited page, then offline.html. Same-origin static assets:
    # stale-while-revalidate. Audio/YouTube/cross-origin: untouched.
    sw_version = hashlib.sha256(
        (CSS + BATCH6_SCRIPT + (latest[0]["slug"] if latest else "")
         + str(len(latest))).encode("utf-8")).hexdigest()[:12]
    precache = ["./", "./index.html", "./offline.html",
                "./manifest.webmanifest", "./favicon.png",
                "./king-gold.jpg", "./queen.jpg",
                "./passport.html", "./favorites.html", "./about.html",
                "./music.html", "./topics.html", "./health-picks.html",
                "./guestbook.html"]
    precache += ["./" + p for p in sitemap
                 if p.startswith("shows/") and p.endswith("/index.html")]
    sw_js = (
        '"use strict";\n'
        f'var CACHE="cu-{sw_version}";\n'
        f'var CORE={json.dumps(precache)};\n'
        'self.addEventListener("install",function(e){'
        'e.waitUntil(caches.open(CACHE).then(function(c){'
        'return Promise.all(CORE.map(function(u){'
        'return c.add(u).catch(function(){});}));})'
        '.then(function(){return self.skipWaiting();}));});\n'
        'self.addEventListener("activate",function(e){'
        'e.waitUntil(caches.keys().then(function(keys){'
        'return Promise.all(keys.map(function(k){'
        'return k===CACHE?null:caches.delete(k);}));})'
        '.then(function(){return self.clients.claim();}));});\n'
        'self.addEventListener("fetch",function(e){'
        'var req=e.request;if(req.method!=="GET")return;'
        'var url=new URL(req.url);'
        'if(url.origin!==self.location.origin)return;'
        'if(req.mode==="navigate"){'
        'e.respondWith(fetch(req).then(function(res){'
        'var copy=res.clone();'
        'caches.open(CACHE).then(function(c){c.put(req,copy);});'
        'return res;}).catch(function(){'
        'return caches.match(req,{ignoreSearch:true}).then(function(hit){'
        'return hit||caches.match("./offline.html");});}));return;}'
        'e.respondWith(caches.match(req).then(function(hit){'
        'var net=fetch(req).then(function(res){'
        'if(res&&res.ok){var copy=res.clone();'
        'caches.open(CACHE).then(function(c){c.put(req,copy);});}'
        'return res;}).catch(function(){return hit;});'
        'return hit||net;}));});\n'
    )
    (OUT / "sw.js").write_text(sw_js, encoding="utf-8")

    (OUT / "opensearch.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<OpenSearchDescription xmlns="http://a9.com/-/spec/opensearch/1.1/">'
        "<ShortName>ChanaUnleashed</ShortName>"
        "<Description>Search ChanaUnleashed podcast episodes</Description>"
        f'<Url type="text/html" template="{SITE_URL}/?q={{searchTerms}}"/>'
        "</OpenSearchDescription>\n", encoding="utf-8")

    (OUT / "humans.txt").write_text(
        "/* TEAM */\nCreator: ChanaUnleashed\n"
        f"Site: {SITE_URL}/\nLinks: {LINKTREE}\n\n/* SITE */\n"
        "Eleven original podcasts, updated automatically from RSS.\n"
        "Built with Python, hosted free on GitHub Pages.\n", encoding="utf-8")

    urls = "".join(
        f"  <url><loc>{html.escape(SITE_URL + '/' + p if p else SITE_URL + '/')}</loc></url>\n"
        for p in sitemap
    )
    (OUT / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{urls}</urlset>\n",
        encoding="utf-8",
    )
    (OUT / "search.json").write_text(
        json.dumps(search_index, ensure_ascii=False), encoding="utf-8"
    )
    (OUT / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\nSitemap: {SITE_URL}/sitemap.xml\n", encoding="utf-8"
    )
    total = sum(v["episodes"] for v in report.values())
    yt_matched = sum(v["matched"] for v in youtube_report.values())
    print(json.dumps({"site_url": SITE_URL, "shows": report,
                      "total_episodes": total,
                      "youtube": youtube_report,
                      "youtube_matched": yt_matched}, indent=2))


if __name__ == "__main__":
    build()
