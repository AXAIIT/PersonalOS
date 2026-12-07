import re


MERMAID_MODE = re.compile(
    r"^(?:(?:flowchart(?:-elk)?|graph)\s+(?:TB|TD|BT|RL|LR)\b|"
    r"(?:sequenceDiagram|classDiagram(?:-v2)?|stateDiagram(?:-v2)?|erDiagram|journey|gantt|"
    r"pie|gitGraph|mindmap|timeline|quadrantChart|requirementDiagram|sankey-beta|"
    r"xychart(?:-beta)?|block(?:-beta)?|architecture-beta|kanban|packet-beta|radar-beta|treemap-beta)\b)"
)
MERMAID_CONFIG = re.compile(r"\A\s*---\s*\n.*?\n---\s*\n|%%\{.*?\}%%", re.DOTALL)


def mermaid_block(block):
    code = block.find("code", recursive=False)
    if "mermaid" in block.get("class", ()) or (code and "language-mermaid" in code.get("class", ())):
        return True
    if not code:
        return False
    source = MERMAID_CONFIG.sub("", code.get_text())
    first = next((line.strip() for line in source.splitlines() if line.strip() and not line.lstrip().startswith("%%")), "")
    return bool(MERMAID_MODE.match(first))
