"""Read tool and skill metadata without importing or executing those modules."""
from __future__ import annotations

import ast
from pathlib import Path


def _const_str(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _const_str(node.left)
        right = _const_str(node.right)
        if left is None or right is None:
            return None
        return left + right
    if isinstance(node, ast.JoinedStr):
        parts: list[str] = []
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                parts.append(value.value)
            else:
                return None
        return "".join(parts)
    return None


def _tool_from_dict(node: ast.Dict) -> dict | None:
    name = description = None
    for key, value in zip(node.keys, node.values):
        label = _const_str(key)
        if label == "name":
            name = _const_str(value)
        elif label == "description":
            description = _const_str(value)
    if not name or not description:
        return None
    summary = " ".join(description.split())
    return {"name": name, "description": summary}


def _assigned_dicts(tree: ast.AST, target: str) -> list[ast.Dict]:
    found: list[ast.Dict] = []

    class _Visit(ast.NodeVisitor):
        def visit_Assign(self, node: ast.Assign) -> None:
            if any(isinstance(item, ast.Name) and item.id == target for item in node.targets):
                self._take(node.value)
            self.generic_visit(node)

        def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
            if isinstance(node.target, ast.Name) and node.target.id == target and node.value is not None:
                self._take(node.value)
            self.generic_visit(node)

        def _take(self, value: ast.AST) -> None:
            if isinstance(value, ast.Dict):
                found.append(value)
            elif isinstance(value, (ast.List, ast.Tuple)):
                found.extend(item for item in value.elts if isinstance(item, ast.Dict))

    _Visit().visit(tree)
    return found


def _catalog_file(path: Path, target: str) -> list[dict]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (OSError, SyntaxError, UnicodeError):
        return []
    rows = []
    for node in _assigned_dicts(tree, target):
        item = _tool_from_dict(node)
        if item:
            item["file"] = path.name
            rows.append(item)
    return rows


def action_catalog(actions_dir: Path) -> list[dict]:
    rows: list[dict] = []
    for path in sorted(actions_dir.glob("*.py")):
        if path.name.startswith("_"):
            continue
        rows.extend(_catalog_file(path, "TOOL"))
    rows.sort(key=lambda row: row["name"])
    return rows


def inline_tool_catalog(main_path: Path) -> list[dict]:
    rows = _catalog_file(main_path, "TOOL_DECLARATIONS")
    rows.sort(key=lambda row: row["name"])
    return rows


def plugin_catalog(plugins_dir: Path) -> list[dict]:
    """Static plugin metadata. Enabling still goes through the reviewed hash gate."""
    from core.plugin_loader import _inspect_plugin_file

    rows = []
    if not plugins_dir.is_dir():
        return rows
    for path in sorted(plugins_dir.glob("*.py")):
        if path.name.startswith("_"):
            continue
        record = _inspect_plugin_file(path)
        rows.append({
            "name": record.name,
            "description": " ".join(str(record.description or "").split()),
            "file": record.file,
            "valid": bool(record.valid),
            "error": str(record.error or ""),
            "source_sha256": str(record.source_sha256 or ""),
        })
    return rows
