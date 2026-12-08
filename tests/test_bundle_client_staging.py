"""Regression: the distributed ingestion client must be staged into
every Linux bundle — /system/integrations/client 404'd on installed
artifacts because INCLUDE omitted it (defect caught in live acceptance)."""
import re
from pathlib import Path


def test_ingest_client_in_bundle_include():
    src = (Path(__file__).resolve().parent.parent
           / "scripts" / "build_bundle.py").read_text()
    assert ("tools/ingest-client" in src), \
        "build_bundle INCLUDE must stage tools/ingest-client"


def test_client_path_fallback_matches_staged_layout():
    """client_path() resolves base/tools/ingest-client/to_ingest.py in
    source/venv layouts — the staged position must match."""
    src = (Path(__file__).resolve().parent.parent
           / "testorchestrator" / "ci_routes.py").read_text()
    assert 'base / "tools" / "ingest-client" / "to_ingest.py"' in src


def test_installer_payload_items_include_tools():
    """PAYLOAD_ITEMS must copy tools/ — the staged ingest client never
    reached installed payloads without it (live-acceptance defect)."""
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent
           / "scripts" / "install.py").read_text()
    assert '"tools"' in src
