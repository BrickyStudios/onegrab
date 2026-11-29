# onegrab

Download complete OneNote notebooks from SharePoint or OneDrive for Business and keep them as
browsable HTML, Markdown and a full-text search index. Local web UI and CLI.

![Library and notebook browser](docs/img/browse.png)

onegrab signs in with a real browser window (so school and work single sign-on, MFA and
conditional access work), then reads the notebook's `.one` section files straight from
SharePoint. It does not use the Microsoft Graph API, so it needs no app registration and no
admin consent. Only files that are new or changed are downloaded on later runs.

## What you get

By default notebooks are stored under `~/.local/share/onegrab/notebooks` (`$XDG_DATA_HOME/onegrab/notebooks` when set; override with `--out` or `$ONEGRAB_OUT`):

```
<out>/<notebook>/raw/        the original .one files (section groups become folders)
<out>/<notebook>/html/       every page as HTML, with its images and attachments
<out>/<notebook>/md/         every page as Markdown (text of .docx attachments included)
<out>/<notebook>/manifest.json   notebook, sections, pages
<out>/<notebook>/search.db   SQLite full-text index
```

## Install

You need Python 3.11+, [uv](https://docs.astral.sh/uv/) and a Rust toolchain
([rustup](https://rustup.rs)), because the `.one` parsing is done by the Rust tool
[one2html](https://github.com/msiemens/one2html), which onegrab builds for you:

```sh
uv tool install git+https://github.com/omeg4-dev/onegrab
onegrab install-browser     # once, downloads Chromium for the sign-in window
onegrab install-converter   # once, builds one2html (about a minute)
onegrab doctor              # checks all of the above
```

`install-converter` builds one2html 2.0.1 with one check relaxed: stock one2html stops a whole
section when a single ink stroke has no pen size ("Malformed OneNote file data: ink stroke
properties has no width"). Without that, real notebooks come out incomplete. The patch is a
two-line change, see `src/onegrab/converter_build.py`. A stock `one2html` on your `PATH` also
works, and `onegrab doctor` tells you when it is not the fixed build.

## Use it

Web UI:

```sh
onegrab serve            # opens http://127.0.0.1:8765
```

Add notebooks, paste a link, sign in when asked, tick the notebooks, watch them download, then
browse and search them.

CLI:

```sh
onegrab login    https://contoso.sharepoint.com/sites/Class-2026
onegrab discover https://contoso.sharepoint.com/sites/Class-2026
onegrab sync     https://contoso.sharepoint.com/sites/Class-2026
onegrab search   "quadratic"
```

The link can be a whole site (finds every notebook on it) or a notebook folder. `--recycle-bin`
includes deleted pages, `--check` shows what would be downloaded without writing files,
`--notebook NAME` picks one, and `--out DIR` chooses a different library folder.

Try the UI without an account: `./scripts/fetch_samples.sh && onegrab serve --demo tests/samples`.

## Desktop app

Run onegrab in its own window without keeping a terminal open:

```sh
onegrab install-desktop   # adds a launcher entry and icon under ~/.local/share
onegrab app               # opens onegrab in a dedicated Chromium window
```

`onegrab app` starts the local server on a loopback port, opens the UI in a standalone Chromium
app window, and stops the server when the window closes. If a Chromium-family browser is not found
automatically, set `$ONEGRAB_BROWSER` to the browser binary name or path (or run
`onegrab install-browser` to use Playwright's Chromium). Use `onegrab install-desktop --uninstall`
to remove the launcher entry and icon.

## How it works

1. A persistent Chromium profile (`~/.local/share/onegrab/profile`) holds your sign-in. Nothing
   leaves your machine.
2. The SharePoint REST API lists document libraries and folders. A notebook is the outermost
   folder that contains a `.onetoc2` file.
3. Each `.one` file is downloaded when its size or modification time changed.
4. `one2html` converts each section. Sections it cannot parse are listed as failed and kept in
   `raw/`; the rest carry on. In my tests 60 of 60 real sections converted with the fixed build;
   stock 1.3.1 failed on 4 of them.

## Limits

- Tested on SharePoint-hosted class notebooks of one tenant. Personal OneDrive and other tenants use
  the same endpoints but are untested.
- Handwriting is not exported: one2html does not render ink strokes (in my test of a sample with
  handwriting, no ink appears in the HTML), and there is no handwriting recognition.
- If a section still fails to convert, it is listed as failed (with the converter's error), the
  original `.one` stays in `raw/`, and the other sections carry on.
- The web UI has no login of its own and listens on `127.0.0.1` only. It rejects foreign `Host`
  headers. Do not expose it to a network.

## Theming

Create `~/.config/onegrab/user.css` (or `$XDG_CONFIG_HOME/onegrab/user.css`) to override any of the
`:root` CSS variables: `--bg`, `--sheet`, `--ink`, `--muted`, `--line`, `--primary`,
`--primary-hover`, `--on-primary`, `--mark`, `--ok`, `--error`.

## Development

```sh
uv sync
./scripts/fetch_samples.sh   # public sample notebook for the tests
uv run pytest
uv run ruff check src tests scripts
uv run python scripts/uicheck.py flow   # browser click-through of the whole UI
```

MIT licensed. Sample test data comes from [msiemens/onenote.rs](https://github.com/msiemens/onenote.rs) (MPL-2.0) and is downloaded, not committed.
