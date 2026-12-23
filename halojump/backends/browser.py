"""Browser backend: reads the page's structure (not pixels) through Playwright.

Uses its own Chromium profile at ~/.halojump/browser so sign-ins persist
between runs. Works on macOS, Windows and Linux.
"""

from __future__ import annotations

import re
from pathlib import Path

from ..screenmap import Element, ScreenMap, short_role
from .base import Backend, Shot, normalize_key

# Collects visible, interactive elements in one pass through the page and tags
# each with data-halojump-idx so actions can find it again.
COLLECT_JS = r"""
() => {
  const SEL = 'a[href],button,input:not([type=hidden]),textarea,select,summary,[role=button],[role=link],' +
    '[role=checkbox],[role=radio],[role=tab],[role=menuitem],[role=option],[role=switch],[role=textbox],' +
    '[role=combobox],[role=searchbox],[contenteditable=""],[contenteditable=true],[onclick],h1,h2,h3';
  const vw = innerWidth, vh = innerHeight;
  const out = [];
  const labelFor = (el) => {
    const aria = el.getAttribute('aria-label');
    if (aria) return aria;
    const by = el.getAttribute('aria-labelledby');
    if (by) { const t = by.split(/\s+/).map(i => document.getElementById(i)?.innerText || '').join(' ').trim(); if (t) return t; }
    if (el.id) { const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]'); if (l?.innerText.trim()) return l.innerText; }
    const wrap = el.closest('label'); if (wrap && wrap !== el && wrap.innerText.trim()) return wrap.innerText;
    if (el.tagName === 'INPUT' && ['submit','button','reset'].includes(el.type)) return el.value;
    return el.placeholder || el.innerText || el.title || el.alt || el.getAttribute('name') || el.value || '';
  };
  const regionFor = (el) => {
    const box = el.closest('dialog,[role=dialog],[aria-modal=true],form,nav,header,footer,aside,main,section,[role=region]');
    if (!box) return '';
    const name = box.getAttribute('aria-label') || box.querySelector('h1,h2,h3,legend')?.innerText || '';
    const kind = box.matches('dialog,[role=dialog],[aria-modal=true]') ? 'dialog' : box.tagName.toLowerCase();
    return (kind + (name ? ': ' + name : '')).slice(0, 50);
  };
  let idx = 0;
  for (const el of document.querySelectorAll(SEL)) {
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2 || r.bottom < 0 || r.right < 0 || r.top > vh || r.left > vw) continue;
    const st = getComputedStyle(el);
    if (st.visibility === 'hidden' || st.display === 'none' || +st.opacity === 0) continue;
    let role = el.getAttribute('role') || el.tagName.toLowerCase();
    if (role === 'a') role = 'link';
    if (role === 'input') role = ({checkbox:'checkbox', radio:'radio', range:'slider', search:'searchbox',
      submit:'button', button:'button', reset:'button', password:'AXSecureTextField'})[el.type] || 'textbox';
    if (/^h[1-3]$/.test(role)) role = 'heading';
    if (el.isContentEditable && role === el.tagName.toLowerCase()) role = 'textbox';
    if (role === 'summary' || role === 'div' || role === 'span' || role === 'li' || role === 'img') role = 'button';
    let value = '';
    if (el.type === 'checkbox' || el.type === 'radio') value = el.checked ? 'checked' : '';
    else if (el.getAttribute('aria-checked')) value = el.getAttribute('aria-checked') === 'true' ? 'checked' : '';
    else if (el.type === 'password') value = el.value ? '••••' : '';
    else if (['INPUT','TEXTAREA','SELECT'].includes(el.tagName)) value = el.value || '';
    else if (el.isContentEditable) value = el.innerText.slice(0, 80);
    el.setAttribute('data-halojump-idx', String(idx));
    out.push({ idx: idx++, role, label: labelFor(el).replace(/\s+/g, ' ').trim().slice(0, 80), value: value.slice(0, 80),
      x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height),
      region: regionFor(el), focused: document.activeElement === el,
      enabled: !(el.disabled || el.getAttribute('aria-disabled') === 'true') });
    if (idx >= 400) break;
  }
  // Short visible text (status lines, alerts, message snippets) so the planner can check results.
  let texts = 0;
  for (const el of document.querySelectorAll('[role=alert],[role=status],[aria-live],p,li,td,dd,blockquote')) {
    if (texts >= 60) break;
    if (el.closest('[data-halojump-idx]') || el.querySelector('[data-halojump-idx]')) continue;
    const t = (el.innerText || '').replace(/\s+/g, ' ').trim();
    if (!t || t.length > 200) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2 || r.bottom < 0 || r.top > vh) continue;
    out.push({ idx: -1, role: 'text', label: t.slice(0, 160), value: '', x: Math.round(r.left), y: Math.round(r.top),
      w: Math.round(r.width), h: Math.round(r.height), region: regionFor(el), focused: false, enabled: true });
    texts++;
  }
  return { title: document.title, url: location.href, elements: out };
}
"""

KEYMAP = {
    "cmd": "Meta",
    "ctrl": "Control",
    "alt": "Alt",
    "shift": "Shift",
    "enter": "Enter",
    "tab": "Tab",
    "escape": "Escape",
    "space": " ",
    "delete": "Backspace",
    "up": "ArrowUp",
    "down": "ArrowDown",
    "left": "ArrowLeft",
    "right": "ArrowRight",
}


class BrowserBackend(Backend):
    name = "browser"

    def __init__(self, start_url: str = "about:blank", headless: bool = False, profile: str | None = None):
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        profile_dir = Path(profile or Path.home() / ".halojump" / "browser")
        profile_dir.mkdir(parents=True, exist_ok=True)
        self.ctx = self._pw.chromium.launch_persistent_context(
            str(profile_dir), headless=headless, viewport={"width": 1280, "height": 800}
        )
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        if start_url and start_url != "about:blank":
            self.open(start_url)

    def _sync_page(self) -> None:
        # Follow new tabs the agent opened.
        pages = [p for p in self.ctx.pages if not p.is_closed()]
        if (
            pages
            and self.page not in pages
            or pages
            and pages[-1] is not self.page
            and pages[-1].url not in ("about:blank", "")
        ):
            self.page = pages[-1]

    def snapshot(self, previous: ScreenMap | None = None) -> ScreenMap:
        self._sync_page()
        try:
            data = self.page.evaluate(COLLECT_JS)
        except Exception:  # page navigating: try once more after it settles
            self.page.wait_for_load_state("domcontentloaded")
            data = self.page.evaluate(COLLECT_JS)
        elements = []
        for d in data["elements"]:
            role = short_role(d["role"])
            if not d["label"] and role not in {"field", "area", "combo", "check"}:
                continue
            elements.append(
                Element(
                    role=role,
                    label=d["label"],
                    value=d["value"],
                    bbox=(d["x"], d["y"], d["w"], d["h"]),
                    region=d["region"],
                    focused=d["focused"],
                    enabled=d["enabled"],
                    handle=d["idx"],
                    web=True,
                )
            )
        screen = ScreenMap("browser", data["title"] or data["url"], elements, previous)
        screen.url = data["url"]
        return screen

    def _loc(self, el: Element):
        return self.page.locator(f'[data-halojump-idx="{el.handle}"]').first

    def click(self, el: Element) -> None:
        # Fast path (~3 ms): a direct mouse click, after checking the element is
        # really the thing under that point. Otherwise Playwright's careful click (~40 ms).
        x, y = el.center
        try:
            hit = self.page.evaluate(
                "([x, y, i]) => { const t = document.elementFromPoint(x, y);"
                " const el = document.querySelector('[data-halojump-idx=\"' + i + '\"]');"
                " return !!(t && el && (t === el || el.contains(t))); }",
                [x, y, el.handle],
            )
        except Exception:
            hit = False
        if hit:
            self.page.mouse.click(x, y)
        else:
            self._loc(el).click(timeout=3000)

    def type_text(self, el: Element | None, text: str) -> None:
        if el is None:
            self.page.keyboard.type(text)
            return
        loc = self._loc(el)
        try:
            loc.fill(text, timeout=3000)
        except Exception:  # contenteditable or custom widget
            loc.click(timeout=3000)
            self.page.keyboard.type(text)

    def press(self, key: str) -> None:
        parts = [KEYMAP.get(p, p.upper() if len(p) == 1 else p) for p in normalize_key(key)]
        self.page.keyboard.press("+".join(parts))

    def scroll(self, direction: str) -> None:
        dx, dy = {"up": (0, -600), "down": (0, 600), "left": (-600, 0), "right": (600, 0)}.get(direction, (0, 600))
        self.page.mouse.wheel(dx, dy)

    def open(self, target: str) -> None:
        url = target.strip()
        if not re.match(r"^[a-z]+://", url):
            url = (
                "https://" + url
                if re.match(r"^[\w.-]+\.[a-z]{2,}(/.*)?$", url)
                else "https://duckduckgo.com/?q=" + url.replace(" ", "+")
            )
        self.page.goto(url, wait_until="domcontentloaded")

    def screenshot(self) -> Shot | None:
        self._sync_page()
        data = self.page.screenshot(type="jpeg", quality=60)
        vp = self.page.viewport_size or {"width": 1280, "height": 800}
        return Shot(data, vp["width"], vp["height"])

    def click_at(self, x: float, y: float, shot: Shot) -> None:
        sx, sy = shot.to_screen(x, y)
        self.page.mouse.click(sx, sy)

    def close(self) -> None:
        try:
            self.ctx.close()
        finally:
            self._pw.stop()
