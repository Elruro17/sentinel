"""Isolate all API tests from the application database."""
import os
import tempfile
from pathlib import Path

_directory = tempfile.TemporaryDirectory(prefix="sentinel-tests-")
os.environ["DATABASE_URL"] = "sqlite:///" + str(Path(_directory.name) / "test.db")
