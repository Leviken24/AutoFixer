"""Auto-Fixer Studio: a window in your browser to run fixes, review them and send the result.
Start it with start.bat, or: python studio.py. It is open only to this computer."""
import json, mimetypes, os, re, secrets, signal, subprocess, sys, threading, time, webbrowser, zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
import autofix, react

HERE = Path(__file__).resolve().parent
DATA = autofix.DATA
KEY = secrets.token_urlsafe(24)
LOCK = threading.Lock()
RUN = dict(status="idle", lines=[], events=[], folder="", out="", error="", at=0, job=None)
OPEN = {}   # folders shown in the browser: {(path, which): (server, address)}
HANDOVER = """What is in this delivery

report.html      Open this first. It shows the website before and after, and every change.
site             The repaired website files.{built}
changes.patch    Every text change, for a developer to review or apply with git.

Before you upload: keep a backup of the live website, and look over the changed pages.
After you upload: send a test message through each form.{env}
"""


class Bad(Exception):
    pass


def read(path, other):
    try:
        return json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return other


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.write_text(json.dumps(value, indent=2, ensure_ascii=False), "utf-8")
    part.replace(path)


def projects():
    """Finished results that still exist, newest first."""
    out = []
    for p in read(DATA / "projects.json", []):
        r = read(Path(p) / "result.json", {})
        if r.get("done") is not None:
            out.append(dict(id=p, name=r["name"], kind=r["kind"], before=r["before"], after=r["after"], at=r["at"]))
    return sorted(out, key=lambda x: -x["at"])


def known(pid):
    """Only folders that Auto-Fixer made can be opened."""
    if pid not in read(DATA / "projects.json", []) or not (Path(pid) / "result.json").is_file():
        raise Bad("That result was not found.")
    return Path(pid)


def start(folder, url="", details=None):
    src = Path(folder.strip().strip('"')).expanduser()
    if not folder.strip() or not src.is_dir():
        raise Bad("That folder was not found. Check the path and try again.")
    src = src.resolve()
    out = src.with_name(src.name + "-fixed")
    with LOCK:
        if RUN["status"] == "running":
            raise Bad("A website is already being fixed. Wait for it to finish, or stop it.")
        if details is not None:
            save(out, details)
        cmd = [sys.executable, str(HERE / "autofix.py"), str(src)] + (["--url", url.strip()] if url.strip() else [])
        group = dict(creationflags=subprocess.CREATE_NO_WINDOW) if os.name == "nt" else dict(start_new_session=True)
        job = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                               env={**os.environ, "AUTOFIXER_EVENTS": "1", "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"}, **group)
        RUN.update(status="running", lines=[], events=[], folder=str(src), out=str(out), error="", at=time.time(), job=job)
    threading.Thread(target=follow, args=(job, str(out)), daemon=True).start()


def follow(job, out):
    for line in job.stdout:
        line = line.rstrip("\n")
        if line.startswith("\x1e"):
            RUN["events"].append({**json.loads(line[1:]), "at": time.time()})
        elif line.strip():
            RUN["lines"].append(line)
    code = job.wait()
    with LOCK:
        if RUN["status"] == "stopped":
            return
        if code:
            tail = [l for l in RUN["lines"] if not l.startswith(" ")] or ["It stopped without a message."]
            RUN.update(status="failed", error=tail[-1] if "Traceback" in "\n".join(RUN["lines"]) else "\n".join(RUN["lines"][-12:]))
            return
        have = read(DATA / "projects.json", [])
        write(DATA / "projects.json", [out] + [p for p in have if p != out])
        RUN["status"] = "done"


def stop():
    with LOCK:
        job = RUN["job"]
        if RUN["status"] != "running":
            return
        RUN["status"] = "stopped"
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(job.pid)], capture_output=True)
    else:
        os.killpg(job.pid, signal.SIGTERM)


def save(out, new):
    """Owner's answers and switched-off fixes. Keeps anything else already in the file."""
    old = read(out / "details.json", {})
    for k in ("business", "form_purpose", "language"):
        if isinstance(new.get(k), str):
            old[k] = new[k].strip()
    if isinstance(new.get("pictures"), dict):
        old["pictures"] = {**old.get("pictures", {}), **{str(a): str(b).strip() for a, b in new["pictures"].items()}}
    if isinstance(new.get("skip"), list):
        old["skip"] = [k for k in new["skip"] if k in autofix.NAMES]
    write(out / "details.json", old)


def show(out):
    r = read(out / "result.json", {})
    shots = sorted(p.name for p in (out / "shots").glob("*.jpg"))
    return dict(id=str(out), result=r, details=read(out / "details.json", {}), shots=shots, names=autofix.NAMES, text=autofix.paper.TEXT, still=r["kind"] != "html",
                can=dict(before=r["kind"] == "html" and Path(r["source"]).is_dir(), after=r["kind"] == "html" or (out / "built").is_dir()), draft=(out / "privacy-draft.txt").is_file())


def website(out, which):
    """Open the original or the fixed website on its own address, away from this window's controls."""
    r = read(out / "result.json", {})
    html = r["kind"] == "html"
    folder = Path(r["source"]) if which == "before" else out / ("site" if html else "built")
    if not folder.is_dir() or which == "before" and not html:
        raise Bad("That version cannot be opened here. Use the pictures instead.")
    k = (str(folder), which)
    if k in OPEN:
        OPEN[k][0].shutdown()
    OPEN[k] = autofix.serve(folder, "" if html else react.prefix(folder), spa=not html and r["kind"] != "next")
    return OPEN[k][1] + "/"


def pack(out):
    """One zip to send to the client."""
    r = read(out / "result.json", {})
    name = re.sub(r"[^\w-]+", "-", r["name"]).strip("-") or "website"
    target, secret = out / f"{name}-delivery.zip", False
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for part in ("report.html", "changes.patch"):
            z.write(out / part, f"{name}/{part}")
        for d in ("site", "built"):
            for f in sorted((out / d).rglob("*")) if (out / d).is_dir() else ():
                if f.name.startswith(".env"):
                    secret = True
                elif f.is_file():
                    z.write(f, f"{name}/{f.relative_to(out).as_posix()}")
        z.writestr(f"{name}/READ-ME.txt", HANDOVER.format(built="\nbuilt            The finished website, ready to upload." if (out / "built").is_dir() else "",
                                                          env="\n\nFiles that start with .env can hold passwords, so they were left out. Keep your own copies." if secret else "").replace("\n", "\r\n"))
    reveal(out)
    return str(target)


def reveal(folder):
    try:
        os.startfile(folder) if os.name == "nt" else subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(folder)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def choose():
    code = "import tkinter as t;from tkinter import filedialog as f;r=t.Tk();r.withdraw();r.attributes('-topmost',1);print(f.askdirectory(title='Choose the website folder'))"
    try:
        return subprocess.run([sys.executable, "-X", "utf8", "-c", code], capture_output=True, text=True, encoding="utf-8", timeout=600).stdout.strip()
    except subprocess.TimeoutExpired:
        return ""


def brand(new):
    c = str(new.get("colour", ""))
    write(DATA / "brand.json", dict(name=str(new.get("name", ""))[:80].strip(), contact=str(new.get("contact", ""))[:160].strip(), colour=c if re.fullmatch(r"#[0-9a-fA-F]{6}", c) else "#1240e0"))
    for p in projects():   # put the new name on reports that already exist
        out = Path(p["id"])
        (out / "report.html").write_text(autofix.paper.client(out, read(out / "result.json", {}), autofix.load_brand()), "utf-8")


def live(out):
    with LOCK:
        if RUN["status"] == "running":
            raise Bad("Wait for the current job to finish first.")
    try:
        return autofix.proof(out, say=lambda *a: None)
    except autofix.Stop as e:
        raise Bad(str(e))


def act(name, d):
    if name == "state":
        return dict(projects=projects(), brand=autofix.load_brand(), run={k: RUN[k] for k in ("status", "events", "folder", "out", "error", "at")} | dict(lines=RUN["lines"][-60:], now=time.time()), names=autofix.NAMES)
    if name == "pick":
        return dict(folder=choose())
    if name == "run":
        return start(str(d.get("folder", "")), str(d.get("url", "")))
    if name == "stop":
        return stop()
    if name == "brand":
        return brand(d)
    out = known(str(d.get("id", "")))
    if name == "show":
        return show(out)
    if name == "again":
        r = read(out / "result.json", {})
        return start(r["source"], r.get("url", ""), d.get("details", {}))
    if name == "open":
        return dict(url=website(out, "before" if d.get("which") == "before" else "after"))
    if name == "pack":
        return dict(file=pack(out))
    if name == "folder":
        return reveal(out)
    if name == "proof":
        return live(out)
    if name == "forget":
        return write(DATA / "projects.json", [p for p in read(DATA / "projects.json", []) if p != str(out)])
    raise Bad("Unknown action.")


def picture(out, name):
    """A picture from the client's website, as the page names it."""
    src = Path(read(out / "result.json", {}).get("source", "")).resolve()
    for f in (src / name.lstrip("/"), src / "public" / name.lstrip("/"), *src.glob("**/" + re.sub(r"[\[\]*?]", "?", Path(name).name))):
        f = f.resolve()
        if f.is_file() and f.is_relative_to(src) and f.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"):
            return f


class Web(BaseHTTPRequestHandler):
    def give(self, code, body, kind="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass

    def ours(self, key):
        """Only this window, on this computer. Stops other websites from using these controls."""
        return self.headers.get("Host") == f"127.0.0.1:{self.server.server_address[1]}" and secrets.compare_digest(key.encode(), KEY.encode())

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if not self.ours(q.get("k", "")):
            return self.give(403, b"Open Auto-Fixer Studio from start.bat.", "text/plain")
        if u.path == "/":
            return self.give(200, (HERE / "studio.html").read_bytes(), "text/html; charset=utf-8")
        try:
            out, name = known(q.get("id", "")), q.get("f", "")
            f = out / "shots" / name if u.path == "/shot" and re.fullmatch(r"[\w-]+\.jpg", name) else out / name if u.path == "/file" and name in ("report.html", "proof.html", "privacy-draft.txt") else picture(out, name) if u.path == "/picture" else None
        except Bad:
            f = None
        if not f or not f.is_file():
            return self.give(404, b"Not found", "text/plain")
        self.give(200, f.read_bytes(), {".txt": "text/plain; charset=utf-8", ".html": "text/html; charset=utf-8"}.get(f.suffix) or mimetypes.guess_type(f.name)[0] or "application/octet-stream")

    def do_POST(self):
        if not self.ours(self.headers.get("X-Key", "")):
            return self.give(403, b"{}")
        try:
            d = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 2_000_000)) or b"{}")
            self.give(200, json.dumps(act(self.path.removeprefix("/api/"), d) or {}).encode())
        except Bad as e:
            self.give(400, json.dumps(dict(error=str(e))).encode())
        except Exception as e:
            self.give(500, json.dumps(dict(error=f"Something went wrong: {e}")).encode())

    def log_message(self, *a):
        pass


def serve(port=0):
    s = ThreadingHTTPServer(("127.0.0.1", port), Web)
    s.daemon_threads = True
    return s, f"http://127.0.0.1:{s.server_address[1]}/?k={KEY}"


if __name__ == "__main__":
    s, url = serve()
    print(f"Auto-Fixer Studio is open in your browser. Keep this window open while you use it.\n{url}", flush=True)
    webbrowser.open(url)
    try:
        s.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop()
