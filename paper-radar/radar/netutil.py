from __future__ import annotations

import socket
import ssl
import time
import urllib.error
import urllib.request

from . import __version__

USER_AGENT = f"paper-radar/{__version__} (personal research tool; python-urllib)"

SSL_HINT = (
    "HTTPS 证书校验失败。如果你在 Mac 上用的是 python.org 安装的 Python，"
    "请打开「应用程序 → Python 3.x」文件夹，双击运行 Install Certificates.command，然后重试。"
)


class RadarNetworkError(RuntimeError):
    pass


def _is_ssl_error(err: BaseException) -> bool:
    if isinstance(err, ssl.SSLError):
        return True
    reason = getattr(err, "reason", None)
    return isinstance(reason, ssl.SSLError)


def http_get(url: str, timeout: float = 40, retries: int = 3, backoff: float = 4.0) -> bytes:
    """GET with retries on transient failures. Raises RadarNetworkError with a readable message."""
    last: BaseException | None = None
    for attempt in range(retries):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                time.sleep(backoff * (attempt + 1))
                continue
            raise RadarNetworkError(f"HTTP {e.code}：{url}") from e
        except (urllib.error.URLError, socket.timeout, ConnectionError, ssl.SSLError) as e:
            if _is_ssl_error(e):
                raise RadarNetworkError(SSL_HINT) from e
            last = e
            if attempt < retries - 1:
                time.sleep(backoff * (attempt + 1))
                continue
    raise RadarNetworkError(f"网络请求失败（{last}）：{url}")
