# Claude Code Docs for Kindle

Small, reproducible exporter for turning the Claude Code docs into a Kindle-friendly Quarto EPUB.

This project intentionally does very little:

- fetch the canonical docs catalog from `https://code.claude.com/docs/llms.txt`
- order pages using the live docs navigation
- strip only the small amount of Mintlify/MDX syntax that Quarto cannot handle
- let Quarto do the real EPUB conversion

## Latest File

[Download the latest EPUB](./claude-code-docs.epub)

## Requirements

- Python 3.10+
- Quarto installed and available on `PATH`
- internet access to fetch the live docs
- `uv`


Install `uv`: <https://docs.astral.sh/uv/getting-started/installation/>  
Install Quarto: <https://quarto.org/docs/get-started/>

## Build It

```bash
git clone https://github.com/eliasdabbas/claude-code-docs.git
cd claude-code-docs
uv run claude-docs-epub build
```

By default this writes the latest EPUB to:

```bash
./claude-code-docs.epub
```

## CLI Options

```text
-h, --help        show this help message and exit
--title TITLE     Book title to use in the generated EPUB.
--author AUTHOR   Author metadata to use in the generated EPUB.
--output OUTPUT   Output EPUB path. Relative paths are resolved from the project root.
--refresh         Ignore the local HTTP cache and re-fetch all remote resources.
--keep-build-dir  Keep the generated Quarto build directory after a successful render.
```

## Useful Variants

Build from fresh docs instead of cache:

```bash
uv run claude-docs-epub build --refresh
```

Write to a custom file:

```bash
uv run claude-docs-epub build --output my-book.epub
```
