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
