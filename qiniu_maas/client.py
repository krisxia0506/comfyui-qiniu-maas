"""HTTP transport shared by the ComfyUI nodes."""

import ipaddress
import os
import socket
import tempfile
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests


class QiniuAPIError(RuntimeError):
    pass


def _media_url(url):
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None:
        raise ValueError("Expected a public HTTP(S) media URL")
    ips = socket.getaddrinfo(parts.hostname, parts.port, type=socket.SOCK_STREAM)
    if not ips or any(not ipaddress.ip_address(entry[4][0]).is_global for entry in ips):
        raise ValueError("Media download requires a public host")
    return url


class QiniuClient:
    def __init__(self, api_key, base_url="https://api.qnaigc.com", timeout=(15, 600)):
        if not api_key or not api_key.strip():
            raise ValueError("Set QINIU_API_KEY in the environment of the ComfyUI server.")
        origin = urlsplit(base_url)
        if (origin.scheme != "https" or not origin.hostname or origin.username is not None
                or origin.query or origin.fragment or origin.path not in {"", "/"}):
            raise ValueError("QINIU_BASE_URL must be an HTTPS origin, e.g. https://api.qnaigc.com")
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key.strip()
        self.timeout = timeout

    @classmethod
    def from_env(cls):
        return cls(os.environ.get("QINIU_API_KEY"), os.environ.get("QINIU_BASE_URL", "https://api.qnaigc.com"))

    def request(self, method, path, *, json=None, data=None, files=None, params=None, headers=None, stream=False, timeout=None):
        parsed = urlsplit(path)
        if (not path.startswith("/") or path.startswith("//") or parsed.netloc or parsed.scheme
                or parsed.fragment or "\\" in path or any(ord(c) < 32 for c in path)):
            raise ValueError("Qiniu API path must be relative to the configured origin")
        headers = dict(headers or {})
        reserved = {"authorization", "proxy-authorization", "x-api-key", "host", "cookie",
                    "content-length", "transfer-encoding", "connection"}
        if any(k.lower() in reserved for k in headers):
            raise ValueError("Credentials and transport headers are managed by the Qiniu client")
        headers["Authorization"] = f"Bearer {self._api_key}"
        # A redirect after a paid POST must never cause an automatic resubmission.
        try:
            response = requests.request(
                method, self.base_url + path, json=json, data=data, files=files, params=params,
                headers=headers, timeout=self.timeout if timeout is None else timeout, stream=stream, allow_redirects=False,
                # Explicit auth prevents requests from overriding Authorization with a netrc entry.
                auth=lambda req: req,
            )
        except requests.RequestException as exc:
            raise QiniuAPIError(f"Qiniu API connection failed ({type(exc).__name__})") from None
        if not 200 <= response.status_code < 300:
            with response:
                try:
                    body = response.json()
                except ValueError:
                    body = {}
                detail = body.get("error", body) if isinstance(body, dict) else {}
                if isinstance(detail, dict):
                    detail = detail.get("message") or detail.get("code") or detail.get("type", "")
                detail = " ".join(str(detail or "").replace(self._api_key, "[redacted]").split())[:500]
                request_id = (response.headers.get("http_x_reqid") or response.headers.get("X-Reqid")
                              or response.headers.get("X-Request-Id"))
                suffix = f" (request ID {request_id})" if request_id else ""
                raise QiniuAPIError(f"Qiniu API HTTP {response.status_code}{suffix}: {detail}".rstrip(": "))
        return response

    def _media_response(self, url):
        # Returned CDN links carry their own signature. Keep the MaaS key on its API origin.
        for _ in range(6):
            url = _media_url(url)
            try:
                response = requests.get(url, timeout=self.timeout, stream=True, allow_redirects=False,
                                        auth=lambda req: req)
            except requests.RequestException as exc:
                raise QiniuAPIError(f"Media download failed ({type(exc).__name__})") from None
            if response.is_redirect:
                with response:
                    url = urljoin(url, response.headers["Location"])
                continue
            if response.status_code == 200:
                return response
            with response:
                raise QiniuAPIError(f"Media download returned HTTP {response.status_code}")
        raise QiniuAPIError("Too many media download redirects")

    def download(self, url):
        with self._media_response(url) as response:
            return response.content

    def download_to(self, url, path):
        path = Path(path)
        with self._media_response(url) as response:
            tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
            try:
                with tmp:
                    for chunk in response.iter_content(1024 * 1024):
                        tmp.write(chunk)
                os.replace(tmp.name, path)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
        return path
