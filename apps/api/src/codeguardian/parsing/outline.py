"""Short file outlines (imports + symbols) given to agents as context (doc 01 C6)."""

from __future__ import annotations

import ast

from codeguardian.parsing import treesitter


def python_outline(text: str) -> str:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return "(file does not parse)"
    imports: list[str] = []
    symbols: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            imports.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            imports.append(f"{node.module or ''}:{','.join(a.name for a in node.names)}")
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            kw = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
            symbols.append(f"{kw} {node.name}() L{node.lineno}")
        elif isinstance(node, ast.ClassDef):
            methods = [
                n.name for n in node.body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)
            ]
            symbols.append(f"class {node.name} L{node.lineno} methods={methods[:15]}")
    return f"imports: {imports[:30]}\nsymbols:\n  " + "\n  ".join(symbols[:60])


def js_outline(path: str, language: str, text: str) -> str:
    tree = treesitter.parse(path, language, text)
    if tree is None:
        return "(outline unavailable)"
    imports, symbols = [], []
    for node in tree.root_node.children:
        line = node.start_point[0] + 1
        snippet = text.encode()[node.start_byte : node.end_byte].decode(errors="replace")
        first = snippet.split("\n", 1)[0][:100]
        if node.type == "import_statement":
            imports.append(first)
        elif node.type in (
            "function_declaration",
            "class_declaration",
            "lexical_declaration",
            "export_statement",
            "interface_declaration",
            "type_alias_declaration",
        ):
            symbols.append(f"L{line}: {first}")
    return f"imports: {imports[:30]}\nsymbols:\n  " + "\n  ".join(symbols[:60])


def outline(path: str, language: str, text: str) -> str:
    if language == "python":
        return python_outline(text)
    return js_outline(path, language, text)
