"""Mintlify/MDX-flavored Markdown normalization for Quarto."""

from __future__ import annotations

import html
import re

from .catalog import absolutize_reference_url, split_doc_target


CALL_OUT_CLASS = {
    "Info": "callout-note",
    "Note": "callout-note",
    "Tip": "callout-tip",
    "Warning": "callout-warning",
    "Danger": "callout-important",
    "Callout": "callout-note",
}
DOCUMENTATION_INDEX_RE = re.compile(
    r"(?sm)\A(?:\s*\n)*>\s*## Documentation Index\s*\n"
    r">\s*Fetch the complete documentation index at:\s*https://code\.claude\.com/docs/llms\.txt\s*\n"
    r">\s*Use this file to discover all available pages before exploring further\.\s*\n+"
)
SINGLE_LINE_CALLOUT_RE = re.compile(
    r"^<(?P<tag>Note|Info|Tip|Warning|Danger|Callout)(?P<attrs>\s[^>]*)?>"
    r"(?P<content>.*)</(?P=tag)>\s*$"
)
CALLOUT_OPEN_RE = re.compile(
    r"^<(?P<tag>Note|Info|Tip|Warning|Danger|Callout)(?P<attrs>\s[^>]*)?>\s*$"
)
CALLOUT_CLOSE_RE = re.compile(r"^</(?P<tag>Note|Info|Tip|Warning|Danger|Callout)>\s*$")
CARD_RE = re.compile(
    r'^<Card\s+title="(?P<title>[^"]+)"(?:\s+icon="[^"]+")?(?:\s+href="(?P<href>[^"]+)")?.*>$'
)
TAB_RE = re.compile(r'^<Tab title="(?P<title>[^"]+)">\s*$')
ACCORDION_RE = re.compile(
    r'^<Accordion title="(?P<title>[^"]+)"(?:\s+icon="[^"]+")?>\s*$'
)
STEP_RE = re.compile(r'^<Step(?:\s+title="(?P<title>[^"]+)")?\s*>\s*$')
WRAPPER_START_RE = re.compile(r"^<(?P<tag>CodeGroup|Frame|div)(?:\s[^>]*)?>\s*$", re.IGNORECASE)
WRAPPER_END_RE = re.compile(r"^</(?P<tag>CodeGroup|Frame|div)>\s*$", re.IGNORECASE)
SELF_CLOSING_COMPONENT_RE = re.compile(r"^<(?P<name>[A-Z][A-Za-z0-9]*)(?:\s[^>]*)?/\s*>\s*$")
SINGLE_LINE_HTML_BLOCK_RE = re.compile(
    r"^<(?P<tag>p|div|span|a)\b(?P<attrs>[^>]*)>(?P<content>.*?)</(?P=tag)>\s*$",
    re.IGNORECASE,
)
SELF_CLOSING_HTML_TAG_RE = re.compile(r"^<(?P<tag>a)\b(?P<attrs>[^>]*)/\s*>\s*$", re.IGNORECASE)
HTML_IMG_RE = re.compile(r"^<img\b(?P<attrs>[^>]*)/?>\s*$")
VIDEO_START_RE = re.compile(r"^<(?P<tag>video|audio)\b(?P<attrs>[^>]*)>\s*$", re.IGNORECASE)
VIDEO_SELF_CLOSING_RE = re.compile(
    r"^<(?P<tag>video|audio)\b(?P<attrs>[^>]*)/>\s*$",
    re.IGNORECASE,
)
VIDEO_END_RE = re.compile(r"^</(?P<tag>video|audio)>\s*$", re.IGNORECASE)
SOURCE_TAG_RE = re.compile(r"^<source\b[^>]*/?>\s*$", re.IGNORECASE)
UPDATE_OPEN_RE = re.compile(r"^<Update\b(?P<attrs>[^>]*)>\s*$")
UPDATE_CLOSE_RE = re.compile(r"^</Update>\s*$")
FENCE_RE = re.compile(r"^(?:```|~~~)")
MARKDOWN_LINK_RE = re.compile(
    r"(?P<bang>!?)\[(?P<label>[^\]]*)\]\((?P<target>[^)\s]+)(?P<trailing>[^)]*)\)"
)
HTML_ATTR_RE = re.compile(r"""(?P<attr>href|src)=(?P<quote>["'])(?P<target>[^"']+)(?P=quote)""")
HTML_HREF_RE = re.compile(r"""href=(?P<quote>["'])(?P<target>[^"']+)(?P=quote)""")


class MintlifyNormalizer:
    """Normalize a single Mintlify-flavored Markdown page."""

    def __init__(self) -> None:
        self.in_code_fence = False
        self.tabs_depth = 0
        self.wrapper_depth = 0
        self.step_stack: list[int] = []
        self.callout_stack: list[tuple[str, str | None]] = []
        self.update_stack: list[tuple[str | None, str | None]] = []
        self.card_meta: dict[str, str | None] | None = None
        self.card_body: list[str] = []

    def normalize(self, text: str, source_url: str) -> str:
        """Convert docs Markdown into Quarto-safe Markdown."""

        self._reset_state()
        text = DOCUMENTATION_INDEX_RE.sub("", text.lstrip("\ufeff"), count=1)
        lines = text.splitlines()
        out: list[str] = []
        i = 0

        while i < len(lines):
            raw_line = lines[i]
            dedented = self._dedent_component_content(raw_line)
            stripped = dedented.strip()

            if FENCE_RE.match(stripped):
                if self.in_code_fence:
                    out.append(dedented.rstrip())
                else:
                    out.extend(self._normalize_fence_opening(dedented.rstrip()))
                self.in_code_fence = not self.in_code_fence
                i += 1
                continue

            if self.in_code_fence:
                out.append(dedented.rstrip())
                i += 1
                continue

            if stripped == "<AgentInstructions>":
                i = self._skip_until(lines, i + 1, "</AgentInstructions>")
                continue

            if stripped.startswith("import "):
                i += 1
                continue

            if stripped.startswith("export const "):
                i = self._skip_component_definition(lines, i)
                continue

            if self.card_meta is not None:
                if stripped == "</Card>":
                    out.append(self._render_card(source_url))
                    out.append("")
                    self.card_meta = None
                    self.card_body = []
                else:
                    body_line = self._dedent_component_content(raw_line).strip()
                    if body_line:
                        self.card_body.append(self._absolutize_inline_urls(body_line, source_url))
                i += 1
                continue

            match = SINGLE_LINE_CALLOUT_RE.match(stripped)
            if match:
                attrs = match.group("attrs") or ""
                title = _extract_html_attribute(attrs, "title")
                content = self._absolutize_inline_urls(match.group("content").strip(), source_url)
                out.extend(self._callout_block(match.group("tag"), [content], title=title))
                i += 1
                continue

            callout_open = CALLOUT_OPEN_RE.match(stripped)
            if callout_open:
                tag = callout_open.group("tag")
                title = _extract_html_attribute(callout_open.group("attrs") or "", "title")
                out.extend(self._callout_open_lines(tag, title))
                self.callout_stack.append((tag, title))
                self.wrapper_depth += 1
                i += 1
                continue

            callout_close = CALLOUT_CLOSE_RE.match(stripped)
            if self.callout_stack and callout_close and callout_close.group("tag") == self.callout_stack[-1][0]:
                out.append(":::")
                out.append("")
                self.callout_stack.pop()
                self.wrapper_depth = max(0, self.wrapper_depth - 1)
                i += 1
                continue

            update_open = UPDATE_OPEN_RE.match(stripped)
            if update_open:
                label = _extract_html_attribute(update_open.group("attrs"), "label")
                description = _extract_html_attribute(update_open.group("attrs"), "description")
                if label:
                    out.append(f"### {label}")
                    out.append("")
                if description:
                    out.append(f"*{description}*")
                    out.append("")
                self.update_stack.append((label, description))
                self.wrapper_depth += 1
                i += 1
                continue

            if self.update_stack and UPDATE_CLOSE_RE.match(stripped):
                self.update_stack.pop()
                self.wrapper_depth = max(0, self.wrapper_depth - 1)
                i += 1
                continue

            if stripped == "<Steps>":
                self.step_stack.append(0)
                self.wrapper_depth += 1
                i += 1
                continue

            if stripped == "</Steps>":
                if self.step_stack:
                    self.step_stack.pop()
                self.wrapper_depth = max(0, self.wrapper_depth - 1)
                i += 1
                continue

            step_match = STEP_RE.match(stripped)
            if step_match:
                step_number = 1
                if self.step_stack:
                    self.step_stack[-1] += 1
                    step_number = self.step_stack[-1]
                title = step_match.group("title")
                if title:
                    out.append(f"### Step {step_number}: {title}")
                else:
                    out.append(f"### Step {step_number}")
                out.append("")
                self.wrapper_depth += 1
                i += 1
                continue

            if stripped == "</Step>":
                self.wrapper_depth = max(0, self.wrapper_depth - 1)
                i += 1
                continue

            if stripped == "<Tabs>":
                self.tabs_depth += 1
                self.wrapper_depth += 1
                i += 1
                continue

            if stripped == "</Tabs>":
                self.tabs_depth = max(0, self.tabs_depth - 1)
                self.wrapper_depth = max(0, self.wrapper_depth - 1)
                i += 1
                continue

            tab_match = TAB_RE.match(stripped)
            if tab_match:
                out.append(self._heading_for_tab(tab_match.group("title")))
                out.append("")
                self.wrapper_depth += 1
                i += 1
                continue

            if stripped == "</Tab>":
                self.wrapper_depth = max(0, self.wrapper_depth - 1)
                i += 1
                continue

            if stripped == "<AccordionGroup>":
                self.wrapper_depth += 1
                i += 1
                continue

            if stripped == "</AccordionGroup>":
                self.wrapper_depth = max(0, self.wrapper_depth - 1)
                i += 1
                continue

            accordion_match = ACCORDION_RE.match(stripped)
            if accordion_match:
                out.append(f"### {accordion_match.group('title')}")
                out.append("")
                self.wrapper_depth += 1
                i += 1
                continue

            if stripped == "</Accordion>":
                self.wrapper_depth = max(0, self.wrapper_depth - 1)
                i += 1
                continue

            if stripped.startswith("<CardGroup"):
                self.wrapper_depth += 1
                i += 1
                continue

            if stripped == "</CardGroup>":
                self.wrapper_depth = max(0, self.wrapper_depth - 1)
                i += 1
                continue

            card_match = CARD_RE.match(stripped)
            if card_match:
                self.card_meta = {
                    "title": card_match.group("title"),
                    "href": card_match.group("href"),
                }
                self.card_body = []
                i += 1
                continue

            if stripped.startswith("<Experiment "):
                i += 1
                continue

            wrapper_match = WRAPPER_START_RE.match(stripped)
            if wrapper_match:
                self.wrapper_depth += 1
                i += 1
                continue

            if WRAPPER_END_RE.match(stripped):
                self.wrapper_depth = max(0, self.wrapper_depth - 1)
                i += 1
                continue

            component_match = SELF_CLOSING_COMPONENT_RE.match(stripped)
            if component_match:
                name = component_match.group("name")
                if name != "Experiment":
                    out.extend(self._note_block(f"Interactive component omitted in ebook export: {name}."))
                i += 1
                continue

            self_closing_html_match = SELF_CLOSING_HTML_TAG_RE.match(stripped)
            if self_closing_html_match:
                i += 1
                continue

            html_block_match = SINGLE_LINE_HTML_BLOCK_RE.match(stripped)
            if html_block_match:
                rendered = self._render_single_line_html_block(
                    tag=html_block_match.group("tag").lower(),
                    attrs=html_block_match.group("attrs"),
                    content=html_block_match.group("content"),
                    source_url=source_url,
                )
                if rendered:
                    out.append(rendered)
                    out.append("")
                i += 1
                continue

            image_match = HTML_IMG_RE.match(stripped)
            if image_match:
                src = _extract_html_attribute(image_match.group("attrs"), "src")
                alt = _extract_html_attribute(image_match.group("attrs"), "alt") or ""
                if src:
                    out.append(f"![{alt}]({absolutize_reference_url(src, source_url)})")
                    out.append("")
                i += 1
                continue

            media_match = VIDEO_SELF_CLOSING_RE.match(stripped)
            if media_match:
                out.extend(self._media_note(media_match.group("tag"), media_match.group("attrs"), source_url))
                i += 1
                continue

            media_match = VIDEO_START_RE.match(stripped)
            if media_match:
                out.extend(self._media_note(media_match.group("tag"), media_match.group("attrs"), source_url))
                i += 1
                while i < len(lines):
                    current = lines[i].strip()
                    if VIDEO_END_RE.match(current):
                        i += 1
                        break
                    i += 1
                continue

            if SOURCE_TAG_RE.match(stripped):
                i += 1
                continue

            dedented = re.sub(r"^```([A-Za-z0-9_+-]+)\s+theme=\{null\}\s*$", r"```\1", dedented)
            out.append(self._absolutize_inline_urls(dedented.rstrip(), source_url))
            i += 1

        return self._clean_output("\n".join(out).rstrip() + "\n")

    def _reset_state(self) -> None:
        self.in_code_fence = False
        self.tabs_depth = 0
        self.wrapper_depth = 0
        self.step_stack = []
        self.callout_stack = []
        self.update_stack = []
        self.card_meta = None
        self.card_body = []

    def _skip_until(self, lines: list[str], start: int, marker: str) -> int:
        for index in range(start, len(lines)):
            if lines[index].strip() == marker:
                return index + 1
        return len(lines)

    def _skip_component_definition(self, lines: list[str], start: int) -> int:
        balance = lines[start].count("{") - lines[start].count("}")
        index = start + 1
        while index < len(lines):
            line = lines[index]
            balance += line.count("{") - line.count("}")
            if balance <= 0 and line.strip().endswith("};"):
                return index + 1
            index += 1
        return len(lines)

    def _dedent_component_content(self, line: str) -> str:
        remove = min(len(line) - len(line.lstrip(" ")), self.wrapper_depth * 2)
        return line[remove:]

    def _normalize_fence_opening(self, line: str) -> list[str]:
        stripped = line.strip()
        if stripped.startswith("~~~"):
            return [stripped]
        if not stripped.startswith("```"):
            return [line]

        info = stripped[3:].strip()
        if not info:
            return ["```"]

        tokens = info.split()
        language = tokens[0] if re.match(r"^[A-Za-z0-9_+-]+$", tokens[0]) else ""
        return [f"```{language}".rstrip()]

    def _heading_for_tab(self, title: str) -> str:
        level = min(6, 2 + max(self.tabs_depth, 1))
        return f'{"#" * level} {title}'

    def _callout_open_lines(self, tag: str, title: str | None = None) -> list[str]:
        lines = [f"::: {{.{CALL_OUT_CLASS[tag]}}}"]
        if title:
            lines.append(f"**{title}**")
            lines.append("")
        return lines

    def _callout_block(self, tag: str, content: list[str], title: str | None = None) -> list[str]:
        return [*self._callout_open_lines(tag, title), *content, ":::", ""]

    def _note_block(self, message: str) -> list[str]:
        return self._callout_block("Note", [message])

    def _media_note(self, tag: str, attrs: str, source_url: str) -> list[str]:
        src = _extract_html_attribute(attrs, "src")
        if src:
            resolved = absolutize_reference_url(src, source_url)
            label = "Watch online" if tag.lower() == "video" else "Listen online"
            message = (
                f"{tag.title()} omitted for Kindle compatibility. "
                f"[{label}]({resolved})"
            )
        else:
            message = f"{tag.title()} omitted for Kindle compatibility."
        return self._note_block(message)

    def _render_card(self, source_url: str) -> str:
        assert self.card_meta is not None
        title = self.card_meta["title"] or "Untitled"
        href = self.card_meta["href"]
        body = " ".join(self.card_body).strip()
        if href and body:
            return f"- [{title}]({absolutize_reference_url(href, source_url)}): {body}"
        if href:
            return f"- [{title}]({absolutize_reference_url(href, source_url)})"
        if body:
            return f"- **{title}**: {body}"
        return f"- **{title}**"

    def _absolutize_inline_urls(self, text: str, source_url: str) -> str:
        def replace_markdown(match: re.Match[str]) -> str:
            target = match.group("target")
            if target.startswith(("#", "mailto:", "tel:", "data:", "javascript:")):
                return match.group(0)
            absolute = absolutize_reference_url(target, source_url)
            return (
                f"{match.group('bang')}[{match.group('label')}]"
                f"({absolute}{match.group('trailing')})"
            )

        text = MARKDOWN_LINK_RE.sub(replace_markdown, text)

        def replace_html_attr(match: re.Match[str]) -> str:
            target = match.group("target")
            if target.startswith(("#", "mailto:", "tel:", "data:", "javascript:")):
                return match.group(0)
            absolute = absolutize_reference_url(target, source_url)
            return f"{match.group('attr')}={match.group('quote')}{absolute}{match.group('quote')}"

        return HTML_ATTR_RE.sub(replace_html_attr, text)

    def _clean_output(self, text: str) -> str:
        return re.sub(r"\n{3,}", "\n\n", text)

    def _render_single_line_html_block(
        self,
        tag: str,
        attrs: str,
        content: str,
        source_url: str,
    ) -> str | None:
        rendered_content = self._render_inline_html_content(content, source_url)
        classes = (
            _extract_html_attribute(attrs, "className")
            or _extract_html_attribute(attrs, "class")
            or ""
        )

        if tag == "a":
            href = _extract_html_attribute(attrs, "href")
            if href and rendered_content:
                return f"[{rendered_content}]({absolutize_reference_url(href, source_url)})"
            return rendered_content or None

        if "digest-feature-title" in classes or "digest-wins-title" in classes:
            return f"### {rendered_content}" if rendered_content else None
        if "digest-feature-pill" in classes:
            return f"*{rendered_content}*" if rendered_content else None
        if tag == "div":
            return f"- {rendered_content}" if rendered_content else None
        return rendered_content or None

    def _render_inline_html_content(self, content: str, source_url: str) -> str:
        def replace_anchor(match: re.Match[str]) -> str:
            href = _extract_html_attribute(match.group("attrs"), "href")
            label = self._render_inline_html_content(match.group("content"), source_url)
            if href and label:
                return f"[{label}]({absolutize_reference_url(href, source_url)})"
            return label

        content = re.sub(
            r"<a\b(?P<attrs>[^>]*)>(?P<content>.*?)</a>",
            replace_anchor,
            content,
            flags=re.IGNORECASE | re.DOTALL,
        )
        content = re.sub(r"<code\b[^>]*>(.*?)</code>", r"`\1`", content, flags=re.IGNORECASE | re.DOTALL)
        content = re.sub(r"<strong\b[^>]*>(.*?)</strong>", r"**\1**", content, flags=re.IGNORECASE | re.DOTALL)
        content = re.sub(r"<em\b[^>]*>(.*?)</em>", r"*\1*", content, flags=re.IGNORECASE | re.DOTALL)
        content = re.sub(r"<br\s*/?>", " ", content, flags=re.IGNORECASE)
        content = re.sub(r"<[^>]+>", "", content)
        content = html.unescape(content)
        content = re.sub(r"\s{2,}", " ", content)
        return content.strip()


def rewrite_doc_links(
    text: str,
    source_url: str,
    current_doc_url: str,
    current_chapter_filename: str,
    current_page_anchor: str,
    chapter_map: dict[str, tuple[str, str]],
) -> str:
    """Rewrite Claude docs links to internal chapter links when available."""

    def replace_markdown(match: re.Match[str]) -> str:
        if match.group("bang"):
            return match.group(0)
        target = match.group("target")
        if target.startswith("#"):
            return match.group(0)
        rewritten = _rewrite_target(
            target=target,
            source_url=source_url,
            current_doc_url=current_doc_url,
            current_chapter_filename=current_chapter_filename,
            current_page_anchor=current_page_anchor,
            chapter_map=chapter_map,
        )
        return f"[{match.group('label')}]({rewritten}{match.group('trailing')})"

    text = MARKDOWN_LINK_RE.sub(replace_markdown, text)

    def replace_href(match: re.Match[str]) -> str:
        target = match.group("target")
        if target.startswith("#"):
            return match.group(0)
        rewritten = _rewrite_target(
            target=target,
            source_url=source_url,
            current_doc_url=current_doc_url,
            current_chapter_filename=current_chapter_filename,
            current_page_anchor=current_page_anchor,
            chapter_map=chapter_map,
        )
        return f'href={match.group("quote")}{rewritten}{match.group("quote")}'

    return HTML_HREF_RE.sub(replace_href, text)


def _rewrite_target(
    target: str,
    source_url: str,
    current_doc_url: str,
    current_chapter_filename: str,
    current_page_anchor: str,
    chapter_map: dict[str, tuple[str, str]],
) -> str:
    doc_target = split_doc_target(target, source_url)
    if doc_target is not None:
        canonical_url, fragment = doc_target
        if canonical_url == current_doc_url:
            if fragment:
                return f"#{fragment}"
            return f"#{current_page_anchor}"

        rewritten = chapter_map.get(canonical_url)
        if rewritten is None:
            return canonical_url

        chapter_filename, page_anchor = rewritten
        if chapter_filename == current_chapter_filename:
            return f"#{page_anchor}"
        return f"{chapter_filename}#{page_anchor}"
    return absolutize_reference_url(target, source_url)


def _extract_html_attribute(attrs: str, attribute: str) -> str | None:
    match = re.search(rf'{attribute}="([^"]*)"', attrs)
    if match:
        return match.group(1)
    match = re.search(rf"{attribute}='([^']*)'", attrs)
    if match:
        return match.group(1)
    return None
