"""Convert agent Markdown into Telegram-safe HTML and split long replies."""

import html
import re

LIMIT = 3800  # Telegram caps a message at 4096 chars; leave room for tags

_FENCE = re.compile(r"^\s*```")


def split_markdown(text: str, limit: int = LIMIT) -> list[str]:
    """Split on line boundaries, closing and reopening code fences across chunks."""
    chunks, cur, fence = [], [], None

    def flush():
        if cur:
            body = "\n".join(cur)
            if fence is not None:
                body += "\n```"
            chunks.append(body)

    size = 0
    for line in text.split("\n"):
        while len(line) > limit:  # a single huge line: hard split
            head, line = line[:limit], line[limit:]
            flush()
            cur, size = ([fence] if fence else []) + [head], limit
        if size + len(line) + 1 > limit and cur:
            flush()
            cur, size = ([fence] if fence else []), 0
        cur.append(line)
        size += len(line) + 1
        if _FENCE.match(line):
            fence = None if fence is not None else line.strip()
    flush()
    return [c for c in chunks if c.strip()] or [""]


def _inline(text: str) -> str:
    codes = []

    def stash(m):
        codes.append(f"<code>{html.escape(m.group(1), quote=False)}</code>")
        return f"\x00{len(codes) - 1}\x00"

    text = re.sub(r"`([^`\n]+)`", stash, text)
    text = html.escape(text, quote=False)
    text = re.sub(r"\[([^\]\n]+)\]\((https?://[^)\s]+)\)",
                  lambda m: f'<a href="{m.group(2).replace(chr(34), "&quot;")}">{m.group(1)}</a>', text)  # already escaped
    text = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"(?<!\w)__(?=\S)(.+?)(?<=\S)__(?!\w)", r"<b>\1</b>", text)
    text = re.sub(r"~~(?=\S)(.+?)(?<=\S)~~", r"<s>\1</s>", text)
    return re.sub(r"\x00(\d+)\x00", lambda m: codes[int(m.group(1))], text)


def to_html(md: str) -> str:
    out, lines, i = [], md.split("\n"), 0
    while i < len(lines):
        line = lines[i]
        if _FENCE.match(line):
            lang = line.strip()[3:].strip()
            body = []
            i += 1
            while i < len(lines) and not _FENCE.match(lines[i]):
                body.append(lines[i])
                i += 1
            i += 1  # closing fence
            code = html.escape("\n".join(body), quote=False)
            cls = f' class="language-{html.escape(lang)}"' if lang else ""
            out.append(f"<pre><code{cls}>{code}</code></pre>")
            continue
        if line.lstrip().startswith("|"):  # tables render badly on phones; keep them monospaced
            rows = []
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                if not re.fullmatch(r"\s*\|[\s:|-]+\|?\s*", lines[i]):
                    rows.append(lines[i].strip())
                i += 1
            out.append("<pre>" + html.escape("\n".join(rows), quote=False) + "</pre>")
            continue
        m = re.match(r"^\s{0,3}#{1,6}\s+(.*)$", line)
        if m:
            out.append(f"<b>{_inline(m.group(1))}</b>")
        else:
            m = re.match(r"^(\s*)[-*+]\s+(.*)$", line)
            out.append(f"{m.group(1)}• {_inline(m.group(2))}" if m else _inline(line))
        i += 1
    return "\n".join(out)
