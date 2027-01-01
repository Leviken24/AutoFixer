# Auto-Fixer

**It repairs a website's own code, and proves that every repair worked.**

Many tools stop at a list of problems, or add a widget on top of the page. Auto-Fixer changes the real files, opens the website in a real browser after each change, and undoes anything that does not pass. It works on plain HTML websites and on React websites made with Vite, Create React App or Next.js.

It is free, uses no AI service and keeps the client's files on your computer. It runs only when you start it, on the one website you choose. It never scans your client list.

## When to use it

1. A client replies and asks you to fix their website.
2. They sign the permission letter and send you a copy of the website's files.
3. You run Auto-Fixer on that folder and send them the before-and-after report.
4. They approve, and you upload the files in the `site` folder.
5. You run the proof step, which checks the live website once.

## Start it

Put this folder beside your [SiteCheck](https://github.com/Leviken24/SiteCheck) folder. You need Python 3.12, 3.13 or 3.14, and Google Chrome. React websites also need [Node.js](https://nodejs.org), which is free.

- **Windows:** double-click `start.bat`. Auto-Fixer Studio opens in your browser.
- **Mac or Linux:** `pip install -r requirements.txt`, then `python studio.py`

In the Studio you choose a folder, watch each fix being tested, and slide between before and after. You can switch off fixes you do not want, answer the owner's questions, and make one zip for the client. Put your own name and colour on the reports under **Your name on reports**.

You can also work without the Studio: drag a folder onto `fix.bat`, or run `python autofix.py path/to/website --url https://example.in`.

After you upload the fixed files, press **Check the live website**, or run `python autofix.py --proof path/to/website-fixed`.

If SiteCheck already has a report for that address, it is reused and the live website is not opened again.

## What you get

Everything goes into a new folder that ends in `-fixed`. The original folder is never changed.

| File | What it is |
| --- | --- |
| `report.html` | The client's report: before and after, measurements and every code change |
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
| Pale text | Finds the style rule that sets the colour and moves it only as far as WCAG AA needs |
| Icon buttons and links without names | Names them when the link or icon makes it clear, such as WhatsApp or Menu |
| Page can jump while loading | Writes each picture's size into the page. On HTML sites, later pictures also load when needed |
| No language set | Adds English or Hindi when the words make it clear, or the one in `details.json` |
| No preview when shared | Adds the title, description and, with a live address, a picture |

It also uses each page like a visitor and reports two things that it cannot fix by itself:

- a contact form that sends nothing when Send is pressed. The test holds back the internet, so no real message goes out
- text that never appears, even after scrolling to it

## How each fix is tested

A change stays only if all of this is true:

- its problem went down, and no other check got worse
- no new page error appeared, and no words went missing
- the page looks the same in a picture comparison, except for changes that are meant to be seen
- React websites still build, and consent banners work when Accept and Reject are really pressed

The report also measures the homepage on an emulated slow phone, and counts accessibility problems with [axe-core](https://github.com/dequelabs/axe-core) before and after.

## Limits

- It changes plain HTML pages, up to 40 at a time, and React code as described above. It cannot change WordPress, Shopify, PHP, Vue, Gatsby or Remix websites yet.
- On React websites it cannot label boxes that come from a ready-made component, describe pictures whose address comes from data, or write titles for the older Next.js `pages` folder. The report lists the file and line where it can.
- Pages that need a login or an id in the address are not opened unless the homepage links to them.
- It knows only the trackers on SiteCheck's short list, and it does not hold back trackers loaded inside embedded frames or modules.
- HTTPS, browser protections and email records need the hosting or domain settings. The report gives the text to paste.
- A program can test only some of the WCAG rules. Never promise a client full WCAG compliance from this report.
- Text colours set by class libraries such as Tailwind are reported, not changed.
- Speed numbers come from a copy on your computer, so the live website will give different ones.
- Look over every changed page before you upload it. Send a test message through each form.
- A report is a technical check, not legal advice or a certificate.

Run the tests with `python tests/test_autofix.py`, `python tests/test_studio.py` and `python tests/test_react.py`. The last one downloads real packages and builds four small websites.

The `docs` folder is Auto-Fixer's own website. To put it online for free, open the repository's Settings, then Pages, and choose the `main` branch and the `/docs` folder. Its fonts, Spectral and Inter, are under the SIL Open Font License.

`vendor/axe.min.js` is axe-core by Deque Systems, unchanged, under the Mozilla Public License 2.0. Its licence files are beside it.
