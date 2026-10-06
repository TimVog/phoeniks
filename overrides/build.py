"""mkdocs hook: the version and commit of the library the manual is built from."""

from phoeniks.utils.provenance import provenance


def on_config(config):
    config.extra["build"] = provenance()["summary"].removeprefix("phoeniks ")
    return config
