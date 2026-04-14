# AGENTS.md

## Project Objective

This project builds a Kindle-friendly Quarto book from the Claude Code
documentation.

The project should remain:

- simple to understand
- simple to reproduce
- resilient when the docs website changes
- conservative about custom logic

The core philosophy is:

1. fetch the docs
2. order the docs
3. strip only the tiny amount of Mintlify/MDX syntax that Quarto cannot handle
4. let Quarto do the heavy lifting of conversion


## Non-Negotiables

- Python code must use the standard library only
- do not add third-party Python dependencies unless explicitly requested
- Quarto is an external tool dependency and is expected to be installed on the
  machine
- do not reimplement rendering that Quarto already handles well
- do not grow normalization into a second renderer
- do not scrape more than necessary


## Source Of Truth

Different parts of the workflow have different sources of truth:

- `https://code.claude.com/docs/llms.txt`
  Content catalog truth. This is the canonical list of docs pages.
- rendered docs HTML
  Navigation truth. This is where top tabs, left sidebar ordering, and similar
  structure come from.
- raw Markdown pages
  Content truth for each individual page.
- Quarto
  Rendering truth. EPUB structure, TOC, numbering, code rendering, tables, and
  packaging should be delegated to Quarto whenever possible.


## What Our Code Is Responsible For

The code in this repository should mainly do five things:

1. discover pages from the canonical catalog
2. discover navigation/order from the rendered docs site
3. download pages and assets
4. minimally normalize unsupported Mintlify/MDX constructs
5. generate a Quarto project and invoke Quarto

If a proposed change does not fit into one of those categories, challenge it.


## What Our Code Should Not Do

Avoid all of the following unless explicitly justified:

- custom EPUB post-processing
- large-scale HTML-to-Markdown rewriting
- replacing Quarto CSS wholesale when a Quarto setting or additive override is
  enough
- inventing parallel document structures that do not exist in the docs site
- adding heuristics that make future maintenance harder than the original issue


## Normalization Rules

Normalization is intentionally narrow.

Allowed:

- remove docs-index boilerplate repeated on every page
- strip MDX imports/exports and site-only components
- translate Mintlify constructs Quarto cannot parse directly
- preserve standard Markdown, links, images, tables, and headings whenever
  Quarto can already handle them

Not allowed by default:

- rewriting ordinary Markdown into a different presentation
- restructuring tables for layout reasons
- altering code blocks to compensate for renderer behavior when a Quarto option
  or additive style is sufficient


## Preferred Workflow

When working on this project:

1. inspect the current site structure first
2. validate ordering/navigation logic separately from the full EPUB build when
   possible
3. prefer small isolated prototypes in dedicated folders
4. merge validated prototypes into the main package and remove stale prototype
   folders
5. keep the production package smaller and clearer after each successful
   experiment

`ordering_test/` is an example of an allowed prototype area. Prototype folders
should exist only while validating a new idea. Once the idea is accepted, merge
or remove them.


## Project Shape

Keep the main project organized around clear responsibilities:

- `catalog.py`: catalog parsing and docs URL helpers
- `ordering.py`: navigation discovery and book ordering
- `normalize.py`: minimal Mintlify/MDX compatibility layer
- `assets.py`: image localization
- `book.py`: Quarto project generation and rendering
- `cli.py`: user-facing entrypoint

Do not blur these boundaries without a strong reason.


## Reproducibility Expectations

This project should remain reproducible when the docs website changes.

That means future work should favor:

- deterministic tests for parsing and ordering behavior
- lightweight drift checks against the live site
- clear fallback behavior when navigation changes
- explicit documentation of assumptions

If a website change breaks the exporter, the fix should start by identifying
which truth changed:

- catalog truth
- navigation truth
- page content truth
- Quarto rendering behavior


## Commands

From the project root:

```bash
uv run claude-docs-epub build
```

Force a fresh fetch:

```bash
uv run claude-docs-epub build --refresh
```

Run tests:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 -m unittest discover -s tests
```

Prototype ordering preview:

```bash
uv run ordering_test/preview_book_order.py --refresh
```


## Decision Heuristics

When choosing between two approaches, prefer the one that:

- keeps the code smaller
- keeps Quarto in charge
- relies on existing docs structure instead of inventing a new one
- makes upstream docs changes easier to detect
- is easier for a new agent to understand in one read-through


## Default Change Policy

Before making a structural change, ask:

1. Can Quarto already do this?
2. Can this be solved by changing ordering rather than content?
3. Can this be handled by a small additive override instead of a replacement?
4. Can this be tested with a small prototype first?

If the answer to any of these is yes, take that path first.
