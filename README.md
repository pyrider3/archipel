<div align="center">

<img src="docs/assets/hero.svg" alt="archipel — A Liquid-Glass Desktop Shell for niri, Umbriel & Hyprland" width="100%" />

<br />

[![Wayland](https://img.shields.io/badge/Wayland-niri%20%7C%20Umbriel%20%7C%20Hyprland-3584e4?style=for-the-badge&logo=wayland&logoColor=white)](https://github.com/YaLTeR/niri)
[![GTK 4](https://img.shields.io/badge/UI-GTK%204%20%2B%20OpenGL-7c5cff?style=for-the-badge&logo=gtk&logoColor=white)](https://gtk.org)
[![Python](https://img.shields.io/badge/Python-3.12%2B-12b3a3?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![License](https://img.shields.io/badge/License-MIT%20%2F%20GPL--3.0-1e293b?style=for-the-badge)](LICENSE)

<br />

**给 `niri`、`Umbriel` 与 `Hyprland` 打造的一整套独立 Wayland 桌面外壳——顶栏、灵动岛、通知、实时窗口切换、字绘屏保与锁屏、一句话交互、壁纸与高度自定义设置，风格浑然一体，不依赖 Noctalia 或任何第三方壳。**

*A standalone, tactile liquid-glass desktop shell for **niri**, **Umbriel**, and **Hyprland** — bar, dynamic islands, live window switcher, notifications, GPU living typography & lock screen, natural-language desktop control, wallpaper, and a full settings suite in one cohesive design language.*

<br />

[✨ 四种顶栏](#-四种顶栏与光边画框) · [🪄 桌面奇观](#-桌面奇观与效率工具) · [🌐 多合成器适配](#-多合成器适配niri--umbriel--hyprland) · [💎 同帧玻璃补丁](#-同帧原生玻璃与软体物理niri-可选) · [🗺️ 架构一览](#️-架构一览) · [🚀 快速安装](#-快速安装) · [⌨️ 命令速查](#️-命令速查)

</div>

---

## ✨ 四种顶栏与光边画框

一套底层服务，**五种截然不同的桌面形态**，通过 `archipel bar <style>` 或「桌面设置 → 顶栏」实时切换，无需重启桌面：

<table>
  <tr>
    <td width="50%" valign="top">
      <p align="center"><img src="settings-app/faces/fused.png" alt="连体玻璃 Fused" width="100%" /></p>
      <strong>🫧 连体玻璃 <code>fused</code>（推荐）</strong><br />
      没有零散胶囊，只有三块温润的奶白/暗黑液态玻璃：左为时间、日程与歌，中为应用与工作区，右为状态与小伙伴。全局只有一滴高亮色像水滴一样流向焦点所在；各灵动岛直接从栏中「生长」而出，邻居自然让位，通知从铃铛里滴落，收起时重新融为一体。
      <br /><sub>搭配 <code>middle = "deck"</code> 可开启<strong>叠着的玻璃</strong>：每个工作区化作一片前后堆叠的实时缩略玻璃，鼠标一碰层层滑落，可直接拖拽窗口跨工作区。</sub>
    </td>
    <td width="50%" valign="top">
      <p align="center"><img src="settings-app/faces/capsules.png" alt="胶囊 Capsules" width="100%" /></p>
      <strong>💊 独立胶囊 <code>capsules</code></strong><br />
      经典灵动岛语言：时钟、日程、媒体、工作区刻度尺、托盘、通知、系统状态、电量与 Grok Bot 各自独立成丸；每个组件都能在「桌面设置」里点击、拖拽排序，自由分配到左 / 中 / 右区域或随时增删，支持黑色、通透液态与 Material 三套面板质感。
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <p align="center"><img src="settings-app/faces/words.png" alt="只有字 Words" width="100%" /></p>
      <strong>✒️ 只有字 <code>words</code></strong><br />
      极简杂志排版：去掉一切胶囊与累赘，粗体时间、农历/日期、天气、歌名、前台程序与细线图标漂浮在一条圆角玻璃（或纯暗底 / 无底）之上，让壁纸自然透出。中部的微光圆点即工作区，一点直达。
    </td>
    <td width="50%" valign="top">
      <p align="center"><img src="settings-app/faces/stickers.png" alt="贴纸 Stickers" width="100%" /></p>
      <strong>🎨 趣味贴纸 <code>stickers</code></strong><br />
      每样组件都是一张粗描边手作贴纸：太阳（夜晚变月亮）光芒每秒走一格，黑胶唱片持续旋转，歌名随频谱起舞；换歌时小幽灵飞过撞走旧歌名，来通知时小伙伴跳起敲铃，切窗口整条栏掀起一波跳跃，指针划过谁近谁抬头。
    </td>
  </tr>
</table>

> **🖼️ 无栏「画框」布局（`archipel frame on`）**：彻底拿掉顶栏，只在屏幕边缘留一圈纤细光带，窗口全屏铺满。绕屏幕一圈即 24 小时，彩色光点标记今日日程，白点指向此刻；鼠标轻触四边，对应面板自然鼓出——上边时间与灵动岛、左边音量、下边音乐、右下角程序、右边通知。全屏观影时自动静默，只保留音量与通知。

---

## 🪄 桌面奇观与效率工具

<table>
  <tr>
    <td width="50%" valign="top">
      <h3>🌊 字绘屏保与字绘锁屏 <code>Mod+P</code> / <code>archipel-lock</code></h3>
      眼前的屏幕在 GPU 上碎成两万五千个独立字符，再重新聚成一幅画：<strong>远看是你的壁纸，近看是你的一天</strong>——此刻时间、正在放的歌、日程、最新通知与打开的窗口。鼠标化作放大镜，音频频谱驱动字浪起伏；点歌名暂停、滚轮切歌、拖住音量直调，<code>Tab</code> 在壁纸 / 专辑封面 / 冻屏之间切换；支持自动后台拍摄 Wallpaper Engine 动态壁纸。<br />
      <strong>原生字绘锁屏（<code>ext-session-lock</code>）</strong>：锁屏时画面同样碎成字海，仅保留时间、天气与音乐，自动隐去私密消息与窗口标题；每敲一个按键从字浪中落下一字，密码错误全屏震散。设置中也可切换 <code>hyprlock</code>，任意异常退出均自动切 <code>swaylock</code> 兜底。
    </td>
    <td width="50%" valign="top">
      <h3>💬 一句话 <code>Mod+/</code> / <code>archipel say</code></h3>
      整个桌面变成一段活的文字：几点、天气、音乐、音量、网络、下个日程与最新消息。每个彩色词都能直接操作——按住数字上下拖调数值，歌名上滚轮切歌，点击词条直达对应灵动岛。继续往下打字：<em>“把音乐关了，九点叫我喝水”</em>，常见指令纯本机秒懂，复杂语句可选交由本地 Claude Code 或兼容 OpenAI 的接口转成受限安全动作执行；提醒持久化落盘，重启不丢。
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>🪟 实时缩略切换器与一键全局浮动</h3>
      · <strong><code>Mod+Tab</code> / <code>Alt+Tab</code> 窗口切换器（<code>switch</code>）</strong>：基于 <code>notifd/livewin</code> 捕获实时窗口缩略图，支持按最近使用顺序切窗与 <code>Mod+`</code> 同应用内切换，原生支持 <code>niri</code>、<code>Umbriel</code> 与 <code>Hyprland</code><br />
      · <strong>一键全局浮动（<code>archipel float</code>）</strong>：在平铺桌面与全窗口自由浮动模式之间一键切换；进入浮动模式自动唤出底部程序坞，切回平铺后完整恢复原有窗口顺序与程序坞状态，支持登录自动还原
    </td>
    <td width="50%" valign="top">
      <h3>⚙️ 高度自定义设置中心 <code>archipel settings</code></h3>
      <strong>9 大分类、32 个配置页、500+ 项即时搜索</strong>，追平 Noctalia / DMS 的定制自由度：<br />
      · <strong>统一配色引擎</strong>：深浅色模式 + 6 套精选色盘 + 壁纸（含 Wallpaper Engine 预览）自动取色 + 屏幕吸管取色<br />
      · <strong>精细布局与手感</strong>：多显示器独立顶栏预设、可视化拖拽排布组件、交互式快捷键录制器、窗口规则（透明度 / 磨砂 / 描边 / 圆角 / 隐私防录屏）<br />
      · <strong>安全校验回滚</strong>：写入合成器配置前自动调用 <code>niri validate</code> / <code>umbriel config validate</code> / <code>Hyprland --verify-config</code> 校验，不通过即自动还原；支持配置档与一键快照备份
    </td>
  </tr>
  <tr>
    <td colspan="2" valign="top">
      <h3>🔍 全局启动器、截图 OCR、Grok Bot 与全能工具集</h3>
      · <strong>全局启动器 <code>archipel launch</code></strong>：单输入框搜应用、窗口、文件、设置页与系统动作，中文支持全拼与首字母；内置计算器、单位换算、Emoji 与剪贴板历史（前缀 <code>&gt; . ; @ = : / ? $</code> 精准过滤）<br />
      · <strong>截图与 OCR 翻译 <code>archipel-screenshot</code></strong>：选区 / 点窗口标注（箭头、框线、序号、马赛克），本机 Tesseract 中英 OCR，可选 AI 译文直接覆盖原文<br />
      · <strong>Grok Bot 深度集成</strong>：30fps 动态眼神小队、岛内展开聊天发消息、适配 Grok Bot 1.15+ 加密存储与 <code>--opened-at-login</code> 后台无窗桥接自愈<br />
      · <strong>更多内置</strong>：带系统音频录屏（自动切换 PipeWire / Portal）、缩放程序坞、0%–100% 平滑亮度与 OSD、夜间护眼、Polkit 权限弹窗、自定义桌面小组件
    </td>
  </tr>
</table>

---

## 🌐 多合成器适配（niri · Umbriel · Hyprland）

Archipel 通过统一的会话抽象层（[desk.py](islands/kit/desk.py)）自动识别当前 Wayland 合成器，无需手动切换，同一套个人配置与灵动岛体验跨合成器无缝衔接：

| 合成器 | 接入方式 | 配置写入与校验 | 特色支持 |
| :--- | :--- | :--- | :--- |
| **niri**（26.04+） | 原生 IPC / LayerShell | `niri/archipel.kdl` · `niri validate` | 可选同帧玻璃（`archipel-glass-v1`）与窗口软体物理补丁 |
| **Umbriel**（1.1+） | [umbriel/bridge.py](umbriel/bridge.py) 透明 IPC 桥接 | `umbriel/archipel.toml` + `archipel-look.toml` · `umbriel config validate` | 原生模糊规则、`with-niri` 工具兼容、独立外观/输入/显示器设置页 |
| **Hyprland**（0.57+ Lua & `<0.57` `.conf`） | [hyprland/bridge.py](hyprland/bridge.py) 双向 IPC 与 `EventStream` 桥接 | `hyprland/archipel.lua` + `archipel-look.lua` · `Hyprland --verify-config` | 原生 0.57+ Lua 配置与 `hl.dsp.*` 分发（含 `scrolling` 滚动布局）、`LIVEWIN_HEX` 实时窗口缩略图、全局浮动与 `Mod+Tab` 切换器、自动回退旧版 `.conf` |

---

## 💎 同帧原生玻璃与软体物理（niri 可选）

普通层外壳自己绘制毛玻璃时，总会比背后画面滞后 1～3 帧。`niri/glass/` 提供了一组直接面向 `niri` 合成器的可选补丁：

- **`niri.patch` + `fuse.patch`**：由 `niri` 合成器在同一帧直接计算背景折射与高斯模糊，**零延迟、静止零重绘省电**，并且让靠近的多个玻璃表面自然**液态融合**（自定义 Wayland 协议 `archipel-glass-v1`）。
- **`physics.patch`**：给窗口注入细腻的弹簧物理手感——拖拽如软布轻摆、窗口间轻柔碰撞、新窗打开时微微鼓起，强度可在「桌面设置 → 窗口 → 动画与手感」中随时微调或关闭。

使用 `paru` 构建 `niri-git` 时，两条命令即可自动挂钩后续每次更新：

```bash
archipel glass on          # 开启自动打补丁（archipel glass off 可随时恢复原版）
paru -S niri-git --rebuild
```

> 补丁具备三级安全降级：若上游 `niri` 更新导致冲突，会优先跳过物理补丁；若仍无法应用则自动回退编译原版 `niri`，灵动岛平滑降级为自带渲染，绝不耽误升级。

---

## 🗺️ 架构一览

```mermaid
flowchart LR
    Comp["Wayland 合成器<br/>niri · Umbriel · Hyprland"]
    Bridge["统一会话与 IPC 桥接<br/>desk.py · umbriel/bridge.py · hyprland/bridge.py"]
    Bar["bar.py 顶栏 & 后台守护<br/>(tray · weather · wallpaper · idle · nightlight)"]
    Islands["灵动岛集群 islands/*<br/>(clock · media · ruler · agenda · launcher · say · zihui · switch · dock · osd)"]
    Grok["Grok Bot 桥接<br/>(bridge.mjs · CDP Pipe · 1.15+ 隐藏渲染自愈)"]
    Notif["notifd 通知中心 & 物理引擎<br/>(gfx.py · springs · livewin · lens)"]
    Lock["锁屏 bin/archipel-lock<br/>(字绘 ext-session-lock / hyprlock · swaylock 兜底)"]
    Settings["桌面设置中心 settings-app<br/>(32 页 · 统一色盘 · niri / umb / hypr 校验回滚)"]

    Comp <-->|"IPC / EventStream / LayerShell"| Bridge
    Bridge <--> Bar
    Bridge <--> Islands
    Comp <-->|"Session Lock"| Lock
    Bar <--> Islands
    Bar <--> Notif
    Bar <--> Grok
    Settings -->|"settings.json / config.toml / KDL·TOML·Lua"| Bar
    Settings --> Lock
```

---

## 🚀 快速安装

**环境要求**：Arch Linux 系发行版 · `niri` 26.04+ / `Umbriel` 1.1+ / `Hyprland` · Python 3.12+ · GTK 4 · `gtk4-layer-shell`

```bash
git clone https://github.com/pyrider3/archipel.git && cd archipel

./install.sh --check                    # 检查依赖，如有缺失会直接给出安装命令
./install.sh --niri --start             # 安装到家目录、接入 niri 配置并立即启动
./install.sh --umbriel --start          # 安装并接入 Umbriel (~/.config/umbriel/config.toml)
./install.sh --hyprland --start         # 安装并接入 Hyprland (~/.config/hypr/hyprland.lua 或 .conf)
./install.sh --niri --import --start    # 接入 niri，并自动迁移 Noctalia 或旧版本配置
```

- 全程仅安装到 `~/.local/share/archipel` 与 `~/.local/bin`，**无需 `sudo` 权限**；接入合成器配置前都会先保留备份并通过官方配置校验。
- 快捷键不会强行覆写你的现有键位，可按当前合成器参考模板按需复制（或在「设置 → 快捷键」里直接录制）：
  - `niri`：[niri/archipel-binds.kdl](niri/archipel-binds.kdl)
  - `Umbriel`：[umbriel/archipel-binds.toml](umbriel/archipel-binds.toml)
  - `Hyprland`：[hyprland/archipel-binds.lua](hyprland/archipel-binds.lua)（旧版 `.conf` 见 [hyprland/archipel-binds.conf](hyprland/archipel-binds.conf)）

---

## ⌨️ 命令速查

| 命令 | 作用 |
| :--- | :--- |
| `archipel on \| off \| toggle` | 启动 / 停止整套桌面服务 / 临时显示或隐藏顶栏 |
| `archipel restart [all]` | 仅重启顶栏（灵动岛不中断）；加 `all` 全部重启 |
| `archipel bar fused \| capsules \| words \| stickers` | 实时切换四种顶栏风格 |
| `archipel frame on \| off` | 切换「光边画框」无顶栏布局 |
| `archipel float [on \| off \| restore]` | 一键切换全局窗口浮动（自动搭配程序坞）或恢复平铺 |
| `archipel settings [page]` | 打开桌面设置中心（可直达如 `clock`、`glass`、`lock` 页面） |
| `archipel launch [文本]` | 打开全局启动器；带前缀 `> . ; @ = : / ? $` 分类筛选 |
| `archipel say [一句话]` | 打开「一句话」交互屏或直接下达指令 |
| `archipel zihui` | 打开 / 收起 25,000 字 GPU 字绘屏保 |
| `archipel arrange` / `add\|remove <组件>` | 在顶栏直接拖动排布，或增删组件（如 `power`、`awake`、`pick`、`shot`） |
| `archipel dock on \| off \| pin \| unpin` | 控制底部缩放程序坞与固定应用 |
| `archipel-lock` | 立即锁屏（字绘原生锁屏或 `hyprlock`，崩溃自动回退 `swaylock`） |
| `archipel-screenshot [screen]` | 区域 / 窗口截图、标注、本机 OCR 与覆盖翻译 |
| `archipel record` / `archipel pick` / `archipel awake` | 带声录屏 / 屏幕取色 / 防休眠开关 |
| `archipel glass on \| off` | 开启或关闭 `niri-git` 同帧玻璃与物理补丁钩子 |

---

## 🛠️ 进阶定制与参考

<details>
<summary><b>🧩 自定义顶栏小组件与交互菜单（零代码 TOML 或 Python 绘图）</b></summary>

可在 **桌面设置 → 顶栏 → 自己做一个** 从模板创建，或直接编辑 `~/.config/archipel/config.toml`：

```toml
[custom.gpu]
title = "显卡温度"
icon = "🌡"                       # 支持 Emoji、文字、图片路径或系统图标名
command = "nvidia-smi --query-gpu=temperature.gpu --format=csv,noheader"
every = 5                         # 刷新间隔（秒）
click = "kitty nvtop"             # 同时支持 right / middle / up / down

[custom.tools]
icon = "📚"
click = "menu:tools"
[[custom.tools.menu]]
icon = "🌐"
text = "浏览器"
run = "xdg-open https://example.org"
[[custom.tools.menu]]
text = "清空下载"
run = "rm -rf ~/Downloads/*"
confirm = true                    # 危险动作二次点击确认
```

脚本输出单行纯文本即直接展示；输出 JSON 可驱动图标、颜色、进度条与自动显隐：
```json
{"text": "42%", "icon": "🔥", "color": "#ff8800", "tooltip": "GPU 负载", "progress": 0.42, "hidden": false}
```
文字变更自动平滑滚动，宽度与进度自动弹簧过渡。若想完全自由绘制图形，只需在 `bar/components/` 中新建 `<name>.py` 继承 `Component` 并导出 `COMPONENT`（可参考 [battery.py](bar/components/battery.py)）。

</details>

<details>
<summary><b>📂 目录与配置文件说明</b></summary>

| 路径 | 用途 |
| :--- | :--- |
| `~/.local/share/archipel` | 程序安装目录（升级会整体覆盖，请勿在此放个人文件） |
| `~/.config/archipel/config.toml` | 手写配置，优先级最高 |
| `~/.config/archipel/settings.json` | 桌面设置中心持久化配置 |
| `~/.config/archipel/launcher-files.json` | 启动器文件索引规则（`roots`、`exclude_dir_names`、`exclude_paths`） |
| `~/.config/hypr/archipel*.lua` | Hyprland 规则、设置覆写、全局浮动与窗口切换器动态文件（不改动手写主配置） |
| `~/.config/umbriel/archipel*.toml` | Umbriel 规则、设置覆写与截图临时规则 |
| `~/.config/notion-now` | 日程同步地址与令牌（未配置则跳过同步） |
| `~/.local/state/archipel` | 运行状态、缓存、配置备份、启动器索引与剪贴板历史（仅当前用户可读） |

> 提示：「桌面设置」默认以屏幕居中浮层打开，在 **外观 → 整体风格** 中开启「作为普通窗口打开」即可像常规应用一样融入工作区平铺。

</details>

<details>
<summary><b>🔤 截图本机 OCR 与 AI 翻译配置</b></summary>

- **本机 OCR**：安装 `tesseract`、`tesseract-data-eng` 与 `tesseract-data-chi_sim`（或将 `.traineddata` 放到 `~/.local/share/archipel-tessdata`），识别全程离线完成。
- **覆盖翻译 / 一句话 AI**：在 **桌面设置 → 弹出与工具 → AI** 中填入 DeepSeek 或任意兼容 OpenAI 格式的接口与密钥（密钥保存在 `~/.config/archipel/translate-key`）。只有当你主动点击「翻译」或由 AI 处理一句话时，才会发送对应的文本片段。

</details>

<details>
<summary><b>🧹 卸载与已知限制</b></summary>

**卸载：**
```bash
~/.local/share/archipel/uninstall.sh           # 卸载程序并清理合成器接入项，保留个人配置
~/.local/share/archipel/uninstall.sh --purge   # 彻底卸载并清空配置
```

**已知限制：**
- 主力测试环境为 16 寸高分缩放中文界面，多外接屏已支持独立配置与锁屏多屏同步，极端异形屏组合仍在持续完善。
- 除连体玻璃（`fused`）外，灵动岛默认对录屏与屏幕共享隐藏（通过 `archipel-hide.kdl` / `archipel-shot.toml` / `archipel-shot.lua` 自动切换），自带截图工具可见。
- 日程岛需配合外部日程源；Grok Bot 组件需本机安装 Grok Bot 应用。
- `settings-app/root_helper.sh` 仅在修改电池充电上限与合盖行为时，经 Polkit 管理员密码确认后执行。

</details>

---

## 📜 致谢与许可

- 主体代码采用 **MIT License**，详见 [LICENSE](LICENSE)。
- `bar/grok` 改写自 Hector Marquez 的 `omarchy-grok-bot`（MIT，许可证见 [bar/grok/LICENSE](bar/grok/LICENSE)）；顶栏胶囊传输沿用 Noctalia 插件接口。
- `niri/glass/*.patch` 修改自 `niri` 源码，遵循上游 **GPL-3.0-or-later** 协议。
