"""Tests with a made-up website. Run: python tests/test_autofix.py"""
import hashlib, io, json, os, random, subprocess, sys, tempfile, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import autofix, patches
from PIL import Image
app, scanner, store = autofix.app, autofix.scanner, autofix.store
T = Path(tempfile.mkdtemp())
store.DB = T / "db" / "t.db"
KEEP = os.environ.get("KEEP")   # folder for a sample result
WORDS = "<p>A made-up online clothing shop for testing. Cotton shirts and kurtas, sent anywhere in India within five days.</p>"
GA = '<script async src="https://www.googletagmanager.com/gtag/js?id=G-TEST"></script>\n<script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments)}gtag("js",new Date());</script>'
FB = '<script>!function(f,b){if(f.fbq)return;f.fbq=function(){};var s=b.createElement("script");s.src="https://connect.facebook.net/en_US/fbevents.js";b.head.appendChild(s)}(window,document);fbq("init","1");</script><noscript><img height=1 src="https://www.facebook.com/tr?id=1"></noscript>'
FORM = '<form action="/send" method="post"><input name="name" placeholder="Your name"><input type="tel" name="phone"><textarea name=message></textarea><button>Send</button></form>'
CSS = "<style>body{margin:0;font-family:sans-serif;color:#17232b}header{background:#7a2e4d;color:#fff;padding:48px}main{padding:32px 48px}img{max-width:100%;width:520px}input,textarea{display:block;padding:12px;margin:10px 0;width:240px;max-width:100%}</style>"


def build(root):
    (root / "img").mkdir(parents=True)
    w = lambda f, t, enc="utf-8": (root / f).write_bytes(t.encode(enc))
    w("index.html", f"<!DOCTYPE html>\n<html lang=en>\n<head>\n<meta charset=utf-8>\n{CSS}{GA}\n{FB}\n</head>\n<body>\n<header><h1>Anvi Cotton Store</h1></header><main>{WORDS}\n<!-- </body> in a comment -->\n<img src=\"img/shirt.jpg\">\n{FORM}\n<a href=\"contact.html\">Contact</a></main>\n</body>\n</html>")
    w("contact.html", f"<html><head><title>Contact</title>{GA}</head><body><h1>Contact</h1>{WORDS}{FORM}<button onclick=\"gtag('event','x');fbq('track','y');document.title='clicked'\">Call</button></body></html>")
    w("wide.html", f"<html><head><title>Sizes</title><meta name=description content=Sizes></head><body><div style='width:1200px'>{WORDS}</div></body></html>")
    w("old.html", f"<html>\r\n<head>\r\n<title>Caf\u00e9</title>\r\n</head>\r\n<body>\r\n{WORDS}\r\n</body>\r\n</html>", "cp1252")
    w("banner.html", f"<html><head><title>B</title><meta name=viewport content='width=device-width'><meta name=description content=B>{GA}</head><body>{WORDS}<div role=dialog style='position:fixed;bottom:0'>We use cookies <button>Accept</button><button>Reject</button></div></body></html>")
    w("fragile.html", f"<html><head><title>F</title><meta name=viewport content='width=device-width'><meta name=description content=F></head><body>{WORDS}<input name=email id=q><script>if(document.getElementById('q').hasAttribute('aria-label'))throw new Error('fragile')</script></body></html>")
    w("robots.txt", "User-agent: *\nDisallow: /")
    random.seed(1)
    im = Image.effect_noise((2600, 1700), 60).convert("RGB")
    im.save(root / "img/shirt.jpg", quality=97)
    (root / "node_modules").mkdir(); w("node_modules/x.html", "<html></html>")
    try:
        (root / "secret").symlink_to("/etc")
    except OSError:
        pass


def prints(root):
    return {f: hashlib.sha256((root / f).read_bytes()).hexdigest() for f in autofix.listing(root)}


# ---- page edits
c = dict(details={}, trackers=scanner.TRACKERS, banner=autofix.fixes.BANNER, ask_pictures=set(), ask_purpose=False, policy="")
assert patches.mobile("<html><head></head></html>", c)[0].count("viewport") == 1
assert patches.mobile("<!doctype html><p>x", c)[0].startswith("<!doctype html>\n<meta")
assert patches.mobile("<meta name=viewport content=x>", c)[0] == "<meta name=viewport content=x>"
assert patches.labels('<label>A<input name=a></label><input id=b><label for=b>B</label><input type=hidden name=email>', c)[0].count("aria-label") == 0
assert 'aria-label="&quot;hi&quot; &amp; you"' in patches.labels('<input placeholder=\'"hi" &amp; you\'>', c)[0]
assert patches.labels("<input name=zq7>", c) == ("<input name=zq7>", [])                       # unknown box: no guess
assert patches.alt("<img src=a.jpg>", c)[0] == "<img src=a.jpg>" and "a.jpg" in c["ask_pictures"]  # never hides a missing description
assert patches.form(FORM, c)[0] == FORM and c["ask_purpose"]                                  # never invents what the owner does
t = patches.trackers('<script src="https://notgoogle-analytics.com/a.js"></script><script>var a="my-hotjar.com.example"</script>', c)[0]
assert "text/plain" not in t, t
assert patches.trackers("<script type=module src=https://www.googletagmanager.com/x></script>", c)[1] == []
assert 'aria-label="Full Name"' in patches.labels('<div><label>Full Name *</label>\n<input placeholder="e.g. Ravi"></div>', c)[0]   # its own label, not the example
assert patches.labels('<input placeholder="e.g. Ravi">', c)[1] == [] and patches.labels('<label>A</label>text<input name=zq7>', c)[1] == []
print("page edits pass")

# ---- what a visitor would notice
v, inbox = T / "visit", []
v.mkdir()


class Inbox(BaseHTTPRequestHandler):   # a form service that must never hear from a test
    def do_POST(self):
        inbox.append(self.path)
    do_GET = do_OPTIONS = do_POST


box_srv = ThreadingHTTPServer(("127.0.0.1", 0), Inbox)
threading.Thread(target=box_srv.serve_forever, daemon=True).start()
post = f"http://127.0.0.1:{box_srv.server_port}"
box = "<input type=email name=q required><button>Send</button></form>"
off = "event.preventDefault();"
(v / "index.html").write_text(f"""<!doctype html><title>x</title><p>This paragraph is easy to see.</p><p style="opacity:0">This one never appears at all.</p>
<p id=late style="opacity:0;transition:opacity .3s">This one fades in on scrolling.</p><script>new IntersectionObserver(e => e[0].isIntersecting && (late.style.opacity = 1)).observe(late)</script>
<form onsubmit="{off}this.innerHTML='Thanks'">{box}<form onsubmit="{off}fetch('{post}/x',{{method:'POST'}})">{box}<form onsubmit="{off}location.href='mailto:a@b.example'">{box}
<form onsubmit="{off}window.open('https://wa.me/1')">{box}<form action="{post}/z" method=post>{box}<form>{box}""", "utf-8")
from playwright.sync_api import sync_playwright
with sync_playwright() as q:
    b = app.launch(q)
    srv, base = autofix.serve(v)
    got = [autofix.deep.send(b, base, "index.html", n) for n in range(6)]
    assert got == [False, True, True, True, True, False] and not inbox, (got, inbox)
    seen = autofix.deep.visitor(b, base, ["index.html"])
    assert len(seen) == 2 and "getting lost" in seen[0] and "never appears at all" in seen[1] and "fades" not in seen[1], seen
    srv.shutdown()
    b.close()
print("visitor checks pass")

# ---- the whole run
src = T / "shop"
build(src)
was = prints(src)
say = lambda *a: print(*a, flush=True)
r = autofix.fix(src, say=say)
out = T / "shop-fixed"
assert prints(src) == was, "the original folder changed"
site = out / "site"
assert not (site / "node_modules").exists() and not (site / "secret").exists()
by = {d["key"]: d for d in r["done"]}
kept = lambda k: {x[0] for x in by[k]["kept"]}
why = lambda k: dict(by[k]["undone"])
assert r["after"] > r["before"]
assert kept("trackers") == {"index.html", "contact.html"} and "already has" in why("trackers")["banner.html"]
assert "wider than a phone" in why("mobile")["wide.html"] and {"index.html", "contact.html", "old.html"} <= kept("mobile")
assert "fragile" in why("labels")["fragile.html"] and '<input name=email id=q>' in (site / "fragile.html").read_text("utf-8")
assert kept("labels") == {"index.html", "contact.html"}
assert not kept("form") and not kept("alt") and any("form_purpose" in t for t in r["todo"]) and any("picture" in t for t in r["todo"])
assert (out / "privacy-draft.txt").is_file() and "[" in (out / "privacy-draft.txt").read_text("utf-8") and not list(site.glob("*privacy*"))
old = (site / "old.html").read_bytes()
assert b"Caf\xe9" in old and old.count(b"\r\n") == old.count(b"\n") and b"viewport" in old
idx = (site / "index.html").read_text("utf-8")
assert "<!-- </body> in a comment -->" in idx and "facebook.com/tr" not in idx and idx.index("pc-box") > idx.index("in a comment")
assert by["weight"]["kept"][0][2] < by["weight"]["kept"][0][1] * .8
print("first run passes")

# answers from the owner, then a second run
d = json.loads((out / "details.json").read_text("utf-8"))
assert "img/shirt.jpg" in d["pictures"]
d.update(business="Anvi Cotton Store (demo)", form_purpose="We reply to your question and nothing else.")
d["pictures"]["img/shirt.jpg"] = 'White cotton shirt on a hanger'
(out / "details.json").write_text(json.dumps(d), "utf-8")
r2 = autofix.fix(src, say=say)
by = {d["key"]: d for d in r2["done"]}
assert kept("form") == {"index.html", "contact.html"} and kept("alt") == {"index.html"} and r2["after"] > r["after"]
assert json.loads((out / "details.json").read_text("utf-8"))["pictures"]["img/shirt.jpg"].startswith("White")
assert prints(src) == was
html = (out / "report.html").read_text("utf-8")
assert "Anvi Cotton Store (demo)" in html and "What we need from you" in html and "legal advice or a certificate" in html

# the patch file gives exactly the same pages
again = T / "again"; build(again)
subprocess.run(["git", "apply", "--whitespace=nowarn", str(out / "changes.patch")], cwd=again, check=True)
for f in autofix.listing(site):
    if f.endswith(".html"):
        assert (again / f).read_bytes() == (site / f).read_bytes(), f
print("second run and patch file pass")

# page code that uses trackers still works before the visitor chooses
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = app.launch(p); s, base = autofix.serve(site); g = b.new_page(); errs = []
    g.on("pageerror", lambda e: errs.append(str(e))); g.goto(base + "/contact.html"); g.click("text=Call")
    assert g.title() == "clicked" and not errs, errs
    assert g.request.get(base + "/../result.json").status == 404 and g.request.get(base + "/%2e%2e/result.json").status == 404
    s.shutdown(); b.close()

# ---- refusals
for bad, out2, words in ((T / "none", None, "not found"), (src, src / "in", "separate"), (src, T, "separate"), (T / "db2", None, "No index.html")):
    (T / "db2").mkdir(exist_ok=True); (T / "db2" / "index.php").write_text("x")
    try: autofix.fix(bad, out2, say=say); raise SystemExit("should have stopped")
    except autofix.Stop as e: assert words in str(e), e
busy = T / "busy"; busy.mkdir(); (busy / "mine.txt").write_text("x")
try: autofix.fix(src, busy, say=say); raise SystemExit("should have stopped")
except autofix.Stop: assert (busy / "mine.txt").read_text() == "x"

# ---- saved SiteCheck report, then proof on the "live" site
store.setup()
live_dir = [src]
class Live(BaseHTTPRequestHandler):
    def do_GET(self):
        f = live_dir[0] / (self.path.lstrip("/") or "index.html")
        ok = f.is_file() and f.name != "robots.txt"; body = f.read_bytes() if ok else b""
        self.send_response(200 if ok else 404); self.send_header("Content-Type", "text/html" if f.suffix == ".html" else "image/jpeg"); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
s = ThreadingHTTPServer(("127.0.0.1", 0), Live); threading.Thread(target=s.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{s.server_address[1]}"
scanner.email_security, scanner.mail_provider = (lambda *a: ("missing", "missing")), (lambda *a: "google")
scans, real = [], app.scan
app.scan = lambda u: scans.append(u) or real(u)
i = store.add_site("127.0.0.1", url + "/"); app.check_site(i); scans.clear()
j = store.add_site("other.example", "http://other.example/")
r3 = autofix.fix(src, url=url, say=say)
assert r3["live"]["saved"] and not scans, "a saved report must be reused"
t = (out / "report.html").read_text("utf-8"); assert "Settings to change on the live website" in t and "_spf.google.com" in t
same = autofix.proof(out, say); assert not same["fixed"], same      # nothing uploaded yet: no false success
live_dir[0] = site
won = autofix.proof(out, say); assert won["after"] > won["before"] and {"trackers", "mobile", "form"} <= set(won["fixed"]) and not won["broke"], won
assert scans == [url + "/"] * 2, scans      # only the chosen client is ever opened
if KEEP:
    import shutil; shutil.copytree(src, Path(KEEP) / "sample-shop", dirs_exist_ok=True, ignore=shutil.ignore_patterns("secret", "node_modules")); shutil.copytree(out, Path(KEEP) / "sample-shop-fixed", dirs_exist_ok=True)
print("ALL TESTS PASS")
