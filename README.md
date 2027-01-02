<div align="center">

<img src="icons/archipel.svg" alt="" width="84" />

# archipel

**一整套会呼吸的 Wayland 桌面外壳。**<br />
顶栏、灵动岛、通知、启动器、锁屏、壁纸和设置，出自同一种手感。

为 **niri** 而生，也能跑在 **Umbriel** 和 **Hyprland** 上。

[安装](#安装) · [顶栏](#一条栏四种性格) · [实时玻璃](#真正实时的玻璃) · [命令](#快捷键与命令) · [自定义](#做成你自己的) · [English](README.en.md)

![niri](https://img.shields.io/badge/niri-26.04+-3584e4?style=flat-square)
![Umbriel](https://img.shields.io/badge/Umbriel-1.1+-7b5c9e?style=flat-square)
![Hyprland](https://img.shields.io/badge/Hyprland-supported-e58a86?style=flat-square)
![GTK 4](https://img.shields.io/badge/GTK-4-131b3e?style=flat-square)
[![MIT](https://img.shields.io/badge/license-MIT-131b3e?style=flat-square)](LICENSE)

<br />

<img src="docs/assets/hero.webp" alt="点一下时间，日历从顶栏里长出来；再点歌曲，播放器长出来；鼠标碰一下中间，工作区一层层展开；通知从铃铛旁落下" width="100%" />

</div>

<br />

archipel 是“群岛”的意思。平时它只是屏幕顶上安静的三小块；你碰到哪一块，哪一块就长成一座岛，用完再缩回去。

- **东西从哪来，就回哪去。** 面板从你点的地方长出来，旁边的让开位置，收起时再合回去。没有凭空弹出的窗口。
- **一套，不是一堆。** 不用再拼 waybar、mako、rofi 和一叠脚本，也不依赖别的桌面外壳。
- **点着改，也能写着改。** 有完整的图形设置，也有一份优先级更高的 `config.toml`。
- **只动你的家目录。** 安装不需要 `sudo`；改合成器配置前会留备份，改完先校验。

> [!NOTE]
> 本页的图都是 archipel 运行时的真实画面，拍摄时用的是打了补丁的 niri；日程、歌曲和通知是演示数据。

## 一条栏，四种性格

随时切换，不用重启桌面：`archipel bar fused | words | stickers | capsules`

**`fused` 连体玻璃**：三块完整的玻璃，没有一粒一粒的胶囊。中间可以换成叠着的工作区，一碰就展开，窗口能直接拖过去。

<img src="docs/assets/bar-fused-glass.webp" alt="连体玻璃，浅色通透" width="100%" />
<img src="docs/assets/bar-fused-black.webp" alt="连体玻璃，纯黑" width="100%" />

**`words` 只有字**：像杂志的页眉，只剩字和细线图标。

<img src="docs/assets/bar-words.webp" alt="只有字" width="100%" />

**`stickers` 贴纸**：手绘粗描边。唱片会转，歌名跟着音乐跳。

<img src="docs/assets/bar-stickers.webp" alt="贴纸" width="100%" />

**`capsules` 胶囊**：经典的灵动岛，每样东西各自一粒，可以拖着排。

<img src="docs/assets/bar-capsules.webp" alt="胶囊" width="100%" />

## 每一块都是一座岛

<img src="docs/assets/islands.webp" alt="从左到右：时钟与日历、日程时间轴、音乐、速控中心" width="100%" />

日历、计时器、番茄钟和秒表；能直接增删拖动的日程；播放器；右键顶栏中间打开的速控中心。还有 Wi‑Fi、蓝牙、音量、亮度、电池、托盘和通知，各有各的岛。

材质有三种：**纯色**、**通透液态**、**Material**。可以全局统一，也可以按区域分别选；深浅色、色盘和从壁纸取色都在设置里。

<img src="docs/assets/light.webp" alt="浅色的通透玻璃" width="100%" />

## 两样最特别的

<table>
<tr>
<td width="50%"><img src="docs/assets/zihui.webp" alt="满屏的字飘散，又聚成一幅由字组成的壁纸，鼠标经过处像放大镜" width="100%" /></td>
<td width="50%"><img src="docs/assets/frame.webp" alt="屏幕边缘一圈光，鼠标碰到哪边，哪边就鼓出一块面板" width="100%" /></td>
</tr>
<tr>
<td valign="top">

**字绘** · `archipel zihui`

屏幕碎成两万多个字，再聚成一幅画。远看是你的壁纸，近看是你的一天：时间、天气、歌、日程。鼠标是放大镜，音乐会掀起浪。

它也能当**锁屏**：不显示通知内容和窗口标题，每敲一个键就有一个字落下。万一它崩溃，`swaylock` 会立刻接手。

</td>
<td valign="top">

**画框** · `archipel frame on`

没有顶栏，只在屏幕边上留一圈光，窗口占满整个屏幕。

一圈就是一天，光点是今天的日程。鼠标碰到哪边，哪边就鼓出来：上面是时间，左边是音量，下面是音乐，右边是通知。

</td>
</tr>
</table>

## 每天都会用到的

<table>
<tr>
<td width="50%"><img src="docs/assets/launcher.webp" alt="启动器：输入拼音 jietu 就找到截图" width="100%" /></td>
<td width="50%"><img src="docs/assets/say.webp" alt="一句话：桌面变成一段可以点的文字" width="100%" /></td>
</tr>
<tr>
<td valign="top">

**启动器** · `archipel launch`

应用、窗口、文件、书签、设置、剪贴板、计算、表情，一个框全搜。支持全拼和首字母，也能直接输网址。

</td>
<td valign="top">

**一句话** · `archipel say`

整个桌面变成一段话，彩色的词都能点、能滚、能拖。也可以接着写：“把音乐关了，九点叫我”。

</td>
</tr>
<tr>
<td width="50%"><img src="docs/assets/switcher.webp" alt="窗口切换器，显示实时画面" width="100%" /></td>
<td width="50%"><img src="docs/assets/settings.webp" alt="桌面设置：主题与风格" width="100%" /></td>
</tr>
<tr>
<td valign="top">

**窗口切换** · <kbd>Mod</kbd>+<kbd>Tab</kbd>

每个窗口都是实时画面，按最近用过的顺序排。有面板、长条、立体翻页三种样子。

</td>
<td valign="top">

**桌面设置** · `archipel settings`

外观、顶栏、窗口、快捷键、网络、显示、电源都在一处，直接打字就能搜。窗口规则和快捷键也能点着改。

</td>
</tr>
</table>

另外还有：截图标注与本机 OCR、翻译后盖回原文、带声录屏、取色、程序坞、音量和亮度提示、夜间模式、防休眠、动态壁纸、一键全部浮动、指纹解锁，以及管理员密码弹窗。指纹需要装好 `fprintd`。

## 真正实时的玻璃

普通外壳的毛玻璃要先截下背后的画面再画，所以总会慢几帧。archipel 给 niri 准备了一组**可选**补丁，让合成器自己在同一帧里画玻璃：

| 补丁 | 带来什么 |
| :-- | :-- |
| `niri.patch` | 折射和模糊与背后的画面同帧，不拖影 |
| `fuse.patch` | 靠近的玻璃像水滴一样融在一起 |
| `physics.patch` | 窗口有了重量：拖动时轻摆，相碰时回弹，强弱可调 |
| `minimize.patch` | niri 原生的最小化，带收起动画 |

```bash
archipel glass on
```

```bash
paru -S --rebuild niri-git
```

之后每次用 `paru` 更新 `niri-git` 都会自动带上。如果哪个补丁和新版本对不上，就跳过它；都不行就编译原版 niri，不会耽误你更新。**不打补丁也能用**，只是玻璃由岛自己来画。

## 安装

需要 Arch 系发行版、Python 3.12+、GTK 4、`gtk4-layer-shell`，以及下面任意一个合成器。

```bash
git clone https://github.com/pyrider3/archipel.git && cd archipel
```

```bash
./install.sh --check
```

`--check` 只检查，不改任何东西；缺什么会直接给出安装命令。然后按你的合成器选一条：

| 合成器 | 安装并启动 |
| :-- | :-- |
| niri 26.04+ | `./install.sh --niri --start` |
| Umbriel 1.1+ | `./install.sh --umbriel --start` |
| Hyprland | `./install.sh --hyprland --start` |

从 Noctalia 搬过来？再加上 `--import`，会带上原来的设置。

<details>
<summary><b>三个合成器有什么不同</b></summary>
<br />

| | niri | Umbriel | Hyprland |
| :-- | :-: | :-: | :-: |
| 顶栏、岛、通知、启动器、锁屏 | ✓ | ✓ | ✓ |
| 实时窗口切换、全部浮动 | ✓ | ✓ | ✓ |
| 图形设置写入合成器配置，先校验再生效 | ✓ | ✓ | ✓ |
| 同帧玻璃、窗口物理、原生最小化 | 需补丁 | – | – |

niri 是主力环境，测得最多。Umbriel 和 Hyprland 通过 [umbriel/bridge.py](umbriel/bridge.py) 与 [hyprland/bridge.py](hyprland/bridge.py) 接入；Hyprland 0.57+ 的 Lua 配置和旧版 `.conf` 都支持。

</details>

<details>
<summary><b>卸载</b></summary>
<br />

```bash
~/.local/share/archipel/uninstall.sh
```

会保留你的设置和数据。加上 `--purge` 则一并删除，删之前会再问一次。

</details>

## 快捷键与命令

安装时不会改你的键位。模板在这里，挑喜欢的抄进自己的配置：[niri](niri/archipel-binds.kdl) · [Umbriel](umbriel/archipel-binds.toml) · [Hyprland](hyprland/archipel-binds.lua)

> [!IMPORTANT]
> niri 模板里的 `minimize-window` 和 `unminimize-window` 需要上面的补丁。用原版 niri 请去掉这几行，否则配置通不过校验。

| 命令 | 作用 |
| :-- | :-- |
| `archipel on` / `off` | 启动或停掉整套桌面，下次登录也照此 |
| `archipel toggle` | 显示或隐藏顶栏 |
| `archipel restart [all]` | 重启顶栏；加 `all` 重启全部 |
| `archipel launch [文字]` | 启动器 |
| `archipel say [一句话]` | 一句话 |
| `archipel control` | 速控中心 |
| `archipel settings [页面]` | 桌面设置 |
| `archipel-screenshot` | 截图、标注、OCR、翻译 |
| `archipel-lock` | 锁屏 |

<details>
<summary><b>全部命令</b></summary>
<br />

| 命令 | 作用 |
| :-- | :-- |
| `archipel status` | 栏上有什么，哪些服务在跑 |
| `archipel bar capsules\|words\|stickers\|fused` | 换顶栏 |
| `archipel frame on\|off` | 画框布局 |
| `archipel zihui` | 字绘，再来一次收起 |
| `archipel arrange` | 在栏上直接拖着排组件 |
| `archipel add 名字` / `remove 名字` | 加上或拿掉一个组件 |
| `archipel menu 名字` | 打开电源菜单，或你自己的菜单 |
| `archipel float [on\|off]` | 所有窗口浮动，或重新平铺 |
| `archipel dock on\|off` | 程序坞 |
| `archipel dock pin\|unpin 名字.desktop` | 固定或取消固定程序 |
| `archipel record` | 开始录屏，再来一次停止并保存 |
| `archipel pick` | 取屏幕上的颜色并复制 |
| `archipel awake [on\|off]` | 防休眠 |
| `archipel glass [on\|off]` | niri 补丁开关；不带参数看现状 |
| `archipel-brightness up\|down` | 调亮度 |

启动器的前缀：`>` 应用　`.` 文件　`;` 剪贴板　`@` 窗口　`!` 书签　`=` 计算　`:` 表情　`/` 操作　`?` 搜网页　`$` 命令

</details>

## 做成你自己的

大多数东西在设置里点着改就行。想写配置的话，编辑 `~/.config/archipel/config.toml`，保存后一秒内生效；写错了会沿用上一次的，顶栏不会消失。

**几行字就是一个新组件：**

```toml
[custom.gpu]
title = "显卡温度"
icon = "🌡"
command = "nvidia-smi --query-gpu=temperature.gpu --format=csv,noheader"
every = 5                # 每 5 秒
click = "kitty nvtop"    # 还有 right、middle、up、down
```

```bash
archipel add gpu
```

<details>
<summary><b>用脚本控制颜色和进度，或做一个菜单</b></summary>
<br />

脚本输出一行文字就显示文字；输出 JSON 还能控制更多：

```json
{"text": "42%", "icon": "🔥", "color": "#ff8800", "tooltip": "显卡负载", "progress": 0.42, "hidden": false}
```

点开是菜单的组件：

```toml
[custom.tools]
icon = "📚"
click = "menu:tools"

[[custom.tools.menu]]
icon = "🌐"
text = "浏览器"
run = "xdg-open https://example.org"

[[custom.tools.menu]]
text = "重启顶栏"
run = "archipel restart"
confirm = true           # 要再点一次才执行
```

想完全自己画：在 `bar/components/` 里新建一个 Python 文件，继承 `Component` 并导出 `COMPONENT`。[battery.py](bar/components/battery.py) 是个不错的起点。

</details>

<details>
<summary><b>每块屏幕各用各的</b></summary>
<br />

```toml
[output."HDMI-A-1"]
end = ["bell", "status"]
wallpaper = "~/Pictures/wall.jpg"
```

更多例子见 [config.example.toml](config.example.toml)。

</details>

<details>
<summary><b>文件都放在哪</b></summary>
<br />

| 位置 | 内容 |
| :-- | :-- |
| `~/.local/share/archipel` | 程序。升级时整个替换，别把自己的东西放这里 |
| `~/.config/archipel/config.toml` | 手写的设置，优先级最高 |
| `~/.config/archipel/settings.json` | 在设置里点出来的 |
| `~/.local/state/archipel` | 状态、备份和剪贴板历史 |

</details>

## 它是怎么搭起来的

```mermaid
flowchart LR
    C["niri<br/>Umbriel<br/>Hyprland"] <-->|"同一套 IPC"| B["顶栏与后台服务<br/>bar/"]
    B <--> I["各个岛<br/>islands/"]
    B <--> N["通知与绘图<br/>notifd/"]
    S["桌面设置<br/>settings-app/"] -->|"校验后写入"| C
    S --> B
    P["补丁 niri/glass/"] -.->|"可选"| C
```

Python 写成，用 GTK 4、Cairo 和 OpenGL 画。动画大多是弹簧，随时能被打断、接着走。Umbriel 和 Hyprland 由一座桥翻译成 niri 的说法，所以上层只有一份代码。

## 隐私

- 识字在本机完成。只有你点了**翻译**，或让 AI 处理**一句话**时，相应的文字才会发给你选的服务。
- 天气来自 [Open‑Meteo](https://open-meteo.com)，只用到所在城市的大致坐标；不想要可以关掉。
- 默认会把多数面板藏在录屏和屏幕共享之外，archipel 自己的截图仍能拍到。

## 已知的限制

- 界面只有中文。
- 主要在一块高分屏的笔记本上开发，多屏能用，但测得少。
- 日程需要接外部日程源；顶栏上的 Grok 小伙伴需要装 Grok Bot。
- 安装脚本只给出 Arch 的包名，别的发行版要自己对应。

遇到问题请[提 issue](https://github.com/pyrider3/archipel/issues)，附上 `archipel status` 的输出会快很多。

## 致谢与许可

[MIT](LICENSE)。有两处例外：

- `niri/glass/*.patch` 改自 [niri](https://github.com/niri-wm/niri)，按上游的 GPL‑3.0‑or‑later 授权。
- `bar/grok` 改写自 Hector Marquez 的 `omarchy-grok-bot`，MIT，见 [bar/grok/LICENSE](bar/grok/LICENSE)。

感谢 niri，没有它就没有这片群岛。
