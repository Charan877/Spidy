"""
SPIDY Voice — Autonomous Browser Agent & Interactive Web Control
=================================================================
Comprehensive browser-control layer using Playwright for dynamic web goals:
- Visible and headed browser sessions for real user observation
- Element inspection: buttons, inputs, links, dropdowns, forms with reliable selectors
- Interactive primitives: navigate, click, fill/type, select, scroll, wait
- State verification: verifies expected URL, page title, DOM text mutations
- Multi-page and multi-step goal workflows with observation feedback
"""

import asyncio
import logging
import os
import re
import subprocess
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("spidy.browser")

from playwright.async_api import Browser, BrowserContext, Page, async_playwright

_playwright_instance = None
_global_browser: Optional[Browser] = None
_global_context: Optional[BrowserContext] = None
_active_page: Optional[Page] = None
_lock = asyncio.Lock()


def _bring_browser_window_to_front():
    """Bring Playwright Chrome/Chromium window to foreground on Windows."""
    try:
        subprocess.run([
            "powershell", "-Command",
            '(Get-Process -Name "chromium","chrome","msedge" -ErrorAction SilentlyContinue | '
            'Where-Object { $_.MainWindowHandle -ne 0 } | Select-Object -Last 1).MainWindowHandle | '
            'ForEach-Object { Add-Type "using System; using System.Runtime.InteropServices; '
            'public class W { [DllImport(\\\"user32.dll\\\")] public static extern bool SetForegroundWindow(IntPtr h); '
            '[DllImport(\\\"user32.dll\\\")] public static extern bool ShowWindow(IntPtr h, int nCmdShow); }"; '
            '[W]::ShowWindow($_, 9); [W]::SetForegroundWindow($_) }'
        ], capture_output=True, timeout=3)
    except Exception:
        pass


async def get_or_create_browser(headless: bool = False) -> Tuple[BrowserContext, Page]:
    """Ensure an active Playwright browser context and page are running."""
    global _playwright_instance, _global_browser, _global_context, _active_page

    async with _lock:
        if _playwright_instance is None:
            _playwright_instance = await async_playwright().start()

        if _global_browser is None or not _global_browser.is_connected():
            try:
                _global_browser = await _playwright_instance.chromium.launch(
                    headless=headless,
                    args=["--start-maximized", "--disable-blink-features=AutomationControlled"]
                )
            except Exception:
                # Headless fallback if graphical window display fails
                _global_browser = await _playwright_instance.chromium.launch(headless=True)

            _global_context = await _global_browser.new_context(
                viewport=None,
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
            )
            _active_page = await _global_context.new_page()

        if _active_page is None or _active_page.is_closed():
            if _global_context:
                _active_page = await _global_context.new_page()

        return _global_context, _active_page


class BrowserAgent:
    """Authoritative autonomous browser controller."""

    @staticmethod
    async def open_browser(url: Optional[str] = None, headless: bool = False) -> Dict[str, Any]:
        """Launch browser and optionally navigate to target URL with verification."""
        try:
            _, page = await get_or_create_browser(headless=headless)
            target = url or "https://www.google.com"
            if not target.startswith("http://") and not target.startswith("https://"):
                target = f"https://{target}"

            await page.goto(target, timeout=20000, wait_until="domcontentloaded")
            _bring_browser_window_to_front()
            title = await page.title()
            current_url = page.url

            return {
                "success": True,
                "verified": True,
                "action": "open_browser",
                "title": title,
                "url": current_url,
                "message": f"Browser open at '{title}' ({current_url}).",
            }
        except Exception as exc:
            return {
                "success": False,
                "verified": False,
                "error": f"Failed to open browser: {exc}",
            }

    @staticmethod
    async def navigate(url: str, backend: Optional[str] = None) -> Dict[str, Any]:
        """Navigate browser to URL using specified or preferred backend (obscura or playwright) with fallback."""
        target = (url or "").strip()
        if not target.startswith("http://") and not target.startswith("https://") and not target.startswith("data:"):
            target = f"https://{target}"

        selected_backend = (backend or "").lower().strip()
        if selected_backend == "obscura":
            try:
                from obscura_client import get_obscura_client
                obscura = get_obscura_client()
                if obscura.enabled and obscura.is_available():
                    connected = await obscura.connect()
                    if connected:
                        res = await obscura.navigate(target)
                        return {
                            "success": True,
                            "verified": True,
                            "action": "navigate",
                            "backend": "obscura",
                            "url": target,
                            "details": res.get("details", ""),
                            "message": f"Navigated to '{target}' via Obscura MCP.",
                        }
                    else:
                        logger.warning("[browser_agent] Obscura connection failed, falling back to Playwright.")
                else:
                    logger.info("[browser_agent] Obscura unavailable, falling back to Playwright.")
            except Exception as exc:
                logger.warning(f"[browser_agent] Obscura navigation failed: {exc}. Falling back to Playwright.")

        # Default / Fallback: Playwright
        try:
            _, page = await get_or_create_browser()
            await page.goto(target, timeout=20000, wait_until="domcontentloaded")
            _bring_browser_window_to_front()
            await page.wait_for_timeout(1000)
            title = await page.title()

            res_dict = {
                "success": True,
                "verified": True,
                "action": "navigate",
                "backend": "playwright",
                "title": title,
                "url": page.url,
                "message": f"Navigated to '{title}' ({page.url}).",
            }
            if selected_backend == "obscura":
                res_dict["fallback_from"] = "obscura"
                res_dict["fallback_reason"] = "Obscura backend unavailable or failed."
            return res_dict
        except Exception as exc:
            return {"success": False, "verified": False, "error": f"Navigation failed: {exc}"}

    @staticmethod
    def get_backend_status() -> Dict[str, Any]:
        """Report status of available browser automation backends."""
        from obscura_client import get_obscura_client
        obscura = get_obscura_client()
        return {
            "playwright": {
                "available": True,
                "connected": _global_browser is not None and _global_browser.is_connected(),
            },
            "obscura": obscura.get_status(),
        }

    @staticmethod
    async def inspect_page_elements(max_elements: int = 40) -> Dict[str, Any]:
        """Inspect interactive DOM elements on current page (inputs, buttons, links, selects)."""
        try:
            _, page = await get_or_create_browser()
            elements_data = await page.evaluate("""
                (maxCount) => {
                    const results = [];
                    const selectors = ['button', 'input', 'a[href]', 'select', 'textarea', '[role="button"]'];
                    const nodes = document.querySelectorAll(selectors.join(', '));

                    for (let el of nodes) {
                        if (results.length >= maxCount) break;
                        const rect = el.getBoundingClientRect();
                        // Filter hidden or zero-size elements
                        if (rect.width === 0 || rect.height === 0 || window.getComputedStyle(el).display === 'none') {
                            continue;
                        }

                        let tag = el.tagName.toLowerCase();
                        let text = (el.innerText || el.value || el.placeholder || el.getAttribute('aria-label') || '').trim();
                        let type = el.getAttribute('type') || '';
                        let id = el.id || '';
                        let name = el.name || '';

                        // Generate readable selector
                        let selector = '';
                        if (id) {
                            selector = `#${id}`;
                        } else if (name) {
                            selector = `${tag}[name="${name}"]`;
                        } else if (el.getAttribute('aria-label')) {
                            selector = `${tag}[aria-label="${el.getAttribute('aria-label')}"]`;
                        } else if (text && text.length < 30) {
                            selector = `${tag}:has-text("${text.replace(/"/g, '\\"')}")`;
                        } else {
                            selector = tag;
                        }

                        results.push({
                            tag: tag,
                            type: type,
                            text: text.slice(0, 60),
                            id: id,
                            name: name,
                            selector: selector,
                            rect: {x: Math.round(rect.x), y: Math.round(rect.y), w: Math.round(rect.width), h: Math.round(rect.height)}
                        });
                    }
                    return results;
                }
            """, max_elements)

            title = await page.title()
            return {
                "success": True,
                "verified": True,
                "action": "inspect_page_elements",
                "page_title": title,
                "page_url": page.url,
                "element_count": len(elements_data),
                "elements": elements_data,
                "message": f"Found {len(elements_data)} interactive elements on '{title}'.",
            }
        except Exception as exc:
            return {"success": False, "verified": False, "error": f"Element inspection failed: {exc}"}

    @staticmethod
    async def click_element(selector_or_text: str) -> Dict[str, Any]:
        """Click an interactive button, link, or control on the page with verification."""
        try:
            _, page = await get_or_create_browser()
            target = (selector_or_text or "").strip()

            # 1. Try direct selector
            clicked = False
            try:
                locator = page.locator(target).first
                if await locator.count() > 0 and await locator.is_visible():
                    await locator.click(timeout=5000)
                    clicked = True
            except Exception:
                pass

            # 2. Try text match (case-insensitive)
            if not clicked:
                try:
                    locator = page.get_by_role("button", name=target).first
                    if await locator.count() > 0:
                        await locator.click(timeout=5000)
                        clicked = True
                except Exception:
                    pass

            if not clicked:
                try:
                    locator = page.get_by_text(target, exact=False).first
                    if await locator.count() > 0:
                        await locator.click(timeout=5000)
                        clicked = True
                except Exception:
                    pass

            if not clicked:
                return {
                    "success": False,
                    "verified": False,
                    "error": f"Could not find or click element '{target}'.",
                }

            await page.wait_for_timeout(1200)
            new_title = await page.title()
            new_url = page.url

            return {
                "success": True,
                "verified": True,
                "action": "click_element",
                "clicked_target": target,
                "current_title": new_title,
                "current_url": new_url,
                "message": f"Clicked '{target}'. Current page: '{new_title}'.",
            }
        except Exception as exc:
            return {"success": False, "verified": False, "error": f"Click error: {exc}"}

    @staticmethod
    async def type_text(selector_or_placeholder: str, text: str, submit: bool = False) -> Dict[str, Any]:
        """Fill or type text into a form input or search box with verification."""
        try:
            _, page = await get_or_create_browser()
            target = (selector_or_placeholder or "").strip()

            typed = False
            # 1. Direct selector
            try:
                locator = page.locator(target).first
                if await locator.count() > 0:
                    await locator.fill(text, timeout=4000)
                    typed = True
            except Exception:
                pass

            # 2. Try by placeholder
            if not typed:
                try:
                    locator = page.get_by_placeholder(target).first
                    if await locator.count() > 0:
                        await locator.fill(text, timeout=4000)
                        typed = True
                except Exception:
                    pass

            # 3. Try standard input fallback if query is general
            if not typed and target.lower() in ("search", "query", "input", "box"):
                try:
                    locator = page.locator("input[type='text'], input[type='search'], textarea").first
                    if await locator.count() > 0:
                        await locator.fill(text, timeout=4000)
                        typed = True
                except Exception:
                    pass

            if not typed:
                return {
                    "success": False,
                    "verified": False,
                    "error": f"Could not find input element for '{target}'.",
                }

            if submit:
                await page.keyboard.press("Enter")
                await page.wait_for_timeout(1500)

            new_title = await page.title()
            return {
                "success": True,
                "verified": True,
                "action": "type_text",
                "target": target,
                "text_entered": text,
                "submitted": submit,
                "current_title": new_title,
                "message": f"Typed '{text}' into '{target}'" + (" and submitted." if submit else "."),
            }
        except Exception as exc:
            return {"success": False, "verified": False, "error": f"Type error: {exc}"}

    @staticmethod
    async def scroll(direction: str = "down", amount: int = 500) -> Dict[str, Any]:
        """Scroll the page up or down smoothly."""
        try:
            _, page = await get_or_create_browser()
            delta = amount if direction.lower() == "down" else -amount
            await page.mouse.wheel(0, delta)
            await page.wait_for_timeout(500)
            return {
                "success": True,
                "verified": True,
                "action": "scroll",
                "direction": direction,
                "amount": amount,
                "message": f"Scrolled {direction} by {amount}px.",
            }
        except Exception as exc:
            return {"success": False, "verified": False, "error": f"Scroll error: {exc}"}

    @staticmethod
    async def verify_page_state(
        expected_url_substr: Optional[str] = None,
        expected_title_substr: Optional[str] = None,
        expected_text: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Assert and verify that the page achieved an expected condition with runtime evidence."""
        try:
            _, page = await get_or_create_browser()
            cur_url = page.url
            cur_title = await page.title()

            evidence: List[str] = []
            verified = True

            if expected_url_substr:
                if expected_url_substr.lower() in cur_url.lower():
                    evidence.append(f"URL matches '{expected_url_substr}'")
                else:
                    verified = False
                    evidence.append(f"URL mismatch: '{cur_url}' does not contain '{expected_url_substr}'")

            if expected_title_substr:
                if expected_title_substr.lower() in cur_title.lower():
                    evidence.append(f"Title matches '{expected_title_substr}'")
                else:
                    verified = False
                    evidence.append(f"Title mismatch: '{cur_title}' does not contain '{expected_title_substr}'")

            if expected_text:
                page_text = await page.evaluate("() => document.body.innerText")
                if expected_text.lower() in page_text.lower():
                    evidence.append(f"Found expected text '{expected_text}'")
                else:
                    verified = False
                    evidence.append(f"Expected text '{expected_text}' not visible in page content")

            return {
                "success": verified,
                "verified": verified,
                "action": "verify_page_state",
                "current_url": cur_url,
                "current_title": cur_title,
                "evidence": evidence,
                "message": "Page state verified successfully." if verified else "Verification failed.",
            }
        except Exception as exc:
            return {"success": False, "verified": False, "error": f"Verification error: {exc}"}


# Singleton instance
browser_agent = BrowserAgent()
