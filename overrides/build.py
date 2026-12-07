"""mkdocs hook: the version and commit of the library the manual is built from, and the license
of the theme whose scripts and styles every page carries."""

import json
from importlib import metadata
from pathlib import Path

from phoeniks.gui import licenses
from phoeniks.utils.provenance import provenance


def on_config(config):
    config.extra["build"] = provenance()["summary"].removeprefix("phoeniks ")
    return config


def on_post_build(config):
    """The theme's name, version and license text beside the pages, where the GUI's about window
    reads them. A pip install has the manual and lacks mkdocs-material itself."""
    theme = metadata.distribution("mkdocs-material")
    entry = {"name": "Material for MkDocs", "version": theme.version,
             "license": licenses.license_name(theme), "texts": licenses.license_texts(theme)}
    (Path(config["site_dir"]) / licenses.THEME_FILE).write_text(
        json.dumps(entry, ensure_ascii=False), encoding="utf-8")
