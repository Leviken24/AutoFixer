"""Deeper checks in a real browser: accessibility rules, text colours, speed on a slow phone, and pictures of each page."""
import colorsys, io, json, re
from pathlib import Path
from urllib.parse import quote

AXE = (Path(__file__).resolve().parent / "vendor" / "axe.min.js").read_text("utf-8")   # axe-core by Deque, MPL-2.0, unchanged
OWN = {"html-has-lang": "lang", "html-lang-valid": "lang", "link-name": "names", "button-name": "names", "color-contrast": "contrast"}
ELSEWHERE = {"image-alt", "label", "select-name", "document-title"}   # counted by SiteCheck's own checks
RUN = """async () => { const r = await axe.run(document, {runOnly: {type: 'tag', values: ['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']}, resultTypes: ['violations'], iframes: false});
  return r.violations.map(v => ({id: v.id, impact: v.impact, help: v.help, url: v.helpUrl, nodes: v.nodes.map(n => ({at: n.target.flat(9), html: n.html.slice(0, 160), d: (n.any[0] || {}).data || null}))})) }"""
MORE = """() => ({steady: [...document.images].filter(i => { const r = i.getBoundingClientRect(); return r.width > 1 && !(i.hasAttribute('width') && i.hasAttribute('height')) && !(i.currentSrc || i.src).startsWith('data:') }).length,
  share: document.querySelector('meta[property="og:title"]') ? 0 : 1})"""
# Which style rule gives an element its text colour.
WHO = """list => { const all = [], num = s => { const x = s.replace(/:not\\(|:is\\(/g, ' ').replace(/::[\\w-]+/g, ''); return (x.match(/#[\\w-]+/g) || []).length * 1e4 + (x.match(/\\.[\\w-]+|\\[|:(?!:)[\\w-]+/g) || []).length * 100 + (x.match(/(^|[\\s>+~,])[a-z][\\w-]*/gi) || []).length };
  const walk = (rules, sheet) => { for (const r of rules) { if (r.media && !matchMedia(r.media.mediaText).matches) continue;
    if (r.selectorText && r.style && r.style.color) all.push({r, sheet}); if (r.cssRules && r.cssRules.length) walk(r.cssRules, sheet) } };
  for (const s of document.styleSheets) { try { walk(s.cssRules, s) } catch (e) {} }
  return list.map(x => { let el; try { el = document.querySelector(x.at) } catch (e) {} for (; el; el = el.parentElement) {
    if (el.style && el.style.color) return {...x, inline: true};
    let best = null; all.forEach((a, i) => { for (const p of a.r.selectorText.split(/,(?![^(]*\\))/)) { let ok = false; try { ok = el.matches(p) } catch (e) {} if (!ok) continue;
      const w = (a.r.style.getPropertyPriority('color') ? 1e8 : 0) + num(p) + i / 1e5; if (!best || w > best.w) best = {w, a} } });
    if (best) return {...x, rule: best.a.r.selectorText, href: best.a.sheet.href || ''} }
    return {...x} }) }"""


def axe(page):
    """(problems per fix, everything found, text colours that are hard to read)."""
    try:
        page.evaluate(AXE + ";0")
        found = page.evaluate(RUN)
    except Exception:
        return None
    bad, rules, pale = dict(lang=0, names=0, contrast=0, other=0), [], []
    for v in found:
        n = len(v["nodes"])
        rules.append(dict(id=v["id"], impact=v["impact"], help=v["help"], url=v["url"], count=n, html=v["nodes"][0]["html"]))
        if v["id"] not in ELSEWHERE:
            bad[OWN.get(v["id"], "other")] += n
        if v["id"] == "color-contrast":
            pale = [dict(at=x["at"][0], fg=x["d"]["fgColor"], bg=x["d"]["bgColor"], need=float(x["d"]["expectedContrastRatio"].split(":")[0]))
                    for x in v["nodes"] if x["d"] and x["d"].get("fgColor") and x["d"].get("bgColor") and len(x["at"]) == 1]
    return bad, rules, page.evaluate(WHO, pale) if pale else []


# ---- colours

def rgb(h):
    h = h.lstrip("#")
    h = "".join(c * 2 for c in h) if len(h) == 3 else h
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def ratio(a, b):
    def lum(c):
        r, g, b = (x / 255 / 12.92 if x / 255 <= .04045 else ((x / 255 + .055) / 1.055) ** 2.4 for x in c)
        return .2126 * r + .7152 * g + .0722 * b
    x, y = sorted((lum(a), lum(b)), reverse=True)
    return (x + .05) / (y + .05)


def readable(pairs):
    """The closest colour, with the same hue, that is easy to read on every background. None if there is none."""
    h, l, s = colorsys.rgb_to_hls(*(x / 255 for x in rgb(pairs[0]["fg"])))
    best = None
    for i in range(101):
        c = tuple(round(x * 255) for x in colorsys.hls_to_rgb(h, i / 100, s))
        if all(ratio(c, rgb(p["bg"])) >= p["need"] + .05 for p in pairs) and (best is None or abs(i / 100 - l) < best[0]):
            best = (abs(i / 100 - l), c)
    return "#%02x%02x%02x" % best[1] if best else None


def tidy(sel):
    sel = re.sub(r"\s+", " ", re.sub(r"/\*.*?\*/", "", sel, flags=re.S)).strip().lower().replace('"', "").replace("'", "")
    return re.sub(r"\s*([>+~,])\s*", r"\1", sel)


def recolor(css, rule, colour):
    """Change the text colour in one rule of a style sheet, or return it unchanged."""
    hit, blank = None, re.sub(r"/\*.*?\*/", lambda m: " " * len(m[0]), css, flags=re.S)
    for m in re.finditer(r"([^{};]+)\{([^{}]*)\}", blank):
        if tidy(m[1]) == tidy(rule):
            for c in re.finditer(r"(?<![-\w])color\s*:\s*([^;}!]+?)(?=\s*(?:!|;|$))", m[2], re.I):
                hit = (m.start(2) + c.start(1), m.start(2) + c.end(1))
    return css[:hit[0]] + colour + css[hit[1]:] if hit else css


def groups(looks):
    """{(style sheet address, rule): colours to solve together}, and notes on text that needs a person."""
    out, hand = {}, set()
    for page, l in looks.items():
        for x in l.get("pale", ()):
            if x.get("rule"):
                out.setdefault((x["href"], x["rule"], page if not x["href"] else ""), []).append(x)
            else:
                hand.add(x["at"])
    return out, hand


# ---- pictures of a page

HIDE = "#pc-box,#pc-open{display:none!important}*,*::before,*::after{animation:none!important;transition:none!important;caret-color:transparent!important}"
SCROLL = "async () => { for (let y = 0; y < Math.min(document.documentElement.scrollHeight, 6000); y += 700) { scrollTo(0, y); await new Promise(r => setTimeout(r, 40)) } scrollTo(0, 0); await Promise.race([Promise.all([...document.images].map(i => i.decode().catch(() => 0))), new Promise(r => setTimeout(r, 2500))]) }"


CALM = """async () => { const t0 = performance.now(), end = Math.min(document.documentElement.scrollHeight, 8000), rest = ms => new Promise(r => setTimeout(r, ms));
  for (let y = 0; y < end; y += 600) { scrollTo(0, y); await rest(50) } scrollTo(0, 0);
  const busy = () => document.getAnimations().some(a => a.playState === 'running' && a.effect && a.effect.getComputedTiming().endTime !== Infinity);
  for (let last = null, same = 0; same < 3 && performance.now() - t0 < 6000;) { await rest(200); const now = document.body.innerText; same = now === last && !busy() ? same + 1 : 0; last = now } }"""


def calm(page):
    """Wait until an opening animation or a fade-in has finished, so that every look sees the same page."""
    try:
        page.evaluate(CALM)
    except Exception:
        pass   # the page moved to another address by itself


def print_of(page):
    """A small grey copy of the whole page, without the consent banner, to see if anything moved."""
    from PIL import Image
    try:
        page.add_style_tag(content=HIDE)
        page.evaluate(SCROLL)
        h = min(page.evaluate("document.documentElement.scrollHeight"), 6000)
        im = Image.open(io.BytesIO(page.screenshot(full_page=True, clip=dict(x=0, y=0, width=1280, height=max(h, 1)), timeout=10000))).convert("L")
        return im.width, im.height, im.resize((320, max(1, im.height // 4)), Image.BOX).tobytes()
    except Exception:
        return None


def moved(a, b):
    """Share of the page that looks different, from 0 to 1. None if there is no picture to compare."""
    if not a or not b:
        return None
    if abs(a[1] - b[1]) > 3:
        return 1.0
    n = min(len(a[2]), len(b[2]))
    return sum(abs(x - y) > 20 for x, y in zip(a[2][:n], b[2][:n])) / max(n, 1)


def album(browser, base, pages, folder, name):
    """Full pictures for the report, on a computer and on a phone."""
    folder.mkdir(parents=True, exist_ok=True)
    for kind, opts in (("computer", dict(viewport=dict(width=1280, height=800))),
                       ("phone", dict(viewport=dict(width=390, height=780), is_mobile=True, has_touch=True, device_scale_factor=2))):
        ctx = browser.new_context(**opts)
        try:
            for i, p in enumerate(pages):
                g = ctx.new_page()
                g.goto(f"{base}/{quote(p)}", wait_until="load", timeout=30000)
                g.wait_for_timeout(500)
                g.evaluate(SCROLL)
                shot = g.screenshot(type="jpeg", quality=72, full_page=True, scale="css", timeout=15000)
                from PIL import Image
                im = Image.open(io.BytesIO(shot))
                if im.height > im.width * 4:
                    im = im.crop((0, 0, im.width, im.width * 4))
                im.save(folder / f"{name}-{kind}-{i}.jpg", quality=72)
                g.close()
        finally:
            ctx.close()


# ---- speed

WATCH = """window.__s={lcp:0,cls:0};new PerformanceObserver(l=>{for(const e of l.getEntries())__s.lcp=e.startTime}).observe({type:'largest-contentful-paint',buffered:true});
new PerformanceObserver(l=>{for(const e of l.getEntries())if(!e.hadRecentInput)__s.cls+=e.value}).observe({type:'layout-shift',buffered:true});"""


def speed(browser, base, page, runs=3):
    """Middle result of a few loads on an emulated slow phone: seconds until the main content shows, movement, and megabytes."""
    got = []
    for _ in range(runs):
        ctx = browser.new_context(viewport=dict(width=390, height=780), is_mobile=True, has_touch=True, device_scale_factor=2)
        try:
            g, size = ctx.new_page(), [0]
            g.add_init_script(WATCH)
            c = ctx.new_cdp_session(g)
            c.on("Network.loadingFinished", lambda e: size.__setitem__(0, size[0] + e.get("encodedDataLength", 0)))
            c.send("Network.enable")
            c.send("Network.emulateNetworkConditions", dict(offline=False, latency=150, downloadThroughput=1.6e6 / 8, uploadThroughput=750e3 / 8))
            c.send("Emulation.setCPUThrottlingRate", dict(rate=4))
            g.goto(f"{base}/{quote(page)}", wait_until="load", timeout=90000)
            g.wait_for_timeout(600)
            s = g.evaluate("window.__s")
            got.append((s["lcp"] / 1000, s["cls"], size[0] / 1e6))
        except Exception:
            return None
        finally:
            ctx.close()
    mid = lambda i: sorted(x[i] for x in got)[len(got) // 2]
    return dict(lcp=round(mid(0), 1), cls=round(mid(1), 3), mb=round(mid(2), 2))


# ---- things only a visitor would notice

UNSEEN = """async () => { const dim = e => { let o = 1; for (let x = e; x; x = x.parentElement) o *= +getComputedStyle(x).opacity; return o < .05 };
  const away = e => { for (let x = e; x && x !== document.body; x = x.parentElement) { const s = getComputedStyle(x); if (s.visibility === 'hidden' || s.pointerEvents === 'none' || /absolute|fixed/.test(s.position) || x.getAttribute('aria-hidden') === 'true' || /^(dialog|tabpanel|menu|tooltip|alert|status)$/.test(x.getAttribute('role') || '')) return true } return false };
  const out = []; for (const e of document.querySelectorAll('body *')) { if (out.length > 11) break; if (+getComputedStyle(e).opacity >= .05 || e.innerText === undefined || e.innerText.trim().length < 12 || out.some(x => x.contains(e)) || away(e)) continue;
    const r = e.getBoundingClientRect(); if (r.width > 40 && r.height > 10) out.push(e) }
  const left = []; for (const e of out) { e.scrollIntoView({block: 'center', behavior: 'instant'}); await new Promise(r => setTimeout(r, 1200)); if (e.isConnected && dim(e)) left.push(e.innerText.replace(/\\s+/g, ' ').trim().slice(0, 60)) }
  return left }"""
FILL = """f => { const set = (e, v) => { Object.getOwnPropertyDescriptor(Object.getPrototypeOf(e), 'value').set.call(e, v); e.dispatchEvent(new Event('input', {bubbles: true})); e.dispatchEvent(new Event('change', {bubbles: true})) };
  for (const e of f.elements) { if (e.disabled || e.readOnly) continue; const t = e.type;
    if (t === 'checkbox' || t === 'radio') { if (e.required && !e.checked) e.click() } else if (e.tagName === 'SELECT') { const o = [...e.options].find(o => o.value && !o.disabled); if (o) set(e, o.value) }
    else if (e.tagName === 'TEXTAREA') set(e, 'This is only a test message.'); else if (t === 'email') set(e, 'test@example.com'); else if (t === 'tel') set(e, '9876543210'); else if (t === 'number') set(e, e.min || '1'); else if (t === 'date') set(e, '2030-01-15'); else if (t === 'url') set(e, 'https://example.com'); else if (t === 'text') set(e, 'Test') }
  return f.checkValidity() }"""
CONTACT = "form:has(textarea, input[type=email], input[type=tel]):not([data-netlify]):not([netlify])"


def send(browser, base, page, n):
    """Fill in one form and press Send with the internet held back. False if the message went nowhere, None if that is unclear."""
    ctx = browser.new_context(viewport=dict(width=1280, height=800))
    try:
        p = ctx.new_page()
        p.add_init_script("window.open = () => { window.__left = 1; return null }")
        url = f"{base}/{quote(page)}"
        p.goto(url, wait_until="load", timeout=30000)
        calm(p)
        form, out = p.locator(CONTACT).nth(n), []
        box = form.element_handle(timeout=2000)
        button = box.query_selector("button[type=submit], input[type=submit], button:not([type])")
        if not button or not box.evaluate(FILL):
            return None
        path = lambda u: u.split("#")[0].split("?")[0].rstrip("/")
        here = path(p.url)

        def stop(route):
            q = route.request
            same = q.resource_type == "document" and q.method == "GET" and path(q.url) == here   # the page only loads itself again
            if not same and q.resource_type not in ("image", "font", "stylesheet", "script", "media") or q.resource_type in ("image", "script") and not q.url.startswith(base):
                out.append(q.url)
            route.abort()
        ctx.route("**/*", stop)
        ctx.set_offline(True)   # twice held: a test must never reach a real inbox
        cdp = ctx.new_cdp_session(p)
        cdp.send("Page.enable")
        cdp.on("Page.frameRequestedNavigation", lambda e: out.append(e["url"]) if re.match(r"(mailto|tel|sms|whatsapp):", e["url"]) else None)
        button.click(timeout=4000)
        p.wait_for_timeout(1500)
        try:
            out += ["window"] if p.evaluate("window.__left") else []
        except Exception:
            pass
        return bool(out)
    except Exception:
        return None
    finally:
        ctx.close()


def visitor(browser, base, pages):
    """Problems a visitor would meet that no rule list finds: a form that sends nothing, and text that never appears."""
    notes = []
    for page in pages[:5]:
        ctx, name = browser.new_context(viewport=dict(width=1280, height=800)), "/" + page
        try:
            p = ctx.new_page()
            p.goto(f"{base}/{quote(page)}", wait_until="load", timeout=30000)
            calm(p)
            forms, unseen = p.locator(CONTACT).count(), p.evaluate(UNSEEN)
        except Exception:
            continue
        finally:
            ctx.close()
        for n in range(min(forms, 3)):
            if send(browser, base, page, n) is False:
                notes.append(f"Messages may be getting lost. On {name}, we filled in the contact form and pressed Send, and the page sent nothing to anyone. Connect the form to an email or form service.")
        if unseen:
            notes.append(f"Some text on {name} never appears, even after scrolling to it: " + "; ".join(f'"{t}"' for t in unseen[:4]) + (f" and {len(unseen) - 4} more" if len(unseen) > 4 else "") + ".")
    return list(dict.fromkeys(notes))
