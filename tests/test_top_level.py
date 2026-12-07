"""The top level imports each name on first use. These keep its two lists in step and the import
itself free of numpy, which is what lets the GUI open its window first."""

import ast
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import phoeniks

INIT = Path(phoeniks.__file__)


def test_every_listed_name_resolves():
    for name in phoeniks.__all__:
        assert getattr(phoeniks, name) is not None, name


def test_the_editor_list_names_the_same_modules_as_the_lazy_one():
    """The TYPE_CHECKING block is what editors and type checkers read. A name added to one list
    and not the other would be missing for either the editor or the program."""
    tree = ast.parse(INIT.read_text(encoding="utf-8"))
    block = next(node for node in tree.body if isinstance(node, ast.If)
                 and getattr(node.test, "id", None) == "TYPE_CHECKING")
    for_editors = {alias.name: "." * node.level + node.module
                   for node in block.body if isinstance(node, ast.ImportFrom)
                   for alias in node.names}
    assert for_editors == phoeniks._EXPORTS
    assert set(phoeniks.__all__) <= set(phoeniks._EXPORTS) | {"__version__"}


def test_importing_phoeniks_loads_no_numpy():
    """Neither the library's top level nor the GUI's start, which opens the window first."""
    script = ("import sys, phoeniks.gui.__main__, phoeniks.gui.run\n"
              "assert 'numpy' not in sys.modules, 'numpy came with the import'\n")
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def test_every_module_is_reachable_from_the_top_level():
    """phoeniks.io.text.read and the like after "import phoeniks" alone, as the manual writes
    them. Each in a fresh interpreter, where nothing else has imported the chain already."""
    package = INIT.parent
    chains = sorted(".".join(("phoeniks", *module.relative_to(package).with_suffix("").parts))
                    .removesuffix(".__init__") for module in package.rglob("*.py")
                    if "gui" not in module.relative_to(package).parts)
    chains = [chain for chain in chains if chain != "phoeniks"]
    script = ("import sys, phoeniks, types\n"
              "assert isinstance(eval(sys.argv[1]), types.ModuleType)\n")

    def reach(chain):
        done = subprocess.run([sys.executable, "-c", script, chain], capture_output=True, text=True)
        return chain, done.returncode, done.stderr[-300:]

    with ThreadPoolExecutor(8) as pool:
        broken = [(chain, err) for chain, code, err in pool.map(reach, chains) if code]
    assert len(chains) > 30
    assert not broken, broken


def test_the_version_loads_no_numpy():
    script = "import sys, phoeniks\nphoeniks.__version__\nassert 'numpy' not in sys.modules\n"
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def test_a_name_that_cannot_be_a_module_is_simply_missing():
    assert not hasattr(phoeniks, "nope.thing")
    assert not hasattr(phoeniks.io, "nope")


def test_an_unknown_name_is_an_attribute_error():
    try:
        phoeniks.no_such_thing  # noqa: B018
    except AttributeError as missing:
        assert "no_such_thing" in str(missing)
    else:
        raise AssertionError("an unknown name resolved")


def test_the_library_never_imports_the_gui():
    """The GUI is a consumer of the library inside its package, never a part the library uses."""
    package = INIT.parent
    for module in package.rglob("*.py"):
        if package / "gui" in module.parents:
            continue
        tree = ast.parse(module.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = ([alias.name for alias in node.names] if isinstance(node, ast.Import)
                     else [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
            assert not any(name.startswith("phoeniks.gui") or name.startswith("gui")
                           for name in names), module


def test_phoeniks_runs_without_matplotlib():
    """phoeniks draws nothing itself, so a fresh install has no matplotlib, and every module
    imports without it, the GUI's too."""
    package = INIT.parent
    names = sorted(".".join(("phoeniks", *module.relative_to(package).with_suffix("").parts))
                   .removesuffix(".__init__") for module in package.rglob("*.py")
                   if module.name != "__main__.py")
    script = ("import sys, importlib\n"
              "sys.modules['matplotlib'] = None\n"
              f"for name in {names!r}:\n"
              "    importlib.import_module(name)\n")
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-2000:]
