# AI Ticker

AI and big-tech news, as it is published, on your desk: a 16x2 LCD driven by an
Arduino, a small always-on-top widget on Windows, and an Android app that keeps
working when the PC is off.

<!-- Photo: put a picture of the LCD at docs/lcd.jpg and replace the line below with
     ![The LCD showing a headline](docs/lcd.jpg) -->
*Photo of the LCD coming soon.*

## What it does

AI Ticker reads the official blogs and newsrooms of OpenAI, Google (and DeepMind),
Microsoft, Anthropic, Meta, Nvidia, Apple, Amazon (and AWS), Hugging Face, Mistral,
Qwen, DeepSeek and others (Anthropic has no RSS feed, so it comes from a community
mirror of its news page), a few tech news sites (keyword-filtered), and Hacker News
stories above 150 points (40 when they mention one of the companies). Every headline is stored once, even when
several sources carry it, and shows up in three places:

| Output | What you get |
| --- | --- |
| **Desktop widget** (Windows) | A frameless LCD-blue strip that cycles through the latest headlines. Click a headline to open it; scroll to move through them; right-click for History, Mute company, Settings and LCD Studio. A tray icon, start with Windows, no console window. |
| **Android app** | A standalone news reader that fetches the feeds itself, so it works with the PC off. Offline mode with saved news, starred items, per-company notifications, quiet hours. |
| **16x2 LCD** (optional) | The newest headline, page by page (nothing scrolls, so blue LCDs don't smear). Unplug the Arduino and the PC app keeps running; plug it back in and it picks up again. |

The PC app also has an **LCD Studio** to put anything on the LCD: two rows of text,
up to 8 custom icons you draw yourself, entrance and loop animations, and live
values such as the time, your phone's battery, the PC's internet speed, the
bitcoin price and exchange rates.

![LCD Studio](docs/lcd-studio.png)

## How it works

```
             internet: RSS/Atom feeds, Hacker News, Hugging Face
                  │                                     │
   ┌──────────────┴──────────────┐       ┌──────────────┴──────────────┐
   │ PC: AI Ticker.exe           │       │ Android app                 │
   │  fetch loop, every 5 min    │       │  background sync, 15 min    │
   │  SQLite news.db (WAL)       │       │  Room database (offline)    │
   │  widget, tray, history      │       │  notifications per company  │
   │  LCD Studio                 │       │                             │
   └──────┬───────────────┬──────┘       └──────────────┬──────────────┘
          │ USB serial    │ optional                    │ optional
          ▼               ▼                             ▼
   Arduino Uno        ntfy.sh  ◄──── phone battery ─────┘
   + 16x2 I2C LCD     (headline pushes, battery for the LCD Studio)
```

- **One list of sources.** `feeds.json` is read by both the PC app and the Android
  app, so both show the same news.
- **No server.** The phone does not depend on the PC, and the PC has no web UI. The
  widget reads the database directly.
- **Same rules on both sides.** A headline's identity is the SHA-1 of its cleaned-up
  URL (lowercase host, no `utm_*`, `ref` or fragment, no trailing slash), computed
  the same way in Python and Kotlin. Shared test vectors in `testdata/` keep them in step.

## Hardware

You need the Arduino parts only for the LCD. The widget and the Android app work
without them.

| Part | Notes |
| --- | --- |
| Arduino Uno R3 | Original or clone. Clones with a CH340 USB chip are found automatically. |
| 16x2 character LCD ("1602", HD44780) with an I2C backpack (PCF8574) | The backpack is the small board soldered to the back, with 4 pins. Address 0x27 (the most common). |
| 4 female-to-male jumper wires | From the backpack's pins to the Uno's headers. |
| USB A-to-B cable | The usual Uno cable, from the Uno to the PC. |
| Windows 10 or 11 PC | Runs the desktop app and feeds the LCD. |
| Android phone, Android 8.0 or newer | Optional, for the app. |

### Wiring

| LCD backpack pin | Arduino Uno pin |
| --- | --- |
| GND | GND |
| VCC | 5V |
| SDA | A4 |
| SCL | A5 |

If the LCD lights up but shows nothing, or only a row of blocks, turn the small
blue contrast screw on the backpack until text appears.

## Setup, step by step

### 1. Get the code

```powershell
git clone https://github.com/gamingziyadx/ai-ticker.git
cd ai-ticker
```

### 2. Flash the Arduino (skip this if you have no LCD)

With the **Arduino IDE**:

1. Plug the Uno into the PC with the USB cable.
2. In **Tools › Manage Libraries**, install **hd44780** by Bill Perry.
3. Open `firmware/news_ticker/news_ticker.ino`.
4. Pick **Tools › Board › Arduino Uno** and the Uno's COM port under **Tools › Port**.
5. Click **Upload**. The LCD then says "AI News Ticker waiting for news".

Or with **arduino-cli** (use your own COM port):

```powershell
arduino-cli core install arduino:avr
arduino-cli lib install hd44780
arduino-cli compile --fqbn arduino:avr:uno firmware/news_ticker
arduino-cli upload -p COM3 --fqbn arduino:avr:uno firmware/news_ticker
```

If the screen stays empty, your backpack may use address 0x3F. Upload
`firmware/tools/i2c_scanner`, open the Serial Monitor at 9600 baud to read the
address, then change `hd44780_I2Cexp lcd(0x27);` in `news_ticker.ino` and upload
again. (`firmware/tools` also has `lcd_diag` and `lcd_test`, which use the
**LiquidCrystal I2C** library by Frank de Brabander.)

### 3. Install the PC app

You need **Python 3.12 or newer** (tested with 3.14) from [python.org](https://www.python.org/downloads/).

```powershell
py -m venv .venv
.venv\Scripts\pip install -r desktop\requirements.txt
powershell -ExecutionPolicy Bypass -File desktop\build.ps1
```

This builds `dist\AI Ticker.exe`, a single file you can keep anywhere. Start it:

- The widget appears in the top-right corner of the screen and fills with
  headlines within a minute. Drag it where you want it; it snaps to screen edges and remembers its place.
- If the Uno is plugged in, the LCD starts showing headlines. It is found
  automatically; no COM port to set.
- It starts with Windows (turn that off in **Settings…**).
- Its settings and database live in `%APPDATA%\AITicker\`.

To run it from source instead of building the exe: `.venv\Scripts\python -m desktop`.

### 4. Install the Android app (optional)

The easiest way is [Android Studio](https://developer.android.com/studio): open the
`android` folder, plug in your phone with USB debugging on, and press **Run**.

From the command line, with JDK 17 or newer and the Android SDK (platform 37)
installed:

```powershell
cd android
.\gradlew.bat assembleDebug
adb install -r app\build\outputs\apk\debug\app-debug.apk
```

The first sync fills the app silently; you only get notifications for news that
arrives after that. If Android puts the app to sleep in the background, the app
shows a card that takes you to the battery setting that fixes it.

### 5. Optional: show your phone's battery on the LCD

The phone sends its battery level through [ntfy.sh](https://ntfy.sh), a free
notification relay, and the PC reads it. On ntfy.sh a topic name works like a
password, so make up a long random one, for example `battery-7f3k9q2xw8`.

1. **PC:** open `%APPDATA%\AITicker\config.json` and set `"phone": {"ntfy_topic": "battery-7f3k9q2xw8", ...}`. Restart AI Ticker.
2. **Android:** add the same name to `android/local.properties` (Git ignores this file):

   ```properties
   aiticker.phoneTopic=battery-7f3k9q2xw8
   ```

   Rebuild and reinstall the app, then turn on **Settings › PC LCD › Send battery level to the PC**.
3. **LCD Studio:** click **Phone battery**. It shows `76%`, or a lightning bolt
   and `+76%` while the phone is plugged in.

### 6. Optional: headline pushes to your phone through ntfy

The Android app notifies you by itself, so this is off by default. If you'd rather
use the [ntfy app](https://ntfy.sh): in `config.json` set `ntfy.topic` to another
random name, set `ntfy.enabled` to `true`, and subscribe to that topic in the ntfy app.

## LCD Studio

Open it from the tray icon or by right-clicking the widget: **LCD Studio…**. Pick a
design (or make your own), then press **Show on LCD**. **Back to news** returns the
LCD to the headlines. Designs are saved in `%APPDATA%\AITicker\lcd_studio.json`.

What you can type in a row:

| Text | Shows |
| --- | --- |
| `{heart}`, `{smile}`, … or `{1}` … `{8}` | One of your 8 icons, by name or by slot. Double-click an icon to redraw it; icons can animate between two drawings. |
| `{time}`, `{date}` | `21:05`, `Tue 08 Dec` |
| `{phone_bat}` | Your phone's battery (step 5). |
| `{net_down}`, `{net_up}` | The PC's current download and upload speed, in bits per second: `12.3M`. |
| `{BTC>USD}`, `{USD>EUR}`, `{100USD>MAD}` | A price or conversion, refreshed every 30 s: `47,441`, `0.9204`. Any code that [Coinbase's public rates](https://api.coinbase.com/v2/exchange-rates?currency=USD) know works, coins included. The **Currency…** button builds these for you. |

Symbols built into the LCD (`° → ← █ · π Ω µ ∞ √ Σ ÷ ¥`) are one click away.
Animations: the text can appear, type itself, decode, wipe in, grow from the center or
slide in, and then stay, blink, flash the backlight, scroll long rows or bounce.

## Configuration

### PC: `%APPDATA%\AITicker\config.json`

Created on the first start with every option and a `_help` section that explains
them. Restart AI Ticker after editing it. The main ones:

| Setting | Default | What it does |
| --- | --- | --- |
| `poll_minutes` | `5` | How often all feeds are checked. |
| `retain_days` | `60` | Older items are deleted. |
| `muted_companies` | `[]` | Companies hidden everywhere (also set by right-click › Mute company). |
| `fetch.workers` / `timeout_seconds` / `deadline_seconds` | `8` / `20` / `45` | Feeds fetched in parallel, per-request timeout, hard limit per feed. |
| `lcd.enabled` | `true` | Use the LCD when the Uno is plugged in. |
| `lcd.port` | `""` | Empty = find the Uno automatically, or e.g. `"COM3"`. |
| `lcd.page_ms` / `end_pause_ms` | `3500` / `2000` | How long each page of a headline stays, and the pause after the last one. |
| `lcd.countdown_from` / `countdown_step_ms` | `3` / `1000` | The "Next in 3-2-1" countdown between headlines. |
| `lcd.rotate_recent` | `15` | How many recent headlines the LCD cycles through. |
| `lcd.studio_min_step_ms` | `100` | Fastest LCD Studio animation step (blue LCDs smear when text moves faster). |
| `catchup.min_items` / `lcd_text` | `2` / `"{n} new while off"` | After the PC was off, the LCD first says how many arrived. |
| `desktop.width` / `height` | `560` / `76` | Widget size in pixels. |
| `desktop.background` / `text_color` / `dim_color` / `flash_color` | `#1B3BFF` … | Widget colors. |
| `desktop.page_hold_seconds` / `cycle_items` | `4` / `15` | How long each headline page stays, and how many headlines the widget cycles. |
| `desktop.start_with_windows` | `true` | Also in **Settings…**. |
| `ntfy.enabled` / `topic` | `false` / `""` | Headline pushes (step 6). |
| `phone.ntfy_topic` / `poll_seconds` / `stale_minutes` | `""` / `30` / `360` | Phone battery (step 5); after `stale_minutes` without news it shows `--%`. |
| `rates.poll_seconds` / `url` | `30` / Coinbase | Prices and exchange rates for the LCD Studio. |

### News sources: `feeds.json`

Shared by the PC and Android apps (the PC exe has a copy built in; the Android app
copies it at build time).

- `companies`: display name → short label (`OAI`), color, and the `keywords` used to
  tag Hacker News stories with a company.
- `feeds`: one entry per source: `company`, `name`, `url`, `type` (`rss` for RSS or
  Atom, `hf_models` for new model repos of a Hugging Face organization) and
  `notify` (`normal`, `quiet` or `none`).
- `hackernews`: `min_points` and whether to tag stories by keywords.
- `news_filter`: keyword lists. Feeds with `"filter": "news_keywords"` (the general
  tech sites) keep only headlines that match them; `"notify_filter": "ai_keywords"`
  stores everything but notifies only for AI headlines. `_readme` at the top of the
  file explains the matching rules.

`.venv\Scripts\python -m core.verify_feeds` fetches every feed and reports which ones work.

### Android

Everything is in the app's **Settings**: companies to show and notify, Hacker News
minimum points, sync interval (15, 30 or 60 min), Wi-Fi only, quiet hours, how long
to keep news, and a feed health page.

## Development

```powershell
# Python tests (core and LCD Studio)
.venv\Scripts\python -m unittest discover -s core -t .

# Android unit tests (including the parity tests against testdata/)
cd android
.\gradlew.bat testDebugUnitTest
```

`.venv\Scripts\python -m core --once --no-serial` polls all feeds once from the
command line. `python -m core.make_testdata` regenerates the shared test vectors
after changing the URL rules.

### Layout

```
feeds.json      news sources, shared by the PC and Android apps
core/           Python: fetching, database, LCD serial link, LCD Studio renderer, live values
desktop/        PySide6 app: widget, tray, history, settings, LCD Studio window; build.ps1
firmware/       Arduino sketch for the LCD (news_ticker) and small test sketches (tools)
android/        Kotlin + Jetpack Compose app (Gradle)
testdata/       saved feed responses and test vectors used by both sides
```

## Credits

- [VT323](https://fonts.google.com/specimen/VT323) font by Peter Hull, under the
  SIL Open Font License (`desktop/assets/VT323-OFL.txt`).
- [hd44780](https://github.com/duinoWitchery/hd44780) Arduino library by Bill Perry.
- Exchange rates from Coinbase's public API; phone relay by [ntfy.sh](https://ntfy.sh).

## License

MIT, see [LICENSE](LICENSE). The VT323 font keeps its own license (SIL OFL).
