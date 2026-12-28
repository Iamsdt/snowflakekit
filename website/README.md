# snowflakekit docs site

Astro + Starlight site. Content is read in place from `../docs/*.md` (not copied).

- Install: `npm ci` (or `npm install`)
- Dev server: `npm run dev` (served under `/snowflakekit/`)
- Build: `npm run build` (output in `dist/`, includes link validation and Pagefind search)
- Preview: `npm run preview`
- Or from the repo root: `make docs-dev`, `make docs-build`
- Doc `.md` links are rewritten to site routes by `src/plugins/remark-docs-links.mjs`.
- Theme: `src/styles/theme.css`; landing page: `src/pages/index.astro` and `src/components/`.
- Sidebar order lives in `astro.config.mjs`; `docs/README.md` becomes `/docs/`.

Regenerate the API reference after changing public exports, signatures, or docstrings.
Run from the repository root with Python 3.11 and the integration extras:

```sh
uv run --python 3.11 --all-extras python website/scripts/generate_api_reference.py
```

Add `--check` to verify that the committed Markdown is up to date. The Astro site
uses the checked-in page, so building the site does not require Python.
