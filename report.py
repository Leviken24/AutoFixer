"""The report for the client. One file that opens anywhere, with the sender's own name and colour on it."""
import base64, html, re, time
import fixes   # from SiteCheck

E = lambda s: html.escape(str(s), quote=True)
TEXT = {   # key: (what it says to the client, why it matters)
    "trackers": ("Visitor tracking now waits for permission", "Tracking tools used to start before visitors could choose. Now they start only after Accept, and stay off after Reject. Both buttons were pressed to check."),
    "form": ("Forms say how details are used", "People see why you ask for their details before they send them."),
    "mobile": ("Pages fit a phone screen", "Before, phones showed a tiny copy of the computer page."),
    "google": ("Search results have a title and description", "Google can show these words when your page appears in search."),
    "labels": ("Form boxes have names", "Screen readers can now say what each box is for."),
    "alt": ("Pictures have descriptions", "People who cannot see a picture hear what it shows."),
    "weight": ("Pictures load with less data", "The same pictures, at the same size on the page, in smaller files."),
    "lang": ("The page says which language it uses", "Screen readers can pronounce the words correctly."),
    "share": ("Shared links show a proper preview", "WhatsApp, Facebook and others can show a title and description when someone shares your page."),
    "names": ("Icon buttons and links have names", "A button with only an icon was silent in a screen reader."),
    "steady": ("The page is told how big each picture is", "This helps the page keep still while pictures load, so people do not tap the wrong thing."),
    "contrast": ("Pale text is easier to read", "Each colour was moved only as far as needed to reach the WCAG AA contrast level."),
}


def many(n, one, more=None):
    return f"{n} {one if n == 1 else more or one + 's'}"


def ink(brand):
    """Brand colour, and black or white text for it."""
    c = brand.get("colour", "")
    c = c if re.fullmatch(r"#[0-9a-fA-F]{6}", c) else "#1240e0"
    import deep
    return c, "#ffffff" if deep.ratio(deep.rgb(c), (255, 255, 255)) >= 4.5 else "#111111"


CSS = """*{box-sizing:border-box;min-width:0}body{margin:0;font:17px/1.55 "Segoe UI",system-ui,-apple-system,sans-serif;color:#111;background:#fff}
.in{max-width:1180px;margin:auto;padding:0 max(4vw,18px)}header{background:VAR_C;color:VAR_T;padding:22px 0 30px}header .in>div{display:flex;justify-content:space-between;gap:8px 24px;flex-wrap:wrap}
h1{font-size:clamp(30px,4.6vw,50px);line-height:1.08;margin:34px 0 10px;max-width:17em;letter-spacing:-.015em}h2{font-size:27px;line-height:1.2;margin:0 0 8px}h3{font-size:18px;margin:0}header p{margin:0;max-width:42em}section{padding:40px 0}
.nums{display:grid;gap:0 20px;grid-template-columns:repeat(auto-fit,minmax(min(100%,150px),1fr))}.nums div{padding:20px 0}.nums b{display:block;font-size:34px;line-height:1.15;font-weight:650;font-variant-numeric:tabular-nums}.nums s{text-decoration:none;color:#666;font-weight:400;font-size:24px}.nums span{font-size:15px;color:#444}
.side span{flex:none}figure{min-width:0}.tabs{display:flex;gap:8px;flex-wrap:wrap;margin:14px 0}button{font:inherit;min-height:44px;padding:8px 16px;border:1px solid #888;background:#fff;color:#111;cursor:pointer}button[aria-pressed=true]{background:#111;color:#fff;border-color:#111}:focus-visible{outline:3px solid VAR_C;outline-offset:2px}
.duo{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,250px);gap:28px;background:#e9e9e6;padding:24px}.cut{position:relative;height:560px;overflow:auto;background:#fff;--x:50%}.cut div{position:relative}.cut img{display:block;width:100%}.cut img+img{position:absolute;inset:0 auto auto 0;clip-path:inset(0 0 0 var(--x))}
.cut i{position:absolute;top:0;bottom:0;left:var(--x);width:3px;margin-left:-1px;background:VAR_C;pointer-events:none}.side{display:flex;justify-content:space-between;font-size:15px;margin:0 0 6px}input[type=range]{width:100%;height:44px;accent-color:VAR_C;margin:0}.phone .cut{border:7px solid #111;border-radius:24px;scrollbar-width:none}
.fix{border-top:1px solid #ccc;padding:20px 0;display:grid;grid-template-columns:minmax(0,5fr) minmax(0,7fr);gap:6px 36px}.fix p{margin:4px 0 0;color:#333}.fix ul{margin:0;padding-left:20px}summary{cursor:pointer;min-height:36px;padding:6px 0}pre{margin:6px 0 12px;padding:12px;background:#f4f4f1;font:13px/1.5 Consolas,monospace;overflow:auto;max-height:340px;white-space:pre-wrap;overflow-wrap:anywhere}pre ins{display:block;background:#d9f2dd;text-decoration:none}pre del{display:block;background:#fbdcd8;text-decoration:none}
.grey{background:#f4f4f1}.grey pre{background:#fff}li{margin:5px 0;overflow-wrap:anywhere}.small{font-size:15px;color:#444}footer{padding:26px 0;border-top:1px solid #ccc}
@media(max-width:760px){.duo,.fix{grid-template-columns:minmax(0,1fr)}.duo{padding:16px}.phone{max-width:260px}.cut{height:420px}}@media print{.tabs,input[type=range]{display:none}.cut{height:auto;max-height:600px;overflow:hidden}section{break-inside:avoid}}"""
JS = """for(const r of document.querySelectorAll('input[type=range]'))r.addEventListener('input',()=>r.closest('figure').querySelector('.cut').style.setProperty('--x',r.value+'%'));
for(const b of document.querySelectorAll('.tabs button'))b.addEventListener('click',()=>{document.querySelectorAll('.tabs button').forEach(x=>x.setAttribute('aria-pressed',x===b));document.querySelectorAll('.duo').forEach((d,i)=>d.hidden=i!=b.dataset.i)});"""


def page(title, body, brand):
    c, t = ink(brand)
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{E(title)}</title>
<style>{CSS.replace('VAR_C', c).replace('VAR_T', t)}.duo[hidden]{{display:none}}</style></head><body>{body}<script>{JS}</script></body></html>"""


def code(d):
    out = ""
    for f in d.get("diff", ()):
        rows = "".join(f"<ins>{E(l)}</ins>" if l.startswith("+") else f"<del>{E(l)}</del>" if l.startswith("-") else E(l) + "\n" for l in f["lines"])
        out += f"<b class=small>{E(f['file'])}</b><pre>{rows}</pre>"
    return f"<details><summary>See the code change</summary>{out}</details>" if out else ""


def compare(out, r):
    shots = out / "shots"
    data = lambda f: "data:image/jpeg;base64," + base64.b64encode(f.read_bytes()).decode()

    def cut(kind, i):
        a, b = shots / f"before-{kind}-{i}.jpg", shots / f"after-{kind}-{i}.jpg"
        if not a.is_file() or not b.is_file():
            return ""
        return f"""<figure class="{kind}" style="margin:0"><div class="side"><span>Before</span><span>After</span></div><div class="cut" tabindex="0" role="group" aria-label="{kind} view"><div><img src="{data(a)}" alt="Before"><img src="{data(b)}" alt="After"><i></i></div></div>
<input type="range" min="0" max="100" value="50" aria-label="Slide between before and after, {kind} view"></figure>"""
    pages = [i for i in range(min(len(r["pages"]), 4)) if (shots / f"before-computer-{i}.jpg").is_file()]
    if not pages:
        return ""
    name = lambda p: "Homepage" if p in ("", "index.html", "index.htm") else p
    tabs = "".join(f'<button type="button" data-i="{i}" aria-pressed="{"true" if not i else "false"}">{E(name(r["pages"][i]))}</button>' for i in pages) if len(pages) > 1 else ""
    return f"""<section><div class="in"><h2>Before and after</h2><p class="small">Drag the slider under each picture. Scroll inside a picture to see the rest of the page.</p>
<div class="tabs">{tabs}</div>{''.join(f'<div class="duo"{" hidden" if i else ""}>{cut("computer", i)}{cut("phone", i)}</div>' for i in pages)}</div></section>"""


def numbers(r):
    a, b = (sum(v["count"] for v in x) for x in r["rules"])
    got = [(f"<s>{r['before']} to</s> {r['after']}", "SiteCheck score out of 100"), (f"<s>{a} to</s> {b}", "accessibility problems found by axe-core")]
    s0, s1 = r["speed"]
    if s0 and s1:
        got += [(f"<s>{s0['lcp']} to</s> {s1['lcp']} s", "until the main content shows on a slow phone"), (f"<s>{s0['mb']:g} to</s> {s1['mb']:g} MB", "downloaded to open the homepage")]
    return "".join(f"<div><b>{x}</b><span>{y}</span></div>" for x, y in got)


def client(out, r, brand):
    kept = [d for d in r["done"] if d["kept"]]
    fixed = sum(a - b for d in kept if d["key"] != "weight" for _, a, b in d["kept"]) + sum(len(d["kept"]) for d in kept if d["key"] == "weight")
    rows = ""
    for d in kept:
        title, why = TEXT[d["key"]]
        if d["key"] == "weight":
            where = [f"{f}: {a / 1e6:.1f} MB to {b / 1e6:.1f} MB" for f, a, b in d["kept"]]
        else:
            where = [f"{p if p not in ('/', '') else 'Homepage'}: {a} to {b}" if b else f"{p if p not in ('/', '') else 'Homepage'}: {many(a, 'problem')} fixed" for p, a, b in d["kept"]]
        words = [n[1] for n in d["notes"] if d["key"] in ("google", "contrast")]
        rows += f"""<div class="fix"><div><h3>{title}</h3><p>{why}</p></div><div><ul>{''.join(f'<li>{E(w)}</li>' for w in where[:12])}{f'<li>and {len(where) - 12} more pages</li>' if len(where) > 12 else ''}</ul>
{'<p class="small">' + '<br>'.join(E(w) for w in words[:12]) + '</p>' if words else ''}{code(d)}</div></div>"""
    back = "".join(f"<li><b>{TEXT[d['key']][0]}</b>, {E(p)}: {E(w)}.</li>" for d in r["done"] for p, w in d["undone"])
    left = [v for v in r["rules"][1] if v["count"]]
    rest = "".join(f"<li>{E(v['help'])} ({many(v['count'], 'place')}). <a href=\"{E(v['url'])}\">How to fix it</a></li>" for v in left)
    live, kit = r["live"], ""
    if live:
        kit = "".join(f"<details><summary>{E(t)}</summary><p>{E(w)}</p><pre>{E(x)}</pre></details>" for t, w, x in fixes.kit(live["raw"], [c for c in live["checks"] if c["key"] in ("https", "mixed", "headers", "spf", "dmarc")], r["name"], live["country"]))
    who = brand.get("name", "")
    touch = brand.get("contact", "")
    return page(f"Website repair report: {r['name']}", f"""<header><div class="in"><div><b>{E(who) or 'Website repair report'}</b><span>{time.strftime('%d %B %Y', time.localtime(r['at']))}</span></div>
<h1>{E(r['name'])}: {many(fixed, 'problem')} fixed and tested</h1><p>Each change was made to a copy of the website, opened in a real browser and checked. Changes that did not pass were undone.</p></div></header>
<div class="in nums">{numbers(r)}</div>{compare(out, r)}
<section><div class="in"><h2>What was fixed</h2>{rows or '<p>No change passed its checks.</p>'}</div></section>
{f'<section class="grey"><div class="in"><h2>What we need from you</h2><ul>{"".join(f"<li>{E(t)}</li>" for t in r["need"])}</ul></div></section>' if r['need'] else ''}
{f'<section><div class="in"><h2>Still open</h2><ul>{"".join(f"<li>{E(t)}</li>" for t in r["notes"])}{rest}</ul></div></section>' if r['notes'] or rest else ''}
{f'<section><div class="in"><h2>Settings to change on the live website</h2><p>Website files cannot change these. They are checked again after the files are uploaded.</p>{kit}</div></section>' if kit else ''}
{f'<section><div class="in"><h2>Tried, then undone</h2><p>These changes did not pass their checks, so your website was left as it was.</p><ul>{back}</ul></div></section>' if back else ''}
<section class="grey"><div class="in"><h2>How this was tested</h2><ul><li>{many(r['checked'], 'page was', 'pages were')} opened after every change that touched {'it' if r['checked'] == 1 else 'them'}.</li><li>A change was kept only if its problem went down, no other check got worse, no new error appeared and no words went missing.</li>
<li>Except for form notes and text colours, which are meant to be seen, a change was also undone if the page looked different on a computer screen. Parts that change by themselves cannot be compared this way.</li>
<li>Speed is the middle of three loads on an emulated slow phone, using a copy of the website. The live website will give different numbers.</li><li>Accessibility was checked with axe-core against WCAG 2.2 A and AA rules that a program can test. People still need to check the rest, so this is not proof of full WCAG conformance, legal advice or a certificate.</li></ul></div></section>
<footer><div class="in small">{E(who)}{' · ' if who and touch else ''}{E(touch)}</div></footer>""", brand)


def live(was, now, fixed, broke, still, brand):
    li = lambda xs: "<ul>" + "".join(f"<li>{E(c['title'])}</li>" for c in xs) + "</ul>" if xs else "<p>None.</p>"
    return page("Live website check", f"""<header><div class="in"><div><b>{E(brand.get('name', '')) or 'Live website check'}</b><span>{time.strftime('%d %B %Y')}</span></div><h1>{many(len(fixed), 'problem')} fixed on the live website</h1><p>{E(was['url'])}</p></div></header>
<div class="in nums"><div><b><s>{was['score']} to</s> {now}</b><span>SiteCheck score out of 100</span></div></div>
<section><div class="in"><h2>Fixed</h2>{li(fixed)}<h2>New problems</h2>{li(broke)}<h2>Still to do</h2>{li(still)}</div></section>""", brand)
