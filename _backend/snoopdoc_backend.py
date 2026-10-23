"""PEP 517 backend: conan-py-build plus exporting the local recipes before building.

cmark-gfm is not in ConanCenter, so its recipe ships in recipes/ (local-recipes-index
layout). conan-py-build only resolves requirements from the remotes and cache of the
Conan home, so this exports every recipe version to the cache first. The
``--build=missing`` that conan-py-build already passes then builds them from source.
"""

from pathlib import Path

import yaml
from conan.api.conan_api import ConanAPI
from conan.cli.cli import Cli
from conan_py_build import build as _backend
from conan_py_build.build import (  # hooks that need no extra step
    build_sdist,
    get_requires_for_build_sdist,
    get_requires_for_build_wheel,
    prepare_metadata_for_build_wheel,
)

# PEP 517 runs the hooks from the project root
RECIPES = Path("recipes")


def _export_recipes():
    api = ConanAPI()
    # command.run() needs the CLI commands registered, as conan_py_build.build does
    Cli(api).add_commands()
    for config in sorted(RECIPES.glob("*/config.yml")):
        name = config.parent.name
        for version, info in yaml.safe_load(config.read_text())["versions"].items():
            api.command.run(["export", str(config.parent / info["folder"]), "--name", name, "--version", version])


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    _export_recipes()
    return _backend.build_wheel(wheel_directory, config_settings, metadata_directory)


def build_editable(wheel_directory, config_settings=None, metadata_directory=None):
    _export_recipes()
    return _backend.build_editable(wheel_directory, config_settings, metadata_directory)
