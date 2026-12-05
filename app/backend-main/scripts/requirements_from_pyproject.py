"""Печатает список зависимостей из pyproject.toml (dev - при INSTALL_DEV=true)."""

import os
import tomllib

with open("pyproject.toml", "rb") as fh:
    project = tomllib.load(fh)["project"]

deps = list(project["dependencies"])
if os.environ.get("INSTALL_DEV", "false").lower() == "true":
    deps += project["optional-dependencies"]["dev"]
print("\n".join(deps))
