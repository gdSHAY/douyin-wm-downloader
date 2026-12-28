# -*- coding: utf-8 -*-
"""微信生态解析引擎：微信公众号（mp.weixin.qq.com）与微信视频号（sph）。

设计说明
--------
1. 架构思路参考开源 MIT 项目 ucmao/media-parser 的微信解析文档与字段映射，
   并按本仓库契约独立实现为纯 requests + 标准库 html.parser 模块（零新增依赖）：
   - **微信公众号（`wechat_mp`）**：100% 免配置直连 SSR HTML 解析：
     - 文章标题、公众号昵称 / gh_ID / 头像、封面图、正文摘要；
     - 正文高清插图自动升级为无损原图（`/640?`、`/300?` -> `/0?`），过滤表情图标；
     - 内嵌视频 / 视频动态 / 多视频（`mpvideo.qpic.cn`）：按 `file_id` 分组，
       单视频返回全部清晰度档位，多视频同时给出 `video_items` 逐条下载列表；
     - 内嵌语音（`<mpvoice voice_encode_fileid="...">`）：提取原生音频直链。
     - 自动识别「环境异常/安全验证」与「已删除/违规无法查看」。
   - **微信视频号（`wechat_channels`）**：双轨机制：
     - 匿名模式（免配置）：直接请求微信官方 `finder-preview/api/feed/get_feed_info`，
       获取作者昵称/头像、文案、封面与互动数据；
     - 授权模式（可选）：当用户在「设置 → 微信视频号」配置了本人腾讯元宝网页版
       Cookie（`hy_user` + `hy_token`，保存于本机 `wechat_config.json`，不回显明文）时，
       先经 `yuanbao.tencent.com/api/weixin/get_parse_result` 换取临时 `token` 与 `eid`，
       再向官方 `get_feed_info` 拿完整未加密 MP4（H264/H265）、图集原图及背景原声 BGM。
       Cookie 过期或未配置时自动降级为匿名模式，并给出明确中文提示。
2. 出口纪律：微信与腾讯元宝均为国内服务，一律直连（`trust_env=False`）。
3. SSRF 防护：所有待抓取链接均通过公网 http(s) 校验与主机白名单校验。
"""

from __future__ import annotations

import html as html_lib
import json
import os
import random
import re
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, quote, urlencode, urlparse

import requests

import runtime_paths

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

MP_REFERER = "https://mp.weixin.qq.com/"
CHANNELS_HOST = "https://channels.weixin.qq.com"
CHANNELS_REFERER = "https://channels.weixin.qq.com/"
CHANNELS_FEED_API = CHANNELS_HOST + "/finder-preview/api/feed/get_feed_info"
CHANNELS_FEED_PAGE = CHANNELS_HOST + "/finder-preview/pages/feed"
CHANNELS_SPH_PAGE = CHANNELS_HOST + "/finder-preview/pages/sph"
YUANBAO_HOST = "https://yuanbao.tencent.com"
YUANBAO_PARSE_API = YUANBAO_HOST + "/api/weixin/get_parse_result"

CONFIG_FILENAME = "wechat_config.json"
CONFIG_PATH = runtime_paths.config_path(CONFIG_FILENAME)

WECHAT_HOST_SUFFIXES: Tuple[str, ...] = (
    "mp.weixin.qq.com",
    "weixin.qq.com",
    "channels.weixin.qq.com",
    "qpic.cn",
    "qlogo.cn",
    "res.wx.qq.com",
    "finder.video.qq.com",
    "music.tc.qq.com",
    "yuanbao.tencent.com",
)

# 仅允许抓取微信官方页面域名
_MP_ALLOWED_HOSTS = ("mp.weixin.qq.com",)
_SPH_ALLOWED_HOSTS = ("weixin.qq.com", "channels.weixin.qq.com")

_AUTH_ERROR_CODES = {"20000", "401", "1001", "20036"}

_SESSION = requests.Session()
_SESSION.trust_env = False


class WeChatError(Exception):
    """面向最终用户的可操作中文解析错误。"""


# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------


def _js_unescape(text: str) -> str:
    """还原公众号内嵌 JS 字符串里常见的转义（\\x26amp;、\\/、&amp; 等）。"""
    if not text:
        return ""
    s = str(text)
    s = s.replace("\\/", "/")
    s = s.replace("\\x26amp;", "&").replace("\\x26", "&")
    s = s.replace("\\x3c", "<").replace("\\x3e", ">")
    s = s.replace("\\x22", '"').replace("\\x27", "'")
    s = s.replace("\\u0026", "&")
    return html_lib.unescape(s).strip()


def _safe_filename(name: str, fallback: str = "wechat") -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t#]+', "_", (name or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return cleaned[:70] or fallback


def _extract_first_url(text: str) -> str:
    raw = (text or "").strip()
    if not raw:
        raise WeChatError("请先粘贴微信链接")
    m = re.search(
        r"https?://[^\s\u4e00-\u9fff\u3000-\u303f\uff00-\uffef<>\"'，。！？、；：）)】》”’]+",
        raw,
        re.I,
    )
    if m:
        return m.group(0).rstrip(".,;:!?)】》”’、。！？；：")
    m_bare = re.search(
        r"(?<![A-Za-z0-9@._-])(?:mp\.weixin\.qq\.com|channels\.weixin\.qq\.com|weixin\.qq\.com/sph/)"
        r"[^\s\u4e00-\u9fff\u3000-\u303f\uff00-\uffef<>\"'，。！？、；：）)】》”’]*",
        raw,
        re.I,
    )
    if m_bare:
        return "https://" + m_bare.group(0).rstrip(".,;:!?)】》”’、。！？；：")
    return ""


def _host_matches(host: str, suffix: str) -> bool:
    h = (host or "").strip().lower().rstrip(".")
    s = (suffix or "").strip().lower().rstrip(".")
    return bool(h) and (h == s or h.endswith("." + s))


def _assert_host(url: str, allowed_suffixes: Tuple[str, ...], label: str) -> str:
    try:
        parsed = urlparse((url or "").strip())
    except Exception:
        raise WeChatError(f"非法的{label}链接")
    if parsed.scheme.lower() not in ("http", "https"):
        raise WeChatError(f"仅支持 http/https 的{label}链接")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not any(_host_matches(host, s) for s in allowed_suffixes):
        raise WeChatError(f"该链接域名（{host or '?'}）不是受支持的{label}地址")
    return url.strip()


def _parse_count(val: Any) -> int:
    if val is None or val == "":
        return 0
    if isinstance(val, (int, float)):
        return int(val)
    s = str(val).strip().rstrip("+").replace(",", "")
    try:
        if s.endswith("万"):
            return int(round(float(s[:-1]) * 10000))
        if s.endswith("亿"):
            return int(round(float(s[:-1]) * 100000000))
        return int(float(s))
    except ValueError:
        return 0


def _strip_html(text: Any) -> str:
    if not text:
        return ""
    s = re.sub(r"<br\s*/?>", " ", str(text), flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    return re.sub(r"\s+", " ", html_lib.unescape(s)).strip()


def _quality_label(width: int, height: int, wording: str = "", ext: str = "mp4") -> str:
    short = min(width, height) if (width and height) else (height or width or 0)
    parts: List[str] = []
    if wording:
        parts.append(wording)
    if short >= 1080:
        parts.append("1080P")
    elif short >= 720:
        parts.append("720P")
    elif short >= 540:
        parts.append("540P")
    elif short >= 480:
        parts.append("480P")
    elif short >= 360:
        parts.append("360P")
    elif short > 0:
        parts.append(f"{short}P")
    if width and height:
        parts.append(f"{width}×{height}")
    parts.append(ext.upper())
    return " · ".join(parts) if parts else ext.upper()


def _img_ext_from_url(url: str) -> str:
    q = parse_qs(urlparse(url or "").query)
    fmt = (q.get("wx_fmt") or [""])[0].lower()
    if fmt in ("jpg", "jpeg"):
        return "jpg"
    if fmt in ("png", "gif", "webp"):
        return fmt
    path = (urlparse(url or "").path or "").lower()
    for ext in (".png", ".gif", ".webp", ".jpeg", ".jpg"):
        if path.endswith(ext):
            return "jpg" if ext == ".jpeg" else ext.lstrip(".")
    return "jpg"


# ---------------------------------------------------------------------------
# 元宝 Cookie 配置（供微信视频号拿视频/图集/原声，保存在本机 wechat_config.json）
# ---------------------------------------------------------------------------


def parse_yuanbao_cookie(text: str) -> Dict[str, Any]:
    """解析腾讯元宝 Cookie（兼容 Netscape cookies.txt 或 Request Header `hy_user=...; hy_token=...`）。

    绝不回传明文值，只返回字段名、是否齐备与打码摘要。
    """
    raw = (text or "").strip()
    if not raw:
        return {"cookie_header": "", "cookie_names": [], "has_hy_user": False, "has_hy_token": False, "valid": False}

    kv: Dict[str, str] = {}
    lines = raw.splitlines()
    netscape_hits = 0
    for line in lines:
        s = line.strip()
        if not s:
            continue
        if s.startswith("#") and not s.startswith("#HttpOnly_"):
            continue
        if s.startswith("#HttpOnly_"):
            s = s[len("#HttpOnly_"):]
        parts = s.split("\t")
        if len(parts) >= 7:
            dom = parts[0].lower()
            if "yuanbao.tencent.com" in dom or "tencent.com" in dom or dom in ("", "."):
                k, v = parts[5].strip(), parts[6].strip()
                if k and v:
                    kv[k] = v
                    netscape_hits += 1

    if not netscape_hits:
        header_line = raw
        if header_line.lower().startswith("cookie:"):
            header_line = header_line.split(":", 1)[1].strip()
        for piece in re.split(r"[;\r\n]+", header_line):
            piece = piece.strip()
            if "=" not in piece:
                continue
            k, v = piece.split("=", 1)
            k, v = k.strip(), v.strip()
            if k and v and not re.search(r"\s", k):
                kv[k] = v

    cookie_header = "; ".join(f"{k}={v}" for k, v in kv.items())
    has_user = bool(kv.get("hy_user"))
    has_token = bool(kv.get("hy_token"))
    return {
        "cookie_header": cookie_header,
        "cookie_names": sorted(kv.keys()),
        "has_hy_user": has_user,
        "has_hy_token": has_token,
        "valid": has_user and has_token,
    }


def _read_config() -> Dict[str, Any]:
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_config(yuanbao_cookie: str = "") -> Dict[str, Any]:
    parsed = parse_yuanbao_cookie(yuanbao_cookie)
    payload = {
        "_说明": "微信视频号解析配置。请粘贴腾讯元宝网页版（yuanbao.tencent.com）Cookie，含 hy_user 与 hy_token；微信公众号无需任何配置。",
        "yuanbao_cookie": parsed["cookie_header"] if yuanbao_cookie.strip() else "",
    }
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_PATH)
    return payload


def clear_config() -> None:
    write_config("")


def config_status() -> Dict[str, Any]:
    cfg = _read_config()
    raw = str(cfg.get("yuanbao_cookie") or "").strip()
    parsed = parse_yuanbao_cookie(raw)
    return {
        "configured": bool(parsed["valid"]),
        "has_raw": bool(raw),
        "has_hy_user": parsed["has_hy_user"],
        "has_hy_token": parsed["has_hy_token"],
        "cookie_names": parsed["cookie_names"][:20],
        "config_file": os.path.basename(CONFIG_PATH),
    }


def _saved_yuanbao_cookie() -> str:
    cfg = _read_config()
    raw = str(cfg.get("yuanbao_cookie") or "").strip()
    if not raw:
        return ""
    parsed = parse_yuanbao_cookie(raw)
    return parsed["cookie_header"] if parsed["valid"] else ""


# ---------------------------------------------------------------------------
# 微信公众号 HTML 解析（纯标准库 HTMLParser）
# ---------------------------------------------------------------------------


class _MpHtmlExtractor(HTMLParser):
    """从公众号 SSR HTML 中提取 meta、h1#activity-name、a#js_name、#js_content 图片与 <mpvoice>。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta: Dict[str, str] = {}
        self.images: List[str] = []
        self.voices: List[Dict[str, str]] = []
        self._in_title_h1 = False
        self.h1_title_parts: List[str] = []
        self._in_author_a = False
        self.author_a_parts: List[str] = []
        self._content_depth = 0
        self.text_parts: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        ad = {k.lower(): (v or "") for k, v in attrs}

        if t == "meta":
            key = (ad.get("property") or ad.get("name") or "").strip().lower()
            val = (ad.get("content") or "").strip()
            if key and val and key not in self.meta:
                self.meta[key] = val
            return

        if t == "h1" and ad.get("id") == "activity-name":
            self._in_title_h1 = True
        elif t == "a" and ad.get("id") == "js_name":
            self._in_author_a = True
        elif t == "div":
            if self._content_depth > 0:
                self._content_depth += 1
            elif ad.get("id") == "js_content":
                self._content_depth = 1
        elif t == "img":
            src = (ad.get("data-src") or ad.get("src") or "").strip()
            if self._content_depth > 0 and src.startswith("http") and "qpic.cn" in src:
                cls = ad.get("class", "").lower()
                if "emoji" not in cls and "wx_fmt=svg" not in src.lower():
                    self.images.append(src)
        elif t == "mpvoice":
            fid = ad.get("voice_encode_fileid", "").strip()
            if fid:
                self.voices.append(
                    {
                        "file_id": fid,
                        "title": ad.get("name", "").strip() or f"公众号语音 {len(self.voices) + 1}",
                        "play_length": ad.get("play_length", "").strip(),
                    }
                )
        elif t in ("p", "br", "li", "section") and self._content_depth > 0:
            self.text_parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "h1" and self._in_title_h1:
            self._in_title_h1 = False
        elif t == "a" and self._in_author_a:
            self._in_author_a = False
        elif t == "div" and self._content_depth > 0:
            self._content_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._in_title_h1:
            self.h1_title_parts.append(data)
        if self._in_author_a:
            self.author_a_parts.append(data)
        if self._content_depth > 0:
            self.text_parts.append(data)


def _upgrade_qpic_url(url: str) -> str:
    """将微信文章图片缩略路径（/640?、/300?）升级为无损原图（/0?）。"""
    clean = _js_unescape(url)
    if "qpic.cn" in clean:
        clean = re.sub(r"/(?:640|300|0)\?", "/0?", clean)
    return clean


def _extract_mp_videos(page_html: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """提取公众号文章中的 mpvideo.qpic.cn 视频流。

    返回 `(primary_qualities, video_items)`：
    - 单视频文章：`primary_qualities` 包含全部清晰度档位（降序）；`video_items` 仅 1 项（最高画质）。
    - 多视频文章：`primary_qualities` 为第 1 段视频的全部档位；`video_items` 包含每段视频的最高画质。
    """
    groups: Dict[str, List[Dict[str, Any]]] = {}
    order: List[str] = []

    for block in re.finditer(
        r"\{[^{}]*?url\s*:\s*['\"`](https?://mpvideo\.qpic\.cn/[^'\"`]+)['\"`][^{}]*?\}",
        page_html,
        re.DOTALL,
    ):
        b_text = block.group(0)
        raw_vurl = _js_unescape(block.group(1))
        if not raw_vurl.startswith("http"):
            continue
        width_m = re.search(r"width\s*:\s*['\"`]?(\d+)", b_text)
        height_m = re.search(r"height\s*:\s*['\"`]?(\d+)", b_text)
        size_m = re.search(r"filesize\s*:\s*['\"`]?(\d+)", b_text)
        dur_m = re.search(r"duration\s*:\s*['\"`]?(\d+)", b_text)
        ql_m = re.search(r"video_quality_level\s*:\s*['\"`]?(\d+)", b_text)
        qw_m = re.search(r"video_quality_wording\s*:\s*['\"`]([^'\"`]+)['\"`]", b_text)
        fmt_m = re.search(r"format_id\s*:\s*['\"`]?(\d+)", b_text)

        width = int(width_m.group(1)) if width_m else 0
        height = int(height_m.group(1)) if height_m else 0
        size = int(size_m.group(1)) if size_m else 0
        duration = int(dur_m.group(1)) if dur_m else 0
        ql = int(ql_m.group(1)) if ql_m else 0
        wording = _js_unescape(qw_m.group(1)) if qw_m else ""
        fmt_id = fmt_m.group(1) if fmt_m else ""

        m_f = re.search(r"mpvideo\.qpic\.cn/([A-Za-z0-9_-]+)\.f(\d+)", raw_vurl)
        if m_f:
            gkey = m_f.group(1)
            fmt_id = fmt_id or m_f.group(2)
        else:
            m_p = re.search(r"mpvideo\.qpic\.cn/([A-Za-z0-9_-]+)", raw_vurl)
            gkey = m_p.group(1) if m_p else raw_vurl.split("?")[0]

        entry = {
            "format_id": fmt_id or f"mpv_{width}x{height}_{ql}",
            "label": _quality_label(width, height, wording=wording, ext="mp4"),
            "width": width,
            "height": height,
            "size": size,
            "duration": duration,
            "quality_level": ql,
            "has_audio": True,
            "needs_mux": False,
            "is_progressive": True,
            "url": raw_vurl,
            "ext": "mp4",
        }
        if gkey not in groups:
            groups[gkey] = []
            order.append(gkey)
        groups[gkey].append(entry)

    # 备选：正则直接扫任意 mpvideo.qpic.cn 链接
    if not groups:
        seen_keys = set()
        for dm in re.findall(r"https?://mpvideo\.qpic\.cn/[^\s'\"`<>\\]+", page_html):
            clean = _js_unescape(dm)
            m_p = re.search(r"mpvideo\.qpic\.cn/([A-Za-z0-9_-]+)", clean)
            gkey = m_p.group(1) if m_p else clean.split("?")[0]
            if gkey in seen_keys:
                continue
            seen_keys.add(gkey)
            groups[gkey] = [
                {
                    "format_id": gkey[:24],
                    "label": "默认 · MP4",
                    "width": 0,
                    "height": 0,
                    "size": 0,
                    "duration": 0,
                    "quality_level": 0,
                    "has_audio": True,
                    "needs_mux": False,
                    "is_progressive": True,
                    "url": clean,
                    "ext": "mp4",
                }
            ]
            order.append(gkey)

    def _tier_sort_key(v: Dict[str, Any]) -> Tuple[int, int, int]:
        return (int(v.get("quality_level") or 0), int(v.get("width") or 0) * int(v.get("height") or 0), int(v.get("size") or 0))

    primary_qualities: List[Dict[str, Any]] = []
    video_items: List[Dict[str, Any]] = []
    for idx, gkey in enumerate(order, start=1):
        tiers = groups[gkey]
        # 按 URL 去重并按清晰度降序
        seen_u = set()
        dedup_tiers = []
        for t in sorted(tiers, key=_tier_sort_key, reverse=True):
            if t["url"] not in seen_u:
                seen_u.add(t["url"])
                dedup_tiers.append(t)
        if not dedup_tiers:
            continue
        if idx == 1:
            primary_qualities = dedup_tiers
        best = dict(dedup_tiers[0])
        best["index"] = idx
        best["title"] = f"视频 {idx}"
        video_items.append(best)

    return primary_qualities, video_items


def parse_mp_html(page_html: str, url: str) -> Dict[str, Any]:
    """解析微信公众号 HTML 字符串（便于单元测试与在线调用共用）。"""
    if "环境异常" in page_html and ("secitptpage/verify" in page_html or "完成验证后即可继续访问" in page_html):
        raise WeChatError("微信公众号访问触发了安全验证（环境异常），请稍后重试或在浏览器打开一次该文章。")

    if any(
        kw in page_html
        for kw in (
            "该内容已被发布者删除",
            "此内容因违规无法查看",
            "此内容已被发布者删除",
            "该内容因违规无法查看",
        )
    ):
        raise WeChatError("该公众号文章已被作者删除或因违规无法查看。")

    parser = _MpHtmlExtractor()
    parser.feed(page_html)

    # 1) 标题
    title = ""
    m_title = re.search(
        r"(?:var\s+msg_title\s*=\s*|msg_title\s*:\s*)(?:htmlDecode\()?\s*['\"]([^'\"]+)['\"]",
        page_html,
    )
    if m_title:
        title = _js_unescape(m_title.group(1))
    if not title:
        title = parser.meta.get("og:title") or "".join(parser.h1_title_parts).strip() or "微信公众号文章"

    # 2) 公众号名称 / gh_ID / 头像
    author_name = ""
    m_nick = re.search(
        r"(?:var\s+nickname\s*=\s*|nick_name\s*:\s*)(?:htmlDecode\()?\s*['\"]([^'\"]+)['\"]",
        page_html,
    )
    if m_nick:
        author_name = _js_unescape(m_nick.group(1))
    if not author_name:
        author_name = (
            "".join(parser.author_a_parts).strip()
            or parser.meta.get("og:article:author")
            or parser.meta.get("author")
            or ""
        )

    author_id = ""
    m_user = re.search(r"(?:var\s+user_name\s*=\s*|user_name\s*:\s*)['\"](gh_[A-Za-z0-9_]+)['\"]", page_html)
    if m_user:
        author_id = m_user.group(1)

    author_avatar = ""
    m_avatar = re.search(r"(?:round_head_img|ori_head_img_url)\s*:\s*['\"](https?://[^'\"]+)['\"]", page_html)
    if m_avatar:
        author_avatar = _js_unescape(m_avatar.group(1))

    # 3) 封面图
    cover = ""
    m_cover = re.search(r"(?:var\s+msg_cdn_url\s*=\s*|cdn_url\s*:\s*)['\"](https?://[^'\"]+)['\"]", page_html)
    if m_cover:
        cover = _js_unescape(m_cover.group(1))
    if not cover:
        cover = parser.meta.get("og:image") or ""

    # 4) 正文高清插图（升级 /0? 无损原图）
    image_items: List[Dict[str, Any]] = []
    seen_img = set()
    for raw_img in parser.images:
        full_res = _upgrade_qpic_url(raw_img)
        if full_res not in seen_img:
            seen_img.add(full_res)
            image_items.append({"index": len(image_items) + 1, "url": full_res, "ext": _img_ext_from_url(full_res)})

    # 5) 视频（单视频多档 + 多视频逐条）
    qualities, video_items = _extract_mp_videos(page_html)

    # 6) 内嵌语音/音频
    audio_items: List[Dict[str, Any]] = []
    seen_fid = set()
    for v in parser.voices:
        fid = v["file_id"]
        if fid in seen_fid:
            continue
        seen_fid.add(fid)
        au_url = f"https://res.wx.qq.com/voice/getvoice?mediaid={quote(fid, safe='')}"
        dur_ms = int(v["play_length"]) if str(v.get("play_length") or "").isdigit() else 0
        audio_items.append(
            {
                "index": len(audio_items) + 1,
                "title": v["title"],
                "url": au_url,
                "ext": "mp3",
                "duration": dur_ms // 1000 if dur_ms > 1000 else dur_ms,
            }
        )

    # 如果没有任何视频、音频或正文图片，但有封面，保留封面
    if not qualities and not audio_items and not image_items and cover:
        image_items.append({"index": 1, "url": _upgrade_qpic_url(cover), "ext": _img_ext_from_url(cover)})

    if not qualities and not audio_items and not image_items:
        raise WeChatError("未能从该公众号文章中提取到图片、视频或音频资源")

    desc = re.sub(r"\n{3,}", "\n\n", "".join(parser.text_parts).strip())
    duration = int(qualities[0].get("duration") or 0) if qualities else 0
    if not duration and audio_items:
        duration = int(audio_items[0].get("duration") or 0)

    hint_parts = ["微信公众号原生解析（免配置直连）"]
    if len(video_items) > 1:
        hint_parts.append(f"共提取到 {len(video_items)} 段内嵌视频（下方可逐条下载最高清）")
    elif qualities:
        hint_parts.append(f"视频含 {len(qualities)} 档画质（直链带限时签名，请尽快下载）")
    if image_items:
        hint_parts.append(f"插图 {len(image_items)} 张（已自动升级 /0 原图）")
    if audio_items:
        hint_parts.append(f"语音/音频 {len(audio_items)} 段")

    filename = _safe_filename(f"{author_name}-{title[:32]}" if author_name else title[:48], fallback="wechat_mp")
    media_type = "video" if qualities else ("images" if image_items else "audio")

    return {
        "platform": "wechat_mp",
        "platform_label": "微信公众号",
        "engine": "native",
        "type": media_type,
        "id": author_id or "",
        "url": url,
        "source_url": url,
        "title": title,
        "description": desc[:500] if desc else "",
        "author": {
            "nickname": author_name,
            "name": author_name,
            "unique_id": author_id,
            "avatar": author_avatar,
        },
        "author_avatar": author_avatar,
        "cover": cover or (image_items[0]["url"] if image_items else ""),
        "duration": duration,
        "stats": {},
        "qualities": qualities,
        "video_items": video_items,
        "audio_items": audio_items,
        "best_audio": audio_items[0] if audio_items else None,
        "preview_url": qualities[0]["url"] if qualities else "",
        "images": [it["url"] for it in image_items],
        "image_items": image_items,
        "filename": filename,
        "hint": " · ".join(hint_parts),
    }


def parse_mp(text: str) -> Dict[str, Any]:
    """抓取并解析微信公众号文章/视频动态/音频页。"""
    url = _extract_first_url(text)
    if not url:
        raise WeChatError("未找到有效的微信公众号链接（如 https://mp.weixin.qq.com/s/...）")
    url = _assert_host(url, _MP_ALLOWED_HOSTS, "微信公众号")

    headers = {
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    try:
        resp = _SESSION.get(url, headers=headers, timeout=18, allow_redirects=True)
    except requests.RequestException as exc:
        raise WeChatError(f"请求微信公众号页面失败：{exc}")
    if resp.status_code >= 400:
        raise WeChatError(f"微信公众号返回 HTTP {resp.status_code}，请确认链接仍可访问")
    resp.encoding = resp.encoding or "utf-8"
    return parse_mp_html(resp.text, str(resp.url or url))


# ---------------------------------------------------------------------------
# 微信视频号解析（官方匿名元数据 + 可选元宝 Cookie 解锁视频/图集/原声）
# ---------------------------------------------------------------------------


def parse_sph_short_id(text: str) -> str:
    raw = (text or "").strip()
    m = (
        re.search(r"weixin\.qq\.com/sph/([A-Za-z0-9_-]+)", raw, re.I)
        or re.search(r"channels\.weixin\.qq\.com/finder-preview/pages/sph\?[^#\s]*?\bid=([A-Za-z0-9_-]+)", raw, re.I)
        or re.search(r"[?&]id=([A-Za-z0-9_-]+)", raw)
    )
    if m:
        return m.group(1)
    if re.fullmatch(r"[A-Za-z0-9_-]{6,32}", raw):
        return raw

    url = _extract_first_url(raw)
    if url:
        _assert_host(url, _SPH_ALLOWED_HOSTS, "微信视频号")
        try:
            resp = _SESSION.get(url, headers={"User-Agent": UA}, timeout=12, allow_redirects=False)
            loc = resp.headers.get("Location") or ""
            m2 = re.search(r"(?:/sph/|[?&]id=)([A-Za-z0-9_-]+)", loc)
            if m2:
                return m2.group(1)
        except requests.RequestException:
            pass
    raise WeChatError("未识别出微信视频号短链（请粘贴形如 https://weixin.qq.com/sph/xxxxx 的链接）")


def _feed_info_request(payload: Dict[str, Any], referer: str, page_url: str) -> Dict[str, Any]:
    rid = f"{random.randrange(16**8):08x}"
    try:
        resp = _SESSION.post(
            f"{CHANNELS_FEED_API}?_rid={rid}&_pageUrl={quote(page_url, safe='')}",
            json=payload,
            headers={
                "Accept": "application/json, text/plain, */*",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                "Content-Type": "application/json",
                "Origin": CHANNELS_HOST,
                "Referer": referer,
                "User-Agent": UA,
            },
            timeout=18,
        )
    except requests.RequestException as exc:
        raise WeChatError(f"请求视频号接口失败：{exc}")
    if resp.status_code >= 400:
        raise WeChatError(f"视频号接口返回 HTTP {resp.status_code}")
    try:
        result = resp.json()
    except ValueError:
        raise WeChatError("视频号接口未返回有效 JSON")
    if result.get("errCode") not in (0, None):
        raise WeChatError(f"视频号接口返回错误：{result.get('errMsg') or result.get('errCode')}")
    return result


def _yuanbao_exchange(share_url: str, cookie_header: str) -> Tuple[str, str]:
    """用用户自己的腾讯元宝 Cookie 换取视频号临时 token 与 exportId。"""
    parsed_ck = parse_yuanbao_cookie(cookie_header)
    if not parsed_ck["valid"]:
        raise WeChatError("元宝 Cookie 缺少 hy_user 或 hy_token，请在「设置 → 微信视频号」重新粘贴。")
    kv = {}
    for pair in parsed_ck["cookie_header"].split("; "):
        if "=" in pair:
            k, v = pair.split("=", 1)
            kv[k] = v

    try:
        resp = _SESSION.post(
            YUANBAO_PARSE_API,
            json={"type": "video_channel_url", "url": share_url, "scene": 1},
            headers={
                "Accept": "application/json, text/plain, */*",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                "Content-Type": "application/json",
                "Origin": YUANBAO_HOST,
                "Referer": YUANBAO_HOST + "/chat",
                "User-Agent": UA,
                "X-Requested-With": "XMLHttpRequest",
                "x-source": "web",
                "X-Id": kv.get("hy_user", ""),
                "T-Userid": kv.get("hy_user", ""),
                "Cookie": parsed_ck["cookie_header"],
            },
            timeout=18,
        )
    except requests.RequestException as exc:
        raise WeChatError(f"请求腾讯元宝解析接口失败：{exc}")
    if resp.status_code in (401, 403):
        raise WeChatError("腾讯元宝 Cookie 已失效或过期（HTTP %d），请在「设置 → 微信视频号」更新。" % resp.status_code)
    if resp.status_code >= 400:
        raise WeChatError(f"腾讯元宝接口返回 HTTP {resp.status_code}")

    try:
        body = resp.json()
    except ValueError:
        raise WeChatError("腾讯元宝接口未返回有效 JSON")
    err_obj = body.get("error") or {}
    err_code = str(err_obj.get("code") or body.get("code") or "")
    if err_code in _AUTH_ERROR_CODES:
        raise WeChatError(f"腾讯元宝登录态已失效（错误码 {err_code}），请重新登录并更新 Cookie。")

    data = body.get("data") or {}
    playable = str(data.get("playable_url") or "")
    export_id = str(data.get("wx_export_id") or "")
    token = ""
    if playable:
        qs = parse_qs(urlparse(playable).query)
        token = (qs.get("token") or [""])[0]
        export_id = (qs.get("eid") or [export_id])[0]
    if not token or not export_id:
        raise WeChatError(body.get("msg") or "元宝未返回视频号临时凭证（可能链接已失效或不是视频号内容）")
    return token, export_id


def _normalize_channels_feed(
    raw_resp: Dict[str, Any],
    short_id: str,
    share_url: str,
    mode: str,
    extra_hint: str = "",
) -> Dict[str, Any]:
    data = raw_resp.get("data") or {}
    feed = data.get("feedInfo") or {}
    author = data.get("authorInfo") or {}

    title = _strip_html(feed.get("title") or feed.get("description") or "") or f"微信视频号 {short_id}"
    desc = _strip_html(feed.get("description") or "")
    author_name = str(author.get("nickname") or "").strip()
    author_avatar = str(author.get("headImgUrl") or "").strip()
    author_id = str(author.get("id") or "").strip()
    cover = str(feed.get("coverUrl") or "").strip()
    create_time = int(feed.get("createtime") or 0) if str(feed.get("createtime") or "").isdigit() else 0

    qualities: List[Dict[str, Any]] = []
    seen_v = set()
    for label, vurl, codec in (
        ("原画 · MP4", feed.get("videoUrl"), ""),
        ("高清 H264 · MP4", (feed.get("h264VideoInfo") or {}).get("videoUrl"), "h264"),
        ("超清 H265 · MP4", (feed.get("h265VideoInfo") or {}).get("videoUrl"), "h265"),
    ):
        vu = str(vurl or "").strip()
        if vu.startswith("http") and vu not in seen_v:
            seen_v.add(vu)
            qualities.append(
                {
                    "format_id": codec or "orig",
                    "label": label,
                    "codec": codec,
                    "has_audio": True,
                    "needs_mux": False,
                    "is_progressive": True,
                    "url": vu,
                    "ext": "mp4",
                }
            )

    image_items: List[Dict[str, Any]] = []
    for idx, pic in enumerate(feed.get("picInfo") or [], start=1):
        if isinstance(pic, dict) and str(pic.get("url") or "").startswith("http"):
            image_items.append({"index": idx, "url": str(pic["url"]), "ext": "jpg"})

    bgm_url = str((feed.get("bgmInfo") or {}).get("bgmUrl") or "").strip()
    audio_items: List[Dict[str, Any]] = []
    if bgm_url.startswith("http"):
        au_ext = "m4a" if ".m4a" in bgm_url.lower() else "mp3"
        audio_items.append({"index": 1, "title": "背景原声", "url": bgm_url, "ext": au_ext})

    stats = {
        "digg": _parse_count(feed.get("likeCountFmt")),
        "comment": _parse_count(feed.get("commentCountFmt")),
        "share": _parse_count(feed.get("forwardCountFmt")),
        "collect": _parse_count(feed.get("favCountFmt")),
    }

    has_media = bool(qualities or image_items or audio_items)
    if not has_media and not cover:
        raise WeChatError("未能从该视频号链接中提取到公开信息（可能已删除或为私密作品）")

    hint_parts: List[str] = []
    if mode == "yuanbao" and has_media:
        hint_parts.append("微信视频号（已通过元宝 Cookie 获取无水印直链）")
    elif has_media:
        hint_parts.append("微信视频号（匿名直链）")
    else:
        hint_parts.append("微信官方匿名接口目前仅返回作者、文案、互动数与封面；要下载无水印视频 / 图集 / 原声，请在右上角「⚙ 设置 → 微信视频号」配置你自己的腾讯元宝 Cookie（hy_user + hy_token，建议用小号）")
    if extra_hint:
        hint_parts.append(extra_hint)

    filename = _safe_filename(f"{author_name}-{title[:32]}" if author_name else title[:48], fallback=f"wechat_sph_{short_id}")
    media_type = "video" if qualities else ("images" if image_items else ("audio" if audio_items else "cover"))

    return {
        "platform": "wechat_channels",
        "platform_label": "微信视频号",
        "engine": "native",
        "type": media_type,
        "id": short_id,
        "url": share_url,
        "source_url": share_url,
        "title": title,
        "description": desc,
        "author": {
            "nickname": author_name,
            "name": author_name,
            "unique_id": author_id,
            "avatar": author_avatar,
        },
        "author_avatar": author_avatar,
        "cover": cover or (image_items[0]["url"] if image_items else ""),
        "duration": 0,
        "create_time": create_time,
        "stats": stats,
        "qualities": qualities,
        "audio_items": audio_items,
        "best_audio": audio_items[0] if audio_items else None,
        "preview_url": qualities[0]["url"] if qualities else "",
        "images": [it["url"] for it in image_items],
        "image_items": image_items,
        "filename": filename,
        "needs_yuanbao_cookie": not has_media,
        "hint": " · ".join(hint_parts),
    }


def parse_channels(text: str, cookie_override: Optional[str] = None) -> Dict[str, Any]:
    """解析微信视频号分享短链（`weixin.qq.com/sph/...` 或 `channels.weixin.qq.com/...`）。"""
    short_id = parse_sph_short_id(text)
    share_url = f"https://weixin.qq.com/sph/{short_id}"
    cookie = _saved_yuanbao_cookie() if cookie_override is None else cookie_override.strip()

    extra_hint = ""
    if cookie:
        try:
            token, export_id = _yuanbao_exchange(share_url, cookie)
            referer = CHANNELS_FEED_PAGE + "?" + urlencode(
                {
                    "entry_card_type": 48,
                    "comment_scene": 39,
                    "appid": 0,
                    "token": token,
                    "entry_scene": 0,
                    "eid": export_id,
                }
            )
            raw_resp = _feed_info_request(
                {"baseReq": {"generalToken": token}, "exportId": export_id},
                referer=referer,
                page_url=CHANNELS_FEED_PAGE,
            )
            return _normalize_channels_feed(raw_resp, short_id, share_url, mode="yuanbao")
        except WeChatError as exc:
            # 元宝凭据失效时优雅降级为匿名信息，并提示用户更新 Cookie
            extra_hint = f"元宝 Cookie 通道失败，已自动降级为匿名模式：{exc}"

    raw_resp = _feed_info_request(
        {"baseReq": {"generalToken": ""}, "shortUri": short_id},
        referer=f"{CHANNELS_SPH_PAGE}?id={quote(short_id, safe='')}",
        page_url=CHANNELS_SPH_PAGE,
    )
    return _normalize_channels_feed(raw_resp, short_id, share_url, mode="public", extra_hint=extra_hint)


def parse(text: str, platform: str = "") -> Dict[str, Any]:
    """统一入口：按显式平台或链接特征分发给微信公众号 / 微信视频号解析器。"""
    plat = (platform or "").strip().lower()
    if plat == "wechat_mp":
        return parse_mp(text)
    if plat == "wechat_channels":
        return parse_channels(text)
    url = _extract_first_url(text)
    host = (urlparse(url).hostname or "").lower() if url else ""
    if _host_matches(host, "mp.weixin.qq.com"):
        return parse_mp(text)
    return parse_channels(text)
