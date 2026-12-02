import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

from qiniu_comfy.qiniu_maas import client
QiniuClient = client.QiniuClient


class TransportTest(unittest.TestCase):
    def setUp(self):
        self.client = QiniuClient("test-token")

    @patch.object(requests, "request")
    def test_routing_and_error(self, send):
        response = send.return_value
        response.status_code = 401
        response.headers = {"X-Reqid": "trace"}
        response.json.return_value = {"error": {"message": "bad test-token"}}
        with self.assertRaisesRegex(client.QiniuAPIError, r"HTTP 401.*trace.*redacted"):
            self.client.request("POST", "/bypass/openai/v1/responses", json={"model": "example"})
        self.assertFalse(send.call_args.kwargs["allow_redirects"])
        self.assertEqual(send.call_args.kwargs["headers"]["Authorization"], "Bearer test-token")
        self.assertEqual(send.call_count, 1)

    @patch.object(requests, "request")
    def test_json_errors_are_utf8_even_with_a_mislabelled_upstream(self, send):
        response = requests.Response()
        response.status_code = 429
        response.encoding = "ISO-8859-1"
        response._content = '{"detail": {"msg": "模型繁忙"}}'.encode()
        response._content_consumed = True
        send.return_value = response
        with self.assertRaisesRegex(client.QiniuAPIError, "模型繁忙"):
            self.client.request("GET", "/v1/models")

    def test_unsafe_origin_and_paths(self):
        for origin in ("http://example.com", "https://example.com/v1", "https://user@example.com"):
            with self.assertRaises(ValueError):
                QiniuClient("test", origin)
        for path in ("https://elsewhere.example/file", "//evil.example/file", "/a\\b", "file"):
            with self.assertRaises(ValueError):
                self.client.request("GET", path)
        with self.assertRaises(ValueError):
            self.client.request("GET", "/", headers={"AUTHORIZATION": "secret"})

    @patch.object(client.urllib3, "HTTPSConnectionPool")
    @patch.object(client.socket, "getaddrinfo", return_value=[(2, 1, 6, "", ("8.8.8.8", 443))])
    def test_unsigned_download(self, resolve, pool):
        response = pool.return_value.urlopen.return_value
        response.status = 200
        response.stream.return_value = [b"media"]
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp, "video.mp4")
            self.client.download_to("https://cdn.example/file", p)
            self.assertEqual(p.read_bytes(), b"media")
            response.stream.side_effect = OSError("connection lost")
            with self.assertRaises(OSError):
                self.client.download_to("https://cdn.example/file", p)
            self.assertEqual(p.read_bytes(), b"media")
            self.assertEqual(list(p.parent.iterdir()), [p])
        self.assertEqual(pool.call_args.args, ("8.8.8.8", 443))
        self.assertEqual(pool.call_args.kwargs["server_hostname"], "cdn.example")
        self.assertEqual(pool.return_value.urlopen.call_args.kwargs["headers"], {"Host": "cdn.example"})

    def test_nested_errors(self):
        self.assertEqual(client._error_detail({"detail": [{"msg": "field required"}]}), "field required")

    @patch.object(client.socket, "getaddrinfo", return_value=[(2, 1, 6, "", ("127.0.0.1", 80))])
    def test_private_download_address(self, resolve):
        with self.assertRaisesRegex(ValueError, "public host"):
            self.client.download("http://cdn.example/file")
