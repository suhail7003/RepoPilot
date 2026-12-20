"""Parse one untrusted source file without importing or executing it."""
import ast
import json
import sys

try:
    import resource
except ImportError:
    resource = None
if resource:
    resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
    resource.setrlimit(resource.RLIMIT_AS, (256 * 1024 * 1024, 256 * 1024 * 1024))

def analyze(text):
    tree = ast.parse(text)
    definitions, imports = [], []
    class Visitor(ast.NodeVisitor):
        def __init__(self):
            self.parents = []
        def visit_Import(self, node):
            imports.extend(alias.name for alias in node.names)
        def visit_ImportFrom(self, node):
            imports.extend(alias.name for alias in node.names)
        def definition(self, node):
            name = ".".join(self.parents + [node.name])
            calls = sorted({n.func.id if isinstance(n.func, ast.Name) else n.func.attr for n in ast.walk(node) if isinstance(n, ast.Call) and isinstance(n.func, (ast.Name, ast.Attribute))})
            definitions.append({"name": name, "start": node.lineno, "end": node.end_lineno, "calls": calls})
            self.parents.append(node.name)
            self.generic_visit(node)
            self.parents.pop()
        visit_FunctionDef = definition
        visit_AsyncFunctionDef = definition
        visit_ClassDef = definition
    Visitor().visit(tree)
    return {"definitions": definitions, "imports": sorted(set(imports))}

if __name__ == "__main__":
    try:
        print(json.dumps(analyze(sys.stdin.buffer.read().decode("utf-8"))))
    except (SyntaxError, ValueError, RecursionError, MemoryError, UnicodeError):
        print(json.dumps({"error": "Unable to parse source"}))
