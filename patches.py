"""Writes the changes for one HTML page. Each function returns new page text and
touches only the spots it needs, so the rest of the file stays byte for byte the same."""
import html, os, re
from html.parser import HTMLParser

VOID = {"input", "img", "meta", "link", "br", "hr", "source", "area", "base", "col", "embed", "track", "wbr"}
KNOWN = [(r"e-?mail", "Email"), (r"phone|mobile|whats ?app|\btel\b", "Phone number"), (r"first.?name", "First name"), (r"last.?name", "Last name"),
         (r"\bname\b|full.?name", "Name"), (r"message|comment|enquiry|query", "Message"), (r"subject", "Subject"), (r"\bdate\b", "Date"),
         (r"address", "Address"), (r"pin ?code|postcode|\bzip\b", "Postcode"), (r"\bcity\b", "City"), (r"search", "Search")]
PERSONAL = re.compile(r"e-?mail|phone|mobile|whats ?app|\btel\b|birth|\bdob\b|aadhaa?r|\bpan\b|address|pin ?code|\bname\b|full.?name|first.?name|last.?name|your.?name", re.I)
EXAMPLE = re.compile(r"^(e\.?g\b|eg[.:]|ex[.:]|for example|such as)|@|^[\d\W]*$", re.I)   # an example is not a name for the box
NOTICE = re.compile(r"privacy|consent|i agree|personal data", re.I)
E = lambda s: html.escape(str(s), quote=True)


class Map(HTMLParser):
    """Where every tag starts and ends in the source."""
    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.text, self.tags, self.open = text, [], []
        self.lines = [0] + [m.end() for m in re.finditer("\n", text)]
        self.feed(text)
        self.close()

    def at(self):
        line, col = self.getpos()
        return self.lines[line - 1] + col

    def handle_starttag(self, tag, attrs):
        raw = self.get_starttag_text()
        t = dict(tag=tag, attrs={k: v if v is not None else "" for k, v in attrs}, a=self.at(), b=self.at() + len(raw), raw=raw, end=None, text="",
                 up=[o["tag"] for o in self.open])
        self.tags.append(t)
        if tag not in VOID:
            self.open.append(t)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.open.pop()

    def handle_endtag(self, tag):
        for i in range(len(self.open) - 1, -1, -1):
            if self.open[i]["tag"] == tag:
                self.open[i]["end"] = self.at()
                del self.open[i:]
                return

    def handle_data(self, d):
        for o in self.open:
            o["text"] += d

    def all(self, *names):
        return [t for t in self.tags if t["tag"] in names]

    def first(self, name):
        return next(iter(self.all(name)), None)


def edit(text, changes):
    """changes: [(start, end, new)], applied from the end so positions stay right."""
    for a, b, new in sorted(changes, key=lambda c: (c[0], c[1]), reverse=True):
        text = text[:a] + new + text[b:]
    return text


def nl(text):
    return "\r\n" if "\r\n" in text else "\n"


def in_head(m, line):
    """Add a line at the end of <head>, or as early as is valid when there is no <head>."""
    head, n = m.first("head"), nl(m.text)
    if head and head["end"] is not None:
        return (head["end"], head["end"], line + n)
    spot = (head or m.first("html") or {}).get("b")
    if spot is None:
        d = re.match(r"\s*<!doctype[^>]*>", m.text, re.I)
        spot = d.end() if d else 0
    return (spot, spot, n + line)


def attr(t, name, value):
    """Change for one start tag that sets name="value", replacing it if it is there."""
    raw, new = t["raw"], f'{name}="{E(value)}"'
    m = re.search(rf'(?<=\s){name}\s*=\s*("[^"]*"|\'[^\']*\'|[^\s>]+)|(?<=\s){name}(?=[\s/>])', raw, re.I)
    if m:
        raw = raw[:m.start()] + new + raw[m.end():]
    else:
        k = len(t["tag"]) + 1
        raw = raw[:k] + " " + new + raw[k:]
    return (t["a"], t["b"], raw)


def clip(s, n):
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0].rstrip(",;:-. ")


# ---- one function per SiteCheck problem: (page text, context) -> (new text, [notes])

def mobile(text, c):
    m = Map(text)
    if any(t["attrs"].get("name", "").lower() == "viewport" for t in m.all("meta")):
        return text, []
    return edit(text, [in_head(m, '<meta name="viewport" content="width=device-width, initial-scale=1">')]), []


def page_words(m, c):
    """A title and a description made only from words already on the page."""
    title = clip(next((h["text"] for h in m.all("h1", "h2") if h["text"].strip()), "") or c["details"].get("business", ""), 60)
    return title, clip(next((p["text"] for p in m.all("p") if len(p["text"].strip()) >= 40), ""), 155)


def google(text, c):
    m, out, notes = Map(text), [], []
    first, more = c.get("words") or page_words(m, c)
    title = next((t for t in m.all("title") if "svg" not in t["up"]), None)
    if not title or not title["text"].strip():
        words = first
        if words:
            out.append((title["b"], title["end"], E(words)) if title and title["end"] is not None else in_head(m, f"<title>{E(words)}</title>"))
            notes.append(f'Title: "{words}"')
    desc = next((t for t in m.all("meta") if t["attrs"].get("name", "").lower() == "description"), None)
    if not desc or not desc["attrs"].get("content", "").strip():
        words = more
        if words:
            out.append(attr(desc, "content", words) if desc else in_head(m, f'<meta name="description" content="{E(words)}">'))
            notes.append(f'Description: "{words}"')
    return edit(text, out), notes


def labels(text, c):
    m, out, notes = Map(text), [], []
    named = {t["attrs"].get("for") for t in m.all("label")}
    for t in m.all("input", "select", "textarea"):
        a = t["attrs"]
        if a.get("type", "").lower() in ("hidden", "submit", "button", "image", "reset") or "label" in t["up"] or \
                any(a.get(k, "").strip() for k in ("aria-label", "aria-labelledby", "title")) or (a.get("id") and a["id"] in named):
            continue
        hint = re.sub(r"[_\[\]-]+", " ", a.get("name", "") + " " + a.get("id", "") + " " + a.get("type", ""))
        beside = next((l for l in m.all("label") if l["end"] is not None and not l["attrs"].get("for") and l["up"] == t["up"] and l["text"].strip()
                       and re.fullmatch(r"</label\s*>\s*(<br\s*/?>)?\s*", text[l["end"]:t["a"]], re.I)), None)
        if beside:   # its label is right above it but not joined to it
            words = clip(beside["text"].strip().rstrip("*: "), 80)
            out.append(attr(t, "aria-label", words))
            notes.append(f'"{words}"')
            continue
        hold = a.get("placeholder", "").strip()
        words = (hold if not EXAMPLE.search(hold) else "") or next((w for rx, w in KNOWN if re.search(rx, hint, re.I)), "")
        if words:
            out.append(attr(t, "aria-label", words))
            notes.append(f'"{words}"')
    return edit(text, out), notes


def alt(text, c):
    """Only descriptions a person wrote in details.json. An empty one would hide the problem, not fix it."""
    m, words, out = Map(text), c["details"].get("pictures", {}), []
    for t in m.all("img"):
        src = t["attrs"].get("src", "")
        if "alt" not in t["attrs"] and "noscript" not in t["up"]:
            if words.get(src, "").strip():
                out.append(attr(t, "alt", "" if words[src].strip().lower() == "decoration" else words[src].strip()))
            else:
                c["ask_pictures"].add(src)
    return edit(text, out), []


LINKS = [(r"wa\.me|whatsapp", "WhatsApp"), (r"instagram\.com", "Instagram"), (r"facebook\.com|fb\.com", "Facebook"), (r"youtube\.com|youtu\.be", "YouTube"), (r"linkedin\.com", "LinkedIn"), (r"github\.com", "GitHub"),
         (r"//(www\.)?(x|twitter)\.com", "X (Twitter)"), (r"t\.me/|telegram", "Telegram"), (r"pinterest\.", "Pinterest"), (r"maps\.app|google\.[a-z.]+/maps|goo\.gl/maps", "Find us on Google Maps"),
         (r"^tel:", "Call us"), (r"^mailto:", "Email us"), (r"^(/|\./|(\./|/)?index\.html?)$", "Home")]
HINTS = [(r"whatsapp", "WhatsApp"), (r"github", "GitHub"), (r"linkedin", "LinkedIn"), (r"instagram", "Instagram"), (r"facebook", "Facebook"), (r"youtube", "YouTube"), (r"telegram", "Telegram"), (r"twitter", "X (Twitter)"), (r"hamburger|menu|nav-?toggle|toggler", "Menu"), (r"close|dismiss", "Close"), (r"search", "Search"), (r"cart|basket", "Cart"), (r"prev", "Previous"), (r"next", "Next"),
         (r"play", "Play"), (r"wish|heart", "Wishlist"), (r"phone|call", "Call us"), (r"mail|envelope", "Email us")]


def call_it(href, hint):
    """A name for a link or button that only shows an icon, or '' when it is not clear."""
    return next((w for rx, w in LINKS if href and re.search(rx, href, re.I)), "") or next((w for rx, w in HINTS if re.search(rx, hint, re.I)), "")


def names(text, c):
    m, out, notes = Map(text), [], []
    for t in m.all("a", "button"):
        a = t["attrs"]
        if t["end"] is None or t["text"].strip() or any(a.get(k, "").strip() for k in ("aria-label", "aria-labelledby", "title")) or (t["tag"] == "a" and "href" not in a):
            continue
        inside = [x for x in m.tags if t["a"] < x["a"] < t["end"]]
        if any(x["attrs"].get("alt", "").strip() or x["attrs"].get("aria-label", "").strip() for x in inside):
            continue
        words = call_it(a.get("href", ""), " ".join([a.get("class", ""), a.get("id", "")] + [x["attrs"].get("class", "") for x in inside]))
        if words:
            out.append(attr(t, "aria-label", words))
            notes.append(f'"{words}"')
    return edit(text, out), notes


def speak(words):
    """en or hi when the words make it clear, else ''."""
    hi, en = len(re.findall(r"[\u0900-\u097f]", words)), len(re.findall(r"\b(the|and|of|to|for|in|our|we|you|with)\b", words, re.I))
    return "hi" if hi > 40 and hi > en * 4 else "en" if en >= 4 and not hi else ""


def lang(text, c):
    m = Map(text)
    t, code = m.first("html"), c["details"].get("language", "").strip() or speak(c.get("read") or re.sub(r"<(script|style).*?</\1>|<[^>]+>", " ", text, flags=re.S | re.I))
    if not t or not code or t["attrs"].get("lang", "").strip():
        return text, []
    return edit(text, [attr(t, "lang", code)]), [code]


def share(text, c):
    """What WhatsApp, Facebook and others show when someone shares the page."""
    m = Map(text)
    if any(t["attrs"].get("property", "").lower().startswith("og:title") for t in m.all("meta")):
        return text, []
    title = next((t["text"].strip() for t in m.all("title") if "svg" not in t["up"]), "")
    about = next((t["attrs"].get("content", "").strip() for t in m.all("meta") if t["attrs"].get("name", "").lower() == "description"), "")
    if not title:
        return text, []
    lines = [f'<meta property="og:{k}" content="{E(v)}">' for k, v in (("title", title), ("description", about), ("type", "website"), ("image", c.get("photo", ""))) if v]
    return edit(text, [in_head(m, nl(text).join(lines))]), []


def steady(text, c):
    """Say how big each picture is, so the page does not jump while it loads. Later pictures wait until they are needed."""
    m, out = Map(text), []
    for i, t in enumerate(x for x in m.all("img") if "noscript" not in x["up"]):
        size = c["size"](t["attrs"].get("src", ""))
        wide = t["attrs"].get("width", "")
        if not size or "height" in t["attrs"] or "width" in t["attrs"] and not wide.isdigit():
            continue
        late = ' loading="lazy"' if i > 2 and "loading" not in t["attrs"] else ""
        out.append((t["a"] + 4, t["a"] + 4, (f' height="{round(int(wide) * size[1] / size[0])}"' if wide else f' width="{size[0]}" height="{size[1]}"') + late))
        if c.get("auto"):   # for styles that set only the width
            style = t["attrs"].get("style", "").strip().rstrip(";")
            a, b, raw = attr(t, "style", f"{style};height:auto".lstrip(";"))
            out[-1] = (a, b, raw[:4] + out[-1][2] + raw[4:])
    return edit(text, out), []


def form(text, c):
    m, out, purpose = Map(text), [], c["details"].get("form_purpose", "").strip()
    for f in m.all("form"):
        if f["end"] is None or NOTICE.search(f["text"]):
            continue
        inside = [t for t in m.tags if f["a"] < t["a"] < f["end"]]
        boxes = [t for t in inside if t["tag"] in ("input", "textarea", "select") and t["attrs"].get("type", "").lower() not in ("hidden", "submit", "button", "password", "search")]
        hint = lambda t: re.sub(r"[_\[\]-]", " ", " ".join(t["attrs"].get(k, "") for k in ("type", "name", "id", "placeholder", "aria-label")))
        if not any(PERSONAL.search(hint(t)) for t in boxes):
            continue
        if not purpose:
            c["ask_purpose"] = True
            continue
        send = [t for t in inside if (t["tag"] == "button" and t["attrs"].get("type", "submit").lower() == "submit") or (t["tag"] == "input" and t["attrs"].get("type", "").lower() in ("submit", "image"))]
        spot = send[-1]["a"] if send else f["end"]
        more = f' See our <a href="{E(c["policy"])}">privacy policy</a>.' if c["policy"] else ""
        out.append((spot, spot, f'<p class="privacy-note">How we use your personal data: {E(purpose)}{more}</p>{nl(text)}'))
    return edit(text, out), []


TOLD = """<script>document.getElementById('pc-box').addEventListener('click',function(e){if(e.target.getAttribute('data-pc')==='yes')window.dispatchEvent(new Event('privacy-yes'))})</script>"""


def trackers(text, c):
    """Hold known trackers until the visitor accepts, and add the banner from SiteCheck.
    c["also"] names trackers that React code starts; that code waits for the banner's privacy-yes event."""
    m, out, hold, names = Map(text), [], [], set()
    hosts = c["trackers"]
    who = lambda s: {n for d, n in hosts.items() if re.search(r"(?<![\w-])" + re.escape(d) + r"(?![\w-]|\.\w)", s)}
    for t in m.all("script"):
        kind = t["attrs"].get("type", "").strip().lower()
        if kind not in ("", "text/javascript", "application/javascript"):
            continue
        src = t["attrs"].get("src", "")
        hit = who(src) if src else who(t["text"]) | ({"Google Analytics"} if re.search(r"\bgtag\s*\(", t["text"]) else set()) | ({"Meta Pixel"} if re.search(r"\bfbq\s*\(", t["text"]) else set())
        if hit:
            hold.append(t)
            names |= hit
    for t in m.all("noscript"):
        if t["end"] is not None and who(text[t["b"]:t["end"]]):
            stop = re.compile(r"</noscript\s*>", re.I).match(text, t["end"])
            if stop:
                out.append((t["a"], stop.end(), ""))
    names |= set(c.get("also", ()))
    if not hold and not c.get("also"):
        return text, []
    for i, t in enumerate(hold):
        a, b, raw = attr(t, "type", "text/plain")
        raw = raw[:7] + " data-consent" + raw[7:]
        if not i:   # page code may call these before the visitor chooses, so give it harmless stand-ins
            n = nl(text)
            raw = (f"<script>window.gtag=window.gtag||function(){{}};window.fbq=window.fbq||function(){{}};window.fbq.held=1;</script>{n}"
                   f'<script type="text/plain" data-consent>if(window.fbq&&window.fbq.held){{delete window.fbq}}</script>{n}') + raw
        out.append((a, b, raw))
    banner = c["banner"].format(names=E(", ".join(sorted(names))))
    link = '<a href="/privacy-policy">Privacy policy</a>'
    assert link in banner, "SiteCheck's banner has changed; update patches.trackers"
    banner = banner.replace('id="pc-open"', 'id="pc-open" style="padding:10px 18px;margin:8px"')   # big enough to tap
    banner = banner.replace(" " + link, f' <a href="{E(c["policy"])}">Privacy policy</a>' if c["policy"] else "").replace("\n", nl(text))
    if c.get("also"):
        banner += nl(text) + TOLD
    body = m.first("body")
    spot = body["end"] if body and body["end"] is not None else len(text)
    out.append((spot, spot, banner + nl(text)))
    return edit(text, out), [", ".join(sorted(names))]


def policy_link(text, page, pages):
    """Address of the site's own privacy page as seen from this page, or ''."""
    for t in Map(text).all("a"):
        if re.search(r"privacy", t["text"] + " " + t["attrs"].get("href", ""), re.I) and t["attrs"].get("href", "").strip("# "):
            return t["attrs"]["href"]
    own = next((p for p in pages if "privacy" in p.lower()), "")
    return os.path.relpath(own, os.path.dirname(page) or ".").replace(os.sep, "/") if own else ""
