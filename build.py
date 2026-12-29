#!/usr/bin/env python3
"""Build the ChanaUnleashed static site from 9 podcast RSS feeds.

Stdlib only. Output: dist/
Config: SITE_URL env var (no trailing slash), e.g.
  SITE_URL=https://chanaunleashed.github.io python3 build.py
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
    "SITE_URL", "https://chanaunleashed.github.io"
).rstrip("/")
OUT = Path(__file__).parent / "dist"
LINKTREE = "https://linktr.ee/chanaunleashed"
ICON_URL = os.environ.get("ICON_URL", "https://d3t3ozftmdmh3i.cloudfront.net/staging/podcast_uploaded_nologo/47256364/47256364-1795454586241-b61be1ef892cd.jpg")
FAVICON_SRC = Path(__file__).parent / "favicon.png"  # gold King, 512x512, in repo root
HAS_FAVICON = FAVICON_SRC.exists()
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
    # spot-the-danger: Apple ID unknown, button omitted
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
    ("All Links", LINKTREE),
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
    Other buttons (Spotify/Apple/All Links) sit compact in the row below."""
    below_row = f'<div class="actions">{below}</div>' if below else ""
    return (f'<div class="actions-top">{youtube_btn()}{google_btn(google_topic)}</div>'
            + below_row)

# One script wires up every big share row on a page; include it once only,
# after the last share row, else handlers would attach twice.
SHARE_SCRIPT = """<script>(function(){function copyLink(b,u,msg){var old=b.textContent;function done(){b.textContent=msg||"Copied!";setTimeout(function(){b.textContent=old},msg?3500:2000)}if(navigator.clipboard&&navigator.clipboard.writeText){navigator.clipboard.writeText(u).then(done,function(){window.prompt("Copy this link:",u)})}else{window.prompt("Copy this link:",u)}}document.querySelectorAll("[data-copy]").forEach(function(b){b.addEventListener("click",function(){copyLink(b,b.getAttribute("data-copy"),b.getAttribute("data-copy-msg"))})});document.querySelectorAll("[data-share-main]").forEach(function(b){b.addEventListener("click",function(){var u=b.getAttribute("data-share-url"),t=b.getAttribute("data-share-title");if(navigator.share){navigator.share({title:t,text:t,url:u}).catch(function(){})}else{copyLink(b,u)}})});})();</script>"""


def share_row(page_url, share_title, button_label):
    """Big share row: main share/copy + WhatsApp/Facebook/X/Threads/
    TikTok/Instagram/Copy link. TikTok and Instagram have no web share
    URL, so those buttons copy the link for pasting in the app."""
    text_q = quote(share_title, safe="")
    url_q = quote(page_url, safe="")
    threads_q = quote(f"{share_title} {page_url}", safe="")
    title_attr = html.escape(share_title, quote=True)
    url_attr = html.escape(page_url, quote=True)
    return f"""
<div class="share-big" aria-label="{html.escape(button_label, quote=True)}">
<button type="button" class="share-main" data-share-main data-share-title="{title_attr}" data-share-url="{url_attr}">&#128279; {html.escape(button_label)}</button>
<a class="share-whatsapp" href="https://wa.me/?text={text_q}%20{url_q}" target="_blank" rel="noopener">WhatsApp</a>
<a class="share-facebook" href="https://www.facebook.com/sharer/sharer.php?u={url_q}" target="_blank" rel="noopener">Facebook</a>
<a class="share-x" href="https://twitter.com/intent/tweet?text={text_q}&amp;url={url_q}" target="_blank" rel="noopener">X</a>
<a class="share-threads" href="https://www.threads.net/intent/post?text={threads_q}" target="_blank" rel="noopener">Threads</a>
<button type="button" class="share-copy share-tiktok" data-copy="{url_attr}" data-copy-msg="Link copied — paste in TikTok">TikTok</button>
<button type="button" class="share-copy share-instagram" data-copy="{url_attr}" data-copy-msg="Link copied — paste in Instagram">Instagram</button>
<button type="button" class="share-copy share-copylink" data-copy="{url_attr}">Copy link</button>
</div>"""

CSS = """
:root{--bg:#0d0b08;--card:#1a160f;--card2:#221c12;--text:#f5efe3;--muted:#c9b995;
--gold:#d4a72c;--gold2:#f2c94c;--border:#3a2f1a}
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;background:var(--bg);
color:var(--text);line-height:1.65}
a{color:var(--gold2)}
a:focus-visible{outline:3px solid var(--gold2);outline-offset:2px}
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
.share-big .share-main{background:var(--gold);color:#171106;border:2px solid var(--gold);
border-radius:12px;padding:.7rem 1.1rem;font-weight:900;font-size:1.02rem;cursor:pointer;
font-family:inherit;box-shadow:0 6px 20px rgba(0,0,0,.35)}
.share-big .share-main:hover{background:var(--gold2)}
.share-big a,.share-big .share-copy{background:transparent;color:var(--gold2);
border:2px solid var(--gold);border-radius:12px;padding:.6rem .8rem;text-decoration:none;
font-weight:800;font-size:.94rem;cursor:pointer;font-family:inherit;display:inline-flex;align-items:center;justify-content:center}
.share-big a:hover,.share-big .share-copy:hover{background:var(--card2);color:#ffe08a}
@media(max-width:640px){.share-big .share-main{flex:1 1 100%;font-size:1.08rem;padding:.85rem}
.share-big a,.share-big .share-copy{flex:1 1 21%;padding:.6rem .3rem;font-size:.9rem}}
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
.social{display:flex;flex-wrap:wrap;gap:.55rem;justify-content:center;align-items:center;margin:0 auto 1rem}
.social a{display:inline-flex;align-items:center;justify-content:center;line-height:1.2;
background:var(--card);border:1px solid var(--border);border-radius:999px;
padding:.45rem .95rem;text-decoration:none;font-weight:700;color:var(--text)}
.social a:hover{border-color:var(--gold);color:var(--gold2)}
.social a.social-youtube{background:linear-gradient(180deg,#b30000,#7a0000);color:#ffe600;
border:3px solid #ffe600;padding:.85rem 1.6rem;font-size:1.12rem;font-weight:900;
box-shadow:0 8px 24px rgba(200,0,0,.45)}
.social a.social-youtube:hover{background:linear-gradient(180deg,#990000,#660000);color:#ffe600}
#toTop{position:fixed;right:1rem;bottom:1rem;z-index:20;background:var(--gold);color:#171106;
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


def shell(title, description, path, body, og_image="", json_ld=None):
    canonical = f"{SITE_URL}/{path}" if path else f"{SITE_URL}/"
    depth = path.count("/") if path else 0
    root = "../" * depth if depth else "./"
    og = f'<meta property="og:image" content="{html.escape(og_image, quote=True)}">' if og_image else ""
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
<header><div class="bar">
<a class="brand" href="{root}index.html">ChanaUnleashed</a>
<nav aria-label="Main">
<a href="{root}index.html">Podcasts &amp; Topics</a>
<a href="{root}health-picks.html">Health Picks</a>
<a href="{root}topics.html">Topics</a>
<a href="{root}music.html">Music</a>
<a href="{root}about.html">About</a>
<a href="{LINKTREE}" target="_blank" rel="noopener">All Links</a>
</nav></div></header>
<main>
{body}
</main>
<footer>
<nav class="social" aria-label="Social links">{''.join(f'<a class="social-youtube" href="{u}" target="_blank" rel="noopener">&#9654; {n}</a>' if n == "YouTube" else f'<a href="{u}" target="_blank" rel="noopener">{n}</a>' for n, u in SOCIALS)}</nav>
<p>{html.escape(DISCLOSURE)}</p>
<p>&copy; {datetime.now(timezone.utc).year} ChanaUnleashed &middot; Podcasts for outwork the algorithm! &middot;
<a href="{LINKTREE}" target="_blank" rel="noopener">linktr.ee/chanaunleashed</a></p>
</footer>
<button id="toTop" type="button" aria-label="Back to top">&uarr; Top</button>
<script>(function(){{var b=document.getElementById("toTop");function t(){{b.style.display=(window.scrollY>600)?"block":"none"}}window.addEventListener("scroll",t,{{passive:true}});t();b.addEventListener("click",function(){{window.scrollTo({{top:0,behavior:"smooth"}})}})}})();</script>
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
        meta = f'{html.escape(ep["show_title"])}<br>{meta}'
    badges = ""
    if ep.get("duration") or ep.get("date_label"):
        badges = '<span class="badges">' + "".join(
            f'<span class="badge">{html.escape(x)}</span>'
            for x in [ep.get("date_label", ""), ep.get("duration", "")] if x) + "</span>"
    search_text = html.escape(f'{ep["title"]} {ep["show_title"]}'.lower(), quote=True)
    return (
        f'<a class="card ep-card{accent_class(ep.get("show_slug", ""))}" href="{href}" data-date="{html.escape(ep["date_iso"], quote=True)}" '
        f'data-search="{search_text}">{cover_tag}'
        f'<span class="card-title">{html.escape(ep["title"])}</span>'
        f'{badges}<span class="card-meta">{meta}</span></a>'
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

    sitemap = ["", "music.html", "about.html"]
    show_cards = []
    latest = []
    search_index = []
    health_picks = {}
    topics = {}
    report = {}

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
                    "desc_plain": plain_text(raw_desc), "raw_desc": raw_desc,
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
            })

        for idx, ep in enumerate(episodes):
            path = f"shows/{slug}/{ep['slug']}.html"
            sitemap.append(path)
            player = (
                f'<audio controls preload="none" src="{html.escape(ep["audio"], quote=True)}"></audio>'
                if ep["audio"] else ""
            )
            cover_tag = (
                f'<img class="cover" src="{html.escape(ep["cover"], quote=True)}" '
                f'alt="{html.escape(title, quote=True)} cover art" loading="lazy">'
                if ep["cover"] else ""
            )
            disclosure_box = (
                f'<div class="disclosure"><strong>Affiliate disclosure:</strong> {html.escape(DISCLOSURE)}</div>'
                if slug == "fat-loss-healthy-food-and-fasting" else ""
            )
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
            share_markup = share_row(page_url, f'{ep["title"]} \u2014 {title}',
                                     "Share this episode")
            share_row_top = share_markup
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
                more = ('<h2>More episodes</h2><div class="grid">'
                        + "".join(ep_card(m, f'{m["slug"]}.html') for m in picks) + "</div>")

            body = f"""
<a class="back" href="index.html">&larr; {html.escape(title)}</a>
<div class="hero page-head{accent_class(slug)}"><div>{cover_tag}</div><div>
<h1>{html.escape(ep['title'])}</h1>
<p class="subtitle">{html.escape(title)}{' &middot; ' + meta_bits if meta_bits else ''}</p>
{player}
{share_row_top}
{ep_badges}
{top_actions(ep['title'], spotify_btn + apple_btn(slug) + f'<a class="btn btn-outline" href="{LINKTREE}" target="_blank" rel="noopener">All Links</a>')}
</div></div>
{disclosure_box}
<div class="notes">{ep['desc_html']}</div>
<p style="margin-top:2rem"><a class="btn" href="{LINKTREE}" target="_blank" rel="noopener">Follow ChanaUnleashed everywhere</a></p>
{pn}
{more}
{top_actions(ep['title'])}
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
<h1>{html.escape(title)}</h1>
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
<span class="card-title">{html.escape(title)}</span>
<span class="card-meta">{html.escape(show['description'])}</span>
<span class="card-meta">{len(episodes)} episodes</span></a>""")

    latest.sort(key=lambda e: e["dt"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    latest_cards = "".join(
        ep_card(ep, f'shows/{ep["show_slug"]}/{ep["slug"]}.html', show_title=True)
        for ep in latest[:12]
    )
    home_body = f"""
<h1>Podcasts for outwork the algorithm!</h1>
<p class="subtitle">Nine original ChanaUnleashed shows: health, sleep, mystery, psychology,
wonders, money, Buddhism, friendly company, and personal safety. Every episode has its own
page here, updated automatically.</p>
<p class="notes" style="margin-bottom:1.75rem">ChanaUnleashed is a podcaster, entrepreneur
and creator based in Tokyo, Japan, making honest, friendly podcasts for your day and your
night — plus daily media and original lo-fi and ambient music. Start with any show below,
or read <a href="about.html">more about ChanaUnleashed</a>.</p>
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
<div class="grid">{''.join(show_cards)}</div>
<h2>Latest episodes</h2>
<div class="grid">{latest_cards}</div>
<p style="margin-top:2rem"><a class="btn" href="{LINKTREE}" target="_blank" rel="noopener">All ChanaUnleashed links</a></p>
{top_actions()}
<h2>Share ChanaUnleashed</h2>
{share_row(f"{SITE_URL}/", "ChanaUnleashed — Podcasts for outwork the algorithm!", "Share ChanaUnleashed")}
{SHARE_SCRIPT}
<script>
(function(){{
var input=document.getElementById("siteSearch"),wrap=document.getElementById("searchWrap"),
grid=document.getElementById("searchGrid"),count=document.getElementById("searchCount"),
index=null;
function load(){{if(index)return Promise.resolve(index);
return fetch("search.json").then(function(r){{return r.json()}}).then(function(d){{index=d;return d}})}}
function card(ep){{
var a=document.createElement("a");a.className="card ep-card"+(ep.accent?" show-"+ep.accent:"");a.href=ep.url;
if(ep.cover){{var img=document.createElement("img");img.className="cover";img.src=ep.cover;
img.alt=ep.title+" cover art";img.loading="lazy";a.appendChild(img)}}
var t=document.createElement("span");t.className="card-title";t.textContent=ep.title;a.appendChild(t);
var m=document.createElement("span");m.className="card-meta";
m.textContent=ep.show+(ep.date?" \\u00b7 "+ep.date:"");a.appendChild(m);return a}}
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
              "Nine original podcasts by ChanaUnleashed: health, sleep, mystery, psychology, wonders, money, Buddhism, company and safety. Podcasts for outwork the algorithm!",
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
<h1>About ChanaUnleashed</h1>
<div class="notes">
<p>ChanaUnleashed is a podcaster, entrepreneur and creator based in Tokyo, Japan.
He makes podcasts for your day and your night: honest, friendly shows you can
listen to while you work, walk, cook, rest, or fall asleep. Nine original shows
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
<p style="margin-top:1.75rem"><a class="btn" href="https://linktr.ee/chanaunleashed" target="_blank" rel="noopener">All Links</a></p>
{SHARE_SCRIPT}
"""
    (OUT / "about.html").write_text(
        shell("About", "Podcaster, entrepreneur and creator covering health, sleep, mystery, psychology, wonders, money and Buddhism.",
              "about.html", about_body),
        encoding="utf-8",
    )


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
        "<description>Nine original podcasts: health, sleep, mystery, psychology, wonders, "
        "money, Buddhism, company and safety.</description>"
        f"<language>en</language>{''.join(feed_items)}</channel></rss>\n", encoding="utf-8")

    (OUT / "404.html").write_text(shell(
        "Page not found", "This ChanaUnleashed page could not be found.", "404.html",
        '<h1>404 — Page not found</h1><p class="subtitle">This page wandered off. '
        'Try search on the home page, or browse all nine shows.</p>'
        '<p><a class="btn" href="./index.html">Go to podcasts</a></p>'), encoding="utf-8")

    (OUT / "manifest.webmanifest").write_text(json.dumps({
        "name": "ChanaUnleashed Podcasts", "short_name": "ChanaUnleashed",
        "description": "Nine original podcasts. Podcasts for outwork the algorithm!",
        "start_url": ".", "scope": ".", "display": "standalone",
        "background_color": "#0d0b08", "theme_color": "#0d0b08",
        "icons": [{"src": "favicon.png" if HAS_FAVICON else ICON_URL,
                   "sizes": "512x512",
                   "type": "image/png" if HAS_FAVICON else "image/jpeg",
                   "purpose": "any"}],
    }, indent=2), encoding="utf-8")

    (OUT / "opensearch.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<OpenSearchDescription xmlns="http://a9.com/-/spec/opensearch/1.1/">'
        "<ShortName>ChanaUnleashed</ShortName>"
        "<Description>Search ChanaUnleashed podcast episodes</Description>"
        f'<Url type="text/html" template="{SITE_URL}/?q={{searchTerms}}"/>'
        "</OpenSearchDescription>\n", encoding="utf-8")

    (OUT / "humans.txt").write_text(
        "/* TEAM */\nCreator: ChanaUnleashed (Gayan Chanaka Wijayawardhana)\n"
        f"Site: {SITE_URL}/\nLinks: {LINKTREE}\n\n/* SITE */\n"
        "Nine original podcasts, updated automatically from RSS.\n"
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
    print(json.dumps({"site_url": SITE_URL, "shows": report, "total_episodes": total}, indent=2))


if __name__ == "__main__":
    build()
