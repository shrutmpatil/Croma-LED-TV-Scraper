"""Scrapy downloader middlewares for Croma headers, cookies, and optional Playwright 403 fallback."""

from __future__ import annotations

import asyncio
import logging
import sys
import threading
from typing import Optional

from scrapy import signals
from scrapy.http import HtmlResponse, Request, Response

logger = logging.getLogger("croma_scrapy.middlewares")


class CromaHeadersMiddleware:
    """Apply HTML or JSON Accept headers and optional CROMA_COOKIE to outgoing Scrapy requests."""

    def __init__(self, cookie: str = "", crawler=None) -> None:
        self.cookie = cookie.strip()
        self.crawler = crawler

    @classmethod
    def from_crawler(cls, crawler):
        return cls(cookie=crawler.settings.get("CROMA_COOKIE", ""), crawler=crawler)

    @staticmethod
    def parse_cookie_header(raw: str) -> dict:
        """'a=1; b=2' -> {'a': '1', 'b': '2'} (values may themselves contain '=')."""
        out = {}
        for part in raw.split(";"):
            if "=" in part:
                k, v = part.split("=", 1)
                if k.strip():
                    out[k.strip()] = v.strip()
        return out

    def process_request(self, request: Request) -> None:
        # Scrapy's CookiesMiddleware (priority 700) deletes any hand-written "Cookie" header,
        # so the cookie must be supplied via request.cookies to survive.
        if self.cookie and not request.cookies:
            request.cookies = self.parse_cookie_header(self.cookie)

        if request.meta.get("is_html_pdp"):
            request.headers["Accept"] = (
                "text/html,application/xhtml+xml,application/xml;"
                "q=0.9,image/avif,image/webp,*/*;q=0.8"
            )
            request.headers["Sec-Fetch-Dest"] = "document"
            request.headers["Sec-Fetch-Mode"] = "navigate"
            request.headers["Sec-Fetch-Site"] = "same-origin"


class _PlaywrightBrowserWorker:
    """Dedicated ProactorEventLoop thread running async Playwright safely inside Scrapy on Windows."""

    def __init__(self, user_agent: str, timeout_ms: int = 20000) -> None:
        self.user_agent = user_agent
        self.timeout_ms = timeout_ms
        self._thread: Optional[threading.Thread] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._ready = threading.Event()
        self._start_lock = threading.Lock()
        self._playwright = None
        self._browser = None
        self._page = None

    def _thread_main(self) -> None:
        if sys.platform == "win32":
            loop = asyncio.WindowsProactorEventLoopPolicy().new_event_loop()
        else:
            loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        self._ready.set()
        loop.run_forever()

        pending = asyncio.all_tasks(loop)
        for task in pending:
            task.cancel()
        if pending:
            loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        loop.close()

    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        with self._start_lock:
            if self._thread is None:
                self._ready.clear()
                self._thread = threading.Thread(
                    target=self._thread_main,
                    name="playwright-proactor-worker",
                    daemon=True,
                )
                self._thread.start()
                self._ready.wait()
        assert self._loop is not None
        return self._loop

    async def _ensure_browser(self) -> None:
        if self._page is not None:
            return
        from playwright.async_api import async_playwright

        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled"],
        )
        context = await self._browser.new_context(user_agent=self.user_agent, locale="en-IN")
        self._page = await context.new_page()
        self._page.set_default_timeout(self.timeout_ms)
        await self._page.goto("https://www.croma.com/", wait_until="domcontentloaded")
        logger.info("Initialized Playwright Chromium fallback session on www.croma.com")

    async def _async_fetch(self, url: str, is_html: bool) -> tuple[int, str]:
        await self._ensure_browser()
        assert self._page is not None
        if is_html:
            resp = await self._page.goto(url, wait_until="domcontentloaded")
            status = resp.status if resp else 0
            return status, await self._page.content()

        result = await self._page.evaluate(
            """async (targetUrl) => {
                const resp = await fetch(targetUrl, { credentials: 'include' });
                const text = await resp.text();
                return { status: resp.status, text };
            }""",
            url,
        )
        return int(result["status"]), str(result["text"])

    async def _async_close(self) -> None:
        if self._browser is not None:
            await self._browser.close()
            self._browser = None
        if self._playwright is not None:
            await self._playwright.stop()
            self._playwright = None
        self._page = None

    def fetch(self, url: str, is_html: bool) -> tuple[int, str]:
        loop = self._ensure_loop()
        return asyncio.run_coroutine_threadsafe(self._async_fetch(url, is_html), loop).result()

    def close(self) -> None:
        if self._loop is not None and self._loop.is_running():
            try:
                fut = asyncio.run_coroutine_threadsafe(self._async_close(), self._loop)
                fut.result(timeout=10)
            except Exception:
                pass
            self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None
            self._loop = None


class TlsImpersonationFallbackMiddleware:
    """On HTTP 403, re-fetch with curl_cffi, which reproduces a real Chrome TLS/HTTP2 fingerprint.

    Akamai Bot Manager fingerprints the TLS handshake (JA3/JA4), not just headers, so plain
    Scrapy/Twisted is rejected even with a perfect User-Agent. This is far lighter than a
    full browser and works on every OS. Enable with USE_TLS_IMPERSONATION=true.
    """

    def __init__(self, enabled: bool, cookie: str, timeout: int, crawler=None) -> None:
        self.enabled = enabled
        self.cookie = cookie.strip()
        self.timeout = timeout
        self.crawler = crawler
        self._session = None

    @classmethod
    def from_crawler(cls, crawler):
        s = crawler.settings
        return cls(
            enabled=bool(s.getbool("USE_TLS_IMPERSONATION", False)),
            cookie=s.get("CROMA_COOKIE", ""),
            timeout=int(s.getint("DOWNLOAD_TIMEOUT", 20)),
            crawler=crawler,
        )

    def _fetch(self, url: str, headers: dict) -> tuple:
        if self._session is None:
            from curl_cffi import requests as cc  # imported lazily: optional dependency

            self._session = cc.Session(impersonate="chrome")
            # Warm up cookies (_abck, bm_sz ...) exactly like a browser landing on the home page.
            try:
                self._session.get("https://www.croma.com/", timeout=self.timeout)
            except Exception as exc:  # warm-up failure is not fatal
                logger.warning("TLS-impersonation warm-up failed: %s", exc)
        resp = self._session.get(url, headers=headers, timeout=self.timeout)
        return resp.status_code, resp.content

    async def process_response(self, request: Request, response: Response):
        if response.status != 403 or not self.enabled or request.meta.get("_tls_retried"):
            return response
        request.meta["_tls_retried"] = True
        headers = {
            "Accept": "text/html,application/xhtml+xml,*/*" if request.meta.get("is_html_pdp")
            else "application/json, text/plain, */*",
            "Referer": "https://www.croma.com/",
            "Origin": "https://www.croma.com",
        }
        if self.cookie:
            headers["Cookie"] = self.cookie
        logger.info("HTTP 403 -> TLS-impersonation fallback | url=%s", request.url)
        try:
            status, body = await asyncio.to_thread(self._fetch, request.url, headers)
        except ImportError:
            logger.error("USE_TLS_IMPERSONATION=true but curl_cffi is missing: pip install curl_cffi")
            return response
        except Exception as exc:
            logger.warning("TLS-impersonation fallback failed for %s: %s", request.url, exc)
            return response
        if self.crawler and self.crawler.stats:
            self.crawler.stats.inc_value("tls_fallback/used")
            if status == 200:
                self.crawler.stats.inc_value("tls_fallback/succeeded")
        return HtmlResponse(url=request.url, status=status, body=body, request=request)


class PlaywrightFallbackMiddleware:
    """Optional middleware that retries HTTP 403 responses via Playwright when enabled."""

    def __init__(
        self,
        enabled: bool,
        user_agent: str,
        timeout_ms: int = 20000,
        crawler=None,
    ) -> None:
        self.enabled = enabled
        self.crawler = crawler
        self._worker: Optional[_PlaywrightBrowserWorker] = (
            _PlaywrightBrowserWorker(user_agent=user_agent, timeout_ms=timeout_ms)
            if enabled
            else None
        )

    @classmethod
    def from_crawler(cls, crawler):
        enabled = bool(crawler.settings.getbool("USE_BROWSER_FALLBACK", False))
        ua = crawler.settings.getdict("DEFAULT_REQUEST_HEADERS").get(
            "User-Agent",
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0 Safari/537.36",
        )
        timeout_ms = int(crawler.settings.getint("DOWNLOAD_TIMEOUT", 20)) * 1000
        mw = cls(enabled=enabled, user_agent=ua, timeout_ms=timeout_ms, crawler=crawler)
        crawler.signals.connect(mw.spider_closed, signal=signals.spider_closed)
        return mw

    async def process_response(self, request: Request, response: Response):
        if (
            response.status == 403
            and self.enabled
            and self._worker is not None
            and not request.meta.get("_pw_retried")
        ):
            request.meta["_pw_retried"] = True
            is_html = bool(request.meta.get("is_html_pdp"))
            logger.info("HTTP 403 -> Playwright fallback | url=%s", request.url)

            try:
                status, body = await asyncio.to_thread(self._worker.fetch, request.url, is_html)
            except ImportError:
                logger.error(
                    "Playwright fallback enabled, but 'playwright' is not installed. "
                    "Install via: pip install playwright && playwright install chromium"
                )
                return response
            except Exception as exc:
                logger.warning("Playwright fallback failed for %s: %s", request.url, exc)
                return response

            if self.crawler and self.crawler.stats:
                self.crawler.stats.inc_value("playwright_fallback/used")
            return HtmlResponse(
                url=request.url,
                status=status,
                body=body.encode("utf-8"),
                encoding="utf-8",
                request=request,
            )

        return response

    def spider_closed(self) -> None:
        if self._worker is not None:
            self._worker.close()
