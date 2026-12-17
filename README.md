# Kindle 4 daily dashboard — v5.0.0

A 600x800, 16-level e-ink dashboard for a Kindle 4 non-touch (D01100, firmware 4.1.4):
date, Perth weather (today + next two days), four headlines, a quote of the day and a
Perth-coast panel (swell / UV / sunset, or a webcam photo if you supply one).

```
render_dashboard.py     renders output/dashboard.png (stdlib + Pillow only)
config.json             location, feeds, optional webcam URL
quotes.json             quote of the day (rotates daily)
fonts/                  DejaVu + Inter (headlines), both free licences, so renders look identical everywhere
.github/workflows/      GitHub Actions: scheduled render (GitHub throttles it, often 6-10 h gaps) -> GitHub Pages
kindle_package/         files that go on the Kindle (settings, test script, KUAL menu)
setup_kindle.ps1        builds the package and copies it to a USB-connected Kindle
output/                 sample renders (dashboard.png live, sample*.png, sleeping.png)
```

## How it works

```
GitHub Actions (best effort, see note)   Kindle 4 (4:30am-9:30pm, every 2 h, asleep in between)
  render_dashboard.py  ->  GitHub Pages  <-  xh downloads PNG over HTTPS -> eips draws it
  Open-Meteo, RSS feeds                       next-wakeup + RTC suspend-to-RAM
```

Nothing needs to stay on at home. The Kindle sleeps between updates (weeks per charge,
per the kindle-dash project) and shows a "Good night" screen from ~9:40pm to 5am.

## Setup, in order

### 0. Check the Kindle (2 minutes)
Settings > Menu > Device Info. You want firmware **4.1.4**. After the jailbreak you should see
a book called *You are Jailbroken*. If you already have that, skip to step 2.

### 1. Jailbreak + KUAL (only if not done)
Follow the MobileRead wiki page for the Kindle 4 NT, which lists the jailbreak as working on
firmware 4.0.0 – 4.1.4: <https://wiki.mobileread.com/wiki/Kindle4NTHacking>.
Forum reports for 4.1.4 say: use the **KUAL "KDK-1" build** (copy the `.azw2` to `documents/`),
not the `.bin`/booklet installer. Read the README inside each download; I have not been able to
test this on your device.
USBNetwork (SSH) is optional but very handy for debugging.

### 2. Publish the renderer (one-off)
1. Create a GitHub repo (e.g. `kindle-dashboard`) and push this folder.
2. Repo **Settings > Pages > Source: GitHub Actions**.
3. **Actions > Render Kindle dashboard > Run workflow.** When it finishes, your image is at
   `https://<your-github-name>.github.io/kindle-dashboard/dashboard.png`. Open it in a browser to check.

### 3. Install on the Kindle
Plug the Kindle in (USB drive mode), then:

```powershell
.\setup_kindle.ps1 -DashboardUrl https://<your-github-name>.github.io/kindle-dashboard/dashboard.png
```

It downloads the kindle-dash release (MIT), adds your settings, shows what is installed
on the Kindle, and copies `dashboard\` and `extensions\kindle-dash\`. Eject, unplug.

### 4. Test, then start
In KUAL: **1. Test download** first. It draws the image once without taking over the Kindle;
read `dashboard\logs\test.log` over USB afterwards. If it says `fetch OK`, run
**2. Start dashboard**. After 10–15 s the Kindle takes over the screen and runs by itself.

To get the normal Kindle back: hold the power switch ~20 s to reboot.

#### No KUAL? Start it over SSH (how this was actually done)
The Kindle 4 only gets a launcher if you install KUAL. Without it, use USBNetwork's SSH over Wi-Fi:

1. **Toggle USBNetwork with the cable unplugged.** On the K4 type in the home-screen search bar
   `;debugOn` then `~usbNetwork` (not `;un`). With the cable plugged in the Kindle prints
   "failed to set usb0 ip, this is bad". The Kindle shows little or no message; plugging in
   afterwards shows Kindle drive mode (off) or not (on). Restarting the Kindle with the cable out
   also enables it if `usbnet/auto` is present.
2. In `usbnet/etc/config` set `K3_WIFI="true"` and put your public key in
   `usbnet/etc/authorized_keys` (edit these while the Kindle is in drive mode).
3. Find the Kindle on your Wi-Fi: scan your subnet for port 22 (an Amazon MAC prefix such as `28:EF:01`).
4. `ssh root@<kindle-ip>` then `sh /mnt/us/dashboard/test-fetch.sh`, and when the picture appears,
   `sh /mnt/us/dashboard/start.sh </dev/null >/dev/null 2>&1`. (This BusyBox has no `nohup`/`setsid`;
   `start.sh` backgrounds itself.) The Kindle then sleeps between refreshes and Wi-Fi/SSH are off.

Windows only: if USBNetwork's USB-Ethernet mode shows up as a COM port, the missing driver is
"USB Ethernet/RNDIS Gadget" from Microsoft Update Catalog. It is not needed for the Wi-Fi route.

`xh` on the Kindle sometimes stalls on its first lookup and ignores `--timeout`, so
`fetch-dashboard.sh` runs it under a 45 s watchdog with 3 tries.

Set the Kindle's date/time correctly (Settings > Menu > Device Time): the schedule uses it.

## Date and quote are right even if nothing rendered overnight
Each render writes `dashboard.png`, `day-<today>.png` and `day-<tomorrow>.png` (tomorrow's
date, quote and forecast, with the headlines of the moment). The Kindle asks for the image
matching its own date and falls back to `dashboard.png`. A pre-made image shows when it was
made, e.g. `upd Thu 23:26`.

## What was wrong with the original plan

| Problem | Fix |
|---|---|
| Script used a Linux font path and `/home/claude/` output, so it would not run on Windows or in CI | Fonts bundled in `fonts/`; paths relative; runs the same locally and on GitHub |
| **Kindle's built-in `wget`/`curl` cannot do modern HTTPS** (ancient OpenSSL) — GitHub Pages/raw are HTTPS-only. Likely why it never worked | Use the bundled `xh` client from kindle-dash (rustls) |
| "Online Screensaver" KUAL extension: I could not confirm it works on a 4.1.4 K4, and it would hit the same HTTPS limit | Use kindle-dash instead; its README says it was tested on the Kindle 4 NT, with suspend-to-RAM scheduling |
| Transport WA's `…/livegfx/camlancelin/live.jpg` pattern now returns **403**; the Swanbourne page loads images through an authenticated API | Webcam is optional; default panel is a drawn coast scene with real swell/UV/sunset data |
| 4 headlines had zero spare space; real titles would overflow | Real wrapped heights measured; falls back to 3 headlines; long titles are penalised when choosing |
| Placeholder data | Live data from Open-Meteo, Open-Meteo Marine and ABC / BBC / Al Jazeera / Guardian / NYT feeds (AP and Reuters no longer publish public RSS) |
| Image format | Output is 8-bit grayscale, exactly 16 levels, no alpha/ICC chunks |
| Open-Meteo sometimes answers **429 Too Many Requests** to GitHub's shared runners, which once published a "No weather data" image | Weather/swell fetches retry with back-off, fall back to `data_cache.json` (published next to the image, valid for same-day data up to 12 h old), and if there is still no weather or no headlines the job fails and the previous good image stays live |

## Webcam status

The old direct image link is gone, and the Swanbourne page now lists photos through
`/api/CoastCam/images`, which rejects non-browser requests (HTTP 417). I did not work around that.
If you find a cam with a stable image URL, put it in `config.json` as `cam_image_url`; the renderer
crops it to 16:9 and dithers it to 16 grays. Otherwise the coast panel stays.

## Everything you can change
* `config.json` — location, marine point, feed lists, webcam URL.
* `kindle_package/dashboard/local/env.sh` — wake schedule (cron syntax), refresh flash rate.
* Layout constants at the top of `render_dashboard.py` (`HEADER_H`, `BOTTOM_Y`).
* Test layout offline: `python render_dashboard.py --sample --hour 22`.

## What else a jailbroken Kindle 4 is good for

The K4 NT is old (no touch, 256 MB RAM, 2011 hardware, Amazon support for it ended in 2026), which
narrows the field. Honest ranking for this device:

1. **E-ink dashboard (what you are building).** This is the best fit: low power, no input needed,
   very readable, and the kindle-dash project was tested on exactly this model.
2. **Better reading app (KOReader).** Better PDF reflow, fonts, dictionaries, and Calibre/Wallabag
   sync. Check the KOReader wiki for K4 support on 4.1.x before relying on it; the kindlemodding.org
   guide lists the K4 under the plain `kindle` package. Worth trying.
3. **Custom screensavers** (the `linkss` hack): rotate your own images when the Kindle sleeps.
4. **SSH + scripts** (USBNetwork): turn it into a tiny Linux box for ambient displays such as
   a calendar, bin-day reminder, or a server-status board.
5. **Newer ideas** such as TRMNL-style display plugins or Home Assistant dashboards exist, but
   they are written for KOReader or newer Kindles; a K4 NT would use the same render-a-PNG pattern
   used here.

Not worthwhile on a K4 NT: web browsing (its browser is ancient), games, or using it as a second monitor.

## Sources
* Kindle 4 NT hacking: <https://wiki.mobileread.com/wiki/Kindle4NTHacking>
* kindle-dash (MIT): <https://github.com/pascalw/kindle-dash>
* Open-Meteo: <https://open-meteo.com/en/docs> and <https://open-meteo.com/en/docs/marine-weather-api>
* Fonts: DejaVu (see `fonts/LICENSE_DEJAVU`)
