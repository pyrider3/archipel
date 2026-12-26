# archipel

给 **niri**（Wayland）用的一整套桌面外壳：顶栏、灵动岛、通知、锁屏、壁纸和设置，风格统一，不依赖 Noctalia 或别的 shell。

A desktop shell for the **niri** compositor: bar, "dynamic island" panels, notifications, lock screen, wallpaper and settings, in one style and without depending on another shell.

## 有什么

- **顶栏**：时钟、日程、媒体、工作区刻度尺、托盘、通知、状态、电量、Grok Bot；放左、中、右或不放，都能在设置里点。
- **岛**：从栏上的胶囊里长出来的面板，三种主题（黑色、通透液态、Material）。
- **后台**：托盘登记、通知、天气、静态与动态壁纸、夜间模式、自动关屏、睡眠前锁屏、管理员密码弹窗。
- **启动器**：一个输入框搜应用、窗口、文件、设置和操作，中文名认拼音和首字母；能算数、换算单位、找表情、翻剪贴板历史。
- **只有字**：顶栏的另一种样子，没有胶囊：粗体的时间、日期、天气、歌名、正在用的程序和细线图标，写在一条浮着的圆角玻璃上，壁纸从里面透出来（也可以换成深色条，或者没有底）。时间点开时钟，日期点开日程，中间的圆点是别的工作区，点一下就过去。桌面设置 → 顶栏 → 样子和大小。
- **贴纸**：顶栏的第三种样子，没有胶囊也没有底，每样东西都是一张粗描边的贴纸：太阳（晚上是月亮）的光芒每秒走一格，唱片会转，歌名和频谱跟着音乐跳，中间是打开的程序，正在用的那个放大并写出名字。换歌时小幽灵飞过去把旧歌名撞掉、带来新的，来通知时另一个小伙伴跳过去敲铃，切窗口时整条栏跟着跳一波，鼠标划过去谁近谁抬头。`archipel bar capsules | words | stickers | fused`，或者桌面设置 → 顶栏 → 样子和大小。装了 Fredoka 字体（OFL）时英文和数字会用它。
- **连体玻璃**：顶栏的第四种样子。没有一个个胶囊，只有三块奶白玻璃：左边时间、日程和歌，中间打开的程序，右边状态和小伙伴。全身只有一个蓝色，落在选中的地方，像一滴水那样流过去；鼠标移到哪个图标，它就在哪里冒出来。调音量和亮度时，旁边临时长出一条滑条。大小和上下留白可以调（桌面设置 → 顶栏 → 样子和大小）。各个岛和通知就从这条栏里长出来：邻居让开，蓝牙、Wi-Fi、音量、亮度的图标滑成面板的标签，歌的小封面飞下来变大，通知从铃铛里滴下来，收起时再合成一块；玻璃和纯黑（整体风格选“黑色岛”）都是这样；只有在这个样式下，录屏和共享屏幕里也看得到这些面板，换成别的顶栏主题就自动藏起来（`niri/archipel-hide.kdl`，由 `bar/bar.py` 放上和拿掉）（`bar/fused.py` 的 Guest，岛那边是 `notifd/gfx.py` 的 join）。玻璃由 niri 画，靠近的几块会融在一起（`niri/glass/fuse.patch`），没有打这个补丁的 niri 上是不融合的半透明底。`archipel bar fused`，或者桌面设置 → 顶栏 → 样子和大小。
- **叠着的玻璃**：连体玻璃中间的另一种样子（桌面设置 → 顶栏 → 各个部分 → 窗口，或 `bar.default.middle = "deck"`）。一个工作区是一片玻璃，前后叠着，最前面那片写着您正在看什么；换工作区时它向上飞走，后面的补上来。鼠标一碰，玻璃一片片分开落下，每片里是那个工作区的窗口，画面是实时的。点窗口就过去，点玻璃的空处去那个工作区，窗口可以拖到另一片上。只有展开时才抓画面
- **画框**：另一种布局，没有顶栏。一圈光贴着屏幕边，窗口铺满；鼠标碰到边，那里就鼓出来：上边时间和各个岛，左边音量，下边音乐，右下角程序（滚轮换），通知从右边来。绕屏幕一圈是 24 小时，彩色圆点是今天的日程，白点是现在。全屏看视频时只有音量和通知会出现。`archipel frame on | off`，或者桌面设置 → 外观 → 布局。
- **一句话**：按 Mod+/（或 `archipel say`），桌面变成一段话：几点、天气、在放什么、音量、网络、接下来的安排、最新的通知。有颜色的词都能用：数字按住上下拖，歌名滚轮换歌，点词打开对应的岛。下面可以接着写：“把音乐关了，九点叫我喝水”，回车就照做。常见的说法在本机理解，不联网；听不懂的整句交给大模型：本机登录好的 Claude Code，或者一个兼容 OpenAI 格式的接口加密钥（设置 → 弹出与工具 → AI；和截图翻译共用，可以关掉），Ctrl+回车总是交给它。模型只能从固定的动作里选，关 Wi-Fi、关蓝牙、锁屏、录屏、换布局要再按一次回车；发出去的只有这几句话、时间和几个开关状态。提醒存在文件里，重启电脑也不丢。
- **字绘**：按 Mod+P（或 `archipel zihui`），眼前的屏幕碎成两万多个字，再聚成一幅画：画是您的壁纸，字是您的一天——时间、歌名、日程、通知、开着的窗口。鼠标是放大镜；点歌名暂停，歌名上滚轮换歌，音量按住拖，点时间、日程、消息打开对应的岛；Tab 换成歌曲封面或眼前的屏幕；Esc、空格、右键拼回去。动态壁纸会在后台拍一张（需要 cage）。全部在本机，不联网。
- **程序坞**：屏幕下沿的图标，鼠标靠近会放大；默认不开，`archipel dock on` 打开，右键图标可以固定、移走、关窗口。
- **弹窗**：调音量、亮度时出现，几秒后收起。
- **截图**：框一块或点一个窗口，直接画线、箭头、方框、文字、序号、马赛克，再复制（空格或回车）或保存（Ctrl+S）。还能识别图里的文字（选一部分或全部复制），或者把译文直接盖在原文上。
- **录屏**：整屏或一块，带电脑的声音，栏上有计时。
- **锁屏**：hyprlock 为主，崩溃时 swaylock 马上接手。
- **桌面设置**：九类，直接打字就能搜。顶栏的每一块单独设：在缩小的栏上点它、拖着换位置，改它显示什么、点击和滚轮做什么。窗口能调透明度（正在用的、其他的、浮动的、某个应用）、磨砂、描边、间距、圆角、排列和动画；写给 niri 之前先让 niri 检查，不通过就还原。

## 安装

```bash
git clone https://github.com/pyrider3/archipel.git && cd archipel
./install.sh --check            # 缺什么，会给出安装命令
./install.sh --niri --start     # 安装、加进 niri 配置并启动
./install.sh --niri --import --start   # 同上，并带上 Noctalia 或旧版本里的设置
```

只装到自己的家目录，不需要管理员权限。快捷键不会自动加，照着 `niri/archipel-binds.kdl` 抄进自己的配置。

需要 Arch 类系统、niri 26.04 以上、Python 3.12 以上和 GTK 4。

## 使用

```
archipel on | off        启动 / 停止（以后登录也一样）
archipel toggle          显示或隐藏顶栏
archipel restart         重启顶栏；restart all 全部重启
archipel status          栏上有什么、后台功能的状态
archipel settings        打开桌面设置
archipel launch          打开启动器；后面加字就直接搜。开头用 > . ; @ = : / ? $ 只搜一类
archipel arrange         在栏上拖动组件
archipel add | remove    放一个组件上栏 / 拿下来
archipel menu power      打开菜单
archipel awake           防休眠开关
archipel pick            取屏幕颜色
archipel dock on | off   程序坞开关；pin | unpin 固定 / 移走一个程序
archipel record          开始录整个屏幕；再运行一次结束，存在 视频/录屏
archipel-screenshot      截图并标注；加 screen 直接截整屏
archipel-lock            锁屏
```

## 东西放在哪

| 位置 | 内容 |
|---|---|
| `~/.local/share/archipel` | 程序。升级会整个替换，不要把自己的东西放这里 |
| `~/.config/archipel/config.toml` | 手写设置，优先级最高 |
| `~/.config/archipel/settings.json` | 桌面设置写的 |
| `~/.config/notion-now` | 日程的地址和访问令牌（没有就不同步） |
| `~/.config/archipel/launcher-files.json` | 启动器搜哪些文件夹：`roots`、`exclude_dir_names`、`exclude_paths` |
| `~/.local/state/archipel` | 状态和缓存；`launcher` 里是文件名索引和剪贴板历史（只有您能读） |

“桌面设置”默认是屏幕中间的一块面板；在 外观 → 整体风格 里打开“作为普通窗口打开”，它就和其他软件一样进工作区。

## 摆成自己的样子

- `archipel arrange`（或 桌面设置 → 顶栏 → 各个部分）：直接在栏上拖动组件，往下拖出栏外就是拿掉，下面的面板里点一下再放回来。
- 每一块的选项写在 `component.名字` 下，例如 `[component.clock]` 里 `seconds = true`、`date = "both"`、`do_right = "archipel launch"`；全部选项见 `bar/settings.py` 开头和 `bar/components/fused.py`。
- 默认没放上栏的：`power` 电源菜单、`awake` 防休眠、`pick` 取色、`shot` 截图、`settings` 设置。`archipel add power` 放上去，`archipel remove power` 拿下来。

## 自己搭组件

桌面设置 → 顶栏 → 自己做一个，从模板点一个再改。也可以写在 `~/.config/archipel/config.toml`：

```toml
[custom.gpu]
title = "显卡温度"
icon = "🌡"                       # 表情、文字、图片文件，或系统图标名（如 mail-unread-symbolic）
command = "nvidia-smi --query-gpu=temperature.gpu --format=csv,noheader"
every = 5                         # 秒
click = "kitty nvtop"             # 还有 right、middle、up、down（滚轮）

[custom.tools]
icon = "📚"
click = "menu:tools"
[[custom.tools.menu]]
icon = "🌐"
text = "浏览器"
run = "xdg-open https://example.org"
[[custom.tools.menu]]
text = "清空下载"
run = "…"
confirm = true                    # 要点两次才执行
```

然后把 `gpu`、`tools` 加进布局，或 `archipel add gpu`。命令打印一行文字就显示那行；打印 JSON 可以控制更多：
`{"text": "42%", "icon": "🔥", "color": "#ff8800", "tooltip": "…", "progress": 0.42, "hidden": false}`。
文字变化会滚动，宽度和进度会滑动，都是自动的。`archipel menu tools` 可以绑到快捷键上。

想画自己的图形，就在 `bar/components/` 里放一个 `名字.py`，定义继承 `Component` 的类并写上 `COMPONENT = 类名`，可以照着 `battery.py` 写。

## 和背景同一帧的玻璃（可选）

岛自己画玻璃时，总比背后的画面慢 1 到 3 帧。`niri/glass/niri.patch` 让 niri 自己来画，和背景在同一帧里算出来，岛静止时也更省电。
用 paru 装 `niri-git` 的话：

    archipel glass on      # 以后每次更新 niri-git 都自动带上；archipel glass off 取消
    paru -S niri-git --rebuild

同时会带上 `physics.patch`：窗口有了物理效果（拖动像软布、互相碰撞、打开时鼓出来），强度在 桌面设置 → 窗口 → 动画与手感 里调，也可以关。

补丁对不上新版本、或编译不过时，会先去掉物理效果，再不行就改编原版 niri，岛退回自己画玻璃。换上新的 niri 要重新登录才生效。

## 卸载

```bash
~/.local/share/archipel/uninstall.sh           # 保留设置
~/.local/share/archipel/uninstall.sh --purge   # 设置也删
```

## 截图里的文字和翻译

识别在本机完成，需要 `tesseract`、`tesseract-data-eng` 和 `tesseract-data-chi_sim`（或者把这两个语言的 `.traineddata` 放进 `~/.local/share/archipel-tessdata`）。翻译用自己的 DeepSeek 或其他兼容 OpenAI 格式的接口密钥，在 桌面设置 → 弹出与工具 → AI 里填，存在 `~/.config/archipel/translate-key`；只有点了“翻译”才会把识别出的文字发给这个接口。

## 已知限制

- 主要在一块 1.75 倍缩放的 16 寸屏幕、中文界面上用过，外接屏幕测得少。
- 岛会出现在 archipel 的截图和 niri 自带的截图（Print）里，不会出现在录屏、共享屏幕和其他截图软件里。例外是连体玻璃：从栏里长出来的面板（时间、日程、播放、托盘、蓝牙等、Grok）到处都看得到。
- 日程岛要配合自建的「规划」系统；Grok Bot 组件需要装了 Grok Bot 应用。
- `settings-app/root_helper.sh` 只在改充电上限和合盖行为时，经管理员密码确认后运行。

## 致谢与许可

MIT，见 [LICENSE](LICENSE)。`bar/grok` 改写自 Hector Marquez 的 omarchy-grok-bot（MIT，许可证在该目录）。胶囊画面的传输方式沿用 Noctalia 插件接口。`niri/glass/*.patch` 改的是 niri 的源码，跟随 niri 用 GPL-3.0-or-later。
