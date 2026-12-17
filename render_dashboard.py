#!/usr/bin/env python3
"""
Kindle 4 (D01100) daily dashboard renderer.

Version : 5.3.0
Output  : 600x800, 8-bit grayscale PNG (16 gray levels, no alpha) - exactly what
          `eips -g` on a Kindle 4 expects.
Needs   : Python 3.9+ and Pillow. No other dependencies (stdlib urllib/xml only).

Usage
    python render_dashboard.py                    -> output/dashboard.png (live data)
    python render_dashboard.py --sample           -> offline layout test, no network
    python render_dashboard.py --out some.png     -> custom output path

Data sources (all free, no API keys):
    Weather   Open-Meteo forecast API
    Swell     Open-Meteo marine API
    Headlines ABC / BBC / Al Jazeera / Guardian / NYT RSS (see config.json)
    Quote     bundled quotes.json, one per day
    Webcam    optional - set cam_image_url (or cam_image_path) in config.json
"""
import argparse
import html
import io
import json
import math
import os
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

VERSION = "5.3.0"
HERE = os.path.dirname(os.path.abspath(__file__))
W, H = 600, 800
SS = 4  # supersampling factor for icons / scene artwork

SANS_B, SANS = "DejaVuSans-Bold.ttf", "DejaVuSans.ttf"
SERIF_B, SERIF_I = "DejaVuSerif-Bold.ttf", "DejaVuSerif-Italic.ttf"
SERIF_BI = "DejaVuSerif-BoldItalic.ttf"
# Headlines: Inter (SIL OFL, variable font). "file#700" = weight 700.
HEAD_B = "Inter.ttf#700"
HEAD_SIZE = 26

BLACK, WHITE = 0, 255
GRAY_DK, GRAY_MD, GRAY_LT = 85, 140, 215


@lru_cache(maxsize=None)
def font(name, size):
    """Load a bundled font. 'File.ttf#700' loads a variable font at weight 700
    (and, for fonts with an optical-size axis, the optical size matching `size`)."""
    path, _, weight = name.partition("#")
    f = ImageFont.truetype(os.path.join(HERE, "fonts", path), size)
    if weight:
        values = []
        for ax in f.get_variation_axes():
            nm = ax["name"]
            nm = nm.decode() if isinstance(nm, bytes) else nm
            if "ptical" in nm:
                values.append(min(ax["maximum"], max(ax["minimum"], size)))
            else:
                values.append(min(ax["maximum"], max(ax["minimum"], float(weight))))
        f.set_variation_by_axes(values)
    return f


# --------------------------------------------------------------------------
# Config + data
# --------------------------------------------------------------------------
def load_config():
    with open(os.path.join(HERE, "config.json"), encoding="utf-8") as fh:
        return json.load(fh)


def http_get(url, timeout=25):
    req = urllib.request.Request(
        url, headers={"User-Agent": f"kindle-dashboard/{VERSION} (personal e-ink display)"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def http_get_retry(url, tries=4, waits=(4, 12, 30), timeout=25):
    """http_get with back-off. Open-Meteo answers 429 (Too Many Requests) to the
    shared GitHub runner addresses now and then; waiting a little usually clears it."""
    last = None
    for i in range(tries):
        try:
            return http_get(url, timeout=timeout)
        except Exception as exc:  # HTTPError, URLError, timeouts
            last = exc
            code = getattr(exc, "code", None)
            if code is not None and code < 500 and code != 429:
                raise  # a real client error (bad URL...): retrying will not help
            if i < tries - 1:
                wait = waits[min(i, len(waits) - 1)]
                print(f"  retry {i + 1}/{tries - 1} in {wait}s after: {exc}", file=sys.stderr)
                time.sleep(wait)
    raise last


def load_cache(cfg, today):
    """Last good weather/marine data, published next to the image on GitHub Pages.
    Only used when today's live fetch fails, and only if it is from today."""
    url = cfg.get("cache_url")
    if not url:
        return {}
    try:
        c = json.loads(http_get(url, timeout=15))
        saved = datetime.fromisoformat(c["time"])
        age_h = (datetime.now(timezone.utc) - saved).total_seconds() / 3600
        if age_h > 12:
            return {}
        w = c.get("weather")
        if w and w["days"][0]["date"] != today:
            dates = [x["date"] for x in w.get("daily", [])]
            # shift to today if the older forecast covers it, else it is no use
            w = weather_for_day(w["daily"], dates.index(today)) if today in dates else None
        return {"weather": w, "marine": c.get("marine"), "age_h": age_h}
    except Exception as exc:
        print(f"cache unavailable: {exc}", file=sys.stderr)
        return {}


def compass(deg):
    names = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
             "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
    return names[int((deg % 360) / 22.5 + 0.5) % 16]


def fetch_weather(cfg):
    url = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={cfg['latitude']}&longitude={cfg['longitude']}"
        "&daily=temperature_2m_max,temperature_2m_min,precipitation_sum,"
        "weather_code,sunrise,sunset,uv_index_max,wind_speed_10m_max"
        "&hourly=uv_index"
        "&current=temperature_2m&timezone=auto&forecast_days=4"
    )
    j = json.loads(http_get_retry(url))
    d = j["daily"]
    daily = []
    for i in range(len(d["time"])):
        daily.append({
            "date": d["time"][i],
            "max": d["temperature_2m_max"][i],
            "min": d["temperature_2m_min"][i],
            "rain": d["precipitation_sum"][i] or 0.0,
            "code": d["weather_code"][i],
            "sunrise": d["sunrise"][i][11:16],
            "sunset": d["sunset"][i][11:16],
            "uv": d["uv_index_max"][i],
            "wind": d["wind_speed_10m_max"][i],
            "sunscreen": sunscreen_window(j.get("hourly"), d["time"][i]),
        })
    weather = weather_for_day(daily, 0)
    weather["now"] = j.get("current", {}).get("temperature_2m")
    weather["now_time"] = (j.get("current", {}).get("time") or "")[11:16]
    return weather


def weather_for_day(daily, i):
    """The dashboard's weather dict as seen from day `i` of the forecast (0 = today).
    There is no current reading for a future day."""
    day = daily[i]
    return {
        "now": None, "now_time": "",
        "days": daily[i:i + 3],
        "daily": daily,
        "sunrise": day["sunrise"], "sunset": day["sunset"],
        "uv": day["uv"], "wind": day["wind"], "sunscreen": day["sunscreen"],
    }


def sunscreen_window(hourly, date, threshold=3.0):
    """Hours (start, end) of today when the UV index is >= 3 (sun protection
    recommended), widened to whole hours. None if hourly data is missing;
    (None, None) if UV never reaches the threshold today."""
    try:
        pts = [(int(t[11:13]), u) for t, u in zip(hourly["time"], hourly["uv_index"])
               if t.startswith(date) and u is not None]
    except Exception:
        return None
    if not pts:
        return None
    pts.sort()
    start = end = None
    for i, (h, u) in enumerate(pts):
        if u >= threshold:
            if start is None:
                # the crossing happened inside the previous hour: start from it
                start = pts[i - 1][0] if i else h
            end = h
    if start is None:
        return (None, None)
    return (start, min(24, end + 1))


def fetch_marine(cfg):
    url = (
        "https://marine-api.open-meteo.com/v1/marine"
        f"?latitude={cfg['marine_latitude']}&longitude={cfg['marine_longitude']}"
        "&daily=wave_height_max,swell_wave_height_max,swell_wave_period_max,"
        "swell_wave_direction_dominant&timezone=auto&forecast_days=2"
    )
    d = json.loads(http_get_retry(url))["daily"]
    def day(i):
        def val(key):
            seq = d.get(key) or []
            return seq[i] if i < len(seq) else None
        height = val("swell_wave_height_max") or val("wave_height_max")
        if height is None:
            return None
        direction = val("swell_wave_direction_dominant")
        return {"height": height, "period": val("swell_wave_period_max"),
                "dir": compass(direction) if direction is not None else ""}

    today = day(0)
    if today:
        today["tomorrow"] = day(1)
    return today


NOISE = re.compile(r"^(live|watch|video|quiz|podcast|photos?|gallery|opinion|in pictures)\b[:\s-]*", re.I)
TAIL = re.compile(r"\s*[|\-–—]\s*(ABC News|BBC News|Al Jazeera|The Guardian|NYT.*)$", re.I)


def fetch_feed(url, limit=10):
    root = ET.fromstring(http_get(url))
    out = []
    for item in root.iter("item"):
        t = item.findtext("title")
        if not t:
            continue
        t = html.unescape(t)
        t = re.sub(r"\s+", " ", t).strip()
        t = TAIL.sub("", t)
        if t and not re.search(r"[\-–—|:]\s*(podcast|video|audio|quiz)s?$", t, re.I):
            out.append(t)
        if len(out) >= limit:
            break
    return out


def words(title):
    return {w for w in re.findall(r"[a-z0-9]+", title.lower()) if len(w) > 3}


def similar(a, b):
    wa, wb = words(a), words(b)
    if not wa or not wb:
        return False
    return len(wa & wb) / min(len(wa), len(wb)) >= 0.5


def wrap(text, fnt, max_w, measure):
    lines, cur = [], ""
    for w in text.split():
        trial = (cur + " " + w).strip()
        if measure.textlength(trial, font=fnt) <= max_w:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def clip_lines(lines, fnt, max_w, measure, n=2):
    if len(lines) <= n:
        return lines
    kept = lines[:n]
    last = " ".join(lines[n - 1:])
    while measure.textlength(last + "…", font=fnt) > max_w and " " in last:
        last = last.rsplit(" ", 1)[0]
    kept[-1] = last.rstrip(" ,;:-") + "…"
    return kept


def fetch_headlines(cfg, fnt, max_w):
    """One headline per slot (AUSTRALIA, WORLD, WORLD, TECH). For each slot the
    'clearest' story across that category's outlets wins: near the top of its
    feed, fits in two lines, concise, not a live-blog/video/quiz item, and not a
    repeat of a story already chosen."""
    measure = ImageDraw.Draw(Image.new("L", (10, 10)))
    pools = {}
    for cat, urls in cfg["feeds"].items():
        cands = []
        for oi, url in enumerate(urls):
            try:
                for rank, title in enumerate(fetch_feed(url)):
                    cands.append((oi, rank, title))
            except Exception as exc:  # one bad feed must not kill the dashboard
                print(f"  feed failed ({cat}): {url}: {exc}", file=sys.stderr)
        pools[cat] = cands

    def score(c):
        oi, rank, title = c
        n_lines = len(wrap(title, fnt, max_w, measure))
        s = rank + 0.15 * oi + 0.012 * len(title)
        if n_lines > 2:
            s += 6
        if NOISE.match(title):
            s += 8
        return s

    chosen = []
    for slot in cfg["slots"]:
        best = None
        for c in sorted(pools.get(slot, []), key=score):
            if any(similar(c[2], t) for _, t in chosen):
                continue
            best = c
            break
        if best:
            title = NOISE.sub("", best[2]).strip() or best[2]
            chosen.append((slot, title))
    return chosen


@lru_cache(maxsize=None)
def _quotes():
    with open(os.path.join(HERE, "quotes.json"), encoding="utf-8") as fh:
        return json.load(fh)


def pick_quote(day_index, max_w, max_h):
    """First quote (starting at today's index) that fits the column at >= 19px."""
    measure = ImageDraw.Draw(Image.new("L", (10, 10)))
    qs = _quotes()
    for k in range(len(qs)):
        q = qs[(day_index + k) % len(qs)]
        for size in (22, 21, 20, 19):
            f = font(SERIF_I, size)
            lines = wrap("“" + q["text"] + "”", f, max_w, measure)
            if len(lines) * (size + 6) <= max_h:
                return q, size, lines
    q = qs[day_index % len(qs)]
    f = font(SERIF_I, 19)
    return q, 19, clip_lines(wrap(q["text"], f, max_w, measure), f, max_w, measure, 5)


SAMPLE = {
    "weather": {
        "now": 23.3,
        "now_time": "14:15",
        "days": [
            {"date": "2026-12-12", "max": 24.3, "min": 18.5, "rain": 0.0, "code": 3},
            {"date": "2026-12-13", "max": 22.6, "min": 15.8, "rain": 0.0, "code": 2},
            {"date": "2026-12-14", "max": 27.1, "min": 15.5, "rain": 6.2, "code": 61},
        ],
        "sunrise": "05:04", "sunset": "19:16", "uv": 9.4, "wind": 17.4,
        "sunscreen": (8, 17),
    },
    "marine": {"height": 1.4, "period": 11.3, "dir": "WSW"},
    "headlines": [
        ("AUSTRALIA", "Reserve Bank holds interest rates steady amid inflation concerns"),
        ("WORLD", "Ceasefire talks resume as diplomats meet in Geneva"),
        ("WORLD", "Wildfires force evacuations across southern Europe"),
        ("TECH", "Major chipmaker unveils breakthrough in AI processing power"),
    ],
}


# --------------------------------------------------------------------------
# Icons + scene artwork (drawn supersampled, then reduced for smooth edges)
# --------------------------------------------------------------------------
def _cloud(d, box, e=0, fill=BLACK):
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    d.rounded_rectangle((x0 + h * 0.05 - e, y1 - h * 0.52 - e, x1 - h * 0.05 + e, y1 + e),
                        radius=h * 0.26 + e, fill=fill)
    for cx, cy, r in ((x0 + w * 0.40, y0 + h * 0.46, h * 0.46),
                      (x0 + w * 0.70, y0 + h * 0.60, h * 0.33)):
        d.ellipse((cx - r - e, cy - r - e, cx + r + e, cy + r + e), fill=fill)


def _cloud_outline(d, box, stroke, gap=0):
    if gap:
        _cloud(d, box, e=gap, fill=WHITE)
    _cloud(d, box, e=0, fill=BLACK)
    _cloud(d, box, e=-stroke, fill=WHITE)


def _sun(d, cx, cy, r, ray_in, ray_out, width):
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=BLACK)
    for k in range(8):
        a = k * math.pi / 4
        d.line((cx + math.cos(a) * ray_in, cy + math.sin(a) * ray_in,
                cx + math.cos(a) * ray_out, cy + math.sin(a) * ray_out), fill=BLACK, width=int(width))


def kind_for(code):
    if code == 0:
        return "sun"
    if code == 1:
        return "mostly_sun"
    if code == 2:
        return "partly"
    if code == 3:
        return "cloud"
    if code in (45, 48):
        return "fog"
    if code in (51, 53, 55, 56, 57):
        return "drizzle"
    if code in (61, 63, 65, 66, 67, 80, 81, 82):
        return "rain"
    if code in (95, 96, 99):
        return "storm"
    if code in (71, 73, 75, 77, 85, 86):
        return "rain"
    return "cloud"


def icon(kind, size):
    s = size * SS
    im = Image.new("L", (s, s), WHITE)
    d = ImageDraw.Draw(im)
    st = s * 0.065  # outline thickness

    def B(a, b, c, e):
        return (a * s, b * s, c * s, e * s)

    if kind == "sun":
        _sun(d, s * .5, s * .5, s * .19, s * .30, s * .46, s * .07)
    elif kind in ("mostly_sun", "partly"):
        big = kind == "partly"
        _sun(d, s * .38, s * .36, s * .15, s * .24, s * .36, s * .06)
        _cloud_outline(d, B(.30, .38, .96, .86) if big else B(.46, .52, .96, .90), st, gap=s * .035)
    elif kind == "cloud":
        _cloud_outline(d, B(.05, .26, .95, .80), st)
    elif kind in ("rain", "drizzle", "storm"):
        _cloud_outline(d, B(.06, .10, .94, .62), st)
        if kind == "storm":
            pts = [(.54, .56), (.34, .80), (.48, .80), (.40, .98), (.68, .70), (.53, .70), (.62, .56)]
            d.polygon([(x * s, y * s) for x, y in pts], fill=BLACK)
        else:
            n = 3 if kind == "rain" else 3
            for k in range(n):
                x = (.28 + k * .22) * s
                if kind == "rain":
                    d.line((x + s * .05, s * .68, x - s * .05, s * .90), fill=BLACK, width=int(s * .07))
                else:
                    d.ellipse((x - s * .03, s * .74, x + s * .03, s * .80), fill=BLACK)
    elif kind == "fog":
        for k, (a, b) in enumerate(((.12, .88), (.22, .78), (.12, .88), (.22, .78))):
            y = (.30 + k * .15) * s
            d.line((a * s, y, b * s, y), fill=BLACK, width=int(s * .07))
    return im.resize((size, size), Image.LANCZOS)


def drop_icon(size):
    s = size * SS
    im = Image.new("L", (s, s), WHITE)
    d = ImageDraw.Draw(im)
    d.polygon([(s * .5, s * .04), (s * .86, s * .62), (s * .14, s * .62)], fill=BLACK)
    d.ellipse((s * .14, s * .38, s * .86, s * .96), fill=BLACK)
    return im.resize((size, size), Image.LANCZOS)


def scene(w, h, sun_frac, swell_m, code):
    """Stylised Perth-coast panel: sky, sun/moon on its real arc, layered swell.
    Daytime is light; night flips to a dark sky with a crescent moon and stars."""
    S = 3
    ww, hh = w * S, h * S
    day = sun_frac is not None and 0.0 <= sun_frac <= 1.0
    ink = BLACK if day else WHITE            # line colour on the sea
    im = Image.new("L", (ww, hh), WHITE if day else 24)
    d = ImageDraw.Draw(im)
    hz = int(hh * 0.50)
    for y in range(hz):                                  # sky: soft gradient
        d.line((0, y, ww, y), fill=(255 - int(38 * (y / hz) ** 1.3)) if day else (24 + int(78 * (y / hz) ** 1.3)))
    for y in range(hz, hh):                              # sea base
        t = (y - hz) / (hh - hz)
        d.line((0, y, ww, y), fill=int(196 - 70 * t) if day else int(96 - 60 * t))

    if day:
        a = math.pi * sun_frac
        sx = ww * 0.5 - math.cos(a) * ww * 0.36
        sy = hz - math.sin(a) * hz * 0.72 - 6 * S
        r = 15 * S
        d.ellipse((sx - r - 3 * S, sy - r - 3 * S, sx + r + 3 * S, sy + r + 3 * S), fill=235)
        d.ellipse((sx - r, sy - r, sx + r, sy + r), fill=WHITE, outline=BLACK, width=int(2.4 * S))
        for k in range(12):
            ang = k * math.pi / 6
            d.line((sx + math.cos(ang) * (r + 5 * S), sy + math.sin(ang) * (r + 5 * S),
                    sx + math.cos(ang) * (r + 11 * S), sy + math.sin(ang) * (r + 11 * S)),
                   fill=BLACK, width=int(2 * S))
    else:
        mx, my, r = ww * 0.47, hz * 0.34, 15 * S
        mask = Image.new("L", (ww, hh), 0)
        md = ImageDraw.Draw(mask)
        md.ellipse((mx - r, my - r, mx + r, my + r), fill=255)
        md.ellipse((mx - r + 9 * S, my - r - 4 * S, mx + r + 9 * S, my + r - 4 * S), fill=0)
        im.paste(WHITE, (0, 0), mask)                    # crescent moon
        for sx_, sy_ in ((0.16, 0.22), (0.30, 0.58), (0.62, 0.16), (0.70, 0.52), (0.90, 0.24), (0.84, 0.70), (0.08, 0.62)):
            x, y = ww * sx_, hz * sy_
            d.line((x - 3 * S, y, x + 3 * S, y), fill=WHITE, width=S)
            d.line((x, y - 3 * S, x, y + 3 * S), fill=WHITE, width=S)

    if code >= 2:                                        # a couple of drifting clouds
        for bx, by, bw in ((0.05, 0.12, 0.28), (0.68, 0.30, 0.24)):
            box = (ww * bx, hz * by, ww * (bx + bw), hz * by + ww * bw * 0.40)
            _cloud(d, box, e=0, fill=150 if day else 170)
            _cloud(d, box, e=-1.6 * S, fill=246 if day else 70)

    d.line((0, hz, ww, hz), fill=ink, width=int(1.6 * S))
    amp_k = 0.7 + min(max(swell_m or 1.0, 0.3), 3.0) * 0.45
    rows = 5
    for i in range(rows):                                # layered swell, back to front
        t = i / (rows - 1)
        y0 = hz + 7 * S + (t ** 1.5) * (hh - hz - 20 * S)
        amp = (1.5 + 6.5 * t) * amp_k * S
        wl = (30 + 70 * t) * S
        ph = i * 1.9
        pts = [(x, y0 + amp * math.sin(2 * math.pi * x / wl + ph)) for x in range(-S, ww + 2 * S, S)]
        shade = int(188 - 62 * t) if day else int(88 - 44 * t)
        d.polygon(pts + [(ww, hh), (0, hh)], fill=shade)
        d.line(pts, fill=ink, width=int((1.2 + 1.6 * t) * S))
        hi = min(255, shade + 70) if day else min(255, shade + 60)
        d.line([(x, y + (3 + 3 * t) * S) for x, y in pts], fill=hi, width=S)
    return im.resize((w, h), Image.LANCZOS)


def dither_to_panel(img, w, h):
    """Photo -> 16:9 crop -> light contrast boost -> Floyd-Steinberg to 16 levels."""
    img = img.convert("L")
    tw, th = img.size
    target = w / h
    if tw / th > target:
        nw = int(th * target)
        img = img.crop(((tw - nw) // 2, 0, (tw - nw) // 2 + nw, th))
    else:
        nh = int(tw / target)
        img = img.crop((0, (th - nh) // 2, tw, (th - nh) // 2 + nh))
    img = img.resize((w, h), Image.LANCZOS)
    lo, hi = img.getextrema()
    if hi - lo > 8:
        img = img.point(lambda v: max(0, min(255, int((v - lo) * 255 / (hi - lo)))))
    pal = Image.new("P", (1, 1))
    pal.putpalette([v for g in range(16) for v in (g * 17,) * 3] + [0] * (768 - 48))
    return img.convert("RGB").quantize(palette=pal, dither=Image.FLOYDSTEINBERG).convert("L")


# --------------------------------------------------------------------------
# Text helpers
# --------------------------------------------------------------------------
def spaced(d, xy, text, fnt, fill, tracking=1.5, anchor="l"):
    """Letter-spaced text. anchor l / m / r on the x axis, 'a' (ascender) on y."""
    widths = [d.textlength(c, font=fnt) for c in text]
    total = sum(widths) + tracking * (len(text) - 1)
    x, y = xy
    if anchor == "m":
        x -= total / 2
    elif anchor == "r":
        x -= total
    for c, w_ in zip(text, widths):
        d.text((x, y), c, font=fnt, fill=fill, anchor="la")
        x += w_ + tracking
    return total


def ordinal(n):
    if 10 <= n % 100 <= 20:
        return "th"
    return {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")


def temp(v):
    return "--" if v is None else str(int(round(v)))


def t12(hhmm):
    h, m = int(hhmm[:2]), hhmm[3:5]
    return f"{(h % 12) or 12}:{m}{'am' if h < 12 else 'pm'}"


def t12h(hour):
    """8 -> '8am', 17 -> '5pm' (24 -> '12am')."""
    hour %= 24
    return f"{(hour % 12) or 12}{'am' if hour < 12 else 'pm'}"


def rain_text(mm):
    return "Dry" if mm < 0.5 else f"{max(1, int(round(mm)))}mm"


# --------------------------------------------------------------------------
# Layout
# --------------------------------------------------------------------------
HEADER_H = 176
BOTTOM_Y = 566
PAD = 18


def render(cfg, weather, marine, headlines, now, cam_img=None, made=None):
    img = Image.new("L", (W, H), WHITE)
    d = ImageDraw.Draw(img)

    # ---------------- header: date block ----------------
    DATE_W = 196
    d.rectangle((0, 0, DATE_W, HEADER_H), fill=BLACK)
    spaced(d, (DATE_W // 2, 12), now.strftime("%A").upper(), font(SANS_B, 21), WHITE, 3, "m")
    num = str(now.day)
    f_num = font(SERIF_B, 104)
    f_ord = font(SANS_B, 24)
    nw = d.textlength(num, font=f_num)
    ow = d.textlength(ordinal(now.day), font=f_ord)
    x0 = (DATE_W - (nw + ow + 2)) / 2
    d.text((x0, 30), num, font=f_num, fill=WHITE, anchor="la")
    d.text((x0 + nw + 2, 52), ordinal(now.day), font=f_ord, fill=WHITE, anchor="la")
    d.line((24, 146, DATE_W - 24, 146), fill=GRAY_MD, width=1)
    spaced(d, (DATE_W // 2, 150), now.strftime("%B").upper(), font(SANS_B, 20), WHITE, 3, "m")

    # ---------------- header: today ----------------
    t = weather["days"][0] if weather else None
    TODAY_X0, TODAY_X1 = DATE_W, 404
    spaced(d, (TODAY_X0 + 16, 14), "TODAY", font(SANS_B, 13), BLACK, 1.8)
    if weather and weather.get("now") is not None:
        # time of the reading (e.g. "3:30pm 34°") instead of the word NOW
        stamp = weather.get("now_time") or now.strftime("%H:%M")
        spaced(d, (TODAY_X1 - 12, 12), f"{t12(stamp)} {temp(weather['now'])}°", font(SANS_B, 15), BLACK, 0.4, "r")
    if t:
        img.paste(icon(kind_for(t["code"]), 74), (TODAY_X0 + 10, 40))
        cx = TODAY_X0 + 100
        f_max = font(SANS_B, 58)
        spaced(d, (cx, 34), "MAX", font(SANS_B, 13), GRAY_DK, 2)
        d.text((cx - 2, 38), temp(t["max"]), font=f_max, fill=BLACK, anchor="la")
        mx = cx - 2 + d.textlength(temp(t["max"]), font=f_max) + 3
        d.text((mx, 46), "\u00b0", font=font(SANS_B, 32), fill=BLACK, anchor="la")
        spaced(d, (cx, 108), "MIN", font(SANS_B, 13), GRAY_DK, 2)
        d.text((cx + 42, 98), temp(t["min"]) + "\u00b0", font=font(SANS_B, 30), fill=BLACK, anchor="la")
        # rain strip
        d.line((TODAY_X0 + 14, 140, TODAY_X1 - 14, 140), fill=GRAY_MD, width=1)
        img.paste(drop_icon(20), (TODAY_X0 + 16, 146))
        label = "Dry day" if t["rain"] < 0.5 else f"Rain  {t['rain']:.0f} mm" if t["rain"] >= 1 else "Rain  <1 mm"
        d.text((TODAY_X0 + 42, 144), label, font=font(SANS_B, 21), fill=BLACK, anchor="la")
    else:
        d.text((TODAY_X0 + 16, 70), "No weather data", font=font(SANS_B, 20), fill=BLACK, anchor="la")

    # ---------------- header: next two days ----------------
    d.line((404, 0, 404, HEADER_H), fill=BLACK, width=2)
    if weather:
        for i, fc in enumerate(weather["days"][1:3]):
            x_mid = 404 + 98 * i + 49
            if i == 1:
                d.line((502, 10, 502, HEADER_H - 10), fill=GRAY_MD, width=1)
            dow = datetime.strptime(fc["date"], "%Y-%m-%d").strftime("%a").upper()
            spaced(d, (x_mid, 12), dow, font(SANS_B, 17), BLACK, 2, "m")
            img.paste(icon(kind_for(fc["code"]), 48), (x_mid - 24, 36))
            d.text((x_mid, 84), temp(fc["min"]) + "°", font=font(SANS_B, 26), fill=GRAY_DK, anchor="ma")
            d.text((x_mid, 112), temp(fc["max"]) + "°", font=font(SANS_B, 30), fill=BLACK, anchor="ma")
            d.text((x_mid, 147), rain_text(fc["rain"]), font=font(SANS_B, 18), fill=BLACK, anchor="ma")

    d.rectangle((0, HEADER_H, W, HEADER_H + 3), fill=BLACK)

    # ---------------- headlines ----------------
    f_head = font(HEAD_B, HEAD_SIZE)
    f_tag = font("Inter.ttf#800", 12)
    max_w = W - 2 * PAD
    area_top, area_bot = HEADER_H + 4, BOTTOM_Y
    items = []
    for tag, title in headlines:
        lines = clip_lines(wrap(title, f_head, max_w, d), f_head, max_w, d, 2)
        items.append((tag, lines))

    def height(its):
        return sum(24 + len(ln) * 30 for _, ln in its)

    # 4 stories if they fit, otherwise drop the second WORLD story
    while len(items) > 3 and height(items) + 8 * (len(items) + 1) > area_bot - area_top:
        idx = [i for i, (tg, _) in enumerate(items) if tg == "WORLD"]
        items.pop(idx[-1] if len(idx) > 1 else len(items) - 1)
    free = (area_bot - area_top) - height(items)
    gap = max(8, min(26, free / (len(items) + 1))) if items else 0
    y = area_top + gap
    for n, (tag, lines) in enumerate(items):
        tw = spaced(ImageDraw.Draw(Image.new("L", (1, 1))), (0, 0), tag, f_tag, 0, 2)
        d.rounded_rectangle((PAD, y, PAD + tw + 14, y + 18), radius=4, fill=BLACK)
        spaced(d, (PAD + 7, y + 2), tag, f_tag, WHITE, 2)
        d.line((PAD + tw + 22, y + 9, W - PAD, y + 9), fill=GRAY_LT, width=1)
        y += 23
        for line in lines:
            d.text((PAD, y), line, font=f_head, fill=BLACK, anchor="la")
            y += 30
        y += gap
    if not items:
        d.text((W // 2, (area_top + area_bot) // 2), "Headlines unavailable", font=font(SANS_B, 24),
               fill=BLACK, anchor="mm")

    d.rectangle((0, BOTTOM_Y, W, BOTTOM_Y + 3), fill=BLACK)

    # ---------------- bottom-left: quote ----------------
    QW = 206
    d.text((QW - 12, BOTTOM_Y - 4), "”", font=font(SERIF_B, 90), fill=GRAY_LT, anchor="ra")
    spaced(d, (PAD, BOTTOM_Y + 14), "QUOTE OF THE DAY", font(SANS_B, 12), BLACK, 1.6)
    qmax_h = H - BOTTOM_Y - 4 - 40 - 62
    q, qsize, qlines = pick_quote(now.timetuple().tm_yday, QW - PAD - 12, qmax_h)
    qf = font(SERIF_I, qsize)
    qy = BOTTOM_Y + 36
    for ln in qlines:
        d.text((PAD, qy), ln, font=qf, fill=BLACK, anchor="la")
        qy += qsize + 6
    af = font(SERIF_BI, 16)
    for ln in wrap("— " + q["by"], af, QW - PAD - 12, d):
        d.text((PAD, qy + 6), ln, font=af, fill=GRAY_DK, anchor="la")
        qy += 21
    made = made or now
    stamp_fmt = "%H:%M" if made.date() == now.date() else "%a %H:%M"
    d.text((PAD, H - 21), f"upd {made.strftime(stamp_fmt)} · v{VERSION}", font=font(SANS_B, 14),
           fill=BLACK, anchor="la")
    d.line((QW, BOTTOM_Y + 12, QW, H - 12), fill=GRAY_LT, width=1)

    # ---------------- bottom-right: cam / coast panel ----------------
    px0, px1 = QW + 12, W - 12
    pw = px1 - px0
    ph = int(pw * 9 / 16)
    py1 = H - 12
    py0 = py1 - ph
    sun_frac = None
    if weather:
        try:
            sr = datetime.strptime(weather["sunrise"], "%H:%M")
            ss = datetime.strptime(weather["sunset"], "%H:%M")
            nm = now.hour * 60 + now.minute
            a, b = sr.hour * 60 + sr.minute, ss.hour * 60 + ss.minute
            sun_frac = (nm - a) / (b - a)
        except Exception:
            pass
    swell_h = marine["height"] if marine else None
    code = weather["days"][0]["code"] if weather else 1
    if cam_img is not None:
        panel = dither_to_panel(cam_img, pw, ph)
    else:
        panel = scene(pw, ph, sun_frac, swell_h, code)
    img.paste(panel, (px0, py0))
    d.rounded_rectangle((px0 - 1, py0 - 1, px1, py1), radius=3, outline=BLACK, width=2)

    # info strip overlaid on the panel
    strip_h = 52
    sx0, sy0, sx1, sy1 = px0 + 8, py1 - strip_h - 8, px1 - 8, py1 - 8
    d.rounded_rectangle((sx0, sy0, sx1, sy1), radius=6, fill=WHITE, outline=BLACK, width=2)
    cols = []  # (label, big text, small text, relative width)
    if marine:
        cols.append(("SWELL", f"{marine['height']:.1f}m",
                     f"{marine['period']:.0f}s {marine['dir']}" if marine["period"] else marine["dir"], 0.9))
    if weather:
        cols.append(("SUNRISE", t12(weather["sunrise"]), "", 1.0))
        cols.append(("SUNSET", t12(weather["sunset"]), "", 1.0))
        uv = weather["uv"]
        win = weather.get("sunscreen")
        if win and win[0] is not None:
            big = f"{t12h(win[0])}–{t12h(win[1])}"
        elif win:
            big = "NOT NEEDED"
        else:
            big = f"UV {uv:.0f}"
        cols.append(("SUNSCREEN", big, f"UV peak {uv:.0f}", 1.35))
    if cols:
        total = sum(c[3] for c in cols)
        x = sx0
        for i, (lab, big, small, rel) in enumerate(cols):
            cw = (sx1 - sx0) * rel / total
            cx = x + cw / 2
            if i:
                d.line((x, sy0 + 7, x, sy1 - 7), fill=GRAY_LT, width=1)
            spaced(d, (cx, sy0 + 4), lab, font(SANS_B, 10), GRAY_DK, 1.2, "m")
            bsize = 20
            while bsize > 12 and d.textlength(big, font=font(SANS_B, bsize)) > cw - 6:
                bsize -= 1
            if small:
                d.text((cx, sy0 + 16), big, font=font(SANS_B, bsize), fill=BLACK, anchor="ma")
                d.text((cx, sy1 - 14), small, font=font(SANS, 11), fill=BLACK, anchor="ma")
            else:
                d.text((cx, sy0 + 21), big, font=font(SANS_B, bsize), fill=BLACK, anchor="ma")
            x += cw
    tag = "SWANBOURNE" if cam_img is not None else "PERTH COAST"
    tw = spaced(ImageDraw.Draw(Image.new("L", (1, 1))), (0, 0), tag, font(SANS_B, 11), 0, 2)
    d.rounded_rectangle((px0 + 8, py0 + 8, px0 + 8 + tw + 14, py0 + 26), radius=4, fill=BLACK)
    spaced(d, (px0 + 15, py0 + 11), tag, font(SANS_B, 11), WHITE, 2)

    # ---------------- finish: exactly 16 gray levels ----------------
    return img.point([min(255, int(round(v / 17.0)) * 17) for v in range(256)])


# --------------------------------------------------------------------------
def render_sleep():
    """Static 'good night' screen. The Kindle shows it overnight; e-ink keeps it
    on screen with zero power until the next scheduled wake-up."""
    img = Image.new("L", (W, H), WHITE)
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, W, 300), fill=BLACK)
    d.text((W // 2, 112), "Good night", font=font(SERIF_B, 64), fill=WHITE, anchor="mm")
    spaced(d, (W // 2, 168), "RESTING UNTIL MORNING", font(SANS_B, 18), WHITE, 4, "m")
    d.line((W // 2 - 60, 214, W // 2 + 60, 214), fill=GRAY_MD, width=1)
    d.text((W // 2, 246), "the dashboard wakes at first light", font=font(SERIF_I, 20), fill=GRAY_LT, anchor="mm")
    d.rectangle((0, 300, W, 304), fill=BLACK)
    img.paste(scene(W, H - 304, None, 1.0, 1), (0, 304))
    return img.point([min(255, int(round(v / 17.0)) * 17) for v in range(256)])


def main():
    ap = argparse.ArgumentParser(description="Render the Kindle dashboard PNG")
    ap.add_argument("--sleeping", action="store_true", help="render the overnight 'good night' screen instead")
    ap.add_argument("--out", default=os.path.join(HERE, "output", "dashboard.png"))
    ap.add_argument("--sample", action="store_true", help="use bundled sample data (offline)")
    ap.add_argument("--hour", type=float, help="pretend the local time is this hour (layout testing)")
    args = ap.parse_args()

    if args.sleeping:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        render_sleep().save(args.out, format="PNG", optimize=True)
        print(f"saved {args.out} (sleeping screen) v{VERSION}")
        return 0

    cfg = load_config()
    tz = timezone(timedelta(hours=cfg["utc_offset_hours"]))
    now = datetime.now(tz)
    if args.hour is not None:
        now = now.replace(hour=int(args.hour), minute=int((args.hour % 1) * 60))

    weather = marine = None
    headlines = []
    cam_img = None
    if args.sample:
        weather, marine, headlines = SAMPLE["weather"], SAMPLE["marine"], SAMPLE["headlines"]
        sample_cam = cfg.get("cam_image_path")
        if sample_cam and os.path.exists(os.path.join(HERE, sample_cam)):
            cam_img = Image.open(os.path.join(HERE, sample_cam))
    else:
        live = False
        try:
            weather = fetch_weather(cfg)
            live = True
        except Exception as exc:
            print(f"weather failed: {exc}", file=sys.stderr)
        try:
            marine = fetch_marine(cfg)
        except Exception as exc:
            print(f"marine failed: {exc}", file=sys.stderr)
        if not weather or not marine:
            cache = load_cache(cfg, now.strftime("%Y-%m-%d"))
            if not weather and cache.get("weather"):
                weather = cache["weather"]
                print(f"using cached weather ({cache['age_h']:.1f} h old)", file=sys.stderr)
            if not marine and cache.get("marine"):
                marine = cache["marine"]
                print(f"using cached swell data ({cache['age_h']:.1f} h old)", file=sys.stderr)
        if weather and live:  # never re-date data that came from the cache
            try:
                cache_path = os.path.join(os.path.dirname(os.path.abspath(args.out)), "data_cache.json")
                os.makedirs(os.path.dirname(cache_path), exist_ok=True)
                with open(cache_path, "w", encoding="utf-8") as fh:
                    json.dump({"time": datetime.now(timezone.utc).isoformat(),
                               "weather": weather, "marine": marine}, fh)
            except Exception as exc:
                print(f"could not write data cache: {exc}", file=sys.stderr)
        headlines = fetch_headlines(cfg, font(HEAD_B, HEAD_SIZE), W - 2 * PAD)
        if cfg.get("cam_image_url"):
            try:
                cam_img = Image.open(io.BytesIO(http_get(cfg["cam_image_url"])))
            except Exception as exc:
                print(f"webcam failed (using coast artwork): {exc}", file=sys.stderr)
        if not weather or not headlines:
            # Better to leave the previous good image on the Kindle than to
            # publish one that says "No weather data" or has no headlines.
            print("weather or headlines missing - not publishing a degraded dashboard", file=sys.stderr)
            return 1

    out = render(cfg, weather, marine, headlines, now, cam_img)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    out.save(args.out, format="PNG", optimize=True)
    print(f"saved {args.out} {out.size} mode={out.mode} v{VERSION} "
          f"[weather={'ok' if weather else 'MISSING'} swell={'ok' if marine else 'MISSING'} "
          f"headlines={len(headlines)} cam={'yes' if cam_img is not None else 'no'}]")
    if not args.sample and weather:
        write_dated_images(cfg, weather, marine, headlines, now, out, os.path.dirname(os.path.abspath(args.out)))
    return 0


def write_dated_images(cfg, weather, marine, headlines, now, today_img, outdir):
    """day-YYYY-MM-DD.png for today and tomorrow. The Kindle asks for the file
    matching its own date, so the date, quote and forecast are right first thing in
    the morning even if no render has run since the previous day."""
    today_img.save(os.path.join(outdir, f"day-{now:%Y-%m-%d}.png"), format="PNG", optimize=True)
    tomorrow = (now + timedelta(days=1)).replace(hour=7, minute=0)
    dates = [x["date"] for x in weather.get("daily", [])]
    key = tomorrow.strftime("%Y-%m-%d")
    if key not in dates:
        print("no forecast for tomorrow - tomorrow's image not written", file=sys.stderr)
        return
    sea = (marine or {}).get("tomorrow") or marine
    img = render(cfg, weather_for_day(weather["daily"], dates.index(key)), sea,
                 headlines, tomorrow, None, made=now)
    img.save(os.path.join(outdir, f"day-{key}.png"), format="PNG", optimize=True)
    print(f"saved day-{now:%Y-%m-%d}.png and day-{key}.png")


if __name__ == "__main__":
    sys.exit(main())
