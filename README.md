<div align="center">

<img src="docs/assets/hero.svg" alt="archipel — A Liquid-Glass Desktop Shell for Niri" width="100%" />

<br />

[![Wayland](https://img.shields.io/badge/Wayland-niri%2026.04%2B-3584e4?style=for-the-badge&logo=wayland&logoColor=white)](https://github.com/YaLTeR/niri)
[![GTK 4](https://img.shields.io/badge/UI-GTK%204%20%2B%20OpenGL-7c5cff?style=for-the-badge&logo=gtk&logoColor=white)](https://gtk.org)
[![Python](https://img.shields.io/badge/Python-3.12%2B-12b3a3?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![Session Lock](https://img.shields.io/badge/Lock-Gtk4SessionLock%20%2B%20PAM-ff5fae?style=for-the-badge)](islands/lock)
[![License](https://img.shields.io/badge/License-MIT%20%2F%20GPL--3.0-1e293b?style=for-the-badge)](LICENSE)

<br />

**给 `niri`（Wayland）打造的一整套独立桌面外壳——顶栏、灵动岛、通知、锁屏、字绘、一句话交互、壁纸与高度自定义设置，风格浑然一体，不依赖 Noctalia 或任何第三方壳。**

*A standalone, tactile liquid-glass desktop shell for the **niri** Wayland compositor — bar, dynamic islands, notifications, native session lock screens, GPU living typography, natural-language desktop control, wallpaper, and a full settings suite in one cohesive design language.*

<br />

[✨ 四种顶栏](#-四种顶栏与光边画框) · [🔐 原生锁屏](#-三套原生锁屏体验) · [🪄 桌面奇观](#-桌面奇观与效率工具) · [💎 同帧玻璃补丁](#-同帧原生玻璃与软体物理可选) · [🚀 快速安装](#-快速安装) · [⌨️ 命令速查](#️-命令速查)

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

## 🔐 三套原生锁屏体验

内置基于 Wayland **`Gtk4SessionLock`（`ext-session-lock-v1`）+ Linux `PAM`** 的原生锁屏引擎，支持多显示器同步与 `SIGUSR1` 逃生；即便遇到任何极端异常，也会在会话持续锁定的前提下由 `swaylock` 无缝接管，绝不漏锁也不卡死。可在 **设置 → 锁屏** 一键切换并免锁屏**安全预览**：

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/assets/lock-grok-guard.png" alt="Grok Bot 守门小队 — 值守态" width="100%" />
      <br /><sub><b>值守态</b>：真实 Grok Bot 小队趴在毛玻璃密码框上沿，眼神随鼠标跟随、独立眨眼；同步显示天气、日程、音乐控制卡与小队在线状态</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/assets/lock-grok-typing.png" alt="Grok Bot 守门小队 — 捂眼防偷看" width="100%" />
      <br /><sub><b>打字彩蛋</b>：键入密码时全员波浪式抬爪捂眼回避，片刻后身旁一位悄悄放下一只爪子偷看；输错集体震惊摇头流汗，解锁弯成笑眼齐跳</sub>
    </td>
  </tr>
</table>

| 风格 | 标识 | 亮点 | 安全预览 |
| :--- | :--- | :--- | :--- |
| **Grok Bot 守门小队** | `grok` | 真实小队 24 种轮廓配色 + 60fps 弹簧物理交互（趴框 / 捂眼 / 偷看 / 扫光验证 / 输错摇头流汗 / 解锁笑眼彩纸）+ 音乐控制 + 天气与日程 | `archipel-lock --preview grok` |
| **字绘锁屏（动态字画）** | `zihui` | 锁屏瞬间把当前桌面打碎成 **25,000 个 GPU 实时动态汉字** 重绘你的壁纸；平时保持纯净海报态，直接打字弹出黑曜石毛玻璃密码框并扩散敲键涟漪，保留放大镜、音乐频谱与 `Tab` 切画布 | `archipel-lock --preview zihui` |
| **经典极简** | `hyprlock` | 轻量 `hyprlock` 配置，自动同步壁纸模糊度、亮度、强调色、自定义时钟与欢迎语 | `archipel-lock` |

---

## 🪄 桌面奇观与效率工具

<table>
  <tr>
    <td width="50%" valign="top">
      <h3>🌊 字绘 <code>Mod+P</code> / <code>archipel zihui</code></h3>
      眼前的屏幕在 GPU 上碎成两万五千个独立字符，再重新聚成一幅画：<strong>远看是你的壁纸，近看是你的一天</strong>——此刻时间、正在放的歌、日程、最新通知与打开的窗口。鼠标化作放大镜，音频频谱驱动字浪起伏；点歌名暂停、滚轮切歌、拖住音量直调，<code>Tab</code> 在壁纸 / 专辑封面 / 冻屏之间切换；支持自动后台拍摄 Wallpaper Engine 动态壁纸。全本机离线运行。
    </td>
    <td width="50%" valign="top">
      <h3>💬 一句话 <code>Mod+/</code> / <code>archipel say</code></h3>
      整个桌面变成一段活的文字：几点、天气、音乐、音量、网络、下个日程与最新消息。每个彩色词都能直接操作——按住数字上下拖调数值，歌名上滚轮切歌，点击词条直达对应灵动岛。继续往下打字：<em>“把音乐关了，九点叫我喝水”</em>，常见指令纯本机秒懂，复杂语句可选交由本地 Claude Code 或兼容 OpenAI 的接口转成受限安全动作执行；提醒持久化落盘，重启不丢。
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>⚙️ 高度自定义设置中心 <code>archipel settings</code></h3>
      <strong>9 大分类、32 个配置页、500+ 项即时搜索</strong>，追平 Noctalia / DMS 的定制自由度：<br />
      · <strong>统一配色引擎</strong>：深浅色模式 + 6 套精选色盘 + 壁纸（含 Wallpaper Engine 预览）自动取色 + 屏幕吸管取色<br />
      · <strong>精细布局与手感</strong>：多显示器独立顶栏预设、可视化拖拽排布组件、交互式快捷键录制器、窗口规则（透明度 / 磨砂 / 描边 / 圆角 / 隐私防录屏）<br />
      · <strong>安全与备份</strong>：写入 <code>niri</code> 配置前先由 <code>niri</code> 校验，不通过自动还原；支持配置档与一键快照备份
    </td>
    <td width="50%" valign="top">
      <h3>🔍 全局启动器与全能工具集</h3>
      · <strong>启动器 <code>archipel launch</code></strong>：单输入框搜应用、窗口、文件、设置页与系统动作，中文支持全拼与首字母；内置计算器、单位换算、Emoji 与剪贴板历史（前缀 <code>&gt; . ; @ = : / ? $</code> 精准过滤）<br />
      · <strong>截图与 OCR 翻译 <code>archipel-screenshot</code></strong>：选区 / 点窗口标注（箭头、框线、序号、马赛克），本机 Tesseract 中英 OCR，可选 AI 译文直接覆盖原文<br />
      · <strong>Grok Bot 深度集成</strong>：30fps 动态眼神小队、岛内展开聊天发消息、<code>--opened-at-login</code> 后台无窗桥接与断线自愈<br />
      · <strong>更多内置</strong>：带系统音频录屏、缩放程序坞、0%–100% 平滑亮度与 OSD、夜间护眼、Polkit 权限弹窗、自定义桌面小组件
    </td>
  </tr>
</table>

---

## 💎 同帧原生玻璃与软体物理（可选）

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
    Niri["niri Wayland 合成器<br/>(可选 archipel-glass-v1 + physics)"]
    Bar["bar.py 顶栏 & 后台守护<br/>(tray · weather · wallpaper · idle · nightlight)"]
    Islands["灵动岛集群 islands/*<br/>(clock · media · ruler · agenda · launcher · say · zihui · dock · osd)"]
    Grok["Grok Bot 桥接<br/>(bridge.mjs · CDP Pipe · 隐藏渲染自愈)"]
    Notif["notifd 通知中心 & 物理引擎<br/>(gfx.py · springs · livewin · lens)"]
    Lock["原生锁屏 islands/lock<br/>(Gtk4SessionLock + PAM · Grok 守门 / 字绘 / swaylock 兜底)"]
    Settings["桌面设置中心 settings-app<br/>(32 页 · 统一色盘引擎 · niri 校验回滚)"]

    Niri <-->|"IPC / LayerShell / Glass"| Bar
    Niri <-->|"LayerShell / Live Capture"| Islands
    Niri <-->|"ext-session-lock-v1"| Lock
    Bar <--> Islands
    Bar <--> Notif
    Bar <--> Grok
    Settings -->|"settings.json / config.toml / niri KDL"| Bar
    Settings --> Lock
```

---

## 🚀 快速安装

**环境要求**：Arch Linux 系发行版 · `niri` 26.04+ · Python 3.12+ · GTK 4 · `gtk4-layer-shell`（含 `Gtk4SessionLock`）

```bash
git clone https://github.com/pyrider3/archipel.git && cd archipel

./install.sh --check                    # 检查依赖，如有缺失会直接给出安装命令
./install.sh --niri --start             # 安装到家目录、写入 niri 配置并立即启动
./install.sh --niri --import --start    # 同上，并自动迁移 Noctalia 或旧版本配置
```

- 全程仅安装到 `~/.local/share/archipel` 与 `~/.local/bin`，**无需 `sudo` 权限**。
- 快捷键不会强行覆写你的现有键位，可参考 [niri/archipel-binds.kdl](niri/archipel-binds.kdl) 按需复制进 `~/.config/niri/config.kdl`（或在「设置 → 快捷键」里直接按键录制）。

---

## ⌨️ 命令速查

| 命令 | 作用 |
| :--- | :--- |
| `archipel on \| off \| toggle` | 启动 / 停止整套桌面服务 / 临时显示或隐藏顶栏 |
| `archipel restart [all]` | 仅重启顶栏（灵动岛不中断）；加 `all` 全部重启 |
| `archipel bar fused \| capsules \| words \| stickers` | 实时切换四种顶栏风格 |
| `archipel frame on \| off` | 切换「光边画框」无顶栏布局 |
| `archipel settings [page]` | 打开桌面设置中心（可直达如 `clock`、`glass`、`lock` 页面） |
| `archipel launch [文本]` | 打开全局启动器；带前缀 `> . ; @ = : / ? $` 分类筛选 |
| `archipel say [一句话]` | 打开「一句话」交互屏或直接下达指令 |
| `archipel zihui` | 打开 / 收起 25,000 字 GPU 字绘屏保 |
| `archipel arrange` / `add\|remove <组件>` | 在顶栏直接拖动排布，或增删组件（如 `power`、`awake`、`pick`、`shot`） |
| `archipel dock on \| off \| pin \| unpin` | 控制底部缩放程序坞与固定应用 |
| `archipel-lock [--preview grok\|zihui]` | 立即锁屏，或免锁屏安全预览「守门小队 / 字绘」锁屏 |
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
~/.local/share/archipel/uninstall.sh           # 卸载程序，保留个人配置
~/.local/share/archipel/uninstall.sh --purge   # 彻底卸载并清空配置
```

**已知限制：**
- 主力测试环境为 16 寸 `1.75x` 缩放中文界面，多外接屏已支持独立配置与锁屏多屏同步，但极端异形屏组合仍在持续完善。
- 除连体玻璃（`fused`）外，灵动岛默认对录屏与屏幕共享隐藏（通过 `niri/archipel-hide.kdl` 自动切换），截图工具可见。
- 日程岛需配合外部日程源；Grok Bot 组件与守门小队实时状态需本机安装 Grok Bot 应用（未安装时锁屏守门小队会自动展示内置默认小队）。
- `settings-app/root_helper.sh` 仅在修改电池充电上限与合盖行为时，经 Polkit 管理员密码确认后执行。

</details>

---

## 📜 致谢与许可

- 主体代码采用 **MIT License**，详见 [LICENSE](LICENSE)。
- `bar/grok` 改写自 Hector Marquez 的 `omarchy-grok-bot`（MIT，许可证见 [bar/grok/LICENSE](bar/grok/LICENSE)）；顶栏胶囊传输沿用 Noctalia 插件接口。
- `niri/glass/*.patch` 修改自 `niri` 源码，遵循上游 **GPL-3.0-or-later** 协议。
