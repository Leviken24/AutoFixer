// Changes React source files for react.py. Reads JSON on stdin, writes JSON on stdout.
// It never runs the client's code: it only parses it and edits the exact spots needed.
import path from "node:path/posix";
import { parse } from "@babel/parser";

const job = JSON.parse(await new Promise((ok) => { let s = ""; process.stdin.setEncoding("utf8").on("data", (d) => (s += d)).on("end", () => ok(s)); }));
const { mode, files, ctx } = job;
const out = { files: {}, notes: [], manual: [], pictures: [], askPurpose: false, routes: [], hash: false, trackers: [], unread: [] };
const known = ctx.known.map(([rx, w]) => [new RegExp(rx, "i"), w]);
const PERSONAL = new RegExp(ctx.personal, "i"), NOTICE = /privacy|consent|i agree|personal data/i;
const INIT = { "react-ga4": "initialize", "react-ga": "initialize", "react-gtm-module": "initialize", "react-facebook-pixel": "init", "react-hotjar": "initialize",
  "@hotjar/browser": "init", "mixpanel-browser": "init", "@microsoft/clarity": "init" };
const INIT_NAME = { "react-ga4": "Google Analytics", "react-ga": "Google Analytics", "react-gtm-module": "Google Tag Manager", "react-facebook-pixel": "Meta Pixel", "react-hotjar": "Hotjar",
  "@hotjar/browser": "Hotjar", "mixpanel-browser": "Mixpanel", "@microsoft/clarity": "Microsoft Clarity" };

function walk(n, f, up = []) {
  if (!n || typeof n.type !== "string") return;
  f(n, up);
  const next = [...up, n];
  for (const k in n) {
    if (k === "loc" || k.endsWith("Comments") || k === "errors" || k === "tokens") continue;
    const v = n[k];
    if (Array.isArray(v)) v.forEach((c) => walk(c, f, next));
    else if (v && typeof v === "object") walk(v, f, next);
  }
}
const closes = (e) => /^<\/|^ ?}/.test(e[2]) ? 1 : 0;   // at one spot, what closes comes before what opens
const apply = (text, es) => es.sort((a, b) => b[0] - a[0] || b[1] - a[1] || closes(a) - closes(b)).reduce((t, [a, b, s]) => t.slice(0, a) + s + t.slice(b), text);
const tag = (el) => (el.openingElement.name.type === "JSXIdentifier" ? el.openingElement.name.name : "");
const attrs = (el) => Object.fromEntries(el.openingElement.attributes.filter((a) => a.type === "JSXAttribute").map((a) => [a.name.name, a]));
const lit = (a) => !a ? undefined : !a.value ? "" : a.value.type === "StringLiteral" ? a.value.value : a.value.type === "JSXExpressionContainer" && a.value.expression.type === "StringLiteral" ? a.value.expression.value : undefined;
const spread = (el) => el.openingElement.attributes.some((a) => a.type === "JSXSpreadAttribute");
// what the attributes say, without the attributes' own names ("name" would look like a person's name)
const hints = (el, text) => el.openingElement.attributes.filter((a) => a.type === "JSXSpreadAttribute" || a.value && ["name", "id", "type", "placeholder", "aria-label", "autoComplete", "label"].includes(a.name.name))
  .map((a) => a.type === "JSXSpreadAttribute" ? text.slice(a.start, a.end) : lit(a) ?? text.slice(a.value.start, a.value.end)).join(" ").replace(/[_\[\]'"(){}=.,-]+/g, " ");
const inJsx = (up) => ["JSXElement", "JSXFragment"].includes(up.at(-1)?.type);
const J = JSON.stringify;
const say = (s) => `{${J(s).replace(/</g, "\\u003c")}}`;
const who = (s) => Object.entries(ctx.trackers).filter(([d]) => new RegExp("(?<![\\w-])" + d.replace(/[.]/g, "\\.") + "(?![\\w-]|\\.\\w)").test(s)).map(([, n]) => n);
const calls = (s) => [...(/\bgtag\s*\(/.test(s) ? ["Google Analytics"] : []), ...(/\bfbq\s*\(/.test(s) ? ["Meta Pixel"] : [])];

function helper(file) {   // how this file should import the consent helper
  let r = path.relative(path.dirname(file), ctx.helper.replace(/\.\w+$/, ""));
  return r.startsWith(".") ? r : "./" + r;
}

for (const { file, text } of files) {
  let ast;
  try {
    ast = parse(text, { sourceType: "module", plugins: [...(/\.ts$/.test(file) ? [] : ["jsx"]), ...(/\.tsx?$/.test(file) ? ["typescript"] : []), "decorators"] });
  } catch (e) { out.unread.push(file); continue; }
  const body = ast.program.body, es = [], bring = new Map(), from = {};
  const line = (n) => `${file}, line ${text.slice(0, n.start).split("\n").length}`;
  for (const s of body) if (s.type === "ImportDeclaration") for (const x of s.specifiers) from[x.local.name] = s.source.value;
  const top = body.length ? body[0].start : text.length;
  const client = ast.program.directives.some((d) => d.value.value === "use client");

  if (mode === "scan") {
    if (Object.values(from).some((s) => /^react-router/.test(s))) walk(ast, (n, up) => {
      if (n.type === "JSXElement" && tag(n) === "HashRouter" || n.type === "CallExpression" && n.callee.name === "createHashRouter") out.hash = true;
      // a full path only when no parent route adds to it
      const nested = up.some((u) => u.type === "JSXElement" && tag(u) === "Route" && lit(attrs(u).path)) || up.some((u) => u.type === "ObjectProperty" && u.key.name === "children");
      const join = (p) => {
        const above = up.flatMap((u) => u.type === "JSXElement" && tag(u) === "Route" ? [lit(attrs(u).path) ?? ""] : u.type === "ObjectExpression" ? u.properties.filter((q) => q.key?.name === "path" && q.value.type === "StringLiteral" && q !== n).map((q) => q.value.value) : []);
        out.routes.push(("/" + (nested && !p.startsWith("/") ? [...above, p] : [p]).join("/")).replace(/\/+/g, "/"));
      };
      if (n.type === "JSXElement" && tag(n) === "Route" && lit(attrs(n).path) !== undefined) join(lit(attrs(n).path));
      if (n.type === "ObjectProperty" && n.key.name === "path" && n.value.type === "StringLiteral") join(n.value.value);
    });
  }

  if (mode === "labels") {
    const named = new Set();
    walk(ast, (n) => { if (n.type === "JSXElement" && tag(n) === "label") named.add(lit(attrs(n).htmlFor)); });
    walk(ast, (n, up) => {
      if (n.type !== "JSXElement" || !["input", "select", "textarea"].includes(tag(n))) return;
      const a = attrs(n), type = (lit(a.type) || "").toLowerCase();
      if (["hidden", "submit", "button", "image", "reset"].includes(type) || a["aria-label"] || a["aria-labelledby"] || a.title || (a.id && (lit(a.id) === undefined || named.has(lit(a.id)))) || up.some((u) => u.type === "JSXElement" && /label/i.test(tag(u)))) return;
      const src = hints(n, text);
      if (type === "file" && (a.hidden || /(^|\s)hidden(\s|$)/.test(lit(a.className) || ""))) return;   // opened by a button that has its own words
      const near = up.at(-1)?.children ?? [], above = near.slice(0, near.indexOf(n)).filter((c) => !(c.type === "JSXText" && !c.value.trim())).at(-1);
      if (above?.type === "JSXElement" && tag(above) === "label" && !attrs(above).htmlFor && above.children.every((c) => c.type === "JSXText")) {   // its label is right above it but not joined to it
        const said = above.children.map((c) => c.value).join(" ").replace(/\s+/g, " ").trim().replace(/[*: ]+$/, "");
        if (said) { es.push([n.openingElement.name.end, n.openingElement.name.end, ` aria-label=${J(said).includes("\\") ? say(said) : J(said)}`]); out.notes.push([file, J(said)]); return; }
      }
      const example = /^(e\.?g\b|eg[.:]|ex[.:]|for example|such as)|@|^[\d\W]*$/i.test(lit(a.placeholder) ?? "x");
      let words = a.placeholder?.value && !example ? text.slice(a.placeholder.value.start, a.placeholder.value.end) : "";
      if (!words) { const w = known.find(([rx]) => rx.test(src)); words = w ? J(w[1]) : ""; }
      if (words) { es.push([n.openingElement.name.end, n.openingElement.name.end, ` aria-label=${words}`]); out.notes.push([file, words]); }
      else out.manual.push(`Add a label to the form box in ${line(n)}.`);
    });
  }

  if (mode === "alt") walk(ast, (n) => {
    if (n.type !== "JSXElement" || !(tag(n) === "img" || from[tag(n)] === "next/image") || spread(n)) return;
    const a = attrs(n);
    if (a.alt || !a.src) return;
    let key = lit(a.src);
    const ex = a.src.value?.expression;
    if (key === undefined && ex?.type === "Identifier" && from[ex.name]) key = from[ex.name].startsWith(".") ? path.join(path.dirname(file), from[ex.name]) : from[ex.name];
    if (!key) return out.manual.push(`Describe the picture in ${line(n)}. Its address comes from data, so the description should too.`);
    const w = (ctx.pictures[key] || "").trim();
    if (!w) return out.pictures.push(key);
    es.push([n.openingElement.name.end, n.openingElement.name.end, ` alt=${w.toLowerCase() === "decoration" ? '""' : say(w)}`]);
  });

  if (mode === "names") walk(ast, (n) => {
    if (n.type !== "JSXElement" || !["a", "button", "Link", "NavLink"].includes(tag(n)) || spread(n)) return;
    const a = attrs(n);
    if (a["aria-label"] || a["aria-labelledby"] || a.title) return;
    let words = false, hint = [lit(a.className), lit(a.id)];
    n.children.forEach((c) => walk(c, (x) => {
      if (x.type === "JSXText" && x.value.trim() || x.type === "JSXExpressionContainer" && x.expression.type !== "JSXEmptyExpression") words = true;
      if (x.type === "JSXElement") { const b = attrs(x); hint.push(tag(x), lit(b.className)); if (b.alt || b["aria-label"] || spread(x) || b.children) words = true; }
    }));
    if (words) return;
    const href = lit(a.href ?? a.to) ?? "", ref = (a.href ?? a.to)?.value?.expression, h = [...hint, ref?.type === "MemberExpression" && ref.property.name].filter(Boolean).join(" ");
    const name = ctx.links.find(([rx]) => href && new RegExp(rx, "i").test(href))?.[1] ?? ctx.hints.find(([rx]) => new RegExp(rx, "i").test(h))?.[1];
    if (name) { es.push([n.openingElement.name.end, n.openingElement.name.end, ` aria-label=${J(name)}`]); out.notes.push([file, `"${name}"`]); }
    else out.manual.push(`Give a name to the icon-only ${tag(n) === "button" ? "button" : "link"} in ${line(n)}.`);
  });

  if (mode === "steady") walk(ast, (n) => {
    if (n.type !== "JSXElement" || tag(n) !== "img" || spread(n)) return;
    const a = attrs(n), ex = a.src?.value?.expression;
    const wide = lit(a.width) ?? a.width?.value?.expression?.value;
    if (!a.src || a.height || a.width && !/^\d+$/.test(wide) || ctx.auto && a.style) return;
    const key = lit(a.src) ?? (ex?.type === "Identifier" && from[ex.name]?.startsWith(".") ? path.join(path.dirname(file), from[ex.name]) : "");
    const size = ctx.sizes[key];
    if (size) es.push([n.openingElement.name.end, n.openingElement.name.end, (a.width ? ` height={${Math.round(wide * size[1] / size[0])}}` : ` width={${size[0]}} height={${size[1]}}`) + (ctx.auto ? ' style={{ height: "auto" }}' : "")]);
  });

  if (mode === "form") walk(ast, (n) => {
    if (n.type !== "JSXElement" || tag(n) !== "form" || !n.closingElement) return;
    const whole = text.slice(n.openingElement.end, n.closingElement.start);
    if (NOTICE.test(whole)) return;
    let personal = false, send = null;
    walk(n, (c, up) => {
      if (c.type !== "JSXElement") return;
      const a = attrs(c), type = (lit(a.type) || "").toLowerCase(), t = tag(c);
      if (/^(input|textarea|select|field)|(input|field|select)$/i.test(t) && !["hidden", "submit", "button", "password", "search"].includes(type))
        personal ||= PERSONAL.test(hints(c, text));
      if (((t.toLowerCase() === "button" && (type === "submit" || !a.type && t === "button")) || (t === "input" && type === "submit")) && inJsx(up)) send = c;
    });
    if (!personal) return;
    if (!ctx.purpose) { out.askPurpose = true; return; }
    const spot = send ? send.start : n.closingElement.start;
    const more = ctx.policy ? ` See our <a href=${say(ctx.policy)}>privacy policy</a>.` : "";
    es.push([spot, spot, `<p className="privacy-note">${say("How we use your personal data: " + ctx.purpose)}${more}</p>\n`]);
  });

  if (mode === "trackers") {
    const next = ctx.kind === "next", ends = [], tags = [];
    walk(ast, (n) => { if (n.type === "JSXElement" && /^script$/i.test(tag(n))) tags.push([n.start, n.end]); });
    const own = (n) => tags.filter(([a, b]) => a >= n.start && b <= n.end).reverse().reduce((t, [a, b]) => t.slice(0, a - n.start) + t.slice(b - n.start), text.slice(n.start, n.end));
    let count = 0;
    const free = (n) => !ends.some(([a, b]) => n.start >= a && n.end <= b);
    walk(ast, (n, up) => {
      if (!free(n)) return;
      if (up.some((u) => u.type === "JSXElement" && tag(u) === "Consented" || u.type === "CallExpression" && u.callee.name === "whenConsented")) return;
      if (next && n.type === "JSXElement") {
        const t = tag(n), src = text.slice(n.start, n.end);
        const third = from[t] === "@next/third-parties/google" && /Google(Analytics|TagManager)/.test(src);
        const script = t === "script" || from[t] === "next/script";
        const hit = third ? ["Google Analytics"] : script ? [...who(src), ...calls(src)] : [];
        if (!hit.length) return;
        if (/(^|\/)pages\/_document\./.test(file)) return out.manual.push(`Move the tracker in ${line(n)} to pages/_app, then run this again.`);
        ends.push([n.start, n.end]);
        out.trackers.push(...hit);
        es.push([n.start, n.start, "<Consented>"], [n.end, n.end, "</Consented>"]);
        if (t === "script") {   // a plain inline script added later by React would not run, so use Next's own
          const id = attrs(n).id ? "" : ` id="held-script-${++count}"`;
          es.push([n.openingElement.name.start, n.openingElement.name.end, "Script" + id]);
          if (n.closingElement) es.push([n.closingElement.name.start, n.closingElement.name.end, "Script"]);
          if (!from.Script) bring.set("Script", 'import Script from "next/script";\n');
        }
        const early = attrs(n).strategy;
        if (lit(early) === "beforeInteractive") es.push([early.start, early.end, 'strategy="afterInteractive"']);
        bring.set("Consented", `import { Consented } from ${J(helper(file))};\n`);
      }
      if (n.type === "ExpressionStatement" && n.expression.type === "CallExpression" && n.expression.callee.type === "MemberExpression") {
        const c = n.expression.callee, pkg = from[c.object.name];
        if (INIT[pkg] && c.property.name === INIT[pkg]) {
          ends.push([n.start, n.end]);
          out.trackers.push(INIT_NAME[pkg]);
          es.push([n.start, n.start, "whenConsented(() => { "], [n.end, n.end, " });"]);
          bring.set("whenConsented", `import { whenConsented } from ${J(helper(file))};\n`);
        }
      }
      if (["ArrowFunctionExpression", "FunctionExpression", "FunctionDeclaration"].includes(n.type) && n.body.type === "BlockStatement") {
        const src = own(n.body), hit = who(src);
        if (!hit.length || !/createElement\(\s*['"`]script/.test(src)) return;
        let inner = false, gives = n.async || n.generator;
        walk(n.body, (c, u) => {
          const mine = !u.some((x) => /Function/.test(x.type));
          if (/Function/.test(c.type) && c.body.type === "BlockStatement") { const s = own(c.body); if (who(s).length && /createElement\(\s*['"`]script/.test(s)) inner = true; }
          if (mine && c.type === "ReturnStatement" && c.argument) gives = true;
          if (c.type === "JSXElement" || c.type === "JSXFragment") gives = true;
        });
        if (inner) return;
        if (gives) return out.manual.push(`Hold back the tracker in ${line(n)} by hand. That function returns a value.`);
        ends.push([n.start, n.end]);
        out.trackers.push(...hit);
        es.push([n.body.start + 1, n.body.start + 1, " whenConsented(() => {"], [n.body.end - 1, n.body.end - 1, "}); "]);
        bring.set("whenConsented", `import { whenConsented } from ${J(helper(file))};\n`);
      }
    });
    if (next && ctx.banner_in === file) {
      let done = false;
      walk(ast, (n) => {
        if (done || n.type !== "JSXElement") return;
        if (/(^|\/)pages\/_app\./.test(file) ? tag(n) === "Component" : tag(n) === "body" && n.closingElement) {
          done = true;
          if (tag(n) === "body") es.push([n.closingElement.start, n.closingElement.start, "<ConsentBanner />"]);
          else es.push([n.start, n.start, "<>"], [n.end, n.end, "<ConsentBanner /></>"]);
          bring.set("ConsentBanner", `import { ConsentBanner } from ${J(helper(file))};\n`);
        }
      });
      if (!done) out.manual.push(`No place for the consent banner was found in ${file}.`);
    }
  }

  if (mode === "meta" && !client) {
    const decl = body.find((s) => s.type === "ExportNamedDeclaration" && s.declaration?.declarations?.[0]?.id.name === "metadata")?.declaration.declarations[0];
    const made = body.some((s) => s.type === "ExportNamedDeclaration" && s.declaration?.id?.name === "generateMetadata");
    if (!made) {
      let obj = decl?.init;
      while (obj && /^TS/.test(obj.type)) obj = obj.expression;
      const have = obj?.type === "ObjectExpression" ? obj.properties.map((p) => p.key?.name ?? p.key?.value) : [];
      const add = Object.entries(ctx.words).filter(([k, v]) => v && !have.includes(k));
      if (add.length && (!decl || obj?.type === "ObjectExpression")) {
        const props = add.map(([k, v]) => `${k}: ${J(v)}`).join(", ");
        const last = body.filter((s) => s.type === "ImportDeclaration").at(-1);
        if (decl) es.push([obj.start + 1, obj.start + 1, ` ${props},`]);
        else es.push(last ? [last.end, last.end, `\n\nexport const metadata = { ${props} };`] : [top, top, `export const metadata = { ${props} };\n\n`]);
        add.forEach(([k, v]) => out.notes.push([file, `${k[0].toUpperCase() + k.slice(1)}: "${v}"`]));
      }
    }
  }

  if (es.length) {
    if (bring.size) es.push([top, top, [...bring.values()].join("")]);
    out.files[file] = apply(text, es);
  }
}
out.trackers = [...new Set(out.trackers)].sort();
out.pictures = [...new Set(out.pictures)].sort();
process.stdout.write(JSON.stringify(out));
