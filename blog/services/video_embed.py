import html
import re
from urllib.parse import parse_qs, urlparse

from bs4 import BeautifulSoup

GENERIC_VIDEO_LABELS = {
    '视频',
    '观看视频',
    '查看视频',
    '原视频',
    '相关视频',
    '点击观看视频',
    'video',
    'watch video',
    'view video',
}

DIRECT_VIDEO_EXTENSIONS = ('.mp4', '.webm', '.ogg', '.ogv', '.mov', '.m4v')
IMAGE_THUMB_EXTENSIONS = ('.jpg', '.jpeg', '.png', '.webp', '.gif', '.avif')

BILIBILI_BV_RE = re.compile(r'/video/(BV[0-9A-Za-z]+)', re.I)
VIMEO_ID_RE = re.compile(r'^/(\d+)(?:/|$)')


def _safe_http_url(url):
    url = (url or '').strip()
    if not url:
        return ''
    parsed = urlparse(url)
    if parsed.scheme.lower() not in {'http', 'https'} or not parsed.netloc:
        return ''
    return url


def _extract_youtube_embed(parsed):
    host = parsed.netloc.lower()
    video_id = ''
    if host in {'youtu.be', 'www.youtu.be'}:
        video_id = parsed.path.strip('/').split('/')[0]
    elif 'youtube.com' in host:
        if parsed.path == '/watch':
            video_id = (parse_qs(parsed.query).get('v') or [''])[0]
        elif parsed.path.startswith(('/embed/', '/shorts/')):
            parts = parsed.path.strip('/').split('/')
            if len(parts) >= 2:
                video_id = parts[1]
    if video_id and re.fullmatch(r'[0-9A-Za-z_-]{6,20}', video_id):
        return f'https://www.youtube-nocookie.com/embed/{video_id}'
    return ''


def _extract_bilibili_embed(parsed):
    host = parsed.netloc.lower()
    if 'bilibili.com' not in host:
        return ''
    match = BILIBILI_BV_RE.search(parsed.path)
    if match:
        bvid = match.group(1)
        return f'https://player.bilibili.com/player.html?bvid={bvid}&high_quality=1&autoplay=0'
    return ''


def _extract_vimeo_embed(parsed):
    host = parsed.netloc.lower()
    if host not in {'vimeo.com', 'www.vimeo.com', 'player.vimeo.com'}:
        return ''
    match = VIMEO_ID_RE.match(parsed.path)
    if match:
        return f'https://player.vimeo.com/video/{match.group(1)}'
    return ''


def _build_direct_video_html(url, display_title):
    escaped_url = html.escape(url, quote=True)
    escaped_title = html.escape(display_title)
    return (
        '<figure class="editorial-video-card">'
        '<div class="editorial-video-stage">'
        f'<video controls preload="metadata" playsinline class="editorial-video-player">'
        f'<source src="{escaped_url}">'
        f'当前浏览器不支持内嵌播放，请<a href="{escaped_url}" target="_blank" rel="noopener nofollow">点击打开原视频</a>。'
        '</video>'
        '</div>'
        '<figcaption class="editorial-video-meta">'
        f'<span class="editorial-video-title">{escaped_title}</span>'
        f'<a href="{escaped_url}" target="_blank" rel="noopener nofollow" class="editorial-video-ext">新窗口打开 &nearr;</a>'
        '</figcaption>'
        '</figure>'
    )


def _build_iframe_embed_html(embed_url, original_url, display_title):
    escaped_embed = html.escape(embed_url, quote=True)
    escaped_orig = html.escape(original_url, quote=True)
    escaped_title = html.escape(display_title)
    return (
        '<figure class="editorial-video-card">'
        '<div class="editorial-video-frame">'
        f'<iframe src="{escaped_embed}" title="{escaped_title}" loading="lazy" '
        'allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture" '
        'allowfullscreen referrerpolicy="no-referrer-when-downgrade"></iframe>'
        '</div>'
        '<figcaption class="editorial-video-meta">'
        f'<span class="editorial-video-title">{escaped_title}</span>'
        f'<a href="{escaped_orig}" target="_blank" rel="noopener nofollow" class="editorial-video-ext">前往原站观看 &nearr;</a>'
        '</figcaption>'
        '</figure>'
    )


def _build_thumb_card_html(thumb_url, display_title, host):
    escaped_url = html.escape(thumb_url, quote=True)
    escaped_title = html.escape(display_title)
    escaped_host = html.escape(host)
    return (
        f'<a href="{escaped_url}" target="_blank" rel="noopener nofollow" class="editorial-video-card editorial-video-thumb-card">'
        '<span class="editorial-video-thumb-wrap">'
        f'<img src="{escaped_url}" alt="{escaped_title}" loading="lazy" decoding="async" class="editorial-video-thumb-img">'
        '<span class="editorial-video-play-badge" aria-hidden="true">'
        '<svg viewBox="0 0 24 24" fill="currentColor" width="22" height="22"><path d="M8 5v14l11-7z"/></svg>'
        '</span>'
        '</span>'
        '<span class="editorial-video-meta">'
        f'<span class="editorial-video-title">{escaped_title}</span>'
        f'<span class="editorial-video-ext">{escaped_host} · 打开原视频/封面 &nearr;</span>'
        '</span>'
        '</a>'
    )


def _build_link_card_html(url, display_title, host):
    escaped_url = html.escape(url, quote=True)
    escaped_title = html.escape(display_title)
    escaped_host = html.escape(host)
    return (
        f'<a href="{escaped_url}" target="_blank" rel="noopener nofollow" class="editorial-video-card editorial-video-link-card">'
        '<span class="editorial-video-play-icon" aria-hidden="true">'
        '<svg viewBox="0 0 24 24" fill="currentColor" width="18" height="18"><path d="M8 5v14l11-7z"/></svg>'
        '</span>'
        '<span class="editorial-video-link-body">'
        f'<span class="editorial-video-title">{escaped_title}</span>'
        f'<span class="editorial-video-host">外部视频来源：{escaped_host}</span>'
        '</span>'
        '<span class="editorial-video-ext">前往观看 &nearr;</span>'
        '</a>'
    )


def enhance_video_links_html(html_content, fallback_title=''):
    """Upgrade bare video links into HTML5 players, embeds, or styled video cards."""
    if not html_content or '<a' not in html_content.lower():
        return html_content

    soup = BeautifulSoup(html_content, 'html.parser')
    changed = False
    clean_fallback = (fallback_title or '').strip()

    for anchor in list(soup.find_all('a', href=True)):
        url = _safe_http_url(anchor.get('href'))
        if not url:
            continue

        link_text = re.sub(r'\s+', ' ', anchor.get_text() or '').strip()
        lower_text = link_text.lower()
        is_generic_label = lower_text in GENERIC_VIDEO_LABELS
        parsed = urlparse(url)
        lower_path = (parsed.path or '').lower()

        is_direct_video = lower_path.endswith(DIRECT_VIDEO_EXTENSIONS)
        embed_url = (
            _extract_youtube_embed(parsed)
            or _extract_bilibili_embed(parsed)
            or _extract_vimeo_embed(parsed)
        )
        is_video_thumb = is_generic_label and (
            lower_path.endswith(IMAGE_THUMB_EXTENSIONS)
            or 'video_thumb' in url.lower()
        )

        if not (is_direct_video or embed_url or is_generic_label):
            continue

        if not is_generic_label and link_text:
            display_title = link_text
        elif clean_fallback:
            display_title = f'相关视频：{clean_fallback}'
        else:
            display_title = '查看相关视频'

        if is_direct_video:
            fragment_html = _build_direct_video_html(url, display_title)
        elif embed_url:
            fragment_html = _build_iframe_embed_html(embed_url, url, display_title)
        elif is_video_thumb:
            fragment_html = _build_thumb_card_html(url, display_title, parsed.netloc)
        else:
            fragment_html = _build_link_card_html(url, display_title, parsed.netloc)

        replacement = BeautifulSoup(fragment_html, 'html.parser')
        # Avoid invalid nesting when <a href> was the sole child of <p>
        parent = anchor.parent
        if parent and parent.name == 'p' and len([c for c in parent.contents if str(c).strip()]) == 1:
            parent.replace_with(replacement)
        else:
            anchor.replace_with(replacement)
        changed = True

    return str(soup) if changed else html_content
