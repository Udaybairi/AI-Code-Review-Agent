"""Deterministic AST / Tree-sitter checks (source_type="ast"). Parsing never executes code."""

from __future__ import annotations

import ast
import re

from codeguardian.findings.schema import EvidenceItem, RawFinding
from codeguardian.parsing import treesitter
from codeguardian.security.injection import find_injection_text

SUPPRESSION = re.compile(
    r"(#\s*nosec\b|#\s*noqa\b|#\s*type:\s*ignore|eslint-disable|nosemgrep|@ts-ignore|@ts-nocheck)"
)


def _f(
    path: str,
    line: int,
    end: int,
    category: str,
    severity: str,
    title: str,
    rule: str,
    explanation: str,
    fix: str | None = None,
    quote: str | None = None,
) -> RawFinding:
    return RawFinding(
        path=path,
        start_line=line,
        end_line=max(end, line),
        category=category,
        severity=severity,
        title=title,
        source_type="ast",
        source_name="ast",
        rule_id=rule,
        explanation=explanation,
        recommended_fix=fix,
        evidence=[
            EvidenceItem("ast_fact", quote or explanation, line, max(end, line), "ast", "ast", rule)
        ],
    )


def python_checks(path: str, text: str) -> list[RawFinding]:
    out: list[RawFinding] = []
    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        line = e.lineno or 1
        return [
            _f(
                path,
                line,
                line,
                "syntax.parse_error",
                "high",
                "Python syntax error",
                "CG-PY-SYNTAX",
                f"File does not parse: {e.msg}",
            )
        ]
    mutable = (ast.List, ast.Dict, ast.Set)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            defaults = [*node.args.defaults, *[d for d in node.args.kw_defaults if d is not None]]
            for d in defaults:
                if isinstance(d, mutable) or (
                    isinstance(d, ast.Call)
                    and isinstance(d.func, ast.Name)
                    and d.func.id in ("list", "dict", "set")
                ):
                    out.append(
                        _f(
                            path,
                            d.lineno,
                            d.end_lineno or d.lineno,
                            "bug.logic",
                            "medium",
                            f"Mutable default argument in {node.name}()",
                            "CG-PY-MUTABLE-DEFAULT",
                            "Defaults are evaluated once; the same object is shared across calls.",
                            "Use None as the default and create the object inside the function.",
                        )
                    )
        elif isinstance(node, ast.ExceptHandler) and node.type is None:
            out.append(
                _f(
                    path,
                    node.lineno,
                    node.lineno,
                    "bug.exception",
                    "medium",
                    "Bare except clause",
                    "CG-PY-BARE-EXCEPT",
                    "`except:` also catches KeyboardInterrupt/SystemExit and hides real errors.",
                    "Catch specific exceptions, or at least `except Exception:`.",
                )
            )
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in ("eval", "exec")
        ):
            out.append(
                _f(
                    path,
                    node.lineno,
                    node.end_lineno or node.lineno,
                    "security.injection",
                    "high",
                    f"Use of {node.func.id}()",
                    f"CG-PY-{node.func.id.upper()}",
                    f"{node.func.id}() runs arbitrary code if its input is attacker-controlled.",
                    "Use ast.literal_eval, a parser, or an explicit dispatch table.",
                )
            )
    return out


_JS_CHECKS = [
    (
        re.compile(r"\beval\s*\("),
        "security.injection",
        "high",
        "Use of eval()",
        "CG-JS-EVAL",
        "eval() executes arbitrary code if its input is attacker-controlled.",
    ),
    (
        re.compile(r"\bnew\s+Function\s*\("),
        "security.injection",
        "high",
        "Use of new Function()",
        "CG-JS-NEW-FUNCTION",
        "new Function() compiles strings into code.",
    ),
    (
        re.compile(r"\.innerHTML\s*=(?!=)"),
        "security.xss",
        "medium",
        "Assignment to innerHTML",
        "CG-JS-INNERHTML",
        "Assigning untrusted strings to innerHTML enables XSS.",
    ),
    (
        re.compile(r"dangerouslySetInnerHTML"),
        "security.xss",
        "medium",
        "dangerouslySetInnerHTML used",
        "CG-JS-DANGEROUS-HTML",
        "Rendering raw HTML enables XSS unless the value is sanitized.",
    ),
]


def js_checks(path: str, language: str, text: str) -> list[RawFinding]:
    out: list[RawFinding] = []
    tree = treesitter.parse(path, language, text)
    if tree is not None:
        err_line = treesitter.first_error_line(tree)
        if err_line:
            out.append(
                _f(
                    path,
                    err_line,
                    err_line,
                    "syntax.parse_error",
                    "high",
                    "Syntax error",
                    "CG-JS-SYNTAX",
                    "Tree-sitter could not parse this region.",
                )
            )
    for lineno, line in enumerate(text.split("\n"), start=1):
        stripped = line.strip()
        if stripped.startswith(("//", "*", "/*")):
            continue
        for pat, cat, sev, title, rule, expl in _JS_CHECKS:
            if pat.search(line):
                out.append(_f(path, lineno, lineno, cat, sev, title, rule, expl, quote=stripped))
    return out


def common_checks(path: str, text: str) -> list[RawFinding]:
    out: list[RawFinding] = []
    for lineno, line in enumerate(text.split("\n"), start=1):
        m = SUPPRESSION.search(line)
        if m:
            out.append(
                _f(
                    path,
                    lineno,
                    lineno,
                    "informational.suppression",
                    "low",
                    f"Analyzer suppression comment ({m.group(1).strip()})",
                    "CG-SUPPRESSION",
                    "Suppression comments are reported, not silently honored.",
                )
            )
    for hit in find_injection_text(text):
        out.append(
            _f(
                path,
                hit.line,
                hit.line,
                "informational.prompt_injection",
                "low",
                "Possible prompt-injection text",
                "CG-PROMPT-INJECTION",
                "This text looks like an instruction to an AI reviewer. It is treated as data.",
                quote=hit.excerpt,
            )
        )
    return out


def run_ast_checks(path: str, language: str, text: str) -> list[RawFinding]:
    findings = common_checks(path, text)
    if language == "python":
        findings += python_checks(path, text)
    elif language in ("javascript", "typescript"):
        findings += js_checks(path, language, text)
    return findings
