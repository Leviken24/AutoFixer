"""Tests for the deeper fixes and the Studio window. Run: python tests/test_studio.py"""
import json, os, sys, tempfile, threading, urllib.error, urllib.request, zipfile
from pathlib import Path
T = Path(tempfile.mkdtemp())
os.environ["AUTOFIXER_DATA"] = str(T / "data")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import autofix, deep, patches, studio
from PIL import Image
from playwright.sync_api import sync_playwright

# ---- deeper page edits
c = dict(details={}, size=lambda s: (40, 30) if s == "a.jpg" else None)
p = deep.readable([dict(fg="#999999", bg="#ffffff", need=4.5)])
assert 4.5 < deep.ratio(deep.rgb(p), (255, 255, 255)) < 4.8, p                  # no darker than needed
assert deep.readable([dict(fg="#777777", bg="#ffffff", need=7), dict(fg="#777777", bg="#000000", need=7)]) is None
assert deep.recolor("/* .a{color:red} */.b{background-color:#fff}.a,.b > i{border-color:red;color:#999 !important}", ".a, .b>i", "#123456") == "/* .a{color:red} */.b{background-color:#fff}.a,.b > i{border-color:red;color:#123456 !important}"
assert deep.recolor(".a{color:red}", ".b", "#123456") == ".a{color:red}"
t = patches.names('<a href="https://wa.me/91"><i></i></a><a href="/x"><svg></svg></a><button class="menu-btn"></button><a href="/y">Y</a><a href="tel:1"><img alt="Ring"></a>', c)[0]
assert t.count("aria-label") == 2 and 'aria-label="WhatsApp"' in t and 'aria-label="Menu"' in t, t   # an unclear icon is not guessed
assert patches.steady('<img src="a.jpg"><img src=b.jpg><img width=5 src="a.jpg">', c)[0] == '<img width="40" height="30" src="a.jpg"><img src=b.jpg><img height="4" width=5 src="a.jpg">'
assert patches.steady('<img width=20 style="top:0" src="a.jpg">', {**c, "auto": True})[0] == '<img height="15" width=20 style="top:0;height:auto" src="a.jpg">'
assert patches.lang("<html><body>Bonjour tout le monde</body></html>", c)[1] == [] and 'lang="hi"' in patches.lang("<html><body>" + "नमस्ते दुनिया " * 10 + "</body></html>", c)[0]
assert patches.share("<html><head></head></html>", c)[1] == [] and "og:title" not in patches.share("<html><head></head></html>", c)[0]
assert deep.moved((1, 40, b"\0" * 100), (1, 40, b"\0" * 90 + b"\xff" * 10)) == .1 and deep.moved((1, 40, b""), (1, 90, b"")) == 1
print("deeper edits pass")

# ---- a website where one fix would change the look
src = T / "shop"
src.mkdir()
Image.effect_noise((900, 600), 60).convert("RGB").save(src / "a.jpg")
WORDS = "<h1>Tea shop</h1><p class=pale>Fresh tea from the hills for you and the whole family, sent in two days.</p><form><input name=email placeholder=Email><button>Send</button></form>"
(src / "style.css").write_text(".pale{color:#aaa}input[aria-label]{margin-left:300px}a i{display:block;width:20px;height:20px}")
(src / "index.html").write_text(f'<!doctype html><html><head><link rel=stylesheet href=style.css></head><body>{WORDS}<img src=a.jpg style="width:200px;height:auto"><a href="https://wa.me/1"><i></i></a></body></html>')
(src / ".env").write_text("SECRET=1")

srv, url = studio.serve()
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = url.split("/?")[0]
studio.reveal = lambda f: None


def ask(path, key=studio.KEY, host=None, data=b"{}"):
    q = urllib.request.Request(base + path, data=data, headers={"X-Key": key, **({"Host": host} if host else {})})
    try:
        return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(q, timeout=20).status
    except urllib.error.HTTPError as e:
        return e.code


assert ask("/api/state") == 200 and ask("/api/state", key="x") == 403 and ask("/api/state", host="evil.example") == 403
assert ask("/", data=None) == 403 and ask(f"/file?k={studio.KEY}&id=/etc&f=report.html", data=None) == 404
assert ask("/api/open", data=json.dumps(dict(id=str(src))).encode()) == 400 and ask("/api/run", data=b'{"folder":"/no/such"}') == 400

with sync_playwright() as pw:
    b = autofix.app.launch(pw)
    g = b.new_page(viewport=dict(width=1300, height=900))
    errs = []
    g.on("pageerror", lambda e: errs.append(str(e)))
    g.goto(url)
    g.fill("#folder", str(src))
    g.click("text=Start fixing")
    g.wait_for_selector("#stop")
    assert ask("/api/run", data=json.dumps(dict(folder=str(src))).encode()) == 400           # one at a time
    g.wait_for_selector("#view img", timeout=120000)
    r = json.loads((T / "shop-fixed/result.json").read_text("utf-8"))
    by = {d["key"]: d for d in r["done"]}
    assert "looked different" in by["labels"]["undone"][0][1], by["labels"]                     # the picture check caught it
    assert by["contrast"]["left"] == 0 and by["names"]["left"] == 0 and by["steady"]["kept"] and by["lang"]["kept"], by
    assert ".pale{color:#aaa}" in (src / "style.css").read_text() and ".pale{color:#aaa}" not in (T / "shop-fixed/site/style.css").read_text()
    assert r["speed"][1]["mb"] > 0 and sum(v["count"] for v in r["rules"][1]) < sum(v["count"] for v in r["rules"][0])
    g.fill("#purpose", "We only reply <b>to you</b>.")
    g.uncheck("#k-contrast")
    g.click("#again")
    g.wait_for_selector("#stop")
    g.wait_for_selector("#view img", timeout=120000)
    d = json.loads((T / "shop-fixed/details.json").read_text("utf-8"))
    assert d["skip"] == ["contrast"] and "We only reply" in d["form_purpose"]
    assert ".pale{color:#aaa}" in (T / "shop-fixed/site/style.css").read_text() and "&lt;b&gt;to you" in (T / "shop-fixed/site/index.html").read_text("utf-8")
    g.click("#pack")
    g.wait_for_function("document.querySelector('#toast').textContent.includes('Ready')")
    z = zipfile.ZipFile(next((T / "shop-fixed").glob("*-delivery.zip"))).namelist()
    assert any(n.endswith("site/index.html") for n in z) and any(n.endswith("report.html") for n in z) and not any(".env" in n for n in z), z
    g.click("#you")
    g.fill("#bn", "My <Web> Care")
    g.click("text=Save")
    g.wait_for_function("document.querySelector('#toast').textContent.includes('Saved')")
    assert "My &lt;Web&gt; Care" in (T / "shop-fixed/report.html").read_text("utf-8")
    g.set_viewport_size(dict(width=390, height=800))
    for where in (url, (T / "shop-fixed/report.html").as_uri()):
        g.goto(where)
        g.wait_for_timeout(900)
        assert g.evaluate("document.documentElement.scrollWidth") <= 390, where
    assert not errs, errs
    b.close()
print("ALL STUDIO TESTS PASS")
