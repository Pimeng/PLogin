#!/usr/bin/env python3
"""Compatibility entry point for the original 1.21.10 build command."""

from pathlib import Path
import runpy


if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).with_name("build-1.21.py")), run_name="__main__")
