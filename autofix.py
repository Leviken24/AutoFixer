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
DATA = Path(os.environ.get("AUTOFIXER_DATA") or HERE / "data")   # your name for reports, and the list of results
for spot in filter(None, [os.environ.get("SITECHECK"), HERE / "SiteCheck", HERE.parent / "SiteCheck", HERE.parent / "sitecheck", HERE]):
    if (Path(spot) / "scanner.py").is_file():
        sys.path.insert(0, str(spot))
        break
else:
    sys.exit("SiteCheck was not found. Put its folder beside this one, or set SITECHECK to its path.")
import app, checks, countries, fixes, scanner, store   # from SiteCheck
import deep, patches, react, report as paper

SHOWN = 6   # pages pictured in the report
MOST, BIG, WIDE = 40, 300_000, 1920   # pages tried, bytes that make a picture heavy, widest picture kept
SKIP = {".git", "node_modules", "__pycache__", ".svn", ".idea", ".vscode"}
TEMPLATES = {".php", ".liquid", ".twig", ".jsp", ".aspx", ".erb", ".vue", ".svelte", ".astro"}
LIVE = {"https": "Secure connection", "mixed": "Files loaded without security", "headers": "Browser protections", "spf": "Email sender list", "dmarc": "Fake email protection"}
NAMES = {"trackers": "Trackers wait for consent", "form": "Privacy note beside forms", "mobile": "Phone setup", "google": "Title and description for Google",
         "labels": "Labels on form boxes", "alt": "Picture descriptions", "weight": "Lighter pictures", "lang": "Language of the page", "share": "Preview when shared",
         "names": "Names for icon buttons and links", "steady": "Page stays still while loading", "contrast": "Text that is easy to read", "other": "Other accessibility rules"}
STILL = {"trackers", "mobile", "google", "labels", "alt", "lang", "share", "names", "steady", "weight"}   # these must not change how a page looks
EVENTS = bool(os.environ.get("AUTOFIXER_EVENTS"))
E = lambda s: html.escape(str(s), quote=True)


class Stop(Exception):
    """A plain message for the person using Auto-Fixer."""


def tell(kind, **more):
    """Live progress for the Studio window."""
    if EVENTS:
        print("\x1e" + json.dumps(dict(kind=kind, **more)), flush=True)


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
        dirs[:] = sorted(d for d in dirs if d not in SKIP | {".next", "coverage"} and not (r == folder and d in {*react.BUILT, "docs"} and (r / d / "index.html").is_file()))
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
        ctx = self.b.new_context(**{"bypass_csp": True, **k})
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
        p.wait_for_timeout(300)
        deep.calm(p)
        d, x, s = scanner.read(p), scanner.read(p, app.EXTRA_JS), scanner.read(p, SEE)
        m, ax, pic = scanner.read(p, deep.MORE), deep.axe(p), deep.print_of(p)
        bare = [f for f in d["forms"] if not re.search(r"privacy|consent|i agree|personal data", f["text"], re.I)]
        return dict(bad=dict(trackers=len({t for h in seen if (t := scanner.tracker(h))}), form=len(bare), mobile=int(not x["mobile"]),
                             google=(not x["title"].strip()) + (not x["description"].strip()), labels=x["nolabel"], alt=x["noalt"], share=m["share"], steady=m["steady"],
                             **(ax[0] if ax else dict(lang=0, names=0, contrast=0, other=0))),
                    rules=ax[1] if ax else None, pale=ax[2] if ax else [], pic=pic, words=s["text"],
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
    if key and key != "weight" and old["bad"][key] and new["bad"][key] >= old["bad"][key]:
        return "it did not solve the problem"
    for k, n in new["bad"].items():
        if n > old["bad"][k]:
            return f"it made another check worse ({NAMES[k].lower()})"
    fresh = [e for e in new["errors"] if e not in old["errors"]]
    if fresh:
        return "it caused a page error: " + fresh[0]
    words = lambda s: re.findall(r"[^\W_]+", s)
    count = lambda ts: collections.Counter(words(" ".join(ts)))   # by word, because a new note can split a line in two
    lost = count(old["text"]) - count(new["text"])
    gone = [t for t in old["text"] if lost.keys() & set(words(t))]
    if gone:
        return f'words went missing from the page: "{gone[0][:60]}"'
    if key in ("weight", "steady") and old["boxes"] != new["boxes"]:
        return "a picture changed size on the page"
    if key in STILL and not old.get("moves"):
        far = deep.moved(old["pic"], new["pic"])
        if far is not None and far > (.02 if key == "weight" else .003):
            return f"the page looked different afterwards ({max(far * 100, .1):.1f}% of it)"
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
            f = near(site, p, t["attrs"].get("src", ""))
            if f and f.stat().st_size > BIG and f.name not in css_here:
                out.setdefault(f, set()).add(p)
    return out


ORDER = ("lang", "mobile", "google", "share", "labels", "names", "alt", "steady", "form", "trackers")


def measure(path):
    """Width and height of a picture as people see it, or None."""
    try:
        from PIL import Image, ImageOps
        with Image.open(path) as im:
            return ImageOps.exif_transpose(im).size
    except Exception:
        return None


def difference(before, folder):
    """Readable code changes of one fix. before: {file: old bytes, or None if it is new}."""
    out = []
    for f, old in before.items():
        new = (folder / f).read_bytes() if (folder / f).is_file() else b""
        if new == (old or b"") or b"\0" in new:
            continue
        x, y = ((t or b"").decode("utf-8", "replace").splitlines() for t in (old, new))
        out.append(dict(file=f, lines=[l[:400] for l in list(difflib.unified_diff(x, y, lineterm="", n=2))[2:160]]))
    return out


def first_look(browser, base, pages):
    """Every page, opened twice, to learn what changes by itself."""
    now = {}
    for p in pages:
        now[p], twice = look(browser, base, p), look(browser, base, p)
        same = set(twice["text"])
        now[p]["text"] = [t for t in now[p]["text"] if t in same]
        far = deep.moved(now[p]["pic"], twice["pic"])
        now[p]["moves"] = far is None or far > .003
    return now


def settle(new, old):
    """Keep watching only what was steady from the start."""
    had = set(old["text"])
    return {**new, "moves": old.get("moves"), "text": [t for t in new["text"] if t in had]}


def sure(key, old, new, again):
    """worse(), but a page that only happened to be mid-movement gets a second look before its fix is thrown away."""
    why = worse(key, old, new)
    if why and why != "it did not solve the problem":
        new = again()
        why = worse(key, old, new)
    return why, new


def improve(browser, site, pages, details, say=print, address=""):
    """Apply each fix to the copy, look again, and undo what does not hold up."""
    srv, base = serve(site)
    ctx = dict(details=details, trackers=scanner.TRACKERS, banner=fixes.BANNER, ask_pictures=set(), ask_purpose=False)
    done, skip = [], set(details.get("skip", []))
    try:
        now = first_look(browser, base, pages)
        ctx["start"] = now.copy()
        for key in ORDER:
            tried, notes, kept, undone = {}, [], [], []
            if key in skip:
                done.append(dict(key=key, kept=[], undone=[], left=sum(now[p]["bad"][key] for p in pages), notes=[], diff=[], off=True))
                continue
            if any(now[p]["bad"][key] for p in pages):
                tell("fix", key=key, name=NAMES[key])
            for p in pages:
                if not now[p]["bad"][key]:
                    continue
                if key == "trackers" and now[p]["banner"]:
                    undone.append((p, "it already has a consent banner; change that banner's settings instead"))
                    continue
                text, enc = load(site / p)
                local = lambda src: near(site, p, src)
                ctx.update(policy=patches.policy_link(text, p, pages), read=" ".join(t for l in now.values() for t in l["words"]), size=lambda src: measure(f) if (f := local(src)) else None, photo=photo(site, p, text, address))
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
                why, new = sure(key, now[p], look(browser, base, p), lambda: look(browser, base, p))
                if why and key == "steady":   # try again for styles that set only a width
                    enc = load(site / p)[1]
                    text = before.decode(enc)
                    (site / p).write_bytes(patches.steady(text, {**ctx, "auto": True, "size": lambda src: measure(f) if (f := near(site, p, src)) else None})[0].encode(enc))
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
                    now[p] = settle(new, now[p])
            left = sum(now[p]["bad"][key] for p in pages)
            good = {p for p, *_ in kept}
            done.append(dict(key=key, kept=kept, undone=undone, left=left, notes=[n for n in notes if n[0] in good], diff=difference({p: tried[p] for p in good}, site)))
            if kept or undone or left:
                say(f"  {NAMES[key]}: {len(kept)} page(s) fixed, {len(undone)} not changed, {left} problem(s) left")
        if "contrast" not in skip:
            clear_text(browser, base, site, pages, now, done, say)
        kept, undone = [], []
        for f, where in ({} if "weight" in skip else heavy(site, pages)).items():
            raw, light, name = f.read_bytes(), shrink(f), f.relative_to(site.resolve()).as_posix()
            if light is None:
                continue
            f.write_bytes(light)
            why = next((w for p in where if (w := sure("weight", now[p], look(browser, base, p), lambda: look(browser, base, p))[0])), "")
            if why:
                f.write_bytes(raw)
                undone.append((name, why))
            else:
                kept.append((name, len(raw), len(light)))
        if kept or undone:
            say(f"  {NAMES['weight']}: {len(kept)} picture(s) made lighter, {len(undone)} not changed")
            done.append(dict(key="weight", kept=kept, undone=undone, left=0, notes=[], diff=[]))
        ctx["now"] = now
    finally:
        srv.shutdown()
    return done, ctx


def near(site, page, src):
    """The file in the site that an address on a page points to, or None."""
    path = unquote(urlparse(src).path)
    if not path or "://" in src or src.startswith(("data:", "//")):
        return None
    f = (site / path.lstrip("/") if path.startswith("/") else site / Path(page).parent / path).resolve()
    return f if f.is_file() and f.is_relative_to(site.resolve()) else None


def photo(site, page, text, address):
    """Full address of the page's first good-sized picture, for share previews. '' without a live address."""
    for t in patches.Map(text).all("img") if address else ():
        f = near(site, page, t["attrs"].get("src", ""))
        size = f and measure(f)
        if size and size[0] >= 400 and size[1] >= 200:
            return address.rstrip("/") + "/" + quote(f.relative_to(site.resolve()).as_posix())
    return ""


def clear_text(browser, base, site, pages, now, done, say):
    """Darken or lighten hard-to-read text in the style rule that sets its colour."""
    key = "contrast"
    if not any(now[p]["bad"][key] for p in pages):
        return
    tell("fix", key=key, name=NAMES[key])
    found, hand = deep.groups(now)
    was, notes, start = {}, [], {p: now[p]["bad"][key] for p in pages}
    undone = []
    for (href, rule, page), pairs in found.items():
        colour = deep.readable(pairs)
        f = near(site, "", href[len(base):]) if href.startswith(base) else site / page if page else None
        if not colour or not f:
            continue
        text, enc = load(f)
        if href:
            new = deep.recolor(text, rule, colour)
        else:
            new = text
            for t in reversed(patches.Map(text).all("style")):
                if t["end"] is not None and (css := deep.recolor(text[t["b"]:t["end"]], rule, colour)) != text[t["b"]:t["end"]]:
                    new = text[:t["b"]] + css + text[t["end"]:]
                    break
        if new == text:
            continue
        name, before = f.relative_to(site.resolve() if href else site).as_posix(), f.read_bytes()
        f.write_bytes(new.encode(enc))
        every = pages if href else [page]
        after = {p: look(browser, base, p) for p in every}
        why = next((w for p in every if (w := worse("", now[p], after[p]))), "")
        if not why and sum(after[p]["bad"][key] for p in every) >= sum(now[p]["bad"][key] for p in every):
            why = "it did not solve the problem"
        if why:
            f.write_bytes(before)
            undone.append((f"{name}: {rule[:80]}", why))
        else:
            was.setdefault(name, before)
            notes.append((name, f"{rule[:80]}: {pairs[0]['fg']} to {colour}"))
            now.update({p: settle(after[p], now[p]) for p in every})
    kept = [(p, start[p], now[p]["bad"][key]) for p in pages if now[p]["bad"][key] < start[p]]
    left = sum(now[p]["bad"][key] for p in pages)
    done.append(dict(key=key, kept=kept, undone=undone, left=left, notes=notes, diff=difference(was, site)))
    say(f"  {NAMES[key]}: {len(kept)} page(s) fixed, {len(undone)} not changed, {left} problem(s) left")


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


def html_site(q, src, out, pages, details, country, say, address=""):
    """Plain HTML pages: (SiteCheck before, SiteCheck after, what was done, questions for the owner, notes)."""
    site = out / "site"
    copy(src, site)

    def whole(folder, when):
        srv, base = serve(folder)
        try:
            tell("look", when=when)
            got = sitecheck(q, base, pages[0], country)
            deep.album(q, base, pages[:SHOWN], out / "shots", when)
            return got, deep.speed(q, base, pages[0]), deep.visitor(q, base, pages) if when == "before" else []
        finally:
            srv.shutdown()
    say(f"Checking {len(pages)} page(s) as they are now...")
    old, fast0, seen = whole(src, "before")
    say("Trying each fix on a copy...")
    done, ctx = improve(q, site, pages, details, say, address)
    say("Checking the fixed copy...")
    new, fast1, _ = whole(site, "after")
    ctx.update(speed=[fast0, fast1], pages=pages)
    return old, new, done, ctx, seen


def tally(looks):
    """Accessibility problems over all pages, biggest first."""
    out = {}
    for l in looks.values():
        for v in l["rules"] or ():
            t = out.setdefault(v["id"], {**v, "count": 0})
            t["count"] += v["count"]
    return sorted(out.values(), key=lambda v: -v["count"])


def only_one(out):
    """Two runs in one results folder would spoil each other. The computer frees this lock even after a crash."""
    f = open(out / ".lock", "a+")
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        raise Stop("This website is already being fixed in another window.")
    return f


def load_brand():
    try:
        return json.loads((DATA / "brand.json").read_text("utf-8"))
    except (OSError, ValueError):
        return {}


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
    held = only_one(out)   # kept open until this run ends
    site = out / "site"
    for d in (site, out / "shots"):
        if d.exists():
            shutil.rmtree(d)   # only ever Auto-Fixer's own earlier copy
    mine.write_text("{}", "utf-8")
    with sync_playwright() as p:
        b = app.launch(p)
        try:
            q = Quiet(b)
            if kind:
                old, new, done, ctx, todo = react.site(sys.modules[__name__], q, src, out, kind, details, country, say)
            else:
                old, new, done, ctx, todo = html_site(q, src, out, pages, details, country, say, live["url"] if live else "")
        finally:
            b.close()
    extra = list(todo)   # notes about the code, which the client may also want to see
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
    ask.write_text(json.dumps({**details, "business": details.get("business", ""), "form_purpose": details.get("form_purpose", ""), "language": details.get("language", ""),
                               "pictures": {**{s: "" for s in sorted(ctx["ask_pictures"])}, **pics}}, indent=2, ensure_ascii=False), "utf-8")
    (out / "changes.patch").write_bytes(patch(src, site))
    name = details.get("business") or (urlparse(live["url"]).hostname if live else src.name)
    need = [t for t, yes in ((f"A short description of {len(ctx['ask_pictures'])} picture(s), so people who cannot see them know what they show.", ctx["ask_pictures"]),
                            ("One sentence on what you do with the details people send through your form.", ctx["ask_purpose"]),
                            ("A privacy policy page. We can send a draft, and a lawyer should review it.", bad & {"policy", "policy_points"})) if yes]
    result = dict(name=name, need=need, kind=kind or "html", at=time.time(), before=old[2], after=new[2], done=done, todo=todo, notes=extra, live=live, source=str(src), url=url, pages=ctx["pages"][:SHOWN],
                  checked=len(ctx["pages"]), speed=ctx["speed"], rules=[tally(ctx["start"]), tally(ctx["now"])])
    mine.write_text(json.dumps(result, indent=1), "utf-8")
    (out / "report.html").write_text(paper.client(out, result, load_brand()), "utf-8")
    held.close()
    tell("end", out=str(out))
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
    (out / "proof.html").write_text(paper.live(was, now, fixed, broke, still, load_brand()), "utf-8")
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
