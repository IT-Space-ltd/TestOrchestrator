"""Test helper: load the zero-dep client as a module despite its
script-style filename/layout."""
import importlib.util
from pathlib import Path


def load_client():
    path = Path(__file__).parent / "ingest-client" / "to_ingest.py"
    spec = importlib.util.spec_from_file_location("to_ingest", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod
