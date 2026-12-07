"""Supply the validated, normalized version to the existing build backend."""

from pathlib import Path
from runpy import run_path

from setuptools import setup

root = Path(__file__).resolve().parent
setup(version=run_path(str(root / "evospec" / "version.py"))["source_version"](root))
