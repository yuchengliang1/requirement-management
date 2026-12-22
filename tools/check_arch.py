"""Static import checks for the proposed src/<package> Python layout."""
import ast
import json
from pathlib import Path
import tokenize

ROOT = Path(__file__).resolve().parents[1]
RULES = json.loads((ROOT / "architecture/rules.json").read_text(encoding="utf8"))


def check(src):
    errors = []
    files = sorted(src.rglob("*.py"))
    for path in files:
        rel = path.relative_to(src)
        owner = rel.parts[0]
        if owner not in RULES:
            errors.append(f"{rel}: unregistered source package")
            continue
        with tokenize.open(path) as stream:
            tree = ast.parse(stream.read(), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    if node.level >= len(rel.parts):
                        errors.append(f"{rel}:{node.lineno}: relative import escapes {owner}")
                    continue
                names = [node.module]
            else:
                continue
            for name in names:
                target = name.split('.')[0]
                if target == 'src' or (target in RULES and target != owner and target not in RULES[owner]):
                    errors.append(f"{rel}:{node.lineno}: forbidden {owner} -> {name}")
                if target == 'sqlite3' and owner != 'infrastructure':
                    errors.append(f"{rel}:{node.lineno}: sqlite3 belongs in infrastructure")
    return len(files), errors


if __name__ == "__main__":
    count, errors = check(ROOT / "src")
    print(f"Python source files: {count}; violations: {len(errors)}")
    if not count:
        print("No application sources to check yet.")
    for error in errors:
        print(error)
    raise SystemExit(int(bool(errors)))
