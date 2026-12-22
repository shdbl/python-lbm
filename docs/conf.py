"""Sphinx configuration for python_lbm user documentation.

Build from the repository root after installing the documentation requirements:
    python -m sphinx -b html docs build/python_lbm-docs

The documentation source is Markdown (MyST); the build output is intentionally
kept in the ignored build directory.
"""

import os
import sys
from pathlib import Path

_DOCS_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _DOCS_DIR.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

project = "python-lbm"
copyright = "2026, python_lbm contributors"
author = "python-lbm contributors"
version = "0.1.1"
release = "0.1.1"
language = "zh_CN"

# Compatibility workaround for the installed toolchain:
# myst-nb 1.4.0 calls myst_parser's setup_sphinx() itself, so listing both
# "myst_parser" and "myst_nb" in extensions triggers the myst_parser 4.0.1 /
# Sphinx 8.1.3 double-setup error (the footnotes transform was already removed).
# Keep both extensions enabled, but make the second setup idempotent and still
# register the Markdown parser when the myst_parser extension asks for it.
try:
    from myst_parser.sphinx_ext import main as _myst_main

    _myst_original_setup = _myst_main.setup_sphinx

    def _myst_setup_once(app, load_parser=False):
        if getattr(app, "_python_lbm_myst_setup_done", False):
            if load_parser:
                from myst_parser.parsers.sphinx_ import MystParser

                app.add_source_suffix(".md", "markdown")
                app.add_source_parser(MystParser)
            return
        _myst_original_setup(app, load_parser=load_parser)
        app._python_lbm_myst_setup_done = True

    _myst_main.setup_sphinx = _myst_setup_once
except Exception:  # pragma: no cover - keep Sphinx usable with other versions
    pass

extensions = [
    "myst_parser",
    "myst_nb",
    "sphinx.ext.autodoc",
    "sphinx.ext.autosummary",
    "numpydoc",
    "sphinx_design",
    "sphinx_copybutton",
    "sphinx_codeautolink",
    "sphinx_autodoc_typehints",
]

root_doc = "index"
source_suffix = {".md": "markdown", ".rst": "restructuredtext"}

# MyST Markdown features used by the user guide.
myst_enable_extensions = [
    "colon_fence",
    "dollarmath",
    "tasklist",
    "substitution",
]
myst_heading_anchors = 3
myst_fence_as_directive = ["mermaid"]

# myst-nb is enabled for future notebook pages; this documentation currently
# ships only Markdown and must not execute anything during a docs build.
nb_execution_mode = "off"

# Code snippets often build on the objects introduced earlier in a tutorial.
# This preface is parsed only by the documentation extension.
codeautolink_global_preface = """
from python_lbm import LBM, Result, BasicState
model = LBM()
result = Result({})
basic = BasicState({})
"""
codeautolink_inventory_map = {
    "python_lbm._basic.read_api.read_basic": "python_lbm.basic_io.read_basic",
    "python_lbm._basic.read_api.inspect_basic": "python_lbm.basic_io.inspect_basic",
    "python_lbm._basic.read_api.validate_basic": "python_lbm.basic_io.validate_basic",
    "python_lbm._basic.writer.convert_basic": "python_lbm.basic_io.convert_basic",
    "python_lbm._basic.writer.write_basic_gtool": "python_lbm.basic_io.write_basic_gtool",
    "python_lbm._basic.writer.write_basic_netcdf": "python_lbm.basic_io.write_basic_netcdf",
    "python_lbm._basic.common.BasicState": "python_lbm.basic_io.BasicState",
    "python_lbm._basic.common.BasicState.to_xarray": "python_lbm.basic_io.BasicState.to_xarray",
    "python_lbm._basic.common.BasicState.to_dataset": "python_lbm.basic_io.BasicState.to_dataset",
}

autosummary_generate = True
numpydoc_show_class_members = False
autodoc_typehints = "description"
nitpicky = False
exclude_patterns = [
    "_build",
    "Thumbs.db",
    ".DS_Store",
    "README.md",
    "contributing/writing-style.md",
]
templates_path = ["_templates"]

html_theme = "pydata_sphinx_theme"
html_title = "python-lbm 0.1.1 文档"
html_short_title = "python-lbm"
html_static_path = ["_static"]
html_css_files = ["css/docs.css"]
html_show_sourcelink = False
html_search_language = "zh"
html_sidebars = {"**": ["sidebar-nav-python_lbm.html"]}
html_theme_options = {
    "show_nav_level": 2,
    "navigation_depth": 3,
    "collapse_navigation": False,
    "header_links_before_dropdown": 6,
    "navbar_center": [],
    "navbar_end": ["theme-switcher", "navbar-icon-links"],
    "icon_links": [
        {
            "name": "GitHub",
            "url": "https://github.com/shdbl/python-lbm",
            "icon": "fa-brands fa-github",
        },
        {
            "name": "PyPI",
            "url": "https://pypi.org/project/python-lbm/",
            "icon": "fa-solid fa-box",
        },
    ],
}

# Keep original Fortran distribution materials out of source control.
def _local_examples(app, docname, source):
    if docname != "tutorials/original-workflow-source":
        return
    import re
    def include_if_present(match):
        if (os.environ.get("PYTHON_LBM_INCLUDE_LOCAL_ORIGINALS") == "1"
                and (_DOCS_DIR / "tutorials" / match.group(1)).is_file()):
            return match.group(0)
        return "本地未附原版样例。请查阅原版发行目录中的 `" + Path(match.group(1)).stem + "`。"
    source[0] = re.sub(r"```\{literalinclude\} (source-files/[^\n]+)\n[^`]*```",
                       include_if_present, source[0])


def _code_link_return_types(app):
    """Supply return-type metadata for the doc link resolver during the build."""
    from python_lbm import BasicState, LBM, Result, read_basic

    for function, result_type in (
        (LBM.from_config.__func__, LBM),
        (LBM.run, Result),
        (Result.open.__func__, Result),
        (read_basic, BasicState),
    ):
        function.__annotations__.setdefault("return", result_type)


def _normalize_code_links(app, exception):
    """codeautolink 0.19 uses Windows paths in local HTML href values."""
    if exception is not None or app.builder.format != "html":
        return
    import re

    pattern = re.compile(r'<a\b[^>]*class="sphinx-codeautolink-a"[^>]*>')
    for page in Path(app.outdir).rglob("*.html"):
        html = page.read_text(encoding="utf8")
        fixed = pattern.sub(
            lambda match: re.sub(
                r'href="([^"]+)"',
                lambda href: 'href="' + href[1].replace(chr(92), "/") + '"',
                match[0],
            ),
            html,
        )
        if fixed != html:
            page.write_text(fixed, encoding="utf8")


def setup(app):
    app.connect("builder-inited", _code_link_return_types, priority=100)
    app.connect("source-read", _local_examples)
    app.connect("build-finished", _normalize_code_links, priority=900)
