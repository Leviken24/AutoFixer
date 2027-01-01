"""Tests with made-up React websites that are really installed and built, so this needs Node.js and internet.
Run: python tests/test_react.py [vite] [cra] [next] [nextpages]"""
import hashlib, json, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import autofix, react
from PIL import Image
T = Path(tempfile.mkdtemp())
autofix.store.DB = T / "db" / "t.db"
WHICH = sys.argv[1:] or ["vite", "cra", "next", "nextpages"]
say = lambda *a: print(*a, flush=True)
ABOUT = "A made-up online clothing shop for testing. Cotton shirts and kurtas, sent anywhere in India within five days."
PIXEL = '''!function(f,b){if(f.fbq)return;f.fbq=function(){};var s=b.createElement("script");s.src="https://connect.facebook.net/en_US/fbevents.js";b.head.appendChild(s)}(window,document);fbq("init","1");'''


def write(root, files):
    for f, t in files.items():
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        (root / f).write_bytes(t.encode("utf-8"))


def picture(f):
    f.parent.mkdir(parents=True, exist_ok=True)
    Image.effect_noise((1800, 1200), 60).convert("RGB").save(f, quality=97)


def package(scripts, **deps):
    return json.dumps(dict(name="shop", private=True, version="1.0.0", scripts=scripts, dependencies=deps), indent=2)


FORM = '''export default function Form() {
  return (
    <form action="/send" method="post">
      <input name="name" placeholder="Your name" />
      <input type="tel" name="phone" />
      <input name="zq7" />
      <label>City <input name="city" /></label>
      <label>Order number *</label><input name="zq8" placeholder="e.g. 1024" />
      <button className="go">Send</button>
    </form>
  );
}
'''

def vite(root):
    """TypeScript, a folder prefix, a type check in the build, trackers in both HTML and code."""
    write(root, {
        "package.json": package(dict(build="tsc --noEmit && vite build"), **{"react": "^19", "react-dom": "^19", "react-router-dom": "^7", "vite": "^8", "@vitejs/plugin-react": "^6", "typescript": "^5", "@types/react": "^19", "@types/react-dom": "^19"}),
        "tsconfig.json": json.dumps(dict(compilerOptions=dict(target="ES2022", lib=["ES2022", "DOM"], module="ESNext", moduleResolution="bundler", jsx="react-jsx", strict=True, skipLibCheck=True, types=["vite/client"]), include=["src"])),
        "vite.config.js": 'import react from "@vitejs/plugin-react";\nexport default { base: "/shop/", plugins: [react()] };\n',
        "index.html": f'<!doctype html>\n<html lang="en">\n  <head>\n    <meta charset="UTF-8" />\n    <script>{PIXEL}</script>\n  </head>\n  <body>\n    <div id="root"></div>\n    <script type="module" src="/src/main.tsx"></script>\n  </body>\n</html>\n',
        "src/main.tsx": 'import { createRoot } from "react-dom/client";\nimport { BrowserRouter } from "react-router-dom";\nimport App from "./App";\ncreateRoot(document.getElementById("root")!).render(<BrowserRouter basename="/shop"><App /></BrowserRouter>);\n',
        "src/App.tsx": '''import { useEffect } from "react";
import { Link, Route, Routes } from "react-router-dom";
import Form from "./parts/Form";
import shirt from "./shirt.jpg";

function load() {
  const s = document.createElement("script");
  s.src = "https://www.googletagmanager.com/gtag/js?id=G-TEST";
  document.head.appendChild(s);
}
const Home = () => <main><h1>Anvi Cotton Store</h1><p>%s</p><img src={shirt} width="300" /><p>{new Date().toISOString()}</p><Link to="/contact">Contact</Link> <Link to="/privacy">Privacy policy</Link></main>;
const Contact = () => <main><h1>Contact</h1><Form /></main>;
const Team = () => <main><h1>Team</h1><Form /></main>;
const Privacy = () => <main><h1>Privacy</h1><p>Words about privacy.</p></main>;

export default function App() {
  useEffect(() => { load(); }, []);
  return <Routes>
    <Route path="/" element={<Home />} />
    <Route path="/contact" element={<Contact />} />
    <Route path="/about"><Route path="team" element={<Team />} /></Route>
    <Route path="/privacy" element={<Privacy />} />
    <Route path="/item/:id" element={<Home />} />
  </Routes>;
}
''' % ABOUT,
        "src/parts/Form.tsx": FORM})
    picture(root / "src/shirt.jpg")


def cra(root):
    """Create React App with # addresses, and a label change that breaks the page."""
    write(root, {
        "package.json": package(dict(build="react-scripts build"), **{"react": "^19", "react-dom": "^19", "react-router-dom": "^6", "react-scripts": "5.0.1"}) ,
        "public/index.html": '<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8" />\n<script async src="https://www.googletagmanager.com/gtag/js?id=G-TEST"></script>\n<script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments)}gtag("js",new Date());</script>\n</head>\n<body>\n<div id="root"></div>\n</body>\n</html>\n',
        "src/index.js": 'import { createRoot } from "react-dom/client";\nimport { HashRouter, Routes, Route } from "react-router-dom";\nimport Form from "./Form";\nimport Fragile from "./Fragile";\n'
                        f'const Home = () => <main><h1>Anvi Cotton Store</h1><p>{ABOUT}</p><img src="/hero.jpg" width="300" /><a href="#/contact">Contact</a></main>;\n'
                        'createRoot(document.getElementById("root")).render(<HashRouter><Routes><Route path="/" element={<Home />} /><Route path="/contact" element={<Form />} /><Route path="/fragile" element={<Fragile />} /></Routes></HashRouter>);\n',
        "src/Form.js": FORM,
        "src/Fragile.js": 'import { useEffect } from "react";\nexport default function Fragile() {\n  useEffect(() => { if (document.getElementById("q").hasAttribute("aria-label")) throw new Error("fragile"); }, []);\n  return <input id="q" name="email" />;\n}\n'})
    picture(root / "public/hero.jpg")


def nextapp(root):
    """Next.js app folder, TypeScript, tracker through next/script and a plain script."""
    write(root, {
        "package.json": package(dict(build="next build"), **{"next": "^16", "react": "^19", "react-dom": "^19", "typescript": "^5", "@types/react": "^19", "@types/node": "^22"}),
        "app/layout.tsx": f'import Script from "next/script";\n\nexport const metadata = {{ openGraph: {{ siteName: "x" }} }};\n\nexport default function Layout({{ children }}: {{ children: React.ReactNode }}) {{\n  return (\n    <html lang="en">\n      <body>\n        {{children}}\n        <Script src="https://www.googletagmanager.com/gtag/js?id=G-TEST" strategy="afterInteractive" />\n        <script dangerouslySetInnerHTML={{{{ __html: `{PIXEL}` }}}} />\n      </body>\n    </html>\n  );\n}}\n',
        "app/page.tsx": f'import Link from "next/link";\n\nexport default function Page() {{\n  return <main><h1>Anvi Cotton Store</h1><p>{ABOUT}</p><img src="/hero.jpg" width={{300}} /><Link href="/contact">Contact</Link></main>;\n}}\n',
        "app/(info)/contact/page.tsx": 'import Form from "../../form";\n\nexport default function Page() {\n  return <main><h1>Contact</h1><Form /></main>;\n}\n',
        "app/item/[id]/page.tsx": "export default function Page() {\n  return <p>Item</p>;\n}\n",
        "app/form.tsx": FORM})
    picture(root / "public/hero.jpg")


def nextpages(root):
    """Next.js pages folder in plain JavaScript."""
    write(root, {
        "package.json": package(dict(build="next build"), **{"next": "^16", "react": "^19", "react-dom": "^19"}),
        "next.config.js": 'module.exports = { basePath: "/shop" };\n',
        "pages/_app.js": 'import Script from "next/script";\n\nexport default function App({ Component, pageProps }) {\n  return <><Script src="https://www.googletagmanager.com/gtag/js?id=G-TEST" /><Component {...pageProps} /></>;\n}\n',
        "pages/index.js": f'export default function Home() {{\n  return <main><h1>Anvi Cotton Store</h1><p>{ABOUT}</p><a href="/shop/contact">Contact</a></main>;\n}}\n',
        "pages/contact/index.js": 'import Form from "../../parts/form";\n\nexport default function Contact() {\n  return <main><h1>Contact</h1><Form /></main>;\n}\n',
        "parts/form.js": FORM})


def prints(root):
    return {f: hashlib.sha256((root / f).read_bytes()).hexdigest() for f in autofix.listing(root)}


def check(name, make, picture_key):
    say(f"---- {name}")
    src = T / name
    make(src)
    was = prints(src)
    r = autofix.fix(src, say=say)
    out = T / f"{name}-fixed"
    assert prints(src) == was, "the original folder changed"
    by = {d["key"]: d for d in r["done"]}
    left = lambda k: by[k]["left"]
    assert r["after"] > r["before"], r
    assert by["trackers"]["kept"] and left("trackers") == 0, by["trackers"]
    assert by["labels"]["kept"] and any("line 6" in t for t in r["todo"]), r["todo"]     # zq7: no guess, a note instead
    assert any("form_purpose" in t for t in r["todo"])
    d = json.loads((out / "details.json").read_text("utf-8"))
    assert list(d["pictures"]) == ([picture_key] if picture_key else []), d
    d.update(business="Anvi (demo)", form_purpose='We reply to your "question" and {nothing} else.')
    d["pictures"] = {picture_key: 'White "cotton" shirt'} if picture_key else {}
    (out / "details.json").write_text(json.dumps(d), "utf-8")
    r2 = autofix.fix(src, say=say)
    by2 = {d["key"]: d for d in r2["done"]}
    assert by2["form"]["left"] == 0 and by2["form"]["kept"] and r2["after"] > r["after"], (r2["before"], r["after"], r2["after"], by2["form"])
    if picture_key:
        assert by2["alt"]["left"] == 0 and by2["weight"]["kept"], r2["done"]
    assert prints(src) == was
    site = out / "site"
    assert not (site / "node_modules").exists() and not (site / ".next").exists()
    again = T / f"{name}-again"
    autofix.copy(src, again)
    subprocess.run(["git", "apply", "--whitespace=nowarn", str(out / "changes.patch")], cwd=again, check=True)
    for f in autofix.listing(site):
        if f.endswith(react.CODE + (".html",)):
            assert (again / f).read_bytes() == (site / f).read_bytes(), f
    say(f"{name} passes: {r['before']} -> {r['after']} -> {r2['after']}")
    return by2, site, out


if "vite" in WHICH:
    by, site, out = check("vite", vite, "src/shirt.jpg")
    assert {p for p, *_ in by["labels"]["kept"]} == {"/contact", "/about/team"}
    assert "whenConsented(" in (site / "src/App.tsx").read_text("utf-8") and "text/plain" in (site / "index.html").read_text("utf-8")
    assert '/shop/privacy' in (site / "src/parts/Form.tsx").read_text("utf-8") and (out / "built/index.html").is_file()
if "cra" in WHICH:
    by, site, out = check("cra", cra, "/hero.jpg")
    assert any("Fragile" in f and "fragile" in w for f, w in by["labels"]["undone"]), by["labels"]
    assert "aria-label" not in (site / "src/Fragile.js").read_text("utf-8").replace('hasAttribute("aria-label")', "")
if "next" in WHICH:
    by, site, out = check("next", nextapp, "/hero.jpg")
    t = (site / "app/layout.tsx").read_text("utf-8")
    assert by["google"]["left"] == 0 and 'title: "Anvi Cotton Store"' in t and "<ConsentBanner />" in t and t.count("<Consented>") == 2 and "<script" not in t, t
if "nextpages" in WHICH:
    by, site, out = check("nextpages", nextpages, "")
    assert by["google"]["left"] and not by["google"]["files"]      # said plainly, not guessed

odd = T / "odd"; write(odd, {"package.json": package({}, react="^19", gatsby="^5")})
try: autofix.fix(odd, say=say); raise SystemExit("should have stopped")
except autofix.Stop as e: assert "was not made with" in str(e)
broken = T / "broken"; vite(broken); (broken / "src/App.tsx").write_text("const x: number = 'a'; export default x;")
if "vite" in WHICH:
    try: autofix.fix(broken, say=say); raise SystemExit("should have stopped")
    except autofix.Stop as e: assert "did not build" in str(e) and "TS2322" in str(e), e
print("ALL REACT TESTS PASS")
