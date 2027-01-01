# The web page

It is online at <https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/>.

Enter a subnet's repository, or open its folder or a zip: the page shows every
line that bittensor 11 breaks, gives the patch that `migrate apply --adapter`
writes, and runs the launch check. It is the command-line tool itself, run by
Python in the browser ([Pyodide](https://pyodide.org)). There is no server.

- **Your code stays with you.** Files are read in a worker of this tab and never
  run. The page may reach two other addresses, `api.github.com` and
  `raw.githubusercontent.com`, and those only for a repository that you name; its
  Content-Security-Policy blocks everything else. For a folder or a zip nothing
  is downloaded at all.
- **The two subnets that it offers always work.** GitHub's API answers an address without
  an account 60 times an hour, and each check asks twice. For these two the build writes
  the list of files beside the page, so they need no question.
- **The same result as the command line.** The build puts `auditor/` into a zip
  as it is, and a test in a real browser compares the patch from the page with
  the one from `python3 -m auditor migrate apply`, byte by byte.
- **It says where it ends.** More than 6,000 files, or more than 80 MB, are too
  much for a browser tab: the page then gives the command for your own computer.

## Build it and try it

```bash
python3 web/build.py site            # needs git and the internet, nothing to install
python3 -m http.server --directory site 8000
```

The build downloads two packages from npm, Pyodide and the typeface
[Recursive](https://www.recursive.design), and stops if one is not the file whose
SHA-512 stands in [`build.py`](build.py).

```bash
python3 -m unittest tests.test_web                      # what the page is told
node --test web/source.test.mjs                         # how it gets a repository
npm install --no-save playwright && npx playwright install chromium
SITE=site node --test web/page.test.mjs                 # the built page in a browser
```

[`page.yml`](../.github/workflows/page.yml) does all this for every change and
publishes the page with GitHub Pages where that is switched on. To run a page of
your own, fork the repository and choose *GitHub Actions* under Settings, Pages.

## What is what

| File | What it does |
|---|---|
| [`index.html`](index.html), [`style.css`](style.css) | the page and how it looks |
| [`app.js`](app.js) | the form: get the files, hand them to the worker, show the result |
| [`source.js`](source.js) | a repository on GitHub, or a folder; leaves out what the tool does not read |
| [`worker.js`](worker.js) | Python in the browser, with the tool as it is |
| [`job.py`](job.py) | one check: scan, patch and launch check, as plain data |
| [`result.js`](result.js) | the map, the patch, what is left, every place |
| [`build.py`](build.py) | puts all this into one folder that any web server can hand out |
| [`bulletin.html`](bulletin.html), [`.css`](bulletin.css), [`.js`](bulletin.js) | the [bulletin](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/bulletin.html), and the timeline of one subnet |
| [`bulletin.py`](bulletin.py) | reads the chain and the repositories for it, and writes its data and the feed |
| [`validators.html`](validators.html), [`.js`](validators.js) | the page [who decides what the miners are paid](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/validators.html) |
| [`validators.py`](validators.py) | reads the chain for it, and writes its data and its feed |
| [`votes.json.gz`](votes.json.gz) | one reading of each day before the page was there; it goes on from there in `votes.json` |
| [`rules.html`](rules.html), [`.css`](rules.css), [`.js`](rules.js) | the page [which rules did the subnets change?](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/rules.html) |
| [`rules.py`](rules.py) | reads the chain for it, and writes its data and its feed |
| [`why.html`](why.html), [`.css`](why.css), [`.js`](why.js) | the page [why did my miner's pay change?](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/why.html): it asks the chain from the visitor's browser, with the tool's own Python |
| [`rules.json.gz`](rules.json.gz) | the changes of the 90 days before the page was there; it goes on from there in `rules-kept.json` |
| [`newcomers.html`](newcomers.html), [`.css`](newcomers.css), [`.js`](newcomers.js) | the page [what becomes of new miners?](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/newcomers.html) |
| [`newcomers.py`](newcomers.py) | reads the chain for it, and writes its data |
| [`newcomers.json.gz`](newcomers.json.gz) | the newcomers of the 30 days before the page was there; it goes on from there in `newcomers-kept.json` |
| [`dom.js`](dom.js) | what the pages about the chain share |
| [`past.json.gz`](past.json.gz) | readings of the chain up to December 2026: where a page of your own begins, because the public node does not answer that many questions at once. To that it adds what it reads itself, in `past.json` |
