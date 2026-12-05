from __future__ import annotations

import json
import os
from http.cookiejar import MozillaCookieJar
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

import cloudscraper
import requests

defaultUa = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class CloudflareBypassSession:
    def __init__(
        self,
        baseUrl: str = "https://hackvshack.net",
        cookieFile: Optional[str] = None,
        proxy: Optional[str] = None,
        userAgent: str = defaultUa,
        timeout: int = 25,
    ) -> None:
        self.baseUrl = baseUrl.rstrip("/")
        self.domain = urlparse(self.baseUrl).hostname or "hackvshack.net"
        self.userAgent = userAgent
        self.timeout = timeout
        self.cookieFile = Path(
            cookieFile or os.getenv("HACKVSHACK_COOKIE_FILE") or (Path.home() / ".hackvshack_mcp_cookies.json")
        )

        self.session: requests.Session = cloudscraper.create_scraper(
            browser={"browser": "chrome", "platform": "windows", "mobile": False}
        )
        self.session.headers.update(
            {
                "User-Agent": self.userAgent,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
                "DNT": "1",
                "Upgrade-Insecure-Requests": "1",
            }
        )
        effectiveProxy = proxy or os.getenv("HACKVSHACK_PROXY")
        if effectiveProxy:
            self.session.proxies.update({"http": effectiveProxy, "https": effectiveProxy})

        self.loadCookies()

    def loadCookies(self) -> None:
        if not self.cookieFile.exists():
            return
        try:
            data = json.loads(self.cookieFile.read_text(encoding="utf-8"))
            for item in data:
                self.session.cookies.set(
                    item["name"],
                    item["value"],
                    domain=item.get("domain") or self.domain,
                    path=item.get("path") or "/",
                )
        except Exception:
            try:
                jar = MozillaCookieJar(str(self.cookieFile))
                jar.load(ignore_discard=True, ignore_expires=True)
                for cookie in jar:
                    self.session.cookies.set_cookie(cookie)
            except Exception:
                pass

    def saveCookies(self) -> None:
        try:
            self.cookieFile.parent.mkdir(parents=True, exist_ok=True)
            items = [
                {
                    "name": c.name,
                    "value": c.value,
                    "domain": c.domain,
                    "path": c.path,
                    "secure": c.secure,
                }
                for c in self.session.cookies
            ]
            self.cookieFile.write_text(json.dumps(items, indent=2), encoding="utf-8")
        except Exception:
            pass

    def clearCookies(self) -> None:
        self.session.cookies.clear()
        if self.cookieFile.exists():
            try:
                self.cookieFile.unlink()
            except Exception:
                pass

    def request(self, method: str, pathOrUrl: str, **kwargs: Any) -> requests.Response:
        url = pathOrUrl if pathOrUrl.startswith("http") else f"{self.baseUrl}{pathOrUrl}"
        kwargs.setdefault("timeout", self.timeout)
        resp = self.session.request(method, url, **kwargs)
        self.saveCookies()
        return resp

    def get(self, pathOrUrl: str, **kwargs: Any) -> requests.Response:
        return self.request("GET", pathOrUrl, **kwargs)

    def post(self, pathOrUrl: str, **kwargs: Any) -> requests.Response:
        return self.request("POST", pathOrUrl, **kwargs)
