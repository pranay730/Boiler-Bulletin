"""Read Instagram posts exposed in public HTML."""

import re
from datetime import datetime
from urllib.parse import urljoin, urlsplit
from urllib.request import urlopen

INSTAGRAM = "https://www.instagram.com"


def post_url(value):
    url = urlsplit(urljoin(INSTAGRAM, value))
    if url.scheme != "https" or url.netloc not in ("www.instagram.com", "instagram.com"):
        return None
    if not re.fullmatch(r"/(?:p|reel)/[\w-]+/?", url.path, re.ASCII):
        return None
    return INSTAGRAM + url.path.rstrip("/") + "/"


def read_page(url):
    try:
        from scrapling import Selector
    except ImportError as error:
        raise ValueError("Install Scrapling with Python 3.10 or newer to use the public HTML source.") from error

    max_bytes = 4 * 1024 * 1024
    with urlopen(url, timeout=20) as response:
        final_url = urlsplit(response.geturl())
        if final_url.hostname not in ("instagram.com", "www.instagram.com"):
            raise ValueError("Instagram redirected away from its public site.")
        if final_url.path.rstrip("/") != urlsplit(url).path.rstrip("/"):
            raise ValueError("Instagram redirected away from the requested page.")
        html = response.read(max_bytes + 1)
    if len(html) > max_bytes:
        raise ValueError("The Instagram page exceeded the HTML size limit.")
    return Selector(html)


def profile_links(account, limit):
    page = read_page(f"{INSTAGRAM}/{account}/")
    links = dict.fromkeys(
        url for href in page.css("a[href]::attr(href)").getall()
        if (url := post_url(href))
    )
    if not links:
        raise ValueError("Public profile HTML exposed no post links.")
    return list(links)[:limit]


def read_post(url):
    page = read_page(url)
    if post_url(page.css('meta[property="og:url"]::attr(content)').get() or "") != url:
        raise ValueError("Public HTML did not expose metadata for this post.")
    timestamp = page.css(
        'meta[property="article:published_time"]::attr(content), '
        'meta[itemprop="uploadDate"]::attr(content), article time::attr(datetime)'
    ).get()
    if not timestamp or datetime.fromisoformat(timestamp.replace("Z", "+00:00")).tzinfo is None:
        raise ValueError("Public HTML did not expose a dated post.")
    caption = page.css('meta[property="og:description"]::attr(content)').get() or ""
    image = page.css('meta[property="og:image"]::attr(content)').get() or ""
    image_host = urlsplit(image).hostname or ""
    if not image.startswith("https://") or not image_host.endswith((".cdninstagram.com", ".fbcdn.net")):
        image = ""
    if not (caption.strip() or image):
        raise ValueError("Public HTML did not expose a caption or image.")
    return {
        "id": url.rstrip("/").rsplit("/", 1)[1],
        "permalink": url,
        "timestamp": timestamp,
        "caption": caption,
        "media_type": "IMAGE" if image else "",
        "media_url": image,
    }
