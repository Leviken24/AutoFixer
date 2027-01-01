# Auto-Fixer

Auto-Fixer changes a client's website files to fix the problems SiteCheck found, then checks that each change worked. It is free and uses no AI service. It works on plain HTML websites and on React websites made with Vite, Create React App or Next.js.

It runs only when you start it, on the one website you choose. It never scans your client list.

## When to use it

1. A client replies and asks you to fix their website.
2. They sign the permission letter and send you a copy of the website's files.
3. You run Auto-Fixer on that folder and send them the before-and-after report.
4. They approve, and you upload the files in the `site` folder.
5. You run the proof step, which checks the live website once.

## Start it

Put this folder beside your [SiteCheck](https://github.com/Leviken24/SiteCheck) folder. You need Python 3.12, 3.13 or 3.14, and Google Chrome. React websites also need [Node.js](https://nodejs.org), which is free.

- **Windows:** drag the website's folder onto `fix.bat`, then type the live address if there is one.
- **Mac or Linux:** `pip install -r requirements.txt`, then `python autofix.py path/to/website --url https://example.in`

After you upload the fixed files: `python autofix.py --proof path/to/website-fixed`

If SiteCheck already has a report for that address, it is reused and the live website is not opened again.

## What you get

Everything goes into a new folder that ends in `-fixed`. The original folder is never changed.

| File | What it is |
| --- | --- |
| `report.html` | Before and after, with a result for every fix |
| `site` | The fixed website |
| `changes.patch` | Every text change, which `git apply` can use |
| `details.json` | Questions for the owner. Fill it in and run again |
| `privacy-draft.txt` | A draft to complete with the owner and a lawyer |

## React websites

Ask the client for the source code, the folder that holds `package.json`, and use it the same way. Auto-Fixer finds out which kind it is.

1. It copies the source into `work`, installs its packages there and builds it.
2. For each fix it changes the source, builds again and opens up to 15 pages. A change that fails is undone.
3. `site` then holds the changed source code. For Vite and Create React App, `built` holds the finished website, ready to upload.

**Only run it on projects you trust.** Building a website runs the client's own code on your computer, in the same way as `npm run build`.

You may delete `work` at any time. Keeping it makes the next run faster.

## What it fixes

| Problem | What it does |
| --- | --- |
| Trackers start before consent | Holds them back and adds a banner with Accept and Reject |
| Form does not say how details are used | Adds a note, once you give the owner's answer |
| Not set up for phones | Adds the setting, if the page then fits a phone screen |
| No title or description for Google | Writes them from words already on the page |
| Form boxes without labels | Adds labels for screen readers |
| Pictures without descriptions | Adds the ones you write in `details.json` |
| Heavy pictures | Makes them lighter without changing their size on the page |

Each change is kept only if the problem went down, no other check got worse, no new page error appeared and no words went missing. For trackers, it also clicks Reject and Accept to see that both work. Anything that fails is undone and listed in the report.

## Limits

- It changes plain HTML pages, up to 40 at a time, and React code as described above. It cannot change WordPress, Shopify, PHP, Vue, Gatsby or Remix websites yet.
- On React websites it cannot label boxes that come from a ready-made component, describe pictures whose address comes from data, or write titles for the older Next.js `pages` folder. The report lists the file and line where it can.
- Pages that need a login or an id in the address are not opened unless the homepage links to them.
- It knows only the trackers on SiteCheck's short list, and it does not hold back trackers loaded inside embedded frames or modules.
- HTTPS, browser protections and email records need the hosting or domain settings. The report gives the text to paste.
- Look over every changed page before you upload it. Send a test message through each form.
- A report is a technical check, not legal advice or a certificate.

Run the tests with `python tests/test_autofix.py` and `python tests/test_react.py`. The second one downloads real packages and builds four small websites.
