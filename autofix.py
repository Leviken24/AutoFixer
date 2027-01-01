"""Auto-Fixer: turns SiteCheck problems into changed files, then checks they worked.

  python autofix.py WEBSITE_FOLDER [--url https://example.in] [--out FOLDER]
  python autofix.py --proof FOLDER        check the live site after the files are uploaded

The original folder is never changed. A change is kept only if the page gets better
and nothing else gets worse; otherwise it is undone. Nothing is uploaded."""
import argparse, base64, collections, difflib, html, io, json, mimetypes, os, re, shutil, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

HERE = Path(__file__).resolve().parent
for spot in filter(None, [os.environ.get("SITECHECK"), HERE / "SiteCheck", HERE.parent / "SiteCheck", HERE.parent / "sitecheck", HERE]):
    if (Path(spot) / "scanner.py").is_file():
        sys.path.insert(0, str(spot))
        break
else:
    sys.exit("SiteCheck was not found. Put its folder beside this one, or set SITECHECK to its path.")
import app, checks, countries, fixes, scanner, store   # from SiteCheck
import patches, react

MOST, BIG, WIDE = 40, 300_000, 1920   # pages tried, bytes that make a picture heavy, widest picture kept
SKIP = {".git", "node_modules", "__pycache__", ".svn", ".idea", ".vscode"}
TEMPLATES = {".php", ".liquid", ".twig", ".jsp", ".aspx", ".erb", ".vue", ".svelte", ".astro"}
LIVE = {"https": "Secure connection", "mixed": "Files loaded without security", "headers": "Browser protections", "spf": "Email sender list", "dmarc": "Fake email protection"}
NAMES = {"trackers": "Trackers wait for consent", "form": "Privacy note beside forms", "mobile": "Phone setup", "google": "Title and description for Google",
         "labels": "Labels on form boxes", "alt": "Picture descriptions", "weight": "Lighter pictures"}
E = lambda s: html.escape(str(s), quote=True)


class Stop(Exception):
    """A plain message for the person using Auto-Fixer."""


# ---- files

def copy(src, dst):
    """Copy a website without following links out of the folder."""
    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d not in SKIP and not (Path(root) / d).is_symlink()]
        to = dst / Path(root).relative_to(src)
        to.mkdir(parents=True, exist_ok=True)
        for f in files:
            if not (Path(root) / f).is_symlink():
                shutil.copy2(Path(root) / f, to / f)


def listing(folder):
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


def listing_own(folder):
    """The same list without packages, hidden tool folders and built files."""
    out = []
    for root, dirs, files in os.walk(folder):
        r = Path(root)
        dirs[:] = sorted(d for d in dirs if d not in SKIP | {".next", "coverage"} and not (r == folder and d in react.BUILT and (r / d / "index.html").is_file()))
        out += [(r / f).relative_to(folder).as_posix() for f in files]
    return sorted(out)


def load(path):
    raw = path.read_bytes()
    for enc in ("utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            pass


def serve(folder, prefix="", spa=False):
    """Show a folder to the browser on this computer only. With spa, page addresses all open index.html."""
    root = folder.resolve()

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            path = unquote(urlparse(self.path).path)
            path = path[len(prefix):] if path.startswith(prefix + "/") else "/" if path == prefix else path
            p = (root / path.lstrip("/")).resolve()
            if p.is_dir():
                p = next((p / n for n in ("index.html", "index.htm") if (p / n).is_file()), p)
            if not p.is_file() and p.with_name(p.name + ".html").is_file():
                p = p.with_name(p.name + ".html")
            if spa and not p.is_file() and not p.suffix and p.is_relative_to(root):
                p = root / "index.html"
            ok = p.is_file() and p.is_relative_to(root) and p != root / "robots.txt"
            body = p.read_bytes() if ok else b"Not found"
            self.send_response(200 if ok else 404)
            self.send_header("Content-Type", (mimetypes.guess_type(p.name)[0] or "application/octet-stream") if ok else "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                self.wfile.write(body)
            except OSError:
                pass

        def log_message(self, *a):
            pass
    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s, f"http://127.0.0.1:{s.server_address[1]}{prefix}"


# ---- looking at pages

class Quiet:
    """A browser whose pages cannot reach trackers, so testing adds no visits to anyone's statistics.
    The attempt is still seen and counted."""
    def __init__(self, browser):
        self.b = browser

    def new_context(self, **k):
        ctx = self.b.new_context(**k)
        ctx.route("**/*", lambda r: r.abort() if scanner.tracker(scanner.host(r.request.url)) else r.continue_())
        return ctx


SEE = """() => ({text:(document.body?.innerText||'').split('\\n').map(s=>s.trim()).filter(Boolean),
  boxes:[...document.images].map(i=>{const r=i.getBoundingClientRect();return [Math.round(r.width),Math.round(r.height)]})})"""


def look(browser, base, page):
    """What one page does: problems counted per kind, plus things that must not change."""
    ctx, seen, errs = browser.new_context(viewport={"width": 1280, "height": 800}), set(), []
    try:
        p = ctx.new_page()
        p.on("dialog", lambda d: d.dismiss())
        p.on("request", lambda q: seen.add(scanner.host(q.url)))
        p.on("pageerror", lambda e: errs.append(str(e).splitlines()[0][:200]))
        p.goto(f"{base}/{quote(page)}", wait_until="load", timeout=30000)
        p.wait_for_timeout(700)
        d, x, s = scanner.read(p), scanner.read(p, app.EXTRA_JS), scanner.read(p, SEE)
        bare = [f for f in d["forms"] if not re.search(r"privacy|consent|i agree|personal data", f["text"], re.I)]
        return dict(bad=dict(trackers=len({t for h in seen if (t := scanner.tracker(h))}), form=len(bare), mobile=int(not x["mobile"]),
                             google=(not x["title"].strip()) + (not x["description"].strip()), labels=x["nolabel"], alt=x["noalt"]),
                    banner=d["banner"] and d["reject"], errors=errs, text=s["text"], boxes=s["boxes"])
    finally:
        ctx.close()


def phone_width(browser, base, page):
    ctx = browser.new_context(viewport={"width": 390, "height": 800}, is_mobile=True, has_touch=True, device_scale_factor=2)
    try:
        p = ctx.new_page()
        p.goto(f"{base}/{quote(page)}", wait_until="load", timeout=30000)
        return p.evaluate("document.documentElement.scrollWidth")
    finally:
        ctx.close()


def consent_works(browser, base, page):
    """Reject must keep trackers off after a reload, and Accept must let them start."""
    for choice, wanted in (("no", False), ("yes", True)):
        ctx, seen = browser.new_context(), []
        try:
            p = ctx.new_page()
            p.on("request", lambda q: seen.append(scanner.tracker(scanner.host(q.url))))
            p.goto(f"{base}/{quote(page)}", wait_until="load", timeout=30000)
            p.click(f'#pc-box [data-pc="{choice}"]', timeout=5000)
            p.wait_for_timeout(500)
            if choice == "no":
                p.reload(wait_until="load")
                p.wait_for_timeout(500)
            if any(seen) != wanted:
                return "Reject did not hold the trackers" if choice == "no" else "Accept did not start the trackers"
        except Exception:
            return "the banner could not be used"
        finally:
            ctx.close()


def worse(key, old, new):
    """Why a change must be undone, or ''."""
    if key != "weight" and old["bad"][key] and new["bad"][key] >= old["bad"][key]:
        return "it did not solve the problem"
    for k, n in new["bad"].items():
        if n > old["bad"][k]:
            return f"it made another check worse ({NAMES[k].lower()})"
    fresh = [e for e in new["errors"] if e not in old["errors"]]
    if fresh:
        return "it caused a page error: " + fresh[0]
    count = lambda ts: collections.Counter(" ".join(ts).split())   # by word, because a new note can split a line in two
    lost = count(old["text"]) - count(new["text"])
    gone = [t for t in old["text"] if lost.keys() & set(t.split())]
    if gone:
        return f'words went missing from the page: "{gone[0][:60]}"'
    if key == "weight" and old["boxes"] != new["boxes"]:
        return "a picture changed size on the page"
    return ""


# ---- fixing

def shrink(path):
    """A lighter version of a picture as bytes, or None if it is not worth changing."""
    try:
        from PIL import Image, ImageOps
    except ImportError:
        return None
    raw = path.read_bytes()
    try:
        im = Image.open(io.BytesIO(raw))
        kind = im.format
        if kind not in ("JPEG", "PNG", "WEBP") or getattr(im, "n_frames", 1) > 1:
            return None
        icc = im.info.get("icc_profile")
        im = ImageOps.exif_transpose(im)
        if im.width > WIDE:
            im = im.resize((WIDE, round(im.height * WIDE / im.width)), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, kind, **({"optimize": True} if kind == "PNG" else {"quality": 82}), **({"progressive": True} if kind == "JPEG" else {}), **({"icc_profile": icc} if icc else {}))
    except Exception:
        return None
    return buf.getvalue() if buf.tell() < len(raw) * .8 else None


def heavy(site, pages):
    """{picture: pages that show it}. Pictures also named in styles are left alone."""
    css = " ".join(load(site / f)[0] for f in listing(site) if f.endswith(".css"))
    out = {}
    for p in pages:
        text = load(site / p)[0]
        css_here = css + " ".join(re.findall(r"url\([^)]*\)", text))
        for t in patches.Map(text).all("img"):
            src = unquote(urlparse(t["attrs"].get("src", "")).path)
            if not src or "://" in t["attrs"]["src"] or t["attrs"]["src"].startswith(("data:", "//")):
                continue
            f = (site / src.lstrip("/") if src.startswith("/") else site / Path(p).parent / src).resolve()
            if f.is_file() and f.is_relative_to(site.resolve()) and f.stat().st_size > BIG and f.name not in css_here:
                out.setdefault(f, set()).add(p)
    return out


def improve(browser, site, pages, details, say=print):
    """Apply each fix to the copy, look again, and undo what does not hold up."""
    srv, base = serve(site)
    ctx = dict(details=details, trackers=scanner.TRACKERS, banner=fixes.BANNER, ask_pictures=set(), ask_purpose=False)
    done = []
    try:
        now = {p: look(browser, base, p) for p in pages}
        for key in ("mobile", "google", "labels", "alt", "form", "trackers"):
            tried, notes, kept, undone = {}, [], [], []
            for p in pages:
                if not now[p]["bad"][key]:
                    continue
                if key == "trackers" and now[p]["banner"]:
                    undone.append((p, "it already has a consent banner; change that banner's settings instead"))
                    continue
                text, enc = load(site / p)
                ctx["policy"] = patches.policy_link(text, p, pages)
                new, n = getattr(patches, key)(text, ctx)
                if new != text:
                    try:
                        body = new.encode(enc)
                    except UnicodeEncodeError:
                        undone.append((p, "the page uses an old text format"))
                        continue
                    tried[p] = (site / p).read_bytes()
                    (site / p).write_bytes(body)
                    notes += [(p, t) for t in n]
            for p, before in tried.items():
                new = look(browser, base, p)
                why = worse(key, now[p], new)
                if not why and key == "mobile" and phone_width(browser, base, p) > 400:
                    why = "the page is wider than a phone screen, so its layout needs work first"
                if not why and key == "trackers":
                    why = consent_works(browser, base, p)
                if why:
                    (site / p).write_bytes(before)
                    undone.append((p, why))
                else:
                    kept.append((p, now[p]["bad"][key], new["bad"][key]))
                    now[p] = new
            left = sum(now[p]["bad"][key] for p in pages)
            good = {p for p, *_ in kept}
            done.append(dict(key=key, kept=kept, undone=undone, left=left, notes=[n for n in notes if n[0] in good]))
            if kept or undone or left:
                say(f"  {NAMES[key]}: {len(kept)} page(s) fixed, {len(undone)} not changed, {left} problem(s) left")
        kept, undone = [], []
        for f, where in heavy(site, pages).items():
            raw, light, name = f.read_bytes(), shrink(f), f.relative_to(site.resolve()).as_posix()
            if light is None:
                continue
            f.write_bytes(light)
            why = next((w for p in where if (w := worse("weight", now[p], look(browser, base, p)))), "")
            if why:
                f.write_bytes(raw)
                undone.append((name, why))
            else:
                kept.append((name, len(raw), len(light)))
        if kept or undone:
            say(f"  {NAMES['weight']}: {len(kept)} picture(s) made lighter, {len(undone)} not changed")
            done.append(dict(key="weight", kept=kept, undone=undone, left=0, notes=[]))
    finally:
        srv.shutdown()
    return done, ctx


def sitecheck(browser, base, start, country):
    """SiteCheck's own result for a copy on this computer, without the parts only the live site can show."""
    real = scanner.email_security, scanner.mail_provider, scanner.robots
    scanner.email_security, scanner.mail_provider, scanner.robots = (lambda *a: ("unknown", "unknown")), (lambda *a: "unknown"), (lambda *a: None)
    try:
        r = scanner.scan_site(browser, {"url": f"{base}/{quote(start)}"}, "not-given", 2, app.extra)
    finally:
        scanner.email_security, scanner.mail_provider, scanner.robots = real
    if r["status"] != "ok":
        raise Stop(f"SiteCheck could not read {start or 'the homepage'}: {r['status']}")
    cs = [c for c in checks.checks(r, country) if c["key"] not in LIVE]
    return r, cs, checks.score(cs)


# ---- results

def patch(old, new):
    """All text changes as one patch file that git can apply."""
    out = []
    for f in listing(new):
        a, b = old / f, new / f
        made = not a.is_file()
        if b"\0" in b.read_bytes() or not made and a.read_bytes() == b.read_bytes():
            continue
        enc = load(b if made else a)[1]
        x, y = ([] if made and p is a else re.findall(r"[^\n]*\n|[^\n]+$", p.read_bytes().decode(enc)) for p in (a, b))
        for line in difflib.unified_diff(x, y, "/dev/null" if made else "a/" + f, "b/" + f):
            out.append((line if line.endswith("\n") else line + "\n\\ No newline at end of file\n").encode(enc))
    return b"".join(out)


def live_report(url):
    """The newest saved SiteCheck report for this address, else a fresh check."""
    got = app.read_address(url)
    if not got:
        raise Stop("That does not look like a website address.")
    host, url = got
    if store.DB.is_file():
        store.setup()
        row = next((s for s in store.board() if s["host"] == host and s["scan_id"]), None)
        if row:
            s = store.scan(row["scan_id"])
            return dict(url=row["url"], country=row["country"], raw=s["raw"], checks=s["checks"], score=s["score"], at=s["at"], saved=True)
    r = app.scan(url)
    if r["status"] != "ok":
        raise Stop(app.explain(r["status"]))
    country = countries.guess(host) or "IN"
    cs = checks.checks(r, country)
    r.pop("shot", None)
    return dict(url=url, country=country, raw=r, checks=cs, score=checks.score(cs), at=time.time(), saved=False)


CSS = """body{font:16px/1.55 system-ui,sans-serif;color:#17232b;background:#f6f8f8;margin:0}main{max-width:900px;margin:auto;padding:32px 20px}
h1{margin:0 0 4px}h2{margin:36px 0 10px;font-size:20px}.mute{color:#55656e}.score{display:flex;gap:28px;align-items:center;background:#fff;border:1px solid #d6dee1;border-radius:8px;padding:18px 22px;margin:20px 0}
.score b{font-size:44px;line-height:1}.score .up{color:#16704a}table{width:100%;border-collapse:collapse;background:#fff;border:1px solid #d6dee1}td,th{padding:10px 12px;text-align:left;vertical-align:top;border-top:1px solid #e3e9eb;overflow-wrap:anywhere}
td:first-child{min-width:110px}.shots{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:16px}.shots img{width:100%;border:1px solid #d6dee1}figure{margin:0}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#fff;border:1px solid #d6dee1;padding:12px;font-size:13px}"""


def page(title, body):
    return f"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>{E(title)}</title><style>{CSS}</style><main>{body}</main></html>"


def report(name, old, new, done, todo, live):
    (r0, c0, s0), (r1, c1, s1) = old, new
    rows = ""
    for d in done:
        if d["kept"]:
            if d["key"] == "weight":
                how = "<br>".join(f"{E(f)}: {a / 1e6:.1f} MB to {b / 1e6:.1f} MB" for f, a, b in d["kept"])
            else:
                how = "<br>".join(f"{E(p)}: {a} problem{'' if a == 1 else 's'} to {b}" for p, a, b in d["kept"])
            if d.get("files"):
                how += f"<br><span class=mute>Changed: {E(', '.join(d['files']))}</span>"
            rows += f"<tr><td>{NAMES[d['key']]}<td>{how}"
    back = "".join(f"<tr><td>{NAMES[d['key']]}<td>{E(p)}<td>{E(w[:1].upper() + w[1:])}" for d in done for p, w in d["undone"])
    words = "".join(f"<tr><td>{E(p)}<td>{E(t)}" for d in done if d["key"] == "google" for p, t in d["notes"])
    shot = lambda r, t: f"<figure><img src='data:image/jpeg;base64,{r['shot']}' alt='{t}'><figcaption>{t}</figcaption></figure>" if r.get("shot") else ""
    kit = ""
    if live:
        kit = "<h2>To do on the live website</h2><p>Files alone cannot change these. They are checked when you run the proof step after uploading.</p>" + "".join(
            f"<h3>{E(t)}</h3><p>{E(w)}</p><pre>{E(x)}</pre>" for t, w, x in fixes.kit(live["raw"], [c for c in live["checks"] if c["key"] in LIVE], name, live["country"]))
    return page(f"Fixes for {name}", f"""<h1>Fixes for {E(name)}</h1><p class=mute>{time.strftime('%d %b %Y')} · tested on a copy on this computer, not on the live website</p>
<div class=score><div><span class=mute>Before</span><br><b>{s0}</b></div><div><span class=mute>After</span><br><b class="{'up' if s1 > s0 else ''}">{s1}</b></div>
<div>SiteCheck score out of 100 for the homepage, contact and privacy pages. It leaves out the secure connection, browser protections and email records, which only the live website can show.</div></div>
<h2>Fixed and checked again</h2>{'<table><tr><th>Fix<th>Result' + rows + '</table>' if rows else '<p>No change passed its check.</p>'}
{'<h2>Wording to check with the owner</h2><p>Taken from words already on the page.</p><table>' + words + '</table>' if words else ''}
{'<h2>Tried or skipped, and left as it was</h2><table><tr><th>Fix<th>Where<th>Why' + back + '</table>' if back else ''}
{'<h2>Needs you</h2><ul>' + ''.join(f'<li>{E(t)}' for t in todo) + '</ul>' if todo else ''}
<h2>Before and after</h2><div class=shots>{shot(r0, 'Before')}{shot(r1, 'After')}</div>{kit}
<p class=mute>This is a technical check, not legal advice or a certificate. Look over every changed page before you upload it.</p>""")


def html_site(q, src, out, pages, details, country, say):
    """Plain HTML pages: (SiteCheck before, SiteCheck after, what was done, questions for the owner, notes)."""
    site = out / "site"
    copy(src, site)

    def whole(folder):
        srv, base = serve(folder)
        try:
            return sitecheck(q, base, pages[0], country)
        finally:
            srv.shutdown()
    say(f"Checking {len(pages)} page(s) as they are now...")
    old = whole(src)
    say("Trying each fix on a copy...")
    done, ctx = improve(q, site, pages, details, say)
    say("Checking the fixed copy...")
    return old, whole(site), done, ctx, []


def fix(folder, out=None, url="", say=print):
    from playwright.sync_api import sync_playwright
    src = Path(folder).expanduser().resolve()
    if not src.is_dir():
        raise Stop("That folder was not found.")
    out = Path(out).expanduser().resolve() if out else src.with_name(src.name + "-fixed")
    if out == src or out.is_relative_to(src) or src.is_relative_to(out):
        raise Stop("Choose a results folder that is separate from the website folder.")
    mine = out / "result.json"
    if out.exists() and any(out.iterdir()) and not mine.is_file():
        raise Stop(f"{out} already has other files in it. Choose another results folder.")
    found = [f for f in listing(src) if f.lower().endswith((".html", ".htm")) and not SKIP & set(Path(f).parts)]
    start = next((f for f in found if f.lower() in ("index.html", "index.htm")), None)
    kinds = sorted({Path(f).suffix for f in listing(src) if Path(f).suffix in TEMPLATES and not SKIP & set(Path(f).parts)})
    kind = react.kind(src)
    if kind:
        react.ready(sys.modules[__name__], src, kind, say)
    elif not start:
        raise Stop("No index.html was found in the top of that folder." + (f" It holds {', '.join(kinds)} files, which Auto-Fixer cannot change yet." if kinds else ""))
    pages = [] if kind else [start] + [p for p in found if p != start][:MOST - 1]
    say("Reading the live report..." if url else "No live address given, so only the files are checked.")
    live = live_report(url) if url else None
    country = live["country"] if live else "IN"
    ask, details = out / "details.json", {}
    if ask.is_file():
        try:
            details = json.loads(ask.read_text("utf-8"))
        except ValueError:
            raise Stop("details.json has a typing mistake in it. Check the quotes and commas.")
    out.mkdir(parents=True, exist_ok=True)
    site = out / "site"
    if site.exists():
        shutil.rmtree(site)   # only ever Auto-Fixer's own earlier copy
    mine.write_text("{}", "utf-8")
    with sync_playwright() as p:
        b = app.launch(p)
        try:
            q = Quiet(b)
            if kind:
                old, new, done, ctx, todo = react.site(sys.modules[__name__], q, src, out, kind, details, country, say)
            else:
                old, new, done, ctx, todo = html_site(q, src, out, pages, details, country, say)
        finally:
            b.close()
    pics = details.get("pictures", {})
    if ctx["ask_pictures"]:
        todo.append(f"Describe {len(ctx['ask_pictures'])} picture(s) in details.json, or write \"decoration\" for ones that add no meaning. Then run this again.")
    if ctx["ask_purpose"]:
        todo.append("Ask the owner what they do with details sent through the form, write it as form_purpose in details.json, then run this again.")
    bad = {c["key"] for c in checks.problems(new[1])}
    if bad & {"policy", "policy_points"}:
        (out / "privacy-draft.txt").write_text(fixes.policy(new[0], details.get("business") or src.name, country), "utf-8")
        todo.append("Complete privacy-draft.txt with the owner and have a lawyer review it. Auto-Fixer never publishes a privacy policy by itself.")
    if not kind and len(found) > MOST:
        todo.append(f"Only the first {MOST} pages were fixed. {len(found) - MOST} more were left as they were.")
    if kinds:
        todo.append(f"Files ending in {', '.join(kinds)} were left as they were. Auto-Fixer changes plain HTML pages and React code only.")
    ask.write_text(json.dumps({**details, "business": details.get("business", ""), "form_purpose": details.get("form_purpose", ""),
                               "pictures": {**{s: "" for s in sorted(ctx["ask_pictures"])}, **pics}}, indent=2, ensure_ascii=False), "utf-8")
    (out / "changes.patch").write_bytes(patch(src, site))
    name = details.get("business") or (urlparse(live["url"]).hostname if live else src.name)
    (out / "report.html").write_text(report(name, old, new, done, todo, live), "utf-8")
    result = dict(name=name, kind=kind or "html", before=old[2], after=new[2], done=done, todo=todo, live=live)
    mine.write_text(json.dumps(result, indent=1), "utf-8")
    say(f"Score {old[2]} -> {new[2]}. Open {out / 'report.html'}")
    return result


def proof(out, say=print):
    """Check the real website after upload and compare it with the first live report."""
    out = Path(out).expanduser().resolve()
    try:
        was = json.loads((out / "result.json").read_text("utf-8")).get("live")
    except (OSError, ValueError):
        raise Stop("That is not an Auto-Fixer results folder.")
    if not was:
        raise Stop("This needs the website's address. Run the fix again with --url.")
    r = app.scan(was["url"])
    if r["status"] != "ok":
        raise Stop(app.explain(r["status"]))
    cs = checks.checks(r, was["country"])
    now, (fixed, broke) = checks.score(cs), checks.compare(was["checks"], cs)
    still = checks.problems(cs)
    li = lambda xs: "<ul>" + "".join(f"<li>{E(c['title'])}" for c in xs) + "</ul>" if xs else "<p>None.</p>"
    (out / "proof.html").write_text(page("Live proof", f"""<h1>Live website check</h1><p class=mute>{E(was['url'])} · {time.strftime('%d %b %Y')}</p>
<div class=score><div><span class=mute>Before</span><br><b>{was['score']}</b></div><div><span class=mute>Now</span><br><b>{now}</b></div></div>
<h2>Fixed on the live website</h2>{li(fixed)}<h2>New problems</h2>{li(broke)}<h2>Still to do</h2>{li(still)}"""), "utf-8")
    say(f"Live score {was['score']} -> {now}. Fixed: {len(fixed)}. New problems: {len(broke)}. Open {out / 'proof.html'}")
    return dict(before=was["score"], after=now, fixed=[c["key"] for c in fixed], broke=[c["key"] for c in broke])


def main():
    a = argparse.ArgumentParser(description="Fix a website's files from SiteCheck's results, and check that the fixes worked.")
    a.add_argument("folder", nargs="?")
    a.add_argument("--url", default="", help="the live address, to use its SiteCheck report")
    a.add_argument("--out", help="where to put the results")
    a.add_argument("--proof", metavar="RESULTS", help="check the live website after uploading")
    v = a.parse_args()
    try:
        if v.proof:
            proof(v.proof)
        elif v.folder:
            fix(v.folder, v.out, v.url)
        else:
            a.print_help()
    except Stop as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
