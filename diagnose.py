"""Read-only check of the IHX page open in the bot's Chrome window (start_chrome.bat).
Run it while the page shows the step the bot got stuck on:

    python diagnose.py

It clicks and types nothing. It writes diagnose.txt and diagnose.png next to this file.
"""
import json
import sys
from pathlib import Path

import yaml
from playwright.sync_api import sync_playwright

HERE = Path(__file__).parent
cfg = yaml.safe_load(open(HERE / "config.yaml", encoding="utf-8"))
port = int(cfg.get("debug_port", 9222))
# python diagnose.py 15  -> wait 15 s first, so you can switch to Chrome and open a pop-up
wait = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 0
if wait:
    import time
    print(f"Switch to the IHX Chrome window now and open the pop-up (calendar / time box). Capturing in {wait} s...")
    for s in range(wait, 0, -1):
        print(f"  {s}", end="\r", flush=True)
        time.sleep(1)
    print("  capturing   ")

JS = r"""
() => {
  const vis = e => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const desc = e => e ? (e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') +
    (typeof e.className === 'string' && e.className ? '.' + e.className.trim().split(/\s+/).slice(0, 4).join('.') : '') +
    ' "' + (e.textContent || '').trim().slice(0, 40) + '"') : null;
  const buttons = [...document.querySelectorAll('button, [role=button]')].filter(vis).map(b => {
    const r = b.getBoundingClientRect();
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    const top = document.elementFromPoint(cx, cy);
    return { text: (b.textContent || '').trim().slice(0, 40), aria: b.getAttribute('aria-label'),
      disabled: b.disabled || b.getAttribute('aria-disabled') === 'true' || b.classList.contains('ant-btn-disabled'),
      cls: b.className, type: b.type, inViewport: cy >= 0 && cy <= innerHeight && cx >= 0 && cx <= innerWidth,
      rect: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)],
      onTop: top === b || b.contains(top) ? 'button itself' : desc(top),
      html: b.outerHTML.slice(0, 300) };
  });
  const labels = [...document.querySelectorAll('label')].filter(vis).map(l => {
    const f = l.getAttribute('for'); const el = f ? document.getElementById(f) : null;
    return { label: l.textContent.trim().slice(0, 60), for: f, found: !!el,
      tag: el ? el.tagName.toLowerCase() + (el.type ? '[' + el.type + ']' : '') : null,
      value: el && 'value' in el ? el.value : null,
      selected: el ? ([...(el.closest('.ant-select')?.querySelectorAll('.ant-select-selection-item') || [])]
                     .map(x => x.textContent.trim()).join(', ') || null) : null };
  });
  const inputs = [...document.querySelectorAll('input, textarea')].map(i => {
    const r = i.getBoundingClientRect(); const top = vis(i) ? document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2) : null;
    return { ph: i.placeholder, id: i.id, type: i.type, visible: vis(i), readonly: i.readOnly, disabled: i.disabled,
      value: i.value, inPicker: !!i.closest('.ant-picker'), inSelect: !!i.closest('.ant-select'),
      rect: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)],
      onTop: !vis(i) ? 'hidden' : (top === i || i.contains(top) ? 'input itself' : desc(top)) };
  }).filter(x => x.visible || x.ph);
  const pickers = [...document.querySelectorAll('.ant-picker')].map(p => ({ visible: vis(p), cls: p.className, html: p.outerHTML.slice(0, 400) }));
  const errors = [...document.querySelectorAll('.ant-form-item-explain-error, .ant-form-item-explain, [role=alert]')]
    .filter(vis).map(e => e.textContent.trim()).filter(Boolean);
  const overlays = [...document.querySelectorAll('.ant-modal-wrap, .ant-select-dropdown, .ant-picker-dropdown, .ant-popover, .ant-drawer, .ant-message, .ant-notification')]
    .filter(vis).map(desc);
  return { url: location.href, scrollY, innerHeight, buttons, labels, inputs, pickers, errors, overlays };
}
"""

with sync_playwright() as pw:
    try:
        browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
    except Exception:
        sys.exit("Couldn't find the bot's Chrome window. Open it with start_chrome.bat first.")
    pages = [p for ctx in browser.contexts for p in ctx.pages if "ihx.in" in p.url]
    if not pages:
        sys.exit("No IHX tab found in the bot's Chrome window.")
    page = pages[0]
    info = page.evaluate(JS)
    # any open pop-up (calendar, dropdown): save its HTML so it can be automated
    popups = page.evaluate(r"""() => {
      const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 &&
        getComputedStyle(e).visibility !== 'hidden' && getComputedStyle(e).display !== 'none'; };
      const strip = e => { const c = e.cloneNode(true); c.querySelectorAll('svg').forEach(s => s.replaceWith('[icon]')); return c.outerHTML; };
      const out = [];
      // IHX's own calendar: climb from its Apply button to the box holding both month panels
      const apply = [...document.querySelectorAll('.datepicker-apply, button')].find(b => /^\s*Apply\s*$/.test(b.textContent) && vis(b));
      if (apply) {
        let box = apply;
        while (box.parentElement && box.querySelectorAll('[class*=datePickerCalender], [class*=Calender], [class*=calender]').length < 2
               && box.parentElement !== document.body) box = box.parentElement;
        out.push(strip(box).slice(0, 150000));
      }
      // layers drawn straight onto the page body (where pop-ups like time choosers usually live)
      for (const e of document.body.children) {
        if (e.id === 'root' || e.id === '__next' || e.tagName === 'SCRIPT' || !vis(e) && !e.querySelector('*')) continue;
        const shown = [...e.querySelectorAll('*')].some(vis);
        if (shown && !(apply && e.contains(apply))) out.push('<!-- page-level layer -->\n' + strip(e).slice(0, 30000));
      }
      // anything else that is open (dropdowns etc.)
      const sel = '.ant-picker-dropdown, .ant-select-dropdown, .ant-popover, .ant-dropdown, [class*=timePicker], [class*=time-picker], [class*=TimePicker]';
      for (const e of document.querySelectorAll(sel)) if (vis(e) && !(apply && e.contains(apply))) out.push(strip(e).slice(0, 30000));
      const picker = document.querySelector('.ant-picker-range, .ant-picker');
      return { popups: out, picker: picker ? picker.outerHTML.replace(/<svg[\s\S]*?<\/svg>/g, '[icon]').slice(0, 3000) : null };
    }""")
    (HERE / "diagnose_calendar.html").write_text(
        "<!-- date box -->\n" + (popups["picker"] or "none") + "\n\n" +
        "\n\n".join(f"<!-- open pop-up {i + 1} -->\n{h}" for i, h in enumerate(popups["popups"])) or "no pop-up open",
        encoding="utf-8")
    info["open_popups"] = len(popups["popups"])
    page.screenshot(path=str(HERE / "diagnose.png"), full_page=True)

out = json.dumps(info, indent=1, ensure_ascii=False)
(HERE / "diagnose.txt").write_text(out, encoding="utf-8")
print(out)
print(f"\nSaved diagnose.txt, diagnose.png and diagnose_calendar.html ({info['open_popups']} pop-up(s) open) - send all three.")
