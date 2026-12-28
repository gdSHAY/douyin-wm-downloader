<div align="center">

<h1>多平台无水印下载站</h1>

<b>抖音 · B站 · TikTok · 小红书</b><br>
粘贴链接，一键解析<b>无水印视频</b> / <b>高清图集</b> / <b>动图（实况照片）</b>

**简体中文** | [English](./README.en.md)

<a href="../../releases/latest"><img src="https://img.shields.io/github/v/release/gdSHAY/douyin-wm-downloader?style=flat-square&label=Release&color=ff4d6d" alt="Release"></a>
<a href="../../releases"><img src="https://img.shields.io/github/downloads/gdSHAY/douyin-wm-downloader/total?style=flat-square&label=Downloads&color=ffd166" alt="Downloads"></a>
<a href="../../stargazers"><img src="https://img.shields.io/github/stars/gdSHAY/douyin-wm-downloader?style=flat-square&label=Stars&color=06d6a0" alt="Stars"></a>
<a href="../../forks"><img src="https://img.shields.io/github/forks/gdSHAY/douyin-wm-downloader?style=flat-square&label=Forks&color=4cc9f0" alt="Forks"></a>
<a href="../../issues"><img src="https://img.shields.io/github/issues/gdSHAY/douyin-wm-downloader?style=flat-square&label=Issues" alt="Issues"></a>

<br>

<a href="#-下载安装"><img src="https://img.shields.io/badge/平台-Windows-0078d4?style=flat-square&logo=windows&logoColor=white" alt="Windows"></a>
<a href="#-下载安装"><img src="https://img.shields.io/badge/平台-Android-3ddc84?style=flat-square&logo=android&logoColor=white" alt="Android"></a>
<img src="https://img.shields.io/badge/Python-3.12%2B-3776ab?style=flat-square&logo=python&logoColor=white" alt="Python">
<img src="https://img.shields.io/badge/许可证-保留所有权利-8b8b8b?style=flat-square" alt="License">

</div>

---

一个**本地运行**的多平台视频下载工具。把链接粘进输入框，自动识别平台、解析出**无水印**的视频 / 图集 / 动图，支持在线预览与保存到本地。

界面是一个网页，但**服务跑在你自己的电脑或手机上**（`127.0.0.1`），不经过任何第三方服务器 —— 你的链接、下载内容、以及可选的 B站 登录凭据都只留在本机。

> ⚠️ **三个平台各有前提**，请先读 [各平台的前提条件](#️-各平台的前提条件重要)：
> **TikTok 在中国大陆必须自备代理**（不挂代理取不到任何数据）；
> **B站 要「能直接播放的成片」需要 ffmpeg**（Windows 版已内置）；
> **小红书必须用 App 里「分享 → 复制链接」得到的完整链接**。

> 🔧 **1.0.17 更新**：① **新增微信生态解析**（折叠在「更多平台 ▾ → 微信生态」）：**微信公众号**（`mp.weixin.qq.com`）免配置直连提取无损原图（自动升级 `/0`）、单/多段最高清视频与内嵌语音；**微信视频号**（`weixin.qq.com/sph/...`）双轨支持匿名元数据/封面与本人腾讯元宝 Cookie 解锁无水印视频/图集/原声（`⚙ 设置 → 微信视频号`）。② **修复 YouTube `yt-dlp` 免登录下载**：出口 IP 触发 `Sign in to confirm you're not a bot` 时自动切换 `web_embedded` 免登录通道（最高 1080P MP4 含原声音轨 + MP3 提取），仅 2K/4K 或受限视频需补 `cookies.txt`。同步更新 **Windows EXE** 与 **Android APK**。

## 🎬 它长什么样

<div align="center">
<img src="./docs/screenshot-result-zh.png" width="880" alt="解析结果">
<br>
<sub>粘一条抖音链接 → 自动识别平台、拉出多档清晰度、默认选中最高档，给出下载按钮</sub>
</div>

<br>

<div align="center">
<img src="./docs/screenshot-home-zh.png" width="880" alt="初始界面">
<br>
<sub>初始界面：顶部四个平台可手动切换，也可以直接粘链接让程序自己认</sub>
</div>

<br>

<div align="center">
<img src="./docs/screenshot-tiktok-photo-zh.png" width="880" alt="TikTok 图文帖解析结果">
<br>
<sub>TikTok <b>图文帖（Photo Mode）</b>：整组无水印原图一次列出，可单张下载，也可一键打包成 ZIP</sub>
</div>

**「无水印」是实打实的差别**，不是宣传词。同一条小红书作品，左边是平台的播放流，右边是本工具取到的原图直链 —— 同一个位置（黄框内），左边有平台角标，右边是干净的：

<div align="center">
<img src="./docs/watermark-compare.png" width="620" alt="带水印 vs 无水印 对比">
</div>

<details>
<summary>这张对比图的可复核依据</summary>

两张素材都是 `540×960`。程序化扫描右下角区域（`x 461~524, y 911~941`）的亮像素（RGB 三项均 > 225）：

| 图 | 亮像素数 |
| --- | --- |
| 平台播放流 | **1241** 个（就是那枚「小红书」角标） |
| 本工具直链 | **0** 个 |

原始素材可在仓库历史中查看，扫描脚本是几行 PIL 代码，可自行复现。

</details>

## 👤 作者主页：粘一次，看 TA 的全部作品

单条作品一条条粘太慢。**粘作者主页链接**（或直接点解析结果里的作者名），就能把这个人发过的作品全部列出来，并支持把 TA 存进本地的「我关注的用户」。

<div align="center">
<img src="./docs/screenshot-user-zh.png" width="880" alt="作者入口与 B站 UP 主主页">
<br>
<sub>解析任意一条作品 → 点结果里的<b>作者名</b>（右侧「全部作品 ›」）→ 直接进入 TA 的作品列表。<br>
图中上半是 B站 视频，下半是同一个 UP 主（老番茄）的主页：粉丝 / 作品数 / 签名，以及首屏作品网格</sub>
</div>

<br>

<div align="center">
<img src="./docs/screenshot-follow-zh.png" width="880" alt="关注列表：平台徽标与平台筛选">
<br>
<sub>「我关注的用户」——每条记录的<b>头像右下角标出平台</b>（抖音=音符、B站=小电视），<br>
顶部一条 <code>全部 / 抖音 / B站</code> 筛选条；有新作品标「N 新」，点「检查更新」逐个比对</sub>
</div>

| 能力 | 抖音 | B站 |
| --- | --- | --- |
| 列出主页全部作品 | ✅ 游标翻页 | ✅ 页码翻页（`space.bilibili.com/546195`） |
| 勾选后批量下载 | ✅ 服务端排队，关页面也继续 | — |
| 单个作品下载 | ✅ 多档清晰度 | ✅ 点封面进详情，服务端 ffmpeg 合流 |
| 存进关注列表 / 新作品提醒 | ✅ | ✅ |

**关注列表会自动标出每个号的来源平台** —— 头像右下角一枚平台徽标（抖音=音符、B站=小电视），
卡片上方还有一条 `全部 / 抖音 / B站` 的筛选条（只列真的有人关注的平台）。抖音号显示 `@抖音号`，
B站 显示 `UID`，不会混在一起分不清。

> **B站 为什么不做批量下载**：B站 的播放地址是 DASH 的**音视频分离轨道**，必须由服务端
> ffmpeg 合流才能得到有声 mp4。假装能批量、点下去存出一堆**无声视频**，比不支持更糟。
> 所以 B站 走「点封面 → 单条详情 → 下载（合流 mp4）」，界面上也直说了这一点。
>
> **TikTok / 小红书 暂不支持主页列表**：它们的列表接口需要额外签名（TikTok 实测
> 「HTTP 200 但返回空 body」），单条作品解析不受影响。
>
> 关注列表只写在本机 `follows.json`，不上传、不外传；写入是原子操作，文件损坏会自动退化成空列表。

## 📥 下载安装

到 [**Releases**](../../releases/latest) 页面下载。两个包都**自带 Python 运行时**，不用先装环境。

### Windows（推荐）

| | |
| --- | --- |
| 文件 | `multipldl-1.0.17-win64.zip`（≈ 74 MB，解压后 ≈ 167 MB） |
| 依赖 | **零** —— Python 3.13、`yt-dlp 2026.12.12`、`yt-dlp-ejs` 与 ffmpeg 都已打包在内 |

1. 下载后**解压整个文件夹**（⚠️ 不要只把 `.exe` 单独拖出来，`_internal/` 是它的一部分）
2. 双击 `多平台无水印下载站.exe`
3. 浏览器会自动打开 `http://127.0.0.1:8787`；关掉那个黑色窗口 = 停止服务

> **杀毒软件报毒？** PyInstaller 打包的程序被 360 / 火绒 / 电脑管家误报是常见现象。
> 把整个文件夹加入信任区即可。**不能接受就别用 —— 不要为了跑它去关掉杀毒软件。**

### Android

| | |
| --- | --- |
| 文件 | `multipldl-1.0.17-arm64-v8a-debug.apk`（含微信生态、YouTube 免登录 `yt-dlp 2026.12.12` 与全部扩展平台） |
| 架构 | `arm64-v8a`（2017 年之后绝大多数手机） |
| 签名 | **debug 签名**，安装时需允许「未知来源」；未做 release 签名 |

界面与桌面版完全一致（同一份前端），解析能力也一致。B站 的高清合流在安卓上走系统 `MediaMuxer`，**不依赖 ffmpeg**。

### 从源码运行

```bash
git clone https://github.com/gdSHAY/douyin-wm-downloader.git
cd douyin-wm-downloader
pip install -r requirements.txt
python server.py
```

浏览器打开 `http://127.0.0.1:8787`。（`python server.py --no-browser` 可不让它自动开浏览器。）

如果 8787 被占用，会自动顺延到 8788 等端口，以控制台打印的地址为准。

## ✨ 四个平台各能拿到什么

| 平台 | 视频 | 图集 | 最高清晰度 | 还支持 |
| --- | --- | --- | --- | --- |
| **抖音** | ✅ 无水印 mp4 | ✅ 原图 | **多档可选，实测 576P ~ 1080P**（默认选中最高档；上限取决于作者上传源） | 实况照片（静态图 + 动态视频）、封面、多档切换 |
| **B站** | ✅ DASH 合流 mp4 | — | 未登录 480P / 登录后可达 4K | 分 P、音频 MP3、弹幕 XML、封面、本机合流兜底 |
| **TikTok** | ✅ 无水印 mp4 | ✅ 无水印原图 | **最高 4K 60fps** | 图文帖（Photo Mode）整组打包、按分辨率 → 帧率 → 码率自动选档、封面、原声 |
| **小红书** | ✅ 无水印 mp4 | ✅ 高清原图 | 原图 / 原片 | 动图（Live Photo）、打包下载全部 |

顶部横条可手动切平台；直接粘贴链接则由前后端自动识别并联动切换。切换平台会清空输入与结果（避免串台），历史记录按平台分开保存。

## ⚙️ 三步开始用

1. **选平台**（或直接粘链接让它自己认）
2. **粘贴** —— 分享短链、网页长链、或 App 里「复制链接」得到的那一整段带中文的分享文案，都能识别
3. **点「开始解析」** → 预览 → 点下载

**支持的链接形态**

| 平台 | 可接受的写法 |
| --- | --- |
| 抖音 | `https://v.douyin.com/xxxxx/`（短链）、`https://www.douyin.com/video/<id>`、`https://www.douyin.com/note/<id>`、含链接的整段分享文案 |
| B站 | `https://www.bilibili.com/video/BV...`、`https://b23.tv/xxxxx`、含分 P 的 `?p=2` |
| TikTok | `https://www.tiktok.com/@user/video/<id>`、`https://www.tiktok.com/@user/photo/<id>`、短链 `https://www.tiktok.com/t/xxxxx/` 与 `https://vm.tiktok.com/xxxxx/` |
| 小红书 | **必须**是 App「分享 → 复制链接」得到的完整链接（含 `xsec_token`），纯笔记 ID 会被平台拒绝 |

## ⚠️ 各平台的前提条件（重要）

这几条**不是工具的局限，是平台的限制**，逐条都有实测记录。

### TikTok 在中国大陆需要代理

实测：DNS 能解析出 IP，但 TCP 443 超时。**不挂代理取不到任何数据**（不是「慢」或「偶尔失败」，是必然失败）。

点页面右上角「设置 → TikTok 代理」，填本机代理地址（Clash / FlClash 一般是 `http://127.0.0.1:7890`），再点「保存并检测」，看到「可连 TikTok」即可。

> 部署在**境外服务器**上时反之 —— 直连即可，代理留空。

> ⚠️ **手机（APK）上必须单独填一次代理**：Android 上的程序**不会**自动继承系统或 WiFi
> 里的代理设置（桌面版会读系统代理，安卓不会），所以即使手机浏览器能打开 TikTok，
> APP 里也可能一条都解析不出来。两个办法：
> ① 在 APP 内「设置 → TikTok 代理」手填地址；
> ② 让代理客户端以 **TUN / VPN 模式**运行，接管全部流量。
>
> 1.0.11 起，若三条取数通道都取不到数据，报错会直接写明**当前用的是哪个代理**、
> **每个通道的 HTTP 状态与响应长度**，一眼就能分辨是「没走代理」还是「节点被风控」。

### B站 出「成片」需要 ffmpeg

B站 高清是 **DASH 音视频分离**（视频轨、音频轨是两条独立流）。要交付一个能直接播放的 mp4，必须服务端合流，因此依赖 ffmpeg。

- **Windows 版已内置 ffmpeg**，开箱可用。
- 从源码跑：装好 ffmpeg 并确保在 `PATH` 里；或设环境变量 `FFMPEG_PATH`。
- **找不到 ffmpeg 时不会静默给你一个没声音的文件** —— 界面会降级为「视频轨 / 音频轨分别下载」，并给出合流命令。

### B站 清晰度取决于账号

| 清晰度 | 前提 |
| --- | --- |
| 360P / 480P | 无需登录（**未登录实测上限 = 480P**） |
| 720P / 1080P / 1080P60 / 4K | 需要登录（`SESSDATA`） |

点页面右上角「⚙ 账号设置」，把**导出的 `cookies.txt` 全文**或 `SESSDATA=xxx` 粘进去即可。保存时会先向 B站 校验登录态，通过了才落盘 —— 一份复制不全的 Cookie 不会把原本可用的配置顶掉。

> 🔒 `SESSDATA` 等同于账号登录态。工具只把它用于请求该账号有权观看的清晰度，**不外传、不上传**。
> 网页的设置面板只回传打码值（形如 `3bee…IIEC`）与长度，任何接口都不返回明文。
> 也正因如此，本仓库的 `.gitignore` 明确排除了 `bili_config.json` —— **不要把它提交上来**。

**实测澄清（2026-09）**：用一个会员早已过期的普通登录账号，同一个视频拿到了 `4K / 1080P60 / 1080P / 720P` 共 6 档；同一链接未登录时只有 480P + 360P。所以「4K 必须大会员」这个说法**不成立**。本工具只以 `dash.video` 里**真实存在的轨道**为准，不信 `vipStatus` 字段。

### 小红书必须带 `xsec_token`

纯笔记 ID 的链接会被平台拒绝（实测返回「你访问的页面不见了」、内嵌数据为空）。**必须用 App 里「分享 → 复制链接」得到的完整链接。**

### 抖音「为什么以前只有一档清晰度」

抖音有两条取流路径，**现在两条都可用**，工具会自动择优：

| 通道 | 调用方式 | 能拿到的档位 | 现状 |
| --- | --- | --- | --- |
| **高清通道**（带签名） | `a_bogus` 签名调 Web 详情接口，读 `bit_rate` 全部档位 | 最高可达 **1440P / 1080P**（取决于作者上传源；本轮实测 576P ~ 1080P 共 6 档） | ✅ **可用**（1.0.10 起） |
| 降级通道（分享页） | 读 share 页 `_ROUTER_DATA` | 只有一档（实测 **720P**） | ✅ 可用（保底） |

**1.0.10 更正**：1.0.9 之前这里写的是「高清通道需要 `Uifid` 设备指纹、已被风控挡死」，
**这个结论是错的**。真实原因只是请求头缺了一个 `x-tt-argus`：

| 请求头 | 结果 |
| --- | --- |
| 不带 `x-tt-argus` | `403 Blocked by ArgusSecurityPlugin Uifid Not Found` |
| 只补一个假 `uifid` | `403 ... Signature Not Found`（**更难排查**，会误以为是签名坏了） |
| 带上 `x-tt-argus`（取值随便写） | **200**，拿到完整档位 |

而且只需要**匿名 `ttwid`**，不需要登录、不需要任何设备指纹。报错文案里那句
「Uifid Not Found」是误导 —— 别被它带去折腾 `Uifid`。

所以现在的实际情况是：

1. 默认走高清通道，**界面上有清晰度下拉框、默认选中最高档**。
2. **作品本身仍有上限** —— 抖音竖屏视频大量只有 720P，只有部分作品有 1080P / 2K / 4K。
   解析结果里的档位来自平台返回的数据，源就是 720p 的话，任何工具都变不出 4K。
3. 高清通道万一失败（作品不可见 / 网关改规则），会自动降级到分享页那**仍然是无水印**的
   720P，界面标「降级通道」。想知道具体原因，按 `F12` 看 `/api/parse` 响应里的
   `hd_error` 字段 —— 后端会如实写明原因。

> ⚠️ 顺带说明：现在靠的是一个**固定头**绕过网关校验（网关眼下不校验它的取值）。
> 如果哪天抖音升级成真校验，高清通道会重新失效、自动降级 —— 到时需要换成
> 「页面注入 JS 让抖音自带 SDK 补头」的方案。

## 🧱 技术栈

| | |
| --- | --- |
| 后端 | Python + [FastAPI](https://fastapi.tiangolo.com/) + Uvicorn（单进程本地服务） |
| 前端 | 单文件原生 HTML / JS，**无构建步骤**，由后端直接渲染注入端口 |
| 网络 | `requests`、`curl_cffi`（小红书需要伪装 TLS 指纹）、`gmssl`（抖音签名） |
| 媒体 | ffmpeg（B站 合流，Windows 版内置） / Android `MediaMuxer` |
| 打包 | PyInstaller（Windows）/ Buildozer + python-for-android（Android，云端构建） |

## 🗂 项目结构

```
server.py              FastAPI 后端：路由、解析编排、下载代理、本机保存
static/index.html      前端界面（单文件，无构建）
douyin_parser.py       抖音解析（含风控降级判定）
douyin_hd.py           抖音高清通道：档位选择
douyin_abogus.py       抖音 a_bogus 签名
bili_parser.py         B站 解析（清晰度、分P、弹幕）
dash_muxer.py          B站 DASH 合流（调 ffmpeg）
tiktok_parser.py       TikTok 解析（视频多档 + 图文帖 + 直链换链重试）
xhs_parser.py          小红书解析（原图 / 动图）
disk_saver.py          服务端落盘：任务队列、进度、取消
runtime_paths.py       路径工具（区分源码 / exe / APK 三种运行形态）
requirements.txt       依赖清单
使用说明.txt            随压缩包分发的快速上手说明
docs/                  README 用的截图
```

## 🔌 REST API

界面不是必须的 —— 服务本身就是一套 HTTP 接口，`python server.py` 之后可以直接调。

| 方法 | 路径 | 作用 |
| --- | --- | --- |
| `POST` | `/api/parse` | 解析链接，返回标题、封面、档位、直链 |
| `GET` | `/api/download` | 代理下载（带 Referer / UA，避免 403） |
| `GET` | `/api/bili/tracks` | B站 可用的视频/音频轨与清晰度列表 |
| `GET` | `/api/bili/download` | B站 合流成片（需要 ffmpeg） |
| `GET` | `/api/bili/danmaku` | 弹幕 XML |
| `POST` | `/api/save` | 服务端下载并落盘（带进度） |
| `GET` / `POST` / `DELETE` | `/api/download/dir` | 查询 / 设置 / 清空自定义下载目录 |
| `POST` | `/api/download/dir/pick` | 弹出 Windows 原生文件夹选择框并保存目录 |
| `GET` | `/api/proxy` | 查询当前 TikTok 代理探测结果 |

交互式接口文档：服务起来后打开 `http://127.0.0.1:8787/docs`。

## ❓ 常见问题

<details>
<summary><b>双击后窗口一闪就没了 / 浏览器没反应</b></summary>

不能只把 `.exe` 拖到别处单独运行，**必须和 `_internal/` 文件夹待在一起**。另外看窗口里打印的地址 —— 8787 被占用时会自动顺延到 8788 等端口。
</details>

<details>
<summary><b>B站 下载下来没声音</b></summary>

说明 ffmpeg 没找到，你拿到的是分离的视频轨。用 **Windows 压缩包版**（内置 ffmpeg）即可；源码运行时请装 ffmpeg 或设 `FFMPEG_PATH`。界面上如果提示「视频轨 / 音频轨分别下载」，就是这种情况。
</details>

<details>
<summary><b>TikTok 能解析出来，但每条下载都 403 / 502</b></summary>

看错误文案里的**状态码**和括号内容，它写明了这次是经谁去取的：

- **403 且域名含 `webapp-prime`** → 该媒体主机被 TikTok 边缘节点拒了。新版会自动换同一档位的其它直链；若仍失败，说明当前代理节点被挡，换个节点。
- **502 且域名是 `tiktokcdn-us.com` / `tiktokv.com`** → 域名没问题，是代理软件转发失败。确认它的分流规则覆盖了 TikTok 的 CDN 域名，或临时切「全局」模式。
- **括号里是「直连」** → 代理没生效。回「设置 → TikTok 代理」点「保存并检测」。
</details>

<details>
<summary><b>我填的设置下次打开还在吗</b></summary>

在。设置存在程序同目录的 `data/`（源码运行时是 `bili_config.json` / `tiktok_config.json` / `download_config.json`），别删。整个文件夹拷到别的电脑，设置也跟着走。
</details>

<details>
<summary><b>下载很慢</b></summary>

最高档可能是几百 MB，属正常。在清晰度下拉里选低一档会快很多。
</details>

## 📄 合规与免责

- 视频与图片的**著作权归原作者及平台所有**。
- 请仅用于**个人学习与技术交流**，不要用于商业或侵权用途；下载内容请在 **24 小时内删除**。
- 擅自下载、传播他人作品可能违反平台服务协议及相关法律法规，**风险由使用者自行承担**。
- 本工具不绕过任何付费内容：能拿到什么清晰度由平台与你的账号权限决定。

## 📮 联系

| | |
| --- | --- |
| 问题反馈 | [Issues](../../issues) |
| 仓库 | <https://github.com/gdSHAY/douyin-wm-downloader> |

## ⭐ Star 历史

<a href="https://star-history.com/#gdSHAY/douyin-wm-downloader&Timeline">
  <img src="https://api.star-history.com/svg?repos=gdSHAY/douyin-wm-downloader&type=Timeline" alt="Star History" width="620">
</a>

## 📄 许可

本仓库**未附带开源许可证**（All rights reserved）。你可以自由下载与使用发行版；如需在其它项目中复用代码或商用，请先通过 Issues 联系作者。

<div align="center">
<sub>本 README 采用「<a href="./README.en.md">简体中文</a> / English」双语，可用顶部链接切换。</sub>
</div>
