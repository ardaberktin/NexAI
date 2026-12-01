"""Keep prose around a Python result while leaving source display to the execution receipt."""

from markdown_it import MarkdownIt

_BLOCK_PARSER = MarkdownIt("commonmark", {"html": False}).disable("inline")


def without_fenced_code(text):
    if "```" not in text and "~~~" not in text:
        return text.strip()
    blocks = [token for token in _BLOCK_PARSER.parse(text) if token.map and token.type != "inline"]
    excluded = set()
    for index, token in enumerate(blocks):
        if token.type == "fence" or _code_only_heading(blocks, index):
            excluded.update(range(*token.map))
    if not excluded:
        return text.strip()
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    retained = []
    for index, line in enumerate(lines):
        if index in excluded:
            continue
        if index - 1 in excluded and not line.strip() and retained and not retained[-1].strip():
            continue
        retained.append(line)
    return "\n".join(retained).strip()


def _code_only_heading(blocks, index):
    heading = blocks[index]
    if heading.type != "heading_open" or index + 1 == len(blocks) or blocks[index + 1].type != "fence":
        return False
    # Preserve a heading if any prose or a subsection still belongs to it.
    for position in range(index + 2, len(blocks)):
        block = blocks[position]
        if block.type != "fence":
            return block.type == "heading_open" and block.level == heading.level and block.tag <= heading.tag
    return True
