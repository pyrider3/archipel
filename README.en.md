<div align="center">

<img src="icons/archipel.svg" alt="" width="84" />

# archipel

**A Wayland desktop shell that breathes.**<br />
Bar, islands, notifications, launcher, lock screen, wallpaper and settings, all with one feel.

Made for **niri**. Also runs on **Umbriel** and **Hyprland**.

[Install](#install) · [The bar](#one-bar-four-characters) · [Live glass](#glass-that-is-really-live) · [Commands](#keys-and-commands) · [Make it yours](#make-it-yours) · [中文](README.md)

![niri](https://img.shields.io/badge/niri-26.04+-3584e4?style=flat-square)
![Umbriel](https://img.shields.io/badge/Umbriel-1.1+-7b5c9e?style=flat-square)
![Hyprland](https://img.shields.io/badge/Hyprland-supported-e58a86?style=flat-square)
![GTK 4](https://img.shields.io/badge/GTK-4-131b3e?style=flat-square)
[![MIT](https://img.shields.io/badge/license-MIT-131b3e?style=flat-square)](LICENSE)

<br />

<img src="docs/assets/hero.webp" alt="Clicking the time grows a calendar out of the bar; clicking the song grows a player; touching the middle unfolds the workspaces; notifications drop from beside the bell" width="100%" />

</div>

<br />

At rest, archipel is three quiet pieces at the top of your screen. Touch one and it grows into an island. When you are done, it shrinks back.

- **Things return to where they came from.** A panel grows out of the spot you clicked, its neighbours make room, and it melts back in. Nothing pops up out of nowhere.
- **One shell, not a pile of parts.** No waybar, mako, rofi and a folder of scripts to glue together, and no other shell underneath.
- **Click it or write it.** There is a full settings app, and a `config.toml` that takes priority over it.
- **It stays in your home folder.** Installing needs no `sudo`. Compositor configs are backed up before a change and validated after it.

> [!NOTE]
> Every picture here is archipel really running, on a patched niri, with made-up events, songs and notifications. **The interface is in Chinese only for now.**

## One bar, four characters

Switch at any time, without restarting the desktop: `archipel bar fused | words | stickers | capsules`

**`fused`**: three whole pieces of glass instead of a row of pills. The middle can be a stack of your workspaces that unfolds at a touch, and you can drag windows between them.

<img src="docs/assets/bar-fused-glass.webp" alt="The fused bar in light glass" width="100%" />
<img src="docs/assets/bar-fused-black.webp" alt="The fused bar in solid black" width="100%" />

**`words`**: like the header of a magazine. Just type and thin icons.

<img src="docs/assets/bar-words.webp" alt="The words bar" width="100%" />

**`stickers`**: hand-drawn, with thick outlines. The record spins and the title dances to the music.

<img src="docs/assets/bar-stickers.webp" alt="The stickers bar" width="100%" />

**`capsules`**: the classic dynamic island, one pill for each thing, arranged by dragging.

<img src="docs/assets/bar-capsules.webp" alt="The capsules bar" width="100%" />

## Every piece is an island

<img src="docs/assets/islands.webp" alt="Left to right: clock and calendar, agenda timeline, music, control center" width="100%" />

Calendar, timer, pomodoro and stopwatch. An agenda you can add to, drag around and delete from. A player. A control center behind a right-click on the middle of the bar. Wi‑Fi, Bluetooth, volume, brightness, battery, tray and notifications each have an island too.

There are three materials: **solid**, **liquid glass** and **Material**. Use one everywhere or choose per area. Dark and light mode, palettes and colours taken from your wallpaper are all in the settings.

<img src="docs/assets/light.webp" alt="Light liquid glass" width="100%" />

## Two showpieces

<table>
<tr>
<td width="50%"><img src="docs/assets/zihui.webp" alt="A screen full of drifting characters gathers into a wallpaper made of text; the pointer acts as a magnifying glass" width="100%" /></td>
<td width="50%"><img src="docs/assets/frame.webp" alt="A line of light around the screen; whichever edge the pointer touches swells into a panel" width="100%" /></td>
</tr>
<tr>
<td valign="top">

**Zihui, a picture made of words** · `archipel zihui`

Your screen shatters into more than twenty thousand characters, which gather into a picture. From afar it is your wallpaper. Up close it is your day: the time, the weather, the song, what comes next. The pointer is a magnifying glass, and music makes waves.

It is also a **lock screen**. It hides notification text and window titles, and drops one character for every key you press. If it ever crashes, `swaylock` takes over at once.

</td>
<td valign="top">

**Frame** · `archipel frame on`

No bar. Just a line of light around the edge, with windows filling the whole screen.

One lap is one day, and the dots are today's events. Touch an edge and it swells: time at the top, volume on the left, music at the bottom, notifications on the right.

</td>
</tr>
</table>

## The things you use every day

<table>
<tr>
<td width="50%"><img src="docs/assets/launcher.webp" alt="The launcher finds the screenshot tool from its pinyin" width="100%" /></td>
<td width="50%"><img src="docs/assets/say.webp" alt="The desktop as a few sentences with words you can click" width="100%" /></td>
</tr>
<tr>
<td valign="top">

**Launcher** · `archipel launch`

Apps, windows, files, bookmarks, settings, clipboard, sums and emoji in one field. It understands pinyin and initials, and opens URLs directly.

</td>
<td valign="top">

**Say** · `archipel say`

The desktop as a few sentences. Click, scroll or drag the coloured words, or keep writing: “turn the music off and call me at nine”.

</td>
</tr>
<tr>
<td width="50%"><img src="docs/assets/switcher.webp" alt="The window switcher with live previews" width="100%" /></td>
<td width="50%"><img src="docs/assets/settings.webp" alt="The settings app, theme page" width="100%" /></td>
</tr>
<tr>
<td valign="top">

**Window switcher** · <kbd>Mod</kbd>+<kbd>Tab</kbd>

Live previews in the order you last used them, as a panel, a strip or flipping cards.

</td>
<td valign="top">

**Settings** · `archipel settings`

Looks, bar, windows, keys, network, displays and power in one place. Just type to search. Window rules and key bindings are editable here too.

</td>
</tr>
</table>

Also included: screenshots with annotation and on-device OCR, translation drawn over the original text, screen recording with sound, a colour picker, a dock, volume and brightness displays, night light, keep-awake, live wallpapers, float-everything, fingerprint unlock (with `fprintd`) and a polkit password dialog.

## Glass that is really live

Shells usually photograph what is behind them and then draw the blur, so the glass always trails by a few frames. archipel ships **optional** patches that let niri itself draw the glass, in the same frame:

| Patch | What it brings |
| :-- | :-- |
| `niri.patch` | Refraction and blur in the same frame as what is behind them |
| `fuse.patch` | Pieces of glass that come close melt together like drops |
| `physics.patch` | Windows with weight: they sway when dragged and bounce when they meet, as much as you like |
| `minimize.patch` | Native minimizing for niri, animated |

```bash
archipel glass on
```

```bash
paru -S --rebuild niri-git
```

From then on, every `niri-git` update through `paru` includes them. A patch that doesn't fit a new version is skipped, and if none fit you get plain niri, so updates are never blocked. **Everything works without the patches**; the islands then draw their own glass.

## Install

You need an Arch-based distribution, Python 3.12+, GTK 4, `gtk4-layer-shell` and one of the compositors below.

```bash
git clone https://github.com/pyrider3/archipel.git && cd archipel
```

```bash
./install.sh --check
```

`--check` changes nothing. If something is missing, it prints the command that installs it. Then pick your compositor:

| Compositor | Install and start |
| :-- | :-- |
| niri 26.04+ | `./install.sh --niri --start` |
| Umbriel 1.1+ | `./install.sh --umbriel --start` |
| Hyprland | `./install.sh --hyprland --start` |

Coming from Noctalia? Add `--import` to bring your settings along.

<details>
<summary><b>How the compositors differ</b></summary>
<br />

| | niri | Umbriel | Hyprland |
| :-- | :-: | :-: | :-: |
| Bar, islands, notifications, launcher, lock screen | ✓ | ✓ | ✓ |
| Live window switcher, float everything | ✓ | ✓ | ✓ |
| Settings written to the compositor's config, validated first | ✓ | ✓ | ✓ |
| Same-frame glass, window physics, native minimizing | patched | – | – |

niri is the main environment and the best tested. Umbriel and Hyprland connect through [umbriel/bridge.py](umbriel/bridge.py) and [hyprland/bridge.py](hyprland/bridge.py). Both the Lua config of Hyprland 0.57+ and the older `.conf` are supported.

</details>

<details>
<summary><b>Uninstall</b></summary>
<br />

```bash
~/.local/share/archipel/uninstall.sh
```

Your settings and data stay. Add `--purge` to delete them too; it asks first.

</details>

## Keys and commands

The installer leaves your key bindings alone. Copy what you like from these templates: [niri](niri/archipel-binds.kdl) · [Umbriel](umbriel/archipel-binds.toml) · [Hyprland](hyprland/archipel-binds.lua)

> [!IMPORTANT]
> `minimize-window` and `unminimize-window` in the niri template need the patches above. On plain niri, leave those lines out or the config won't validate.

| Command | What it does |
| :-- | :-- |
| `archipel on` / `off` | Start or stop everything, now and at every login |
| `archipel toggle` | Show or hide the bar |
| `archipel restart [all]` | Restart the bar, or everything |
| `archipel launch [text]` | Launcher |
| `archipel say [sentence]` | Say |
| `archipel control` | Control center |
| `archipel settings [page]` | Settings |
| `archipel-screenshot` | Screenshot, annotate, OCR, translate |
| `archipel-lock` | Lock the screen |

<details>
<summary><b>All commands</b></summary>
<br />

| Command | What it does |
| :-- | :-- |
| `archipel status` | What is on the bar and which services run |
| `archipel bar capsules\|words\|stickers\|fused` | Change the bar |
| `archipel frame on\|off` | Frame layout |
| `archipel zihui` | The picture made of words; again to leave |
| `archipel arrange` | Drag components around on the bar |
| `archipel add NAME` / `remove NAME` | Put a component on the bar or take it off |
| `archipel menu NAME` | Open the power menu or one of your own |
| `archipel float [on\|off]` | Float every window, or tile them again |
| `archipel dock on\|off` | Dock |
| `archipel dock pin\|unpin NAME.desktop` | Pin or unpin a program |
| `archipel record` | Start recording; again to stop and save |
| `archipel pick` | Pick a colour from the screen and copy it |
| `archipel awake [on\|off]` | Keep the screen on |
| `archipel glass [on\|off]` | The niri patches; without an argument, how things stand |
| `archipel-brightness up\|down` | Brightness |

Launcher prefixes: `>` apps, `.` files, `;` clipboard, `@` windows, `!` bookmarks, `=` sums, `:` emoji, `/` actions, `?` web search, `$` commands

</details>

## Make it yours

Most things are a click away in the settings. If you prefer a file, edit `~/.config/archipel/config.toml`. Changes apply within a second, and a mistake keeps the previous settings, so the bar never disappears.

**A new component takes a few lines:**

```toml
[custom.gpu]
title = "GPU temperature"
icon = "🌡"
command = "nvidia-smi --query-gpu=temperature.gpu --format=csv,noheader"
every = 5                # seconds
click = "kitty nvtop"    # also: right, middle, up, down
```

```bash
archipel add gpu
```

<details>
<summary><b>Colours and progress from a script, or a menu</b></summary>
<br />

If the command prints a line of text, the bar shows it. JSON gives you more control:

```json
{"text": "42%", "icon": "🔥", "color": "#ff8800", "tooltip": "GPU load", "progress": 0.42, "hidden": false}
```

A component that opens a menu:

```toml
[custom.tools]
icon = "📚"
click = "menu:tools"

[[custom.tools.menu]]
icon = "🌐"
text = "Browser"
run = "xdg-open https://example.org"

[[custom.tools.menu]]
text = "Restart the bar"
run = "archipel restart"
confirm = true           # asks for a second click
```

To draw one yourself, add a Python file to `bar/components/` that subclasses `Component` and exports `COMPONENT`. [battery.py](bar/components/battery.py) is a good place to start.

</details>

<details>
<summary><b>A different setup for each monitor</b></summary>
<br />

```toml
[output."HDMI-A-1"]
end = ["bell", "status"]
wallpaper = "~/Pictures/wall.jpg"
```

There are more examples in [config.example.toml](config.example.toml).

</details>

<details>
<summary><b>Where everything is</b></summary>
<br />

| Place | What is there |
| :-- | :-- |
| `~/.local/share/archipel` | The program. Updates replace it, so keep nothing of your own here |
| `~/.config/archipel/config.toml` | Settings written by hand; these win |
| `~/.config/archipel/settings.json` | Settings made in the app |
| `~/.local/state/archipel` | State, backups and clipboard history |

</details>

## How it fits together

```mermaid
flowchart LR
    C["niri<br/>Umbriel<br/>Hyprland"] <-->|"one IPC"| B["Bar and services<br/>bar/"]
    B <--> I["Islands<br/>islands/"]
    B <--> N["Notifications and drawing<br/>notifd/"]
    S["Settings<br/>settings-app/"] -->|"validated"| C
    S --> B
    P["Patches niri/glass/"] -.->|"optional"| C
```

Written in Python and drawn with GTK 4, Cairo and OpenGL. Most animations are springs, so you can interrupt them at any point and they carry on from there. For Umbriel and Hyprland a bridge translates to niri's language, which keeps everything above it in one codebase.

## Privacy

- OCR runs on your computer. Text leaves it only when you press **translate** or let an AI handle a **say** sentence, and then goes to the service you chose.
- Weather comes from [Open‑Meteo](https://open-meteo.com), which gets the rough coordinates of your city. You can turn it off.
- Most panels are kept out of recordings and shared screens by default. archipel's own screenshots still show them.

## Known limits

- The interface is in Chinese only.
- It is mostly developed on one laptop with a high-resolution screen. Several monitors work but are less tested.
- The agenda needs an external calendar source, and the Grok companion needs Grok Bot.
- The installer only knows Arch package names. On other distributions you have to match them yourself.

Something wrong? [Open an issue](https://github.com/pyrider3/archipel/issues) and include the output of `archipel status`.

## Credits and license

[MIT](LICENSE), with two exceptions:

- `niri/glass/*.patch` derive from [niri](https://github.com/niri-wm/niri) and are GPL‑3.0‑or‑later, like upstream.
- `bar/grok` is adapted from `omarchy-grok-bot` by Hector Marquez, MIT, see [bar/grok/LICENSE](bar/grok/LICENSE).

Thanks to niri. Without it there would be no archipelago.
