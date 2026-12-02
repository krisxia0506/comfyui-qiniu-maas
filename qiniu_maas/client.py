"""HTTP transport shared by the ComfyUI nodes."""

import json as jsonlib
import ipaddress
import os
import socket
import tempfile
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit

import requests
import urllib3


class QiniuAPIError(RuntimeError):
    pass


def _error_detail(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return " | ".join(filter(None, (_error_detail(item) for item in value[:3])))
    if isinstance(value, dict):
        for key in ("error", "detail", "message", "msg", "code", "type"):
            if key in value:
                result = _error_detail(value[key])
                if result:
                    return result
    if isinstance(value, (int, float)):
        return str(value)
    return ""


def _open_media(url, timeout):
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None:
        raise ValueError("Expected a public HTTP(S) media URL")
    secure = parts.scheme == "https"
    port = parts.port or (443 if secure else 80)
    try:
        addresses = socket.getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)
    except OSError:
        raise QiniuAPIError("Could not resolve the media host") from None
    ips = list(dict.fromkeys(entry[4][0] for entry in addresses))
    if not ips or any(not ipaddress.ip_address(ip).is_global for ip in ips):
        raise ValueError("Media download requires a public host")
    target = requests.utils.requote_uri(urlunsplit(("", "", parts.path or "/", parts.query, "")))
    for ip in ips:
        # Connect to the address we checked, retaining the original TLS name and HTTP host.
        if secure:
            pool = urllib3.HTTPSConnectionPool(ip, port, server_hostname=parts.hostname,
                assert_hostname=parts.hostname, cert_reqs="CERT_REQUIRED", ca_certs=requests.certs.where())
        else:
            pool = urllib3.HTTPConnectionPool(ip, port)
        try:
            response = pool.urlopen("GET", target, headers={"Host": parts.netloc}, retries=False,
                timeout=urllib3.Timeout(connect=timeout[0], read=timeout[1]), redirect=False, preload_content=False)
            return pool, response
        except urllib3.exceptions.HTTPError:
            pool.close()
    raise QiniuAPIError("Could not connect to the media host")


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
                    body = jsonlib.loads(response.content) if isinstance(response.content, bytes) else response.json()
                except ValueError:
                    body = {}
                detail = " ".join(_error_detail(body).replace(self._api_key, "[redacted]").split())[:500]
                request_id = (response.headers.get("http_x_reqid") or response.headers.get("X-Reqid")
                              or response.headers.get("X-Request-Id"))
                suffix = f" (request ID {request_id})" if request_id else ""
                raise QiniuAPIError(f"Qiniu API HTTP {response.status_code}{suffix}: {detail}".rstrip(": "))
        return response

    @contextmanager
    def _media_response(self, url):
        # Signed CDN links have their own authentication. Validate every redirect target.
        for _ in range(6):
            pool, response = _open_media(url, self.timeout)
            try:
                if response.status in {301, 302, 303, 307, 308} and response.headers.get("Location"):
                    url = urljoin(url, response.headers["Location"])
                    continue
                if response.status != 200:
                    raise QiniuAPIError(f"Media download returned HTTP {response.status}")
                yield response
                return
            except urllib3.exceptions.HTTPError as exc:
                raise QiniuAPIError(f"Media transfer failed ({type(exc).__name__})") from None
            finally:
                response.close()
                pool.close()
        raise QiniuAPIError("Too many media download redirects")

    def download(self, url):
        with self._media_response(url) as response:
            return response.read()

    def download_to(self, url, path):
        path = Path(path)
        with self._media_response(url) as response:
            tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
            try:
                with tmp:
                    for chunk in response.stream(1024 * 1024):
                        tmp.write(chunk)
                os.replace(tmp.name, path)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
        return path
