"""
Job Hunter Scraper — 基于 Crawl4AI 的可视化登录网页抓取服务。

特性
  - CDP 远程调试：宿主机 Chrome 连接容器内 Chromium，可视化登录后共享登录态
  - 持久化 profile：登录态保存在 volume 中，重启不丢失
  - 浏览器崩溃恢复：自动检测并重建 Chromium 实例
  - 并发控制：最多 2 个抓取任务同时运行

API
  POST /crawl/url    — 抓取单页内容，返回 Markdown
  POST /crawl/search — 搜索（需自行实现搜索引擎后端）
  GET  /health       — 健康检查
"""

import asyncio
import logging
import os
import subprocess
import time
from contextlib import asynccontextmanager
from typing import Optional

import aiohttp
from fastapi import FastAPI
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("job-hunter-scraper")

# ── Concurrency ────────────────────────────────────────────

MAX_CONTENT_LENGTH = int(os.getenv("MAX_CONTENT_LENGTH", "50000"))
_crawl_semaphore = asyncio.Semaphore(2)  # max concurrent pages
_MAX_RETRIES = 1  # browser restart retries on crash

# ── Shared browser instance ────────────────────────────────

_crawler: Optional["AsyncWebCrawler"] = None  # type: ignore[name-defined]
_cdp_chrome_proc: Optional[subprocess.Popen] = None


# ═══════════════════════════════════════════════════════════
# CDP TCP forwarder
# ═══════════════════════════════════════════════════════════

_cdp_forwarder_task: Optional[asyncio.Task] = None


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
    try:
        while True:
            data = await reader.read(65536)
            if not data:
                break
            writer.write(data)
            await writer.drain()
    except Exception:
        pass
    finally:
        try:
            writer.close()
        except Exception:
            pass


async def _cdp_tcp_forwarder(dst_host: str, dst_port: int, listen_port: int):
    """Forward TCP from 0.0.0.0:listen_port → dst_host:dst_port.

    Chromium's CDP binds only to 127.0.0.1 regardless of
    --remote-debugging-address. This forwarder makes it accessible
    from outside the container via Docker port mapping.
    """

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        try:
            other_reader, other_writer = await asyncio.open_connection(dst_host, dst_port)
            await asyncio.gather(
                _pipe(reader, other_writer),
                _pipe(other_reader, writer),
            )
        except ConnectionRefusedError:
            pass
        except Exception:
            pass

    server = await asyncio.start_server(handle, "0.0.0.0", listen_port)
    logger.info("CDP forwarder: 0.0.0.0:%d → %s:%d", listen_port, dst_host, dst_port)
    async with server:
        await server.serve_forever()


# ═══════════════════════════════════════════════════════════
# Browser lifecycle
# ═══════════════════════════════════════════════════════════


async def _ensure_crawler() -> "AsyncWebCrawler":
    """Get or create the shared crawler instance.

    When CRAWL4AI_CDP_PORT is set, starts a persistent Chromium with
    remote debugging enabled and connects Crawl4AI to it. This allows
    you to log into websites via chrome://inspect on the host and share
    the session with the crawler.
    """
    global _crawler, _cdp_chrome_proc

    if _crawler is not None:
        return _crawler

    cdp_port_str = os.getenv("CRAWL4AI_CDP_PORT", "")
    cdp_port = int(cdp_port_str) if cdp_port_str else 9222

    if not cdp_port_str:
        # Normal mode — let Crawl4AI manage its own browser
        from crawl4ai import AsyncWebCrawler

        logger.info("Creating new AsyncWebCrawler instance (no CDP)")
        _crawler = AsyncWebCrawler()
        await _crawler.__aenter__()
        logger.info("AsyncWebCrawler started")
        return _crawler

    # ── CDP mode ────────────────────────────────────────────

    # Kill any leftover Chrome from a previous failed run
    try:
        subprocess.run(
            ["pkill", "-9", "-f", "chrome.*remote-debugging"],
            capture_output=True, timeout=5,
        )
    except Exception:
        pass
    await asyncio.sleep(1)

    user_data = "/tmp/chrome-profile"

    # Clean stale profile locks
    import shutil
    if os.path.exists(user_data):
        shutil.rmtree(user_data, ignore_errors=True)
    os.makedirs(user_data, exist_ok=True)

    # Locate Playwright-installed Chromium
    import playwright  # slow import — defer

    cdp_chrome_path = _find_chrome_binary()
    if not cdp_chrome_path:
        raise RuntimeError("Chromium binary not found")

    logger.info("Starting persistent Chromium for CDP: %s", cdp_chrome_path)

    _cdp_chrome_proc = subprocess.Popen(
        [
            cdp_chrome_path,
            f"--remote-debugging-port={cdp_port}",
            f"--user-data-dir={user_data}",
            "--headless=new",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--no-first-run",
            "--window-size=1080,600",
            "--disable-gpu",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    # Wait for CDP endpoint
    cdp_http = f"http://127.0.0.1:{cdp_port}/json/version"
    for attempt in range(15):
        await asyncio.sleep(1)
        try:
            async with aiohttp.ClientSession() as s:
                async with s.get(cdp_http, timeout=aiohttp.ClientTimeout(total=2)) as r:
                    if r.status == 200:
                        logger.info("CDP endpoint ready after %ds", attempt + 1)
                        break
        except Exception:
            continue
    else:
        _cdp_chrome_proc.kill()
        raise RuntimeError("CDP endpoint not ready")

    # Connect Crawl4AI to the running Chromium
    from crawl4ai import AsyncWebCrawler, BrowserConfig

    browser_cfg = BrowserConfig(
        browser_type="chromium",
        headless=True,
        use_managed_browser=True,
        cdp_url=f"http://127.0.0.1:{cdp_port}",
        user_data_dir=user_data,
        verbose=False,
    )
    logger.info("Connecting Crawl4AI to existing Chromium CDP")
    _crawler = AsyncWebCrawler(config=browser_cfg)
    await _crawler.__aenter__()
    logger.info("AsyncWebCrawler started (CDP mode)")
    return _crawler


def _find_chrome_binary() -> Optional[str]:
    """Find the Chromium binary installed by Playwright."""
    import glob as _glob

    candidates = [
        "/root/.cache/ms-playwright/chromium-*/chrome-linux/chrome",
        os.path.expanduser("~/.cache/ms-playwright/chromium-*/chrome-linux/chrome"),
    ]
    for pattern in candidates:
        matches = sorted(_glob.glob(pattern))
        if matches:
            return matches[-1]
    return None


async def _restart_crawler() -> "AsyncWebCrawler":
    """Kill the existing browser and start fresh."""
    global _crawler, _cdp_chrome_proc

    if _cdp_chrome_proc is not None:
        try:
            _cdp_chrome_proc.kill()
            _cdp_chrome_proc.wait(timeout=5)
        except Exception:
            logger.warning("Error killing CDP Chrome", exc_info=True)
        _cdp_chrome_proc = None
    if _crawler is not None:
        try:
            await _crawler.__aexit__(None, None, None)
        except Exception:
            logger.warning("Error shutting down crawler", exc_info=True)
        _crawler = None
    return await _ensure_crawler()


def _is_browser_error(msg: str) -> bool:
    keywords = (
        "browser", "chromium", "chrome", "crash", "timeout",
        "page crashed", "navigable", "detached", "session closed",
        "context destroyed", "protocol error", "target closed",
        "websocket", "connection refused",
    )
    return any(kw in msg.lower() for kw in keywords)


# ═══════════════════════════════════════════════════════════
# FastAPI app
# ═══════════════════════════════════════════════════════════


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _crawler, _cdp_forwarder_task

    _crawler = await _ensure_crawler()

    # Start CDP forwarder
    cdp_port = os.getenv("CRAWL4AI_CDP_PORT", "")
    if cdp_port:
        fwd_port = int(os.getenv("CRAWL4AI_CDP_FWD_PORT", "9223"))
        _cdp_forwarder_task = asyncio.create_task(
            _cdp_tcp_forwarder("127.0.0.1", int(cdp_port), fwd_port),
        )

    logger.info("Scraper ready")
    yield

    if _cdp_forwarder_task:
        _cdp_forwarder_task.cancel()
        try:
            await _cdp_forwarder_task
        except asyncio.CancelledError:
            pass
    if _crawler:
        await _crawler.__aexit__(None, None, None)
        logger.info("Crawler stopped")
    if _cdp_chrome_proc is not None:
        try:
            _cdp_chrome_proc.kill()
            _cdp_chrome_proc.wait(timeout=5)
        except Exception:
            pass


app = FastAPI(title="Job Hunter Scraper", lifespan=lifespan)


# ── Models ─────────────────────────────────────────────────


class CrawlUrlRequest(BaseModel):
    url: str
    wait_ms: int = 0


class CrawlUrlResponse(BaseModel):
    url: str
    title: str = ""
    content: str = ""
    error: str = ""


# ── Endpoints ──────────────────────────────────────────────


@app.post("/crawl/url")
async def crawl_url(req: CrawlUrlRequest):
    """Fetch a single URL and return its content as Markdown."""
    _t0 = time.monotonic()
    crawler = await _ensure_crawler()

    for attempt in range(_MAX_RETRIES + 1):
        try:
            from crawl4ai.async_configs import CrawlerRunConfig
            from crawl4ai.cache_context import CacheMode

            config = CrawlerRunConfig(
                word_count_threshold=10,
                cache_mode=CacheMode.BYPASS,
                verbose=False,
            )
            async with _crawl_semaphore:
                result = await crawler.arun(url=req.url, config=config)

            if not result.success:
                if attempt < _MAX_RETRIES and _is_browser_error(result.error_message or ""):
                    logger.warning("Crawl failed, restarting browser: %s", result.error_message)
                    crawler = await _restart_crawler()
                    continue
                return CrawlUrlResponse(url=req.url, error=result.error_message or "Fetch failed")

            break

        except Exception as e:
            err = str(e)
            if attempt < _MAX_RETRIES and _is_browser_error(err):
                logger.warning("Crawl exception, restarting browser: %s", err)
                crawler = await _restart_crawler()
                continue
            return CrawlUrlResponse(url=req.url, error=err)

    title = (result.metadata.get("title") or "") if result.metadata else ""
    content = (result.markdown or "")[:MAX_CONTENT_LENGTH]

    logger.info("Crawled %s — %d chars in %.1fs", req.url, len(content), time.monotonic() - _t0)
    return CrawlUrlResponse(url=req.url, title=title, content=content)


@app.get("/health")
async def health():
    return {"status": "ok", "service": "job-hunter-scraper"}
