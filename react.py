"""React websites: Vite, Create React App and Next.js.

Changes the source code, builds the site again after every change, opens its pages,
and undoes any change that does not help or that breaks something."""
import hashlib, json, os, re, shutil, socket, subprocess, time, urllib.error, urllib.request
from pathlib import Path
from urllib.parse import unquote
import patches

HERE = Path(__file__).resolve().parent
TYPES = {"next": "Next.js", "cra": "Create React App", "vite": "Vite"}
MOST, EACH = 15, 8       # pages opened, and files tried one at a time when a change fails as a whole
BUILT = ("dist", "build", "out")
CODE = (".js", ".jsx", ".ts", ".tsx", ".mjs")
KEY = "privacy-choice"   # the same name SiteCheck's banner uses

HOLD = """const KEY = "%s";
const w%s = typeof window === "undefined" ? null : window;
if (w) {   // harmless stand-ins, for code that calls a tracker before the visitor has chosen
  w.gtag = w.gtag || function () {};
  if (!w.fbq) { w.fbq = function () {}; w.fbq.held = 1; }
}
let now%s = null;
function choice() { try { return localStorage.getItem(KEY) || now; } catch { return now; } }

/** Runs start only after the visitor has pressed Accept. */
export function whenConsented(start%s) {
  if (!w) return;
  const go = () => { if (w.fbq && w.fbq.held) delete w.fbq; start(); };
  if (choice() === "yes") go(); else w.addEventListener("privacy-yes", go, { once: true });
}
"""
BANNER = """
export function Consented({ children }%s) {
  const [yes, setYes] = useState(false);
  useEffect(() => { whenConsented(() => setYes(true)); }, []);
  return yes ? <>{children}</> : null;
}

export function ConsentBanner() {
  const [open, setOpen] = useState(false);
  useEffect(() => { if (!choice()) setOpen(true); }, []);
  const save = (answer%s) => {
    const before = choice();
    now = answer;
    try { localStorage.setItem(KEY, answer); } catch {}
    setOpen(false);
    if (answer === "yes" && before !== "yes") w.dispatchEvent(new Event("privacy-yes"));
    if (answer === "no" && before === "yes") w.location.reload();
  };
  return (
    <>
      <div id="pc-box" role="dialog" aria-label="Privacy choices" hidden={!open}
        style={{ position: "fixed", left: 16, right: 16, bottom: 16, zIndex: 99999, maxWidth: 560, padding: 18, background: "#fff", color: "#17232b", border: "1px solid #84929a", borderRadius: 6, font: "15px/1.5 sans-serif" }}>
        <p style={{ margin: "0 0 12px" }}>{%s}%s</p>
        <button type="button" data-pc="yes" style={{ padding: "10px 18px" }} onClick={() => save("yes")}>Accept</button>{" "}
        <button type="button" data-pc="no" style={{ padding: "10px 18px" }} onClick={() => save("no")}>Reject</button>
      </div>
      <button type="button" id="pc-open" style={{ padding: "10px 18px", margin: 8 }} onClick={() => setOpen(true)}>Privacy choices</button>
    </>
  );
}
"""


def kind(src):
    """next, cra, vite, or '' when the folder is not a React project."""
    try:
        p = json.loads((src / "package.json").read_text("utf-8-sig"))
    except (OSError, ValueError):
        return ""
    has = {**p.get("devDependencies", {}), **p.get("dependencies", {})}
    if "react" not in has:
        return ""
    return "next" if "next" in has else "cra" if "react-scripts" in has else "vite" if "vite" in has and (src / "index.html").is_file() else "other"


def ready(af, src, k, say):
    """Stop early, in plain words, when this computer or project cannot be used."""
    if k == "other":
        raise af.Stop("This React project was not made with Vite, Create React App or Next.js, so Auto-Fixer cannot build it yet.")
    if not shutil.which("node") or not shutil.which("npm"):
        raise af.Stop("React websites need Node.js, which is free. Install it from nodejs.org, then run this again.")
    if not (HERE / "node_modules" / "@babel" / "parser").is_dir():
        say("Setting up the React part. This happens only once.")
        run(af, HERE, ["npm", "install", "--ignore-scripts", "--no-audit", "--no-fund"], "The React part could not be set up")


def env():
    e = {k: v for k, v in os.environ.items() if k not in ("NODE_ENV", "CI")}
    return {**e, "CI": "false", "NEXT_TELEMETRY_DISABLED": "1", "BROWSER": "none", "NO_COLOR": "1"}


def run(af, folder, cmd, problem, timeout=900):
    try:
        r = subprocess.run([shutil.which(cmd[0]) or cmd[0], *cmd[1:]], cwd=folder, env=env(), stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        raise af.Stop(f"{problem}: it took too long.")
    if r.returncode:
        raise af.Stop(f"{problem}:\n" + "\n".join((r.stdout + r.stderr).strip().splitlines()[-25:]))


class Project:
    """A working copy that can be changed, built and opened."""
    def __init__(self, af, src, work, k, say):
        self.af, self.src, self.work, self.kind = af, src, work, k
        self.server = self.node = None
        self.base = self.prefix = ""
        self.hash = False
        self.changed = {}        # file -> new bytes, for the finished copy
        self.fill(say)

    def fill(self, say):
        mods, stamp = self.work / "node_modules", self.work / "node_modules" / ".auto-fixer"
        locks = [self.src / n for n in ("package.json", "package-lock.json", "yarn.lock", "pnpm-lock.yaml", ".npmrc")]
        want = "".join(hash_of(f) for f in locks if f.is_file())
        reuse = stamp.is_file() and stamp.read_text() == want
        if self.work.exists():
            for p in self.work.iterdir():
                if p != mods or not reuse:
                    shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink()
        self.af.copy(self.src, self.work)
        for d in (*BUILT, ".next"):
            if self.made(d):
                shutil.rmtree(self.work / d)
        if reuse:
            return
        say("Getting the packages this website uses. This can take a few minutes...")
        quiet = ["--ignore-scripts", "--include=dev", "--no-audit", "--no-fund"]
        problem = "The website's packages could not be installed"
        try:
            run(self.af, self.work, ["npm", "ci" if (self.src / "package-lock.json").is_file() else "install", *quiet], problem)
        except self.af.Stop:
            run(self.af, self.work, ["npm", "install", *quiet, "--legacy-peer-deps"], problem)
        stamp.write_text(want)

    def made(self, d):
        """True for a folder that a build wrote, never for a folder of source code."""
        f = self.work / d
        return f.is_dir() and (d == ".next" or (f / "index.html").is_file())

    def build(self):
        """Build and open the site. Raises Stop if the build fails."""
        self.close()
        for d in (*BUILT, ".next"):
            if self.made(d):
                shutil.rmtree(self.work / d)
        run(self.af, self.work, ["npm", "run", "build"], "The website did not build")
        self.out = next((self.work / d for d in BUILT if (self.work / d / "index.html").is_file()), None)
        if self.kind == "next" and not self.out:
            self.start_next()
            return
        if not self.out:
            raise self.af.Stop("The website was built, but its index.html was not found in dist, build or out.")
        if self.kind != "next":
            self.prefix = prefix(self.out)
        self.server, base = self.af.serve(self.out, self.prefix, spa=self.kind != "next")
        self.base = base + ("/#" if self.hash else "")

    def start_next(self):
        try:
            self.prefix = json.loads((self.work / ".next" / "routes-manifest.json").read_text("utf-8")).get("basePath", "")
        except (OSError, ValueError):
            self.prefix = ""
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.node = subprocess.Popen([shutil.which("node"), str(self.work / "node_modules/next/dist/bin/next"), "start", "-p", str(port), "-H", "127.0.0.1"],
                                     cwd=self.work, env=env(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.base = f"http://127.0.0.1:{port}{self.prefix}"
        direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for _ in range(120):
            try:
                direct.open(self.base + "/", timeout=10).close()
                return
            except urllib.error.HTTPError:
                return
            except OSError:
                if self.node.poll() is not None:
                    break
                time.sleep(.5)
        self.close()
        raise self.af.Stop("The Next.js website was built but did not start.")

    def close(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
        if self.node:
            self.node.terminate()
            try:
                self.node.wait(15)
            except subprocess.TimeoutExpired:
                self.node.kill()
                self.node.wait()
        self.server = self.node = None

    def code(self):
        """[{file, text}] for the website's own code."""
        out = []
        for f in self.af.listing_own(self.work):
            if f.endswith(CODE) and not re.search(r"(^|/)(public|\.next|__tests__|coverage)/|\.(test|spec|config|stories|min)\.\w+$|\.d\.ts$|(^|/)\.", f):
                text, enc = self.af.load(self.work / f)
                if enc == "utf-8" and len(text) < 1_000_000:
                    out.append(dict(file=f, text=text))
        return out

    def jsx(self, mode, **c):
        r = subprocess.run([shutil.which("node"), str(HERE / "jsx.mjs")], input=json.dumps(dict(mode=mode, files=self.code(), ctx=dict(
            dict(known=patches.KNOWN, personal=patches.PERSONAL.pattern, trackers=self.af.scanner.TRACKERS, kind=self.kind, links=patches.LINKS, hints=patches.HINTS, sizes={}, pictures={}, purpose="", policy="", helper="", banner_in="", words={}), **c))),
            capture_output=True, text=True, encoding="utf-8", timeout=180)
        if r.returncode:
            raise self.af.Stop("The React code could not be read: " + r.stderr.strip()[-400:])
        return json.loads(r.stdout)


def prefix(built):
    """The folder name the website expects to live under, such as /shop, or ''."""
    m = re.search(r"""(?:src|href)=["']?(/[^"'\s>]*?)/(?:assets|static)/""", (built / "index.html").read_text("utf-8", "replace"))
    return m[1] if m else ""


def hash_of(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


def first(work, *names):
    return next((n for n in names if (work / n).is_file()), "")


def find_pages(pr, q):
    """Addresses from the code and from links on the homepage, without the ones that need an id."""
    found = [""]
    if pr.kind == "next":
        for f in pr.af.listing_own(pr.work):
            m = re.fullmatch(r"(?:src/)?app/(.*?)/?page\.(?:jsx?|tsx?|mdx?)", f) or re.fullmatch(r"(?:src/)?pages/(?!api/|_)(.+)\.(?:jsx?|tsx?|mdx?)", f)
            if m and not re.search(r"\[|@|\(\.", m[1]):
                parts = [x for x in m[1].split("/") if x and not x.startswith("(")]
                found.append("/".join(parts[:-1] if parts and parts[-1] == "index" and "/page." not in f and "pages/" in f else parts))
    else:
        found += [r.strip("/") for r in pr.jsx("scan")["routes"] if not re.search(r"[:*?]", r)]
    ctx = q.new_context()
    try:
        p = ctx.new_page()
        p.goto(pr.base + "/", wait_until="load", timeout=30000)
        p.wait_for_timeout(700)
        markup = p.content()
        root = pr.base + "/"
        for h in p.evaluate("[...document.links].map(a=>a.href)"):
            if h.startswith(root):
                path = unquote((h[len(root):] if pr.hash else h[len(root):].split("#")[0]).split("?")[0]).strip("/")
                if not re.search(r"\.\w{2,5}$", path):
                    found.append(path)
    finally:
        ctx.close()
    return list(dict.fromkeys(found)), markup


def site(af, q, src, out, k, details, country, say):
    """Same results as autofix.html_site, for a React project."""
    pr = Project(af, src, out / "work", k, say)
    try:
        return _site(af, pr, q, src, out, details, country, say)
    finally:
        pr.close()


def _site(af, pr, q, src, out, details, country, say):
    pr.hash = pr.kind != "next" and pr.jsx("scan")["hash"]
    say(f"Building the {TYPES[pr.kind]} website as it is now...")
    pr.build()
    pages, markup = find_pages(pr, q)
    todo = []
    if len(pages) > MOST:
        todo.append(f"Only {MOST} of {len(pages)} page addresses were opened while testing. Look at the others yourself: {', '.join('/' + p for p in pages[MOST:MOST + 10])}.")
        pages = pages[:MOST]
    say(f"Checking {len(pages)} page(s) as they are now...")
    af.tell("look", when="before")
    old = af.sitecheck(q, pr.base, "", country)
    af.deep.album(q, pr.base, pages[:af.SHOWN], out / "shots", "before")
    fast = af.deep.speed(q, pr.base, "")

    def look_all():
        return {p: af.look(q, pr.base, p) for p in pages}
    todo += af.deep.visitor(q, pr.base, pages)
    now = af.first_look(q, pr.base, pages)
    state = dict(now=now)
    start, skip = now, set(details.get("skip", []))
    total = lambda s, key: sum(s[p]["bad"][key] for p in pages)
    name = lambda p: "/" + p
    ctx = dict(details=details, ask_pictures=set(), ask_purpose=False)
    done = []

    def attempt(key, files):
        """Write the files, build, look at every page. '' if the change can stay, else why it was undone."""
        was = {f: (pr.work / f).read_bytes() if (pr.work / f).is_file() else None for f in files}
        for f, b in files.items():
            (pr.work / f).parent.mkdir(parents=True, exist_ok=True)
            (pr.work / f).write_bytes(b)
        before = state["now"]
        try:
            pr.build()
            new = look_all()
            why = next((w for p in pages if (w := worse_page(key, before[p], new[p]))), "")
            if why:   # a page may only have been mid-movement, so look once more
                new = look_all()
                why = next((w for p in pages if (w := worse_page(key, before[p], new[p]))), "")
            if not why and key != "weight" and total(new, key) >= total(before, key):
                why = "it did not solve the problem"
            if not why and key == "mobile" and any(af.phone_width(q, pr.base, p) > 400 for p in pages):
                why = "a page is wider than a phone screen, so its layout needs work first"
            if not why and key == "trackers":
                why = next((w for p in [p for p in pages if before[p]["bad"][key]][:3] if (w := af.consent_works(q, pr.base, p))), "")
        except af.Stop as e:
            why = "the website did not build with it: " + next((x.strip() for x in str(e).splitlines()[1:] if re.search(r"error", x, re.I) and "occurred" not in x), "see the build message")[:200]
        if why:
            for f, b in was.items():
                (pr.work / f).unlink() if b is None else (pr.work / f).write_bytes(b)
            state["stale"] = True
            return why
        state.update(now={p: af.settle(new[p], before[p]) for p in pages}, stale=False)
        pr.changed.update(files)
        return ""

    def worse_page(key, a, b):
        if b["bad"].get(key, 0) > a["bad"].get(key, 0):
            return f"it made a page worse ({af.NAMES[key].lower()})"
        flat = lambda l: {**l, "bad": {**l["bad"], key: 0}}   # one page may stay the same while others improve
        return af.worse(key, flat(a), flat(b))

    def step(key, files, notes=(), split=True, left_note=""):
        """One fix. Tries all its files together, then one by one if that fails."""
        before, kept, undone = state["now"], [], []
        if key in skip:
            if total(before, key):
                done.append(dict(key=key, kept=[], undone=[], left=total(before, key), files=[], notes=[], diff=[], off=True))
            return
        af.tell("fix", key=key, name=af.NAMES[key])
        was = {f: (pr.work / f).read_bytes() if (pr.work / f).is_file() else None for f in files}
        if files:
            why = attempt(key, files)
            if why and split and len(files) > 1:
                for f in sorted(files)[:EACH]:
                    w = attempt(key, {f: files[f]})
                    if w:
                        undone.append((f, w))
                undone += [(f, why) for f in sorted(files)[EACH:]]
            elif why:
                undone = [(", ".join(sorted(files)), why)]
            after = state["now"]
            kept = [(name(p), before[p]["bad"][key], after[p]["bad"][key]) for p in pages if after[p]["bad"][key] < before[p]["bad"][key]]
        left = total(state["now"], key)
        bad = {f for u, _ in undone for f in u.split(", ")}
        done.append(dict(key=key, kept=kept, undone=undone, left=left, files=sorted(set(files) - bad), diff=af.difference(was, pr.work), notes=[n for n in notes if n[0] not in bad]))
        if kept or undone or left:
            say(f"  {af.NAMES[key]}: {len(kept)} page(s) fixed, {len(undone)} change(s) undone, {left} problem(s) left")
        if left and left_note and not undone:
            todo.append(left_note)

    say("Trying each fix. The website is built again after each one...")
    enc = lambda files: {f: t.encode("utf-8") for f, t in files.items()}
    shell = {"vite": "index.html", "cra": "public/index.html"}.get(pr.kind, "")
    words = patches.page_words(patches.Map(markup), dict(details=details))
    own = next((p for p in pages if "privacy" in p.lower()), "")
    policy = (("#/" if pr.hash else pr.prefix + "/") + own) if own else ""

    for key in ("lang", "mobile", "google", "share"):
        if not total(state["now"], key):
            continue
        if shell:
            text, e = af.load(pr.work / shell)
            new, notes = getattr(patches, key)(text, dict(ctx, words=words, read=" ".join(t for p in pages for t in state["now"][p]["words"])))
            step(key, {shell: new.encode(e, "xmlcharrefreplace")} if new != text else {}, [(shell, n) for n in notes],
                 left_note="Some pages still lack a title or description. They need their own wording from the owner." if key == "google" else "")
        elif key == "google":
            layout = first(pr.work, *(f"{d}layout.{x}" for d in ("app/", "src/app/") for x in ("tsx", "jsx", "js")))
            blank = {"title": words[0], "description": words[1]}
            r = pr.jsx("meta", words=blank) if layout else dict(files={}, notes=[])
            files = {f: t for f, t in r["files"].items() if f == layout}
            step(key, enc(files), [n for n in r["notes"] if n[0] == layout],
                 left_note="Some pages still lack a title or description. Add them in the page's own metadata, or in next/head for the older pages folder.")
        elif key != "share":
            step(key, {})
    if total(state["now"], "labels"):
        r = pr.jsx("labels")
        step("labels", enc(r["files"]))
        todo += r["manual"] if total(state["now"], "labels") else []
    if total(state["now"], "alt"):
        r = pr.jsx("alt", pictures={a: b for a, b in details.get("pictures", {}).items() if isinstance(b, str)})
        ctx["ask_pictures"] |= set(r["pictures"])
        step("alt", enc(r["files"]))
        todo += r["manual"]
    if total(state["now"], "form"):
        r = pr.jsx("form", purpose=details.get("form_purpose", "").strip(), policy=policy)
        ctx["ask_purpose"] = r["askPurpose"]
        step("form", enc(r["files"]), left_note="" if r["askPurpose"] else "A form still needs a privacy note. Its boxes come from a component or an outside service, so add the note by hand.")
    for key in ("names", "steady"):
        if total(state["now"], key):
            know = sizes(af, pr) if key == "steady" else {}
            r = pr.jsx(key, sizes=know)
            step(key, enc(r["files"]))
            if key == "steady" and r["files"] and key not in skip and not done[-1]["kept"]:   # try again for styles that set only a width
                done.pop()
                step(key, enc(pr.jsx(key, sizes=know, auto=True)["files"]))
            todo += r["manual"] if total(state["now"], key) else []
    if total(state["now"], "contrast"):
        step("contrast", *clear_text(af, pr, state["now"]), split=True,
             left_note="Some text is still hard to read. Its colour comes from a class library or from code, so change it there. The report's rule list shows where.")
    hold_trackers(af, pr, state, step, pages, total, shell, policy, todo)
    if "weight" not in skip:
        weigh(af, pr, attempt, done, say)

    if state.get("stale"):
        pr.build()
    say("Checking the fixed copy...")
    af.tell("look", when="after")
    new = af.sitecheck(q, pr.base, "", country)
    af.deep.album(q, pr.base, pages[:af.SHOWN], out / "shots", "after")
    ctx.update(start=start, now=state["now"], pages=pages, speed=[fast, af.deep.speed(q, pr.base, "")])
    af.copy(src, out / "site")
    for f, b in pr.changed.items():
        (out / "site" / f).parent.mkdir(parents=True, exist_ok=True)
        (out / "site" / f).write_bytes(b)
    ready_made = out / "built"
    if ready_made.exists():
        shutil.rmtree(ready_made)
    if pr.out:
        shutil.copytree(pr.out, ready_made)
    return old, new, done, ctx, list(dict.fromkeys(todo))


def sizes(af, pr):
    """{how the code names a picture: its size}"""
    out = {}
    for f in af.listing_own(pr.work):
        if f.lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".gif")) and (size := af.measure(pr.work / f)):
            out["/" + f[7:] if f.startswith("public/") else f] = list(size)
    return out


def clear_text(af, pr, now):
    """Style sheets with readable colours in place of pale ones, and what changed."""
    found, _ = af.deep.groups(now)
    sheets = {f: af.load(pr.work / f) for f in af.listing_own(pr.work) if f.endswith((".css", ".scss", ".sass", ".less")) and not f.startswith("public/")}
    new, notes = {f: t for f, (t, _) in sheets.items()}, []
    for (_, rule, _), pairs in found.items():
        colour = af.deep.readable(pairs)
        for f in new:
            if colour and (t := af.deep.recolor(new[f], rule, colour)) != new[f]:
                new[f] = t
                notes.append((f, f"{rule[:80]}: {pairs[0]['fg']} to {colour}"))
                break
    return {f: t.encode(sheets[f][1]) for f, t in new.items() if t != sheets[f][0]}, notes


def hold_trackers(af, pr, state, step, pages, total, shell, policy, todo):
    ts = (pr.work / "tsconfig.json").is_file()
    top = "src/" if (pr.work / "src").is_dir() else ""
    nxt = pr.kind == "next"
    ext = ("tsx" if ts else "jsx") if nxt else ("ts" if ts else "js")
    helper = next(f"{top}{n}.{ext}" for n in ("privacy-consent", "auto-fixer-consent") if not (pr.work / f"{top}{n}.{ext}").exists())
    seat = first(pr.work, *(f"{d}{n}.{x}" for d in ("", "src/") for n in ("app/layout", "pages/_app") for x in ("tsx", "jsx", "js"))) if nxt else ""
    r = pr.jsx("trackers", helper=helper, banner_in=seat)
    files, names = dict(r["files"]), set(r["trackers"])
    made = HOLD % (KEY, *((": any", ": string | null", ": () => void") if ts else ("",) * 3))
    if nxt:
        link = ' <a href={%s}>Privacy policy</a>' % json.dumps(policy) if policy else ""
        ask = f"We would like to use {', '.join(sorted(names))} to understand visits and improve our marketing. Is that okay?"
        made = '"use client";\nimport { useEffect, useState%s } from "react";\n\n' % (", type ReactNode" if ts else "") + made + BANNER % (
            ": { children: ReactNode }" if ts else "", ": string" if ts else "", json.dumps(ask, ensure_ascii=False), link)
        if names and not seat:
            todo.append("No layout or _app file was found, so the consent banner could not be added.")
            return
    else:
        text, e = af.load(pr.work / shell)
        new, more = patches.trackers(text, dict(trackers=af.scanner.TRACKERS, banner=af.fixes.BANNER, policy=policy, also=names))
        if new != text:
            files[shell] = new
            names |= set(more[0].split(", "))
    found = bool(names)
    if found and any(f in files for f in r["files"]) and r["trackers"]:
        files[helper] = made
    if not total(state["now"], "trackers"):
        if found:
            todo.append(f"The code has {', '.join(sorted(names))}, but it did not start during the test, so it was left as it was. It may need a setting that only the live website has.")
        return
    if any(state["now"][p]["banner"] for p in pages):
        todo.append("This website already has a consent banner, but trackers start before a choice. Change that banner's settings instead of adding a second one.")
        files = {}
    if shell in files:
        files[shell] = files[shell].encode(af.load(pr.work / shell)[1], "xmlcharrefreplace")
    step("trackers", {f: t if isinstance(t, bytes) else t.encode("utf-8") for f, t in files.items()} if found else {}, split=False,
         left_note="" if not files else "Some trackers still start before consent. They are started by a package or an embedded frame.")
    if not found:
        todo.append("The tracker's code was not found in this project. A package or an embedded frame starts it, so hold it back by hand.")
    todo.extend(r["manual"])


def weigh(af, pr, attempt, done, say):
    """Lighter versions of heavy pictures that the code names and the styles do not."""
    own = af.listing_own(pr.work)
    text = " ".join(af.load(pr.work / f)[0] for f in own if f.endswith((*CODE, ".html", ".mdx")))
    css = " ".join(af.load(pr.work / f)[0] for f in own if f.endswith((".css", ".scss", ".sass", ".less"))) + " ".join(re.findall(r"url\([^)]*\)", text))
    light = {}
    for f in own:
        p = pr.work / f
        if f.lower().endswith((".jpg", ".jpeg", ".png", ".webp")) and p.stat().st_size > af.BIG and p.name in text and p.name not in css:
            b = af.shrink(p)
            if b:
                light[f] = b
    if not light:
        return
    size = {f: (pr.work / f).stat().st_size for f in light}
    why, undone = attempt("weight", light), []
    if why and len(light) > 1:
        for f in sorted(light)[:EACH]:
            w = attempt("weight", {f: light[f]})
            undone += [(f, w)] if w else []
        undone += [(f, why) for f in sorted(light)[EACH:]]
    elif why:
        undone = [(f, why) for f in light]
    bad = {f for f, _ in undone}
    kept = [(f, size[f], len(light[f])) for f in sorted(light) if f not in bad]
    say(f"  {af.NAMES['weight']}: {len(kept)} picture(s) made lighter, {len(undone)} not changed")
    done.append(dict(key="weight", kept=kept, undone=undone, left=0, notes=[], diff=[]))
