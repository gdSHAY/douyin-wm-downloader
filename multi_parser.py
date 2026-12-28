# -*- coding: utf-8 -*-
"""多平台解析与下载引擎（YouTube + KuKuTool 全部其他平台 + yt-dlp 1700+ 通用平台）。

架构取舍
--------
1. **杜绝重复造轮子**：YouTube / Instagram / Facebook / Twitter(X) / Pinterest /
   微博 / 知乎 / 西瓜视频 / 其他 1700+ 站点统一优先复用 `yt-dlp`。
2. **国内原生补齐**：`yt-dlp` 目前不含快手 / 好看视频 / 百度贴吧提取器，且对
   图集 / 实况 / 微博/知乎/Pinterest 图片帖支持有限，因此为快手、好看视频、
   百度贴吧、微博、知乎、西瓜视频、Pinterest 提供轻量化原生 HTML/JSON 兜底。
3. **出口与凭据纪律**：
   - 国内平台一律直连（`trust_env=False`，不吃系统代理变量）；
   - 海外平台优先读 `ytdlp_config.json` 里的 `proxy`，留空自动复用
     `tiktok_parser.resolve_proxy()`（含本地 7890/7897/10809 自动探测）；
   - `ytdlp_config.json` 里的 `cookies` 为用户自行导出的 Netscape `cookies.txt`
     （与 B站 SESSDATA 同款机制，不主动读取浏览器本地数据库，不外传、不回显明文）。
4. **音视频合流**：YouTube 等站点的 1080P/2K/4K 通常是 DASH 音视频分离流，
   因此下载接口由 `yt-dlp` + `ffmpeg` 服务端无损合流成可直接播放的 MP4，
   并同时提供「下载音频 MP3」能力（对齐 KuKuTool 音频提取）。
"""

from __future__ import annotations

import base64
import html as html_lib
import ipaddress
import json
import os
import re
import shutil
import tempfile
import threading
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlparse

import requests

try:  # pragma: no cover - 环境相关
    from curl_cffi import requests as _curl_requests  # type: ignore
    _HAS_CURL_CFFI = True
except Exception:  # pragma: no cover
    _curl_requests = None
    _HAS_CURL_CFFI = False

import runtime_paths
import tiktok_parser

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_2 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.2 Mobile/15E148 Safari/604.1"
)

CONFIG_FILENAME = "ytdlp_config.json"
CONFIG_PATH = runtime_paths.config_path(CONFIG_FILENAME)

URL_RE = re.compile(
    r"https?://[^\s\u4e00-\u9fff\u3000-\u303f\uff00-\uffef<>\"'，。！？、；：）)】》”’]+",
    re.I,
)
BARE_HOST_RE = re.compile(
    r"(?<![A-Za-z0-9@._-])"
    r"(?:(?:www|m|mobile|v|web|video|zhuanlan|haokan|sv|tieba|space|mp|channels)\.)?"
    r"(?:youtube\.com|youtu\.be|youtube-nocookie\.com|"
    r"mp\.weixin\.qq\.com|channels\.weixin\.qq\.com|weixin\.qq\.com/sph/|"
    r"kuaishou\.com|chenzhongtech\.com|kuaishoupay\.com|kwai\.com|kwaixiaodian\.com|"
    r"weibo\.com|weibo\.cn|t\.cn|"
    r"instagram\.com|instagr\.am|ig\.me|"
    r"facebook\.com|fb\.watch|fb\.com|"
    r"twitter\.com|x\.com|fxtwitter\.com|vxtwitter\.com|t\.co|"
    r"pinterest\.[a-z]{2,3}(?:\.[a-z]{2})?|pin\.it|"
    r"zhihu\.com|haokan\.baidu\.com|sv\.baidu\.com|tieba\.baidu\.com|ixigua\.com|"
    r"bilibili\.com|b23\.tv|acg\.tv|xiaohongshu\.com|xhslink\.(?:com|cn)|"
    r"tiktok\.com|tiktokv\.com|douyin\.com|iesdouyin\.com)"
    r"(?:[/?#][^\s\u4e00-\u9fff\u3000-\u303f\uff00-\uffef<>\"'，。！？、；：）)】》”’]*)?",
    re.I,
)
SAFE_FORMAT_ID_RE = re.compile(r"^[A-Za-z0-9_.+\-]{1,48}$")
SAFE_YTDLP_CLIENTS = frozenset({"web_embedded"})
_PINTEREST_HOST_RE = re.compile(
    r"^(?:[a-z0-9-]+\.)*pinterest\.(?:com|[a-z]{2}|[a-z]{2}\.[a-z]{2}|co\.[a-z]{2})$",
    re.I,
)

# 平台元信息（供服务端与提示文案复用）
PLATFORM_LABELS: Dict[str, str] = {
    "youtube": "YouTube",
    "wechat_mp": "微信公众号",
    "wechat_channels": "微信视频号",
    "kuaishou": "快手",
    "weibo": "微博",
    "instagram": "Instagram",
    "facebook": "Facebook",
    "twitter": "Twitter / X",
    "pinterest": "Pinterest",
    "zhihu": "知乎",
    "haokan": "好看视频",
    "tieba": "百度贴吧",
    "xigua": "西瓜视频",
    "other": "其他平台",
}

EXTENDED_PLATFORMS = tuple(PLATFORM_LABELS.keys())
OVERSEAS_PLATFORMS = frozenset({"youtube", "instagram", "facebook", "twitter", "pinterest"})
DOMESTIC_PLATFORMS = frozenset({"wechat_mp", "wechat_channels", "kuaishou", "weibo", "zhihu", "haokan", "tieba", "xigua"})

PLATFORM_REFERERS: Dict[str, str] = {
    "youtube": "https://www.youtube.com/",
    "wechat_mp": "https://mp.weixin.qq.com/",
    "wechat_channels": "https://channels.weixin.qq.com/",
    "kuaishou": "https://www.kuaishou.com/",
    "weibo": "https://weibo.com/",
    "instagram": "https://www.instagram.com/",
    "facebook": "https://www.facebook.com/",
    "twitter": "https://x.com/",
    "pinterest": "https://www.pinterest.com/",
    "zhihu": "https://www.zhihu.com/",
    "haokan": "https://haokan.baidu.com/",
    "tieba": "https://tieba.baidu.com/",
    "xigua": "https://www.ixigua.com/",
}

PLATFORM_HOST_SUFFIXES: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("bilibili", ("bilibili.com", "b23.tv", "acg.tv")),
    ("xiaohongshu", ("xiaohongshu.com", "xhslink.com", "xhslink.cn")),
    ("tiktok", ("tiktok.com", "tiktokv.com", "tiktokv.us")),
    ("douyin", ("douyin.com", "iesdouyin.com")),
    ("wechat_mp", ("mp.weixin.qq.com",)),
    ("wechat_channels", ("channels.weixin.qq.com",)),
    ("youtube", ("youtube.com", "youtu.be", "youtube-nocookie.com")),
    ("kuaishou", ("kuaishou.com", "chenzhongtech.com", "kuaishoupay.com", "kwai.com", "kwaixiaodian.com")),
    ("weibo", ("weibo.com", "weibo.cn", "t.cn")),
    ("instagram", ("instagram.com", "instagr.am", "ig.me")),
    ("facebook", ("facebook.com", "fb.watch", "fb.com")),
    ("twitter", ("twitter.com", "x.com", "fxtwitter.com", "vxtwitter.com", "t.co")),
    ("pinterest", ("pin.it",)),
    ("zhihu", ("zhihu.com",)),
    ("haokan", ("haokan.baidu.com", "sv.baidu.com")),
    ("tieba", ("tieba.baidu.com",)),
    ("xigua", ("ixigua.com",)),
)

# 下载/代理白名单补充后缀（解析产出的动态 CDN 主机仍会由 server._remember_media_hosts 放行）
EXTRA_ALLOWED_HOST_SUFFIXES: Tuple[str, ...] = (
    # YouTube
    "googlevideo.com", "ytimg.com", "ggpht.com", "youtube.com", "youtu.be",
    # 微信生态（公众号 / 视频号）
    "mp.weixin.qq.com", "weixin.qq.com", "channels.weixin.qq.com",
    "qpic.cn", "qlogo.cn", "res.wx.qq.com", "finder.video.qq.com", "music.tc.qq.com",
    # 快手
    "kuaishou.com", "yximgs.com", "kwimgs.com", "kwaicdn.com", "kuaishouzt.com",
    "kspkg.com", "chenzhongtech.com", "kwai.net",
    # 微博
    "weibo.com", "weibo.cn", "sinaimg.cn", "weibocdn.com", "miaopai.com",
    # Instagram / Facebook
    "instagram.com", "cdninstagram.com", "fbcdn.net", "fbsbx.com", "facebook.com",
    # Twitter / X
    "twimg.com", "x.com", "twitter.com",
    # Pinterest
    "pinimg.com", "pinterest.com",
    # 知乎
    "zhihu.com", "zhimg.com", "vzuu.com",
    # 好看视频 / 百度贴吧
    "baidu.com", "bdstatic.com", "baidubce.com", "bdimg.com", "bcebos.com",
    # 西瓜视频
    "ixigua.com", "toutiaovod.com", "byteimg.com", "pstatp.com", "snssdk.com",
)

CDN_HOST_SUFFIXES: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("youtube", ("googlevideo.com", "ytimg.com", "ggpht.com", "youtube.com")),
    ("wechat_channels", ("finder.video.qq.com", "music.tc.qq.com", "channels.weixin.qq.com")),
    ("wechat_mp", ("mpvideo.qpic.cn", "mmbiz.qpic.cn", "res.wx.qq.com", "qpic.cn", "qlogo.cn", "mp.weixin.qq.com")),
    ("kuaishou", ("yximgs.com", "kwimgs.com", "kwaicdn.com", "kuaishou.com", "kuaishouzt.com", "kwai.net")),
    ("weibo", ("sinaimg.cn", "weibocdn.com", "weibo.com", "weibo.cn", "miaopai.com")),
    ("instagram", ("cdninstagram.com", "instagram.com")),
    ("facebook", ("fbcdn.net", "fbsbx.com", "facebook.com")),
    ("twitter", ("twimg.com", "twitter.com", "x.com")),
    ("pinterest", ("pinimg.com", "pinterest.com")),
    ("zhihu", ("zhimg.com", "vzuu.com", "zhihu.com")),
    ("haokan", ("haokan.baidu.com", "bdstatic.com", "baidubce.com", "bcebos.com")),
    ("tieba", ("tieba.baidu.com", "bdimg.com")),
    ("xigua", ("ixigua.com",)),
)

_BV_RE = re.compile(r"\bBV[0-9A-Za-z]{10}\b")
_LOCK = threading.Lock()
_DIRECT_SESSION = requests.Session()
_DIRECT_SESSION.trust_env = False
_PROXY_SESSION = requests.Session()
_PROXY_SESSION.trust_env = False

# 记录「某直链/媒体主机」最近是否经代理成功解析（供 other 平台下载/封面代理复用）
_URL_USES_PROXY: Dict[str, bool] = {}
_URL_PROXY_LIMIT = 400


class MultiParseError(Exception):
    """面向最终用户的可操作中文解析错误。"""


# ---------------------------------------------------------------------------
# 链接提取 / SSRF 校验 / 平台识别
# ---------------------------------------------------------------------------


def _host_matches(host: str, suffix: str) -> bool:
    h = (host or "").strip().lower().rstrip(".")
    s = (suffix or "").strip().lower().rstrip(".")
    return bool(h) and (h == s or h.endswith("." + s))


def _match_host_platform(host: str, path: str = "") -> str:
    h = (host or "").strip().lower().rstrip(".")
    p = (path or "").strip().lower()
    if not h:
        return ""
    if _PINTEREST_HOST_RE.match(h):
        return "pinterest"
    for plat, suffixes in PLATFORM_HOST_SUFFIXES:
        if any(_host_matches(h, s) for s in suffixes):
            return plat
    if _host_matches(h, "weixin.qq.com") and (p == "/sph" or p.startswith("/sph/")):
        return "wechat_channels"
    return ""


def _trim_url(raw: str) -> str:
    return (raw or "").strip().rstrip(".,;:!?)】》”’、。！？；：")


def extract_url(text: str) -> str:
    """从整段分享文案中提取第一个 http(s) URL（支持无协议头的常见域名）。"""
    raw = (text or "").strip()
    if not raw:
        raise MultiParseError("请先粘贴视频或图文链接")
    m = URL_RE.search(raw)
    if m:
        return _trim_url(m.group(0))
    bm = BARE_HOST_RE.search(raw)
    if bm:
        candidate = _trim_url(bm.group(0))
        return candidate if candidate.lower().startswith(("http://", "https://")) else ("https://" + candidate)
    raise MultiParseError("未在输入内容中找到有效的 http/https 链接")


def is_safe_public_url(url: str) -> bool:
    """拦截本机回环 / 内网私网 / 非 http(s) 地址，避免服务端被当作 SSRF 跳板。"""
    try:
        parsed = urlparse((url or "").strip())
    except Exception:
        return False
    if parsed.scheme.lower() not in ("http", "https"):
        return False
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        return False
    if host in ("localhost", "localhost.localdomain") or host.endswith(".local") or host.endswith(".internal"):
        return False
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
            return False
    except ValueError:
        pass
    return True


def assert_public_url(url: str) -> str:
    cleaned = _trim_url(url)
    if not is_safe_public_url(cleaned):
        raise MultiParseError("该链接不是可访问的公网 http/https 地址，已拒绝请求")
    return cleaned


def detect_platform(text: str) -> str:
    """精确按主机名识别平台（避免 x.com 误伤 netflix.com、t.cn 误伤 test.cn）。

    识别不到已知 15 个平台时：
      - 若包含公网 http(s) 链接 → 返回 "other"（走 yt-dlp 通用引擎）；
      - 否则返回空串。
    """
    raw = (text or "").strip()
    if not raw:
        return ""
    # BV 号可能脱离链接单独出现
    if _BV_RE.search(raw):
        return "bilibili"

    for m in URL_RE.finditer(raw):
        parsed = urlparse(_trim_url(m.group(0)))
        hit = _match_host_platform((parsed.hostname or "").lower(), parsed.path or "")
        if hit:
            return hit

    for m in BARE_HOST_RE.finditer(raw):
        token = _trim_url(m.group(0))
        if not token.lower().startswith(("http://", "https://")):
            token = "https://" + token
        parsed = urlparse(token)
        hit = _match_host_platform((parsed.hostname or "").lower(), parsed.path or "")
        if hit:
            return hit

    # 任意其他 http(s) 公网链接 → 通用 yt-dlp 平台
    for m in URL_RE.finditer(raw):
        url = _trim_url(m.group(0))
        if is_safe_public_url(url):
            return "other"

    return ""


def cdn_platform_of_url(url: str) -> str:
    """按媒体/封面直链域名兜底推断所属平台。"""
    host = (urlparse(url or "").hostname or "").lower()
    if not host:
        return ""
    for plat, suffixes in CDN_HOST_SUFFIXES:
        if any(_host_matches(host, s) for s in suffixes):
            return plat
    return ""


def headers_for(platform: str, mobile: bool = False) -> Dict[str, str]:
    plat = (platform or "").strip().lower()
    ref = PLATFORM_REFERERS.get(plat, "")
    hdr = {
        "User-Agent": MOBILE_UA if mobile else UA,
        "Accept": "*/*",
        "Accept-Language": "zh-CN,zh;q=0.9,en-US;q=0.8,en;q=0.7",
    }
    if ref:
        hdr["Referer"] = ref
    return hdr


def remember_host_proxy(url: str, used_proxy: bool) -> None:
    host = (urlparse(url or "").hostname or "").lower()
    if not host:
        return
    with _LOCK:
        if len(_URL_USES_PROXY) >= _URL_PROXY_LIMIT:
            _URL_USES_PROXY.pop(next(iter(_URL_USES_PROXY)))
        _URL_USES_PROXY[host] = bool(used_proxy)


def host_used_proxy(url: str) -> bool:
    host = (urlparse(url or "").hostname or "").lower()
    with _LOCK:
        return bool(_URL_USES_PROXY.get(host, False))


# ---------------------------------------------------------------------------
# 配置（Cookie 与可选代理）—— 与 bili_config.json / tiktok_config.json 同款机制
# ---------------------------------------------------------------------------


def _read_config() -> Dict[str, Any]:
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_config(cookies_text: Optional[str] = None, proxy: Optional[str] = None) -> Dict[str, Any]:
    current = _read_config()
    new_cookies = current.get("cookies", "") if cookies_text is None else str(cookies_text or "").strip()
    new_proxy = current.get("proxy", "") if proxy is None else tiktok_parser._normalize_proxy(str(proxy or ""))
    payload = {
        "_说明": "YouTube 及其他平台配置。cookies 请粘贴 Netscape 格式的 cookies.txt 全文；proxy 留空则自动复用 TikTok 代理设置。",
        "cookies": new_cookies,
        "proxy": new_proxy,
    }
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_PATH)
    return payload


def clear_config() -> None:
    write_config(cookies_text="", proxy="")


def parse_cookies_summary(text: str) -> Dict[str, Any]:
    """解析 Netscape cookies.txt 的摘要（只统计条数和域名，绝不回传明文）。"""
    raw = (text or "").strip()
    if not raw:
        return {"configured": False, "count": 0, "domains": [], "valid_netscape": False}
    count = 0
    domains = set()
    for line in raw.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("#") and not s.startswith("#HttpOnly_"):
            continue
        if s.startswith("#HttpOnly_"):
            s = s[len("#HttpOnly_"):]
        parts = s.split("\t")
        if len(parts) >= 7:
            count += 1
            dom = parts[0].lstrip(".").lower()
            if dom:
                domains.add(dom)
    return {
        "configured": count > 0,
        "count": count,
        "domains": sorted(domains)[:20],
        "valid_netscape": count > 0,
        "has_youtube": any(d == "youtube.com" or d.endswith(".youtube.com") or d.endswith("google.com") for d in domains),
        "has_instagram": any("instagram.com" in d for d in domains),
        "has_twitter": any(d in ("x.com", "twitter.com") or d.endswith(".x.com") or d.endswith(".twitter.com") for d in domains),
        "has_facebook": any("facebook.com" in d for d in domains),
        "has_weibo": any("weibo.com" in d or "weibo.cn" in d for d in domains),
        "has_zhihu": any("zhihu.com" in d for d in domains),
    }


def resolve_proxy(platform: str = "") -> Tuple[str, str]:
    """返回 `(proxy, source)`。

    - 国内平台一律直连（`("", "direct")`）；
    - 海外平台与通用重试：先看 `ytdlp_config.json` 的 `proxy`，
      留空则复用 `tiktok_parser.current_proxy()`（避免重复探测端口）。
    """
    plat = (platform or "").strip().lower()
    if plat in DOMESTIC_PLATFORMS:
        return "", "direct"

    cfg_proxy = tiktok_parser._normalize_proxy(str(_read_config().get("proxy") or ""))
    if cfg_proxy:
        return cfg_proxy, "ytdlp_config"

    try:
        tt_proxy, tt_src = tiktok_parser.current_proxy()
        if tt_proxy:
            return tt_proxy, f"tiktok:{tt_src}"
    except Exception:
        pass
    return "", "none"


def ytdlp_available() -> bool:
    import importlib.util

    return importlib.util.find_spec("yt_dlp") is not None


def ytdlp_version() -> str:
    if not ytdlp_available():
        return ""
    try:
        import yt_dlp

        return str(getattr(yt_dlp.version, "__version__", "") or "")
    except Exception:
        return ""


def detect_js_runtime() -> Dict[str, str]:
    """探测本机可用的 JS 运行时（新版 yt-dlp 解析 YouTube 签名时会调用）。"""
    for name in ("deno", "node", "bun", "qjs"):
        path = shutil.which(name)
        if path:
            return {"name": name, "path": path}
    return {}


def config_status(ffmpeg_available: bool = False) -> Dict[str, Any]:
    cfg = _read_config()
    ck = parse_cookies_summary(str(cfg.get("cookies") or ""))
    cfg_proxy = tiktok_parser._normalize_proxy(str(cfg.get("proxy") or ""))
    eff_proxy, eff_source = resolve_proxy("youtube")
    js_rt = detect_js_runtime()
    return {
        "configured": ck["configured"],
        "cookies": ck,
        "proxy": cfg_proxy,
        "effective_proxy": eff_proxy,
        "effective_proxy_source": eff_source,
        "ytdlp_available": ytdlp_available(),
        "ytdlp_version": ytdlp_version(),
        "ffmpeg_available": bool(ffmpeg_available),
        "js_runtime": js_rt.get("name") or "",
        "config_file": os.path.basename(CONFIG_PATH),
    }


def _cookie_tempfile() -> Optional[str]:
    raw = str(_read_config().get("cookies") or "").strip()
    if not raw or not parse_cookies_summary(raw)["configured"]:
        return None
    fd, path = tempfile.mkstemp(prefix="ytdlp_ck_", suffix=".txt")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(raw + ("\n" if not raw.endswith("\n") else ""))
        return path
    except OSError:
        try:
            os.unlink(path)
        except OSError:
            pass
        return None


def _cookie_header_for_domain(domain_substr: str) -> str:
    """从 Netscape cookies.txt 提取指定域名对应的 Cookie 请求头（用于原生兜底）。"""
    raw = str(_read_config().get("cookies") or "").strip()
    if not raw:
        return ""
    pairs = []
    for line in raw.splitlines():
        s = line.strip()
        if not s or (s.startswith("#") and not s.startswith("#HttpOnly_")):
            continue
        if s.startswith("#HttpOnly_"):
            s = s[len("#HttpOnly_"):]
        parts = s.split("\t")
        if len(parts) >= 7 and domain_substr in parts[0].lower():
            pairs.append(f"{parts[5]}={parts[6]}")
    return "; ".join(pairs)


# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------


def _safe_filename(name: str, fallback: str = "media") -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t#]+', "_", (name or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return cleaned[:70] or fallback


def _extract_balanced_json(html_text: str, marker_pattern: str) -> Optional[Any]:
    """从 HTML 中按括号配对提取 JS 对象字面量并解析为 JSON（比正则 .+? 稳得多）。"""
    m = re.search(marker_pattern, html_text)
    if not m:
        return None
    start = html_text.find("{", m.end() - 1)
    if start < 0:
        return None
    depth = 0
    in_str = False
    quote_char = ""
    escaped = False
    end = -1
    for i in range(start, len(html_text)):
        ch = html_text[i]
        if in_str:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote_char:
                in_str = False
        else:
            if ch in ('"', "'"):
                in_str = True
                quote_char = ch
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    end = i + 1
                    break
    if end <= start:
        return None
    blob = html_text[start:end]
    # 常见 JS 字面量清洗
    blob = re.sub(r":\s*undefined\b", ": null", blob)
    try:
        return json.loads(blob)
    except ValueError:
        return None


def _http_get(
    url: str,
    headers: Optional[Dict[str, str]] = None,
    proxy: str = "",
    timeout: int = 20,
    allow_redirects: bool = True,
    impersonate: bool = True,
):
    proxies = {"http": proxy, "https": proxy} if proxy else {}
    hdrs = dict(headers or {"User-Agent": UA})
    if impersonate and _HAS_CURL_CFFI and _curl_requests is not None:
        try:
            return _curl_requests.get(
                url,
                headers=hdrs,
                proxies=proxies or None,
                timeout=timeout,
                allow_redirects=allow_redirects,
                impersonate="chrome",
            )
        except Exception:
            pass
    session = _PROXY_SESSION if proxy else _DIRECT_SESSION
    return session.get(
        url,
        headers=hdrs,
        proxies=proxies,
        timeout=timeout,
        allow_redirects=allow_redirects,
    )


def _format_quality_label(height: int, fps: int = 0, codec: str = "", ext: str = "", has_audio: bool = True) -> str:
    if height >= 4320:
        res = "8K"
    elif height >= 2160:
        res = "4K"
    elif height >= 1440:
        res = "2K"
    elif height > 0:
        res = f"{height}P"
    else:
        res = "默认画质"
    parts = [res + (f"{fps}" if fps and fps >= 50 else "")]
    c = (codec or "").lower()
    if c.startswith(("avc", "h264")):
        parts.append("H264")
    elif c.startswith(("hev", "hvc", "h265")):
        parts.append("H265")
    elif c.startswith("vp09") or c.startswith("vp9"):
        parts.append("VP9")
    elif c.startswith("av01") or c.startswith("av1"):
        parts.append("AV1")
    elif ext:
        parts.append(ext.upper())
    if not has_audio:
        parts.append("需合流")
    return " · ".join(parts)


def _codec_rank(codec: str) -> int:
    c = (codec or "").lower()
    if c.startswith(("avc", "h264")):
        return 4
    if c.startswith(("hev", "hvc", "h265")):
        return 3
    if c.startswith(("vp9", "vp09")):
        return 2
    if c.startswith(("av01", "av1")):
        return 1
    return 0


def _pick_best_audio(formats: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    audios = [
        f for f in formats
        if (f.get("vcodec") or "none") == "none"
        and (f.get("acodec") or "none") != "none"
        and f.get("format_id")
    ]
    if not audios:
        return None

    def key(f: Dict[str, Any]) -> Tuple[int, float]:
        ext = str(f.get("ext") or "").lower()
        acodec = str(f.get("acodec") or "").lower()
        compat = 2 if (ext in ("m4a", "mp4") or acodec.startswith("mp4a")) else 1
        return (compat, float(f.get("abr") or f.get("tbr") or 0))

    audios.sort(key=key, reverse=True)
    best = audios[0]
    return {
        "format_id": str(best.get("format_id")),
        "ext": str(best.get("ext") or "m4a"),
        "codec": str(best.get("acodec") or ""),
        "bitrate": int((best.get("abr") or best.get("tbr") or 0) * 1000),
        "url": str(best.get("url") or ""),
    }


def _dedupe_ytdlp_qualities(formats: List[Dict[str, Any]], ffmpeg_available: bool) -> List[Dict[str, Any]]:
    """整理 yt-dlp 返回的视频格式：去重、按清晰度/帧率/兼容性降序排列。"""
    candidates: List[Dict[str, Any]] = []
    for f in formats:
        vcodec = str(f.get("vcodec") or "none")
        if vcodec == "none":
            continue
        fmt_id = str(f.get("format_id") or "")
        ext = str(f.get("ext") or "mp4").lower()
        proto = str(f.get("protocol") or "").lower()
        if "storyboard" in fmt_id.lower() or ext in ("mhtml",):
            continue
        url = str(f.get("url") or "")
        if not url:
            continue
        width = int(f.get("width") or 0)
        height = int(f.get("height") or 0)
        fps = int(round(float(f.get("fps") or 0)))
        has_audio = str(f.get("acodec") or "none") != "none"
        bitrate = int((f.get("tbr") or f.get("vbr") or 0) * 1000)
        size = int(f.get("filesize") or f.get("filesize_approx") or 0)
        is_progressive = has_audio and ("m3u8" not in proto and "dash" not in proto)
        lang_pref = int(f.get("language_preference") or 0)
        fmt_note = str(f.get("format_note") or "").strip()
        is_orig = 1 if ("original" in fmt_note.lower() or lang_pref >= 10) else 0
        is_dub = 1 if "dub" in fmt_note.lower() else 0
        candidates.append(
            {
                "format_id": fmt_id,
                "label": _format_quality_label(height, fps, vcodec, ext, has_audio=has_audio),
                "width": width,
                "height": height,
                "fps": fps,
                "codec": vcodec.split(".")[0],
                "ext": ext,
                "bitrate": bitrate,
                "size": size,
                "has_audio": has_audio,
                "needs_mux": not has_audio,
                "is_progressive": is_progressive,
                "url": url,
                "protocol": proto,
                "language": str(f.get("language") or ""),
                "_lang_rank": (is_orig, lang_pref, -is_dub),
            }
        )

    # 同一 (高度, fps桶, 是否含音频, 是否H264) 只保留最优一条，避免下拉框几十项；
    # 多音轨视频（如 web_embedded 返回的 96-0..96-8）优先原声音轨，避免误选外语配音。
    best_by_key: Dict[Tuple[int, int, int, int], Dict[str, Any]] = {}
    for q in candidates:
        short = min(q["width"], q["height"]) if (q["width"] and q["height"]) else q["height"]
        # 用短边归档（横屏 1920x1080 与竖屏 1080x1920 都归 1080P）
        q_bucket = short or q["height"]
        fps_bucket = 60 if q["fps"] >= 50 else 30
        h264 = 1 if q["codec"].lower().startswith(("avc", "h264")) else 0
        key = (q_bucket, fps_bucket, 1 if q["has_audio"] else 0, h264)
        prev = best_by_key.get(key)
        cur_score = (*q["_lang_rank"], q["bitrate"], q["size"])
        prev_score = (*prev["_lang_rank"], prev["bitrate"], prev["size"]) if prev is not None else None
        if prev is None or cur_score > prev_score:
            best_by_key[key] = q

    out = list(best_by_key.values())
    for q in out:
        q.pop("_lang_rank", None)

    def sort_key(q: Dict[str, Any]) -> Tuple[int, int, int, int, int]:
        short = min(q["width"], q["height"]) if (q["width"] and q["height"]) else q["height"]
        # 没有 ffmpeg 时优先排「自带音频的直出流」，避免默认选中无声视频
        audio_first = 1 if (ffmpeg_available or q["has_audio"]) else 0
        # 若 ffmpeg 可用，同分辨率下 mp4/H264 兼容更好；直出优先仅作为次级加分
        h264_pref = _codec_rank(q["codec"])
        return (audio_first, short, 1 if q["fps"] >= 50 else 0, h264_pref, q["bitrate"])

    out.sort(key=sort_key, reverse=True)
    # 若某些网站（如 Twitter/FB）只给了单一「合并」流但没标 height，保留之
    if not out and candidates:
        out = candidates[:6]
    # 更新短边标准标签
    for q in out:
        short = min(q["width"], q["height"]) if (q["width"] and q["height"]) else q["height"]
        q["label"] = _format_quality_label(short, q["fps"], q["codec"], q["ext"], has_audio=q["has_audio"])
    return out[:18]


def _humanize_ytdlp_error(raw_err: str, platform: str) -> str:
    label = PLATFORM_LABELS.get(platform, platform or "该平台")
    msg = (raw_err or "").strip()
    low = msg.lower()
    if "sign in to confirm you" in low and "not a bot" in low:
        return (
            f"{label} 要求登录验证（当前代理出口被风控提示「Sign in to confirm you're not a bot」）。"
            "请在右上角「⚙ 设置 → YouTube / 海外」粘贴你自己的 Cookies（cookies.txt），"
            "或切换代理节点后重试。"
        )
    if "login required" in low or "sign in" in low or "cookies" in low or "authentication" in low or "requested content is not available" in low:
        if "not available in your country" in low or "geo" in low:
            return f"该 {label} 内容受地区限制，请更换对应地区的代理节点后重试。"
        return (
            f"{label} 需要登录后才能访问该内容。"
            "请在右上角「⚙ 设置 → YouTube / 海外」粘贴对应账号导出的 cookies.txt 后重试。"
        )
    if "private video" in low or "private" in low and "account" in low:
        return f"该 {label} 内容为私密作品，无法解析。"
    if "video unavailable" in low or "has been removed" in low or "404" in low or "not found" in low:
        return f"该 {label} 内容不存在、已被删除或仅限特定观众观看。"
    if "proxy" in low or "timed out" in low or "connection" in low or "ssl" in low or "network" in low:
        hint = "请确认代理客户端已开启且节点可用（右上角「⚙ 设置 → TikTok 代理 / YouTube / 海外」）。" if platform in OVERSEAS_PLATFORMS or platform == "other" else "请检查网络连接后重试。"
        return f"连接 {label} 失败：{msg[:180]}。{hint}"
    if "unsupported url" in low:
        return f"通用引擎暂不支持该链接格式，请确认粘贴的是具体的作品/视频页面链接。"
    return f"{label} 解析失败：{msg[:240]}"


# ---------------------------------------------------------------------------
# yt-dlp 解析与下载
# ---------------------------------------------------------------------------


def _is_youtube_auth_or_bot_error(raw_err: str) -> bool:
    """判断错误是否属于 YouTube 登录验证 / bot 风控（可自动切免登录 web_embedded 重试）。"""
    low = (raw_err or "").lower()
    if "private video" in low or "members-only" in low or "has been removed" in low:
        return False
    return any(
        kw in low
        for kw in (
            "not a bot",
            "sign in to confirm",
            "login required",
            "please sign in",
            "cookies",
            "authentication",
            "requested content is not available",
            "failed to extract any player response",
        )
    )


def _build_ytdlp_opts(
    platform: str,
    proxy: str,
    ffmpeg_path: Optional[str],
    cookie_path: Optional[str],
    extra: Optional[Dict[str, Any]] = None,
    player_client: str = "",
) -> Dict[str, Any]:
    opts: Dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 25,
        "retries": 2,
        "http_headers": {"User-Agent": UA},
    }
    ref = PLATFORM_REFERERS.get(platform)
    if ref:
        opts["http_headers"]["Referer"] = ref
    if proxy:
        opts["proxy"] = proxy
    if ffmpeg_path:
        opts["ffmpeg_location"] = ffmpeg_path
    if cookie_path:
        opts["cookiefile"] = cookie_path
    if player_client and player_client in SAFE_YTDLP_CLIENTS:
        opts["extractor_args"] = {"youtube": {"player_client": [player_client]}}
    js_rt = detect_js_runtime()
    if js_rt:
        opts["js_runtimes"] = {js_rt["name"]: {"path": js_rt["path"]}}
    if extra:
        opts.update(extra)
    return opts


def _parse_with_ytdlp(
    url: str,
    platform: str,
    proxy: str,
    ffmpeg_path: Optional[str],
) -> Dict[str, Any]:
    if not ytdlp_available():
        raise MultiParseError("当前环境未安装 yt-dlp，请先执行 pip install yt-dlp")
    import yt_dlp

    cookie_path = _cookie_tempfile()
    used_client = ""
    try:
        opts = _build_ytdlp_opts(
            platform,
            proxy,
            ffmpeg_path,
            cookie_path,
            extra={"skip_download": True},
        )
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
        except Exception as first_exc:
            # YouTube 在无 Cookie 或 Cookie 过期/出口 IP 触发 bot 风控时，
            # 自动切免登录 web_embedded 通道重试（实测可直出最高 1080P60 含音轨 MP4/HLS）。
            if platform == "youtube" and _is_youtube_auth_or_bot_error(str(first_exc)):
                fb_opts = _build_ytdlp_opts(
                    platform,
                    proxy,
                    ffmpeg_path,
                    cookie_path=None,
                    extra={"skip_download": True},
                    player_client="web_embedded",
                )
                with yt_dlp.YoutubeDL(fb_opts) as ydl:
                    info = ydl.extract_info(url, download=False)
                used_client = "web_embedded"
            else:
                raise first_exc
    except Exception as exc:
        raise MultiParseError(_humanize_ytdlp_error(str(exc), platform))
    finally:
        if cookie_path and os.path.exists(cookie_path):
            try:
                os.unlink(cookie_path)
            except OSError:
                pass

    if not isinstance(info, dict):
        raise MultiParseError("未能从该链接提取到媒体信息")

    # 多图/轮播/播放列表取第一个或收集图片条目
    image_items: List[Dict[str, Any]] = []
    if info.get("_type") == "playlist":
        entries = [e for e in (info.get("entries") or []) if isinstance(e, dict)]
        if not entries:
            raise MultiParseError("该列表为空或需要登录查看")
        info = entries[0]

    formats = info.get("formats") or []
    qualities = _dedupe_ytdlp_qualities(formats, ffmpeg_available=bool(ffmpeg_path))
    best_audio = _pick_best_audio(formats)

    # 若 yt-dlp 只返回了单条直链（无 formats 列表）
    if not qualities and info.get("url"):
        direct_url = str(info.get("url"))
        ext = str(info.get("ext") or "mp4").lower()
        if ext in ("jpg", "jpeg", "png", "webp"):
            image_items.append({"index": 1, "url": direct_url, "ext": ext})
        else:
            has_audio = str(info.get("acodec") or "mp4a") != "none"
            qualities = [
                {
                    "format_id": str(info.get("format_id") or "best"),
                    "label": _format_quality_label(int(info.get("height") or 0), int(info.get("fps") or 0), str(info.get("vcodec") or ""), ext, has_audio=has_audio),
                    "width": int(info.get("width") or 0),
                    "height": int(info.get("height") or 0),
                    "fps": int(info.get("fps") or 0),
                    "codec": str(info.get("vcodec") or "").split(".")[0],
                    "ext": ext,
                    "bitrate": int((info.get("tbr") or 0) * 1000),
                    "size": int(info.get("filesize") or info.get("filesize_approx") or 0),
                    "has_audio": has_audio,
                    "needs_mux": not has_audio,
                    "is_progressive": has_audio,
                    "url": direct_url,
                    "protocol": str(info.get("protocol") or ""),
                }
            ]

    if not qualities and not image_items:
        raise MultiParseError("未获取到可下载的视频或图片流")

    # 登记直链主机是否走代理（供封面/预览代理使用）
    used_proxy = bool(proxy)
    remember_host_proxy(url, used_proxy)
    cover = str(info.get("thumbnail") or "")
    if cover:
        remember_host_proxy(cover, used_proxy)
    for q in qualities:
        if q.get("url"):
            remember_host_proxy(q["url"], used_proxy)
    for it in image_items:
        remember_host_proxy(it["url"], used_proxy)

    title = str(info.get("title") or info.get("description") or f"{PLATFORM_LABELS.get(platform, platform)} {info.get('id') or ''}").strip()
    uploader = str(info.get("uploader") or info.get("channel") or info.get("creator") or "").strip()
    uploader_url = str(info.get("uploader_url") or info.get("channel_url") or "").strip()
    uploader_id = str(info.get("uploader_id") or info.get("channel_id") or "").strip()
    vid_id = str(info.get("id") or "")
    filename = _safe_filename(f"{uploader}-{title[:32]}" if uploader else title[:48], fallback=f"{platform}_{vid_id or 'video'}")
    # 找一条适合 <video> 直接预览的渐进式直链
    preview_url = ""
    for q in qualities:
        if q.get("is_progressive") and q.get("url"):
            preview_url = q["url"]
            break

    upload_ts = 0
    if info.get("timestamp"):
        try:
            upload_ts = int(info["timestamp"])
        except (TypeError, ValueError):
            upload_ts = 0

    extractor_name = str(info.get("extractor_key") or info.get("extractor") or "").strip()
    hint_parts = []
    if used_client == "web_embedded":
        hint_parts.append("已自动启用 yt-dlp 免登录通道（web_embedded），无需登录即可下载最高 1080P MP4（含音频）或提取 MP3；如需 2K/4K 可在设置中补充最新 cookies.txt")
    elif qualities and qualities[0].get("needs_mux"):
        if ffmpeg_path:
            hint_parts.append("最高画质为音视频分离流（DASH），点击下载将由服务端 ffmpeg 自动无损合流成 MP4")
        else:
            hint_parts.append("未找到 ffmpeg：已优先排列自带音频的画质，高画质合并需要安装 ffmpeg")
    if platform in OVERSEAS_PLATFORMS or (platform == "other" and used_proxy):
        hint_parts.append(f"出口：{proxy}" if used_proxy else "出口：直连")

    return {
        "platform": platform,
        "platform_label": PLATFORM_LABELS.get(platform, extractor_name or "其他平台"),
        "engine": "ytdlp",
        "ytdlp_client": used_client,
        "type": "images" if (image_items and not qualities) else "video",
        "id": vid_id,
        "url": url,
        "source_url": url,
        "extractor": extractor_name,
        "title": title,
        "author": {
            "nickname": uploader,
            "name": uploader,
            "unique_id": uploader_id,
            "url": uploader_url,
        },
        "author_url": uploader_url,
        "cover": cover,
        "duration": int(info.get("duration") or 0),
        "create_time": upload_ts,
        "stats": {
            "play": int(info.get("view_count") or 0),
            "digg": int(info.get("like_count") or 0),
            "comment": int(info.get("comment_count") or 0),
        },
        "qualities": qualities,
        "best_audio": best_audio,
        "preview_url": preview_url,
        "images": [it["url"] for it in image_items],
        "image_items": image_items,
        "filename": filename,
        "ffmpeg": {"available": bool(ffmpeg_path), "path": ffmpeg_path or ""},
        "proxy": {"value": proxy, "configured": bool(proxy)},
        "hint": " · ".join(hint_parts),
    }


def download_with_ytdlp(
    page_url: str,
    platform: str = "other",
    format_id: str = "",
    audio_id: str = "",
    has_audio: bool = False,
    audio_only: bool = False,
    ffmpeg_path: Optional[str] = None,
    timeout: int = 1800,
    player_client: str = "",
) -> Tuple[str, str, str]:
    """用 yt-dlp 下载并（必要时）用 ffmpeg 合流为 MP4 或提取 MP3。

    返回 `(workdir, file_path, media_type)`，调用方负责在响应结束后清理 `workdir`。
    """
    safe_url = assert_public_url(page_url)
    if not ytdlp_available():
        raise MultiParseError("当前环境未安装 yt-dlp")
    import yt_dlp

    plat = (platform or "").strip().lower() or detect_platform(safe_url) or "other"
    req_client = (player_client or "").strip().lower()
    if req_client and req_client not in SAFE_YTDLP_CLIENTS:
        raise MultiParseError("不支持的 yt-dlp 客户端通道")

    proxy, _src = resolve_proxy(plat)
    if plat == "other" and not proxy and host_used_proxy(safe_url):
        proxy, _src = resolve_proxy("youtube")

    if format_id and not SAFE_FORMAT_ID_RE.match(format_id):
        raise MultiParseError("非法的格式编号")
    if audio_id and not SAFE_FORMAT_ID_RE.match(audio_id):
        raise MultiParseError("非法的音频流编号")

    workdir = tempfile.mkdtemp(prefix="ytdlp_")
    cookie_path = _cookie_tempfile()
    try:
        extra: Dict[str, Any] = {
            "outtmpl": os.path.join(workdir, "media.%(ext)s"),
            "socket_timeout": max(30, min(timeout, 600)),
        }
        if audio_only:
            if not ffmpeg_path:
                raise MultiParseError("提取 MP3 音频需要 ffmpeg，当前未找到 ffmpeg")
            extra["format"] = "bestaudio/best"
            extra["postprocessors"] = [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "0",
                }
            ]
        else:
            if format_id:
                if has_audio or not ffmpeg_path:
                    extra["format"] = format_id
                elif audio_id:
                    extra["format"] = f"{format_id}+{audio_id}/{format_id}+bestaudio/best"
                else:
                    extra["format"] = f"{format_id}+bestaudio/best"
            else:
                extra["format"] = "bestvideo*+bestaudio/best" if ffmpeg_path else "best"
            if ffmpeg_path:
                extra["merge_output_format"] = "mp4"

        def _exec(use_proxy: str, use_client: str = "", use_ck: bool = True, override_extra: Optional[Dict[str, Any]] = None) -> None:
            ck = cookie_path if (use_ck and not use_client) else None
            opts = _build_ytdlp_opts(
                plat,
                use_proxy,
                ffmpeg_path,
                ck,
                extra=override_extra if override_extra is not None else extra,
                player_client=use_client,
            )
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([safe_url])

        try:
            _exec(proxy, use_client=req_client, use_ck=(not req_client))
        except Exception as first_exc:
            if plat == "youtube" and not req_client and _is_youtube_auth_or_bot_error(str(first_exc)):
                fb_extra = dict(extra)
                if not audio_only:
                    fb_extra["format"] = "best[ext=mp4]/bestvideo*+bestaudio/best"
                _exec(proxy, use_client="web_embedded", use_ck=False, override_extra=fb_extra)
            elif plat == "other" and not proxy:
                alt_proxy, _ = resolve_proxy("youtube")
                if alt_proxy:
                    _exec(alt_proxy, use_client=req_client, use_ck=(not req_client))
                else:
                    raise first_exc
            else:
                raise first_exc

        files = [
            f for f in os.listdir(workdir)
            if not f.endswith((".part", ".ytdl", ".temp")) and os.path.isfile(os.path.join(workdir, f))
        ]
        if not files:
            raise MultiParseError("下载完成但未生成输出文件")
        files.sort(key=lambda fn: os.path.getsize(os.path.join(workdir, fn)), reverse=True)
        out_path = os.path.join(workdir, files[0])
        if os.path.getsize(out_path) == 0:
            raise MultiParseError("下载文件为空（0 字节）")
        ext = os.path.splitext(out_path)[1].lower()
        mime_map = {
            ".mp4": "video/mp4",
            ".mkv": "video/x-matroska",
            ".webm": "video/webm",
            ".mov": "video/quicktime",
            ".mp3": "audio/mpeg",
            ".m4a": "audio/mp4",
            ".opus": "audio/ogg",
        }
        return workdir, out_path, mime_map.get(ext, "application/octet-stream")
    except MultiParseError:
        shutil.rmtree(workdir, ignore_errors=True)
        raise
    except Exception as exc:
        shutil.rmtree(workdir, ignore_errors=True)
        raise MultiParseError(_humanize_ytdlp_error(str(exc), plat))
    finally:
        if cookie_path and os.path.exists(cookie_path):
            try:
                os.unlink(cookie_path)
            except OSError:
                pass


# ---------------------------------------------------------------------------
# 国内平台原生解析（快手 / 好看视频 / 百度贴吧 / 微博 / 知乎 / 西瓜视频）
# ---------------------------------------------------------------------------


def _walk_find(node: Any, predicate, limit: int = 10, depth: int = 0) -> List[Any]:
    out: List[Any] = []
    if depth > 18 or len(out) >= limit:
        return out
    if isinstance(node, dict):
        if predicate(node):
            out.append(node)
            if len(out) >= limit:
                return out
        for v in node.values():
            out.extend(_walk_find(v, predicate, limit - len(out), depth + 1))
            if len(out) >= limit:
                break
    elif isinstance(node, list):
        for v in node:
            out.extend(_walk_find(v, predicate, limit - len(out), depth + 1))
            if len(out) >= limit:
                break
    return out


def _native_result(
    platform: str,
    title: str,
    vid_id: str,
    url: str,
    author_name: str = "",
    author_url: str = "",
    author_avatar: str = "",
    cover: str = "",
    duration: int = 0,
    qualities: Optional[List[Dict[str, Any]]] = None,
    images: Optional[List[Dict[str, Any]]] = None,
    stats: Optional[Dict[str, int]] = None,
    hint: str = "",
) -> Dict[str, Any]:
    qs = qualities or []
    imgs = images or []
    filename = _safe_filename(f"{author_name}-{title[:32]}" if author_name else title[:48], fallback=f"{platform}_{vid_id or 'media'}")
    media_type = "video" if qs else "images"
    return {
        "platform": platform,
        "platform_label": PLATFORM_LABELS.get(platform, platform),
        "engine": "native",
        "type": media_type,
        "id": vid_id,
        "url": url,
        "source_url": url,
        "title": title or f"{PLATFORM_LABELS.get(platform, platform)} {vid_id}",
        "author": {
            "nickname": author_name,
            "name": author_name,
            "url": author_url,
        },
        "author_url": author_url,
        "author_avatar": author_avatar,
        "cover": cover or (imgs[0]["url"] if imgs else ""),
        "duration": int(duration or 0),
        "stats": stats or {},
        "qualities": qs,
        "preview_url": qs[0]["url"] if qs else "",
        "images": [it["url"] for it in imgs],
        "image_items": imgs,
        "filename": filename,
        "hint": hint,
    }


def _meta_content(page_html: str, *names: str) -> str:
    for name in names:
        pat = rf'<meta[^>]+(?:property|name)=["\']{re.escape(name)}["\'][^>]+content=["\']([^"\']+)["\']'
        m = re.search(pat, page_html, re.I)
        if not m:
            pat2 = rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\']{re.escape(name)}["\']'
            m = re.search(pat2, page_html, re.I)
        if m:
            return html_lib.unescape(m.group(1).strip())
    return ""


def parse_kuaishou_native(url: str) -> Dict[str, Any]:
    """快手无水印解析：跟随短链跳转 → 提取 INIT_STATE / __APOLLO_STATE__。"""
    resp = _http_get(url, headers=headers_for("kuaishou", mobile=True), timeout=20)
    final_url = str(resp.url or url)
    page_html = resp.text or ""

    state = (
        _extract_balanced_json(page_html, r"window\.INIT_STATE\s*=\s*\{")
        or _extract_balanced_json(page_html, r"window\.__APOLLO_STATE__\s*=\s*\{")
        or _extract_balanced_json(page_html, r"window\.__INITIAL_STATE__\s*=\s*\{")
    )
    if not state:
        # 再试一次桌面 UA
        resp2 = _http_get(final_url, headers=headers_for("kuaishou", mobile=False), timeout=20)
        page_html = resp2.text or page_html
        final_url = str(resp2.url or final_url)
        state = (
            _extract_balanced_json(page_html, r"window\.__APOLLO_STATE__\s*=\s*\{")
            or _extract_balanced_json(page_html, r"window\.INIT_STATE\s*=\s*\{")
            or _extract_balanced_json(page_html, r"window\.__INITIAL_STATE__\s*=\s*\{")
        )

    qualities: List[Dict[str, Any]] = []
    images: List[Dict[str, Any]] = []
    title = _meta_content(page_html, "og:title", "twitter:title")
    cover = _meta_content(page_html, "og:image", "twitter:image")
    author_name, author_avatar, author_url = "", "", ""
    duration = 0
    stats: Dict[str, int] = {}
    vid_id = ""
    id_m = re.search(r"/(?:short-video|photo|fw/photo)/([A-Za-z0-9_-]+)", final_url)
    if id_m:
        vid_id = id_m.group(1)

    if state:
        # 1) 定位含 photoUrl / mainMvUrls / adaptationSet / manifest 的核心对象
        video_nodes = _walk_find(
            state,
            lambda d: isinstance(d, dict) and any(k in d for k in ("photoUrl", "mainMvUrls", "videoResource", "manifest")),
            limit=6,
        )
        for node in video_nodes:
            if not title and node.get("caption"):
                title = str(node.get("caption")).strip()
            if not author_name:
                author_name = str(node.get("userName") or (node.get("author") or {}).get("name") or "").strip()
            if not author_avatar:
                author_avatar = str(node.get("headUrl") or (node.get("author") or {}).get("headerUrl") or "").strip()
            if not duration and node.get("duration"):
                try:
                    dur_val = int(node.get("duration"))
                    duration = dur_val // 1000 if dur_val > 1000 else dur_val
                except (TypeError, ValueError):
                    pass
            if not cover:
                c_urls = node.get("coverUrls") or []
                if c_urls and isinstance(c_urls[0], dict):
                    cover = str(c_urls[0].get("url") or "")
                elif node.get("coverUrl"):
                    cover = str(node.get("coverUrl"))
            if not stats:
                stats = {
                    "play": int(node.get("viewCount") or 0) if str(node.get("viewCount") or "").isdigit() else 0,
                    "digg": int(node.get("likeCount") or 0) if str(node.get("likeCount") or "").isdigit() else 0,
                    "comment": int(node.get("commentCount") or 0) if str(node.get("commentCount") or "").isdigit() else 0,
                }
            # manifest.adaptationSet -> 多档 mp4
            manifest = node.get("manifest") or {}
            if isinstance(manifest, dict):
                for aset in manifest.get("adaptationSet") or []:
                    for rep in (aset or {}).get("representation") or []:
                        rep_url = str(rep.get("url") or "")
                        if not rep_url.startswith("http"):
                            continue
                        h = int(rep.get("height") or 0)
                        w = int(rep.get("width") or 0)
                        qualities.append(
                            {
                                "label": _format_quality_label(min(w, h) if (w and h) else h, int(rep.get("frameRate") or 0), str(rep.get("codecs") or ""), "mp4", True),
                                "width": w,
                                "height": h,
                                "fps": int(rep.get("frameRate") or 0),
                                "bitrate": int(rep.get("avgBitrate") or rep.get("maxBitrate") or 0),
                                "has_audio": True,
                                "needs_mux": False,
                                "is_progressive": True,
                                "url": rep_url,
                                "ext": "mp4",
                            }
                        )
            # mainMvUrls
            for mv in node.get("mainMvUrls") or []:
                u = mv.get("url") if isinstance(mv, dict) else (mv if isinstance(mv, str) else "")
                if u and u.startswith("http"):
                    qualities.append({"label": "原画 · MP4", "has_audio": True, "needs_mux": False, "is_progressive": True, "url": u, "ext": "mp4", "height": 1080})
            # photoUrl
            pu = str(node.get("photoUrl") or "")
            if pu.startswith("http"):
                qualities.append({"label": "默认高清 · MP4", "has_audio": True, "needs_mux": False, "is_progressive": True, "url": pu, "ext": "mp4", "height": 720})

        # 2) 快手图集（atlas）
        atlas_nodes = _walk_find(
            state,
            lambda d: isinstance(d, dict) and "atlas" in d and isinstance(d["atlas"], dict) and d["atlas"].get("list"),
            limit=2,
        )
        for anode in atlas_nodes:
            atlas = anode["atlas"]
            cdns = atlas.get("cdn") or []
            cdn_host = cdns[0] if cdns else "tx2.a.yximgs.com"
            if not cdn_host.startswith("http"):
                cdn_host = "https://" + cdn_host.lstrip("/")
            for idx, path_item in enumerate(atlas.get("list") or [], start=1):
                img_url = path_item if str(path_item).startswith("http") else (cdn_host.rstrip("/") + "/" + str(path_item).lstrip("/"))
                images.append({"index": idx, "url": img_url, "ext": "jpg"})

    # 3) OG 视频兜底
    if not qualities and not images:
        og_vid = _meta_content(page_html, "og:video", "og:video:url", "og:video:secure_url")
        if og_vid.startswith("http"):
            qualities.append({"label": "默认 · MP4", "has_audio": True, "needs_mux": False, "is_progressive": True, "url": og_vid, "ext": "mp4"})

    # 去重
    seen_q = set()
    dedup_q = []
    for q in sorted(qualities, key=lambda x: (x.get("height") or 0, x.get("bitrate") or 0), reverse=True):
        if q["url"] not in seen_q:
            seen_q.add(q["url"])
            dedup_q.append(q)

    if not dedup_q and not images:
        raise MultiParseError("未能从快手页面提取到无水印视频或图集（可能触发了滑块验证，或作品已私密/删除）")

    return _native_result(
        platform="kuaishou",
        title=title or f"快手 {vid_id}",
        vid_id=vid_id,
        url=final_url,
        author_name=author_name,
        author_url=author_url,
        author_avatar=author_avatar,
        cover=cover,
        duration=duration,
        qualities=dedup_q,
        images=images,
        stats=stats,
        hint="快手原生解析（直连）" + (f" · 共 {len(images)} 张原图" if images and not dedup_q else ""),
    )


def parse_haokan_native(url: str) -> Dict[str, Any]:
    """百度好看视频原生解析：提取 window.__PRELOADED_STATE__ / window.jsonData。"""
    resp = _http_get(url, headers=headers_for("haokan", mobile=False), timeout=20)
    final_url = str(resp.url or url)
    page_html = resp.text or ""
    vid_m = re.search(r"[?&]vid=(\d+)", final_url)
    vid_id = vid_m.group(1) if vid_m else ""

    state = (
        _extract_balanced_json(page_html, r"window\.__PRELOADED_STATE__\s*=\s*\{")
        or _extract_balanced_json(page_html, r"window\.jsonData\s*=\s*\{")
    )
    meta: Dict[str, Any] = {}
    if isinstance(state, dict):
        meta = (
            state.get("curVideoMeta")
            or (state.get("jsonData") or {}).get("data", {}).get("videoInfo")
            or {}
        )
        if not meta:
            found = _walk_find(state, lambda d: isinstance(d, dict) and ("clarityUrl" in d or ("playurl" in d and "title" in d)), limit=1)
            if found:
                meta = found[0]

    qualities: List[Dict[str, Any]] = []
    label_height = {"1080p": 1080, "sc": 720, "hd": 540, "sd": 360}
    for item in meta.get("clarityUrl") or []:
        u = str(item.get("url") or "")
        if not u.startswith("http"):
            continue
        key = str(item.get("key") or "").lower()
        lbl = str(item.get("title") or key.upper() or "默认")
        h = label_height.get(key, 1080 if "1080" in lbl else 720 if "超清" in lbl or "720" in lbl else 480)
        qualities.append(
            {
                "label": f"{lbl} · MP4",
                "height": h,
                "has_audio": True,
                "needs_mux": False,
                "is_progressive": True,
                "url": u,
                "ext": "mp4",
            }
        )
    if not qualities and str(meta.get("playurl") or "").startswith("http"):
        qualities.append({"label": "默认 · MP4", "height": 720, "has_audio": True, "needs_mux": False, "is_progressive": True, "url": str(meta["playurl"]), "ext": "mp4"})
    if not qualities:
        og_vid = _meta_content(page_html, "og:video", "og:video:url")
        if og_vid.startswith("http"):
            qualities.append({"label": "默认 · MP4", "has_audio": True, "needs_mux": False, "is_progressive": True, "url": og_vid, "ext": "mp4"})

    qualities.sort(key=lambda x: x.get("height") or 0, reverse=True)
    if not qualities:
        raise MultiParseError("未能从好看视频页面提取到视频地址（可能视频已失效或需要验证码）")

    title = str(meta.get("title") or _meta_content(page_html, "og:title") or f"好看视频 {vid_id}").strip()
    author_name = str(meta.get("author") or meta.get("mth_name") or "").strip()
    author_avatar = str(meta.get("author_avatar") or "").strip()
    cover = str(meta.get("poster") or meta.get("cover_url") or _meta_content(page_html, "og:image") or "").strip()
    duration = int(meta.get("duration_raw") or 0) if str(meta.get("duration_raw") or "").isdigit() else 0
    return _native_result(
        platform="haokan",
        title=title,
        vid_id=vid_id or str(meta.get("id") or ""),
        url=final_url,
        author_name=author_name,
        author_avatar=author_avatar,
        cover=cover,
        duration=duration,
        qualities=qualities,
        stats={"play": int(meta.get("fmplaycnt_raw") or 0) if str(meta.get("fmplaycnt_raw") or "").isdigit() else 0},
        hint="好看视频原生解析（直连）",
    )


def _upgrade_tieba_image(url: str) -> str:
    """将贴吧缩略图/水印签名图尽量还原成 forum/pic/item 原图。"""
    m = re.search(r"/([0-9a-f]{20,}\.(?:jpg|jpeg|png|gif|webp))", url, re.I)
    if m and ("tiebapic.baidu.com" in url or "imgsa.baidu.com" in url or "imgsrc.baidu.com" in url):
        return f"https://imgsrc.baidu.com/forum/pic/item/{m.group(1)}"
    return url


def parse_tieba_native(url: str) -> Dict[str, Any]:
    """百度贴吧原生解析：提取帖子内的视频 MP4 与高清原图/表情包。"""
    resp = _http_get(url, headers=headers_for("tieba", mobile=False), timeout=20)
    final_url = str(resp.url or url)
    page_html = resp.text or ""
    if resp.status_code == 403 or "安全验证" in page_html or "biometric" in page_html:
        # 再尝试移动端 UA
        resp2 = _http_get(final_url, headers=headers_for("tieba", mobile=True), timeout=20)
        page_html = resp2.text or page_html
        if resp2.status_code == 403 or "安全验证" in page_html:
            raise MultiParseError("百度贴吧当前返回了 403/安全验证，请稍后重试或检查该帖子是否需登录浏览")

    tid_m = re.search(r"/p/(\d+)", final_url)
    tid = tid_m.group(1) if tid_m else ""
    title_m = re.search(r"<title[^>]*>([^<]+)</title>", page_html, re.I)
    title = html_lib.unescape(title_m.group(1)).replace("_百度贴吧", "").strip() if title_m else f"贴吧帖子 {tid}"

    qualities: List[Dict[str, Any]] = []
    seen_v = set()
    for vm in re.finditer(r'(?:data-video|video_url|mp4)["\']?\s*[:=]\s*["\'](https?://[^"\']+\.mp4[^"\']*)["\']', page_html, re.I):
        vu = html_lib.unescape(vm.group(1).replace("\\/", "/"))
        if vu not in seen_v:
            seen_v.add(vu)
            qualities.append({"label": f"视频 {len(qualities)+1} · MP4", "has_audio": True, "needs_mux": False, "is_progressive": True, "url": vu, "ext": "mp4"})

    images: List[Dict[str, Any]] = []
    seen_i = set()
    img_pat = re.compile(r'https?://(?:tiebapic|imgsa|imgsrc)\.baidu\.com/forum/[^"\'\s<>]+?(?:\.jpg|\.jpeg|\.png|\.gif|\.webp)(?:\?[^"\'\s<>]*)?', re.I)
    for im in img_pat.finditer(page_html):
        raw_i = html_lib.unescape(im.group(0))
        low = raw_i.lower()
        if any(skip in low for skip in ("himg", "avatar", "emotion", "face", "icon", "abpic/item")):
            continue
        clean_i = _upgrade_tieba_image(raw_i)
        if clean_i not in seen_i:
            seen_i.add(clean_i)
            ext = os.path.splitext(urlparse(clean_i).path)[1].lower().lstrip(".") or "jpg"
            images.append({"index": len(images) + 1, "url": clean_i, "ext": ext})
            if len(images) >= 120:
                break

    if not qualities and not images:
        raise MultiParseError("未能从该贴吧帖子提取到视频或图片（可能为纯文字帖、已删帖或触发验证）")

    return _native_result(
        platform="tieba",
        title=title,
        vid_id=tid,
        url=final_url,
        qualities=qualities,
        images=images,
        hint=f"百度贴吧原生解析 · 提取到 {len(qualities)} 段视频 / {len(images)} 张原图",
    )


def parse_weibo_native(url: str) -> Dict[str, Any]:
    """微博原生兜底（支持视频、图集原图及实况照片）。"""
    resp = _http_get(url, headers=headers_for("weibo", mobile=True), timeout=20)
    final_url = str(resp.url or url)
    mid_m = re.search(r"/(?:detail|status|statuses)/([A-Za-z0-9]+)", final_url)
    if not mid_m:
        mid_m = re.search(r"weibo\.com/\d+/([A-Za-z0-9]+)", final_url)
    mid = mid_m.group(1) if mid_m else ""
    if not mid:
        raise MultiParseError("未能识别微博帖子 ID，请粘贴具体微博或视频链接")

    hdr = headers_for("weibo", mobile=True)
    hdr["Referer"] = f"https://m.weibo.cn/detail/{mid}"
    ck = _cookie_header_for_domain("weibo.")
    if ck:
        hdr["Cookie"] = ck
    api_resp = _http_get(f"https://m.weibo.cn/statuses/show?id={mid}", headers=hdr, timeout=20)
    try:
        payload = api_resp.json()
    except ValueError:
        raise MultiParseError("微博接口未返回有效数据（可能需要配置微博 Cookie）")
    data = payload.get("data") or {}
    if not isinstance(data, dict) or not data.get("id"):
        raise MultiParseError("未能读取微博内容（可能为私密/已删除或需要登录 Cookie）")

    raw_text = re.sub(r"<[^>]+>", "", str(data.get("text") or "")).strip()
    user = data.get("user") or {}
    author_name = str(user.get("screen_name") or "").strip()
    author_url = f"https://weibo.com/u/{user['id']}" if user.get("id") else ""
    author_avatar = str(user.get("avatar_hd") or user.get("profile_image_url") or "")

    qualities: List[Dict[str, Any]] = []
    page_info = data.get("page_info") or {}
    urls_map = page_info.get("urls") or {}
    media_info = page_info.get("media_info") or {}
    for label, key, h in (
        ("高清 1080P · MP4", "mp4_1080p_mp4", 1080),
        ("高清 720P · MP4", "mp4_720p_mp4", 720),
        ("高清 · MP4", "mp4_hd_mp4", 720),
        ("高清流 · MP4", "stream_url_hd", 720),
        ("标清 · MP4", "mp4_ld_mp4", 480),
        ("流畅 · MP4", "stream_url", 360),
    ):
        u = str(urls_map.get(key) or media_info.get(key) or "")
        if u.startswith("http"):
            qualities.append({"label": label, "height": h, "has_audio": True, "needs_mux": False, "is_progressive": True, "url": u, "ext": "mp4"})

    images: List[Dict[str, Any]] = []
    for idx, pic in enumerate(data.get("pics") or [], start=1):
        large = (pic.get("large") or {}).get("url") or pic.get("url") or ""
        if not large:
            continue
        item: Dict[str, Any] = {"index": idx, "url": large, "ext": "jpg"}
        live_url = str(pic.get("videoSrc") or "")
        if live_url.startswith("http"):
            item["live"] = {"url": live_url}
        images.append(item)

    cover = str((page_info.get("page_pic") or {}).get("url") or (images[0]["url"] if images else ""))
    if not qualities and not images:
        raise MultiParseError("该微博不包含可下载的视频或图片")
    return _native_result(
        platform="weibo",
        title=raw_text[:80] or f"微博 {mid}",
        vid_id=str(data.get("id") or mid),
        url=final_url,
        author_name=author_name,
        author_url=author_url,
        author_avatar=author_avatar,
        cover=cover,
        qualities=qualities,
        images=images,
        stats={
            "digg": int(data.get("attitudes_count") or 0),
            "comment": int(data.get("comments_count") or 0),
        },
        hint="微博原生解析（直连）" + (" · 含实况照片" if any(it.get("live") for it in images) else ""),
    )


def parse_zhihu_native(url: str) -> Dict[str, Any]:
    """知乎原生兜底：解析回答/专栏里的视频与高清原图。"""
    hdr = headers_for("zhihu", mobile=False)
    ck = _cookie_header_for_domain("zhihu.com")
    if ck:
        hdr["Cookie"] = ck
    resp = _http_get(url, headers=hdr, timeout=20)
    page_html = resp.text or ""
    final_url = str(resp.url or url)

    title = _meta_content(page_html, "og:title") or "知乎内容"
    qualities: List[Dict[str, Any]] = []
    # 从页面中检索 zhihu video id（调用官方公开 lens 接口）
    vids = list(dict.fromkeys(re.findall(r"(?:zvideo|video\.zhihu\.com/video|lens\.zhihu\.com/api/v4/videos)/(\d{10,24})", page_html)))
    for vid in vids[:3]:
        try:
            vr = _http_get(f"https://lens.zhihu.com/api/v4/videos/{vid}", headers=hdr, timeout=12)
            vdata = vr.json()
            pl = vdata.get("playlist") or {}
            for key, lbl, h in (("HD", "超清 HD · MP4", 1080), ("SD", "高清 SD · MP4", 720), ("LD", "标清 LD · MP4", 480)):
                info = pl.get(key) or {}
                pu = str(info.get("play_url") or "")
                if pu.startswith("http"):
                    qualities.append({"label": lbl, "height": int(info.get("height") or h), "width": int(info.get("width") or 0), "has_audio": True, "needs_mux": False, "is_progressive": True, "url": pu, "ext": "mp4"})
        except Exception:
            continue

    images: List[Dict[str, Any]] = []
    seen_i = set()
    for im in re.finditer(r'https?://pic[\w-]*\.zhimg\.com/[^"\'\s<>]+?(?:_r|_hd|_720w)?\.(?:jpg|jpeg|png|webp)', page_html, re.I):
        img_u = im.group(0)
        if any(skip in img_u.lower() for skip in ("_im", "_is", "_xl", "_xs", "_m.", "_l.", "avatar")):
            continue
        if img_u not in seen_i:
            seen_i.add(img_u)
            images.append({"index": len(images) + 1, "url": img_u, "ext": "jpg"})
            if len(images) >= 80:
                break

    if not qualities and not images:
        raise MultiParseError("未能从知乎页面提取到视频或图片（可能需要配置知乎 Cookie 或链接受登录限制）")
    return _native_result(
        platform="zhihu",
        title=title,
        vid_id=vids[0] if vids else "",
        url=final_url,
        cover=_meta_content(page_html, "og:image"),
        qualities=qualities,
        images=images,
        hint=f"知乎原生解析 · 提取到 {len(qualities)} 档视频 / {len(images)} 张图片",
    )


def parse_xigua_native(url: str) -> Dict[str, Any]:
    """西瓜视频原生兜底：解析 _SSR_HYDRATED_DATA 中的 video_list。"""
    resp = _http_get(url, headers=headers_for("xigua", mobile=False), timeout=20)
    final_url = str(resp.url or url)
    page_html = resp.text or ""
    state = (
        _extract_balanced_json(page_html, r"window\._SSR_HYDRATED_DATA\s*=\s*\{")
        or _extract_balanced_json(page_html, r"window\.__INITIAL_STATE__\s*=\s*\{")
    )
    qualities: List[Dict[str, Any]] = []
    title = _meta_content(page_html, "og:title")
    cover = _meta_content(page_html, "og:image")
    if isinstance(state, dict):
        nodes = _walk_find(state, lambda d: isinstance(d, dict) and "video_list" in d and isinstance(d["video_list"], dict), limit=2)
        for node in nodes:
            for item in node["video_list"].values():
                if not isinstance(item, dict):
                    continue
                main_u = str(item.get("main_url") or "")
                if main_u and not main_u.startswith("http"):
                    try:
                        main_u = base64.b64decode(main_u).decode("utf-8", "ignore")
                    except Exception:
                        main_u = ""
                if main_u.startswith("http"):
                    h = int(item.get("vheight") or 0)
                    qualities.append(
                        {
                            "label": _format_quality_label(h, 0, str(item.get("codec_type") or ""), "mp4", True),
                            "height": h,
                            "width": int(item.get("vwidth") or 0),
                            "bitrate": int(item.get("bitrate") or 0),
                            "has_audio": True,
                            "needs_mux": False,
                            "is_progressive": True,
                            "url": main_u,
                            "ext": "mp4",
                        }
                    )
    qualities.sort(key=lambda x: (x.get("height") or 0, x.get("bitrate") or 0), reverse=True)
    if not qualities:
        raise MultiParseError("未能从西瓜视频页面提取到可用直链（付费/版权内容不支持，或需要更新 Cookie）")
    return _native_result(
        platform="xigua",
        title=title or "西瓜视频",
        vid_id="",
        url=final_url,
        cover=cover,
        qualities=qualities,
        hint="西瓜视频原生解析（直连）",
    )


def _upgrade_pinterest_image(url: str) -> str:
    return re.sub(r"(i\.pinimg\.com)/(?:236x|474x|564x|736x|1200x)/", r"\1/originals/", url or "")


def parse_og_fallback(url: str, platform: str, proxy: str = "") -> Dict[str, Any]:
    """海外/图文兜底（Pinterest 原图、Instagram/Facebook/Twitter 公开封面或 OG 视频）。"""
    resp = _http_get(url, headers=headers_for(platform, mobile=False), proxy=proxy, timeout=20)
    final_url = str(resp.url or url)
    page_html = resp.text or ""
    used_proxy = bool(proxy)

    title = _meta_content(page_html, "og:title", "twitter:title") or PLATFORM_LABELS.get(platform, platform)
    og_vid = _meta_content(page_html, "og:video", "og:video:url", "og:video:secure_url")
    og_img = _meta_content(page_html, "og:image", "twitter:image", "twitter:image:src")

    qualities: List[Dict[str, Any]] = []
    images: List[Dict[str, Any]] = []
    if og_vid.startswith("http"):
        remember_host_proxy(og_vid, used_proxy)
        qualities.append({"label": "默认 · MP4", "has_audio": True, "needs_mux": False, "is_progressive": True, "url": og_vid, "ext": "mp4"})
    if og_img.startswith("http"):
        if platform == "pinterest":
            og_img = _upgrade_pinterest_image(og_img)
        remember_host_proxy(og_img, used_proxy)
        images.append({"index": 1, "url": og_img, "ext": "jpg"})

    # Pinterest 额外扫描 originals 大图
    if platform == "pinterest":
        seen = {it["url"] for it in images}
        for m in re.finditer(r"https://i\.pinimg\.com/originals/[A-Za-z0-9/_.-]+\.(?:jpg|jpeg|png|webp)", page_html, re.I):
            pu = m.group(0)
            if pu not in seen:
                seen.add(pu)
                remember_host_proxy(pu, used_proxy)
                images.append({"index": len(images) + 1, "url": pu, "ext": "jpg"})
                if len(images) >= 20:
                    break

    if not qualities and not images:
        raise MultiParseError(f"未能从该 {PLATFORM_LABELS.get(platform, platform)} 页面提取到公开媒体（可能需要登录 Cookie）")

    return _native_result(
        platform=platform,
        title=title,
        vid_id="",
        url=final_url,
        cover=og_img,
        qualities=qualities,
        images=images,
        hint=f"{PLATFORM_LABELS.get(platform, platform)} 网页兜底提取（若需完整多图/高清视频请在「⚙ 设置 → YouTube / 海外」配置 Cookie）",
    )


# ---------------------------------------------------------------------------
# 统一主入口
# ---------------------------------------------------------------------------


def parse(text: str, platform: str = "", ffmpeg_path: Optional[str] = None) -> Dict[str, Any]:
    """解析 YouTube / KuKuTool 全部其他平台 / 通用 1700+ 平台链接。"""
    url = assert_public_url(extract_url(text))
    plat = (platform or "").strip().lower()
    if plat in ("", "auto", "all"):
        plat = detect_platform(url) or "other"

    # 无原生 yt-dlp 提取器的国内三家：直接走原生解析
    if plat == "kuaishou":
        return parse_kuaishou_native(url)
    if plat == "haokan":
        return parse_haokan_native(url)
    if plat == "tieba":
        return parse_tieba_native(url)

    proxy, _src = resolve_proxy(plat)

    # 其余平台：优先 yt-dlp，失败时按平台走原生兜底
    ytdlp_err: Optional[MultiParseError] = None
    if ytdlp_available():
        try:
            return _parse_with_ytdlp(url, plat, proxy, ffmpeg_path)
        except MultiParseError as exc:
            ytdlp_err = exc
            # 「other」平台若直连失败且存在可用代理，自动换代理重试一次
            if plat == "other" and not proxy:
                alt_proxy, _ = resolve_proxy("youtube")
                if alt_proxy:
                    try:
                        return _parse_with_ytdlp(url, plat, alt_proxy, ffmpeg_path)
                    except MultiParseError as exc2:
                        ytdlp_err = exc2

    # 平台专属原生兜底（主要覆盖图文帖、实况照片及 yt-dlp 结构失效场景）
    fallbacks = {
        "weibo": lambda: parse_weibo_native(url),
        "zhihu": lambda: parse_zhihu_native(url),
        "xigua": lambda: parse_xigua_native(url),
        "pinterest": lambda: parse_og_fallback(url, plat, proxy),
        "instagram": lambda: parse_og_fallback(url, plat, proxy),
        "facebook": lambda: parse_og_fallback(url, plat, proxy),
        "twitter": lambda: parse_og_fallback(url, plat, proxy),
    }
    if plat in fallbacks:
        try:
            return fallbacks[plat]()
        except MultiParseError:
            if ytdlp_err is not None:
                raise ytdlp_err
            raise

    if ytdlp_err is not None:
        raise ytdlp_err
    raise MultiParseError(f"当前环境未安装 yt-dlp，且 {PLATFORM_LABELS.get(plat, plat)} 暂无原生解析兜底")
