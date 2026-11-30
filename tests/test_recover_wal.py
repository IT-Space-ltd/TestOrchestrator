"""recover() must not leave stale SQLite WAL/SHM files paired with a
restored database — rehearsal finding 2026-11-30: a restored pre-upgrade
db cross-paired with a post-upgrade WAL produced phantom migration stamps
(alembic_version reading newer than the backup's actual schema).

The real hazard shape: the extraction target ALREADY contains the same
relative database path with foreign -wal/-shm siblings (e.g. an operator
recovering into the live instance directory, or reusing a target dir).
tar extraction overwrites the .db but never deletes the siblings — the
restored db replays foreign wal pages on first open.
"""
import sqlite3
import tarfile

import pytest

from testorchestrator.updater import recover


def _mkdb(path, marker_table):
    db = sqlite3.connect(str(path))
    db.execute(f"CREATE TABLE {marker_table} (id INTEGER)")
    db.commit()
    db.close()


def _mktar(tmp_path, name, members):
    tar_path = tmp_path / name
    with tarfile.open(tar_path, "w:gz") as tf:
        for arcname, src in members.items():
            tf.add(src, arcname=arcname)
    return tar_path


@pytest.mark.xfail(strict=True, reason="known defect reported to owner "
                 "2026-11-30 — recover leaves foreign wal/shm beside a "
                 "restored db; fix pending owner acknowledgement")
def test_recover_removes_foreign_wal_shadowing_restored_db(tmp_path):
    # archive: quiesced backup — db only, no wal/shm members
    src = tmp_path / "src"
    src.mkdir()
    _mkdb(src / "testorchestrator.db", "backup_era_table")
    tar_path = _mktar(tmp_path, "b1.tar.gz", {
        "testorchestrator/testorchestrator.db":
            src / "testorchestrator.db",
    })
    # target already populated at the SAME relative layout — the live-
    # dir recovery shape: foreign wal/shm sit beside where the restored
    # db will land
    target = tmp_path / "target"
    (target / "testorchestrator").mkdir(parents=True)
    (target / "testorchestrator" /
     "testorchestrator.db-wal").write_bytes(b"FOREIGN-WAL")
    (target / "testorchestrator" /
     "testorchestrator.db-shm").write_bytes(b"FOREIGN-SHM")

    recover(tar_path, target)

    wal = target / "testorchestrator" / "testorchestrator.db-wal"
    shm = target / "testorchestrator" / "testorchestrator.db-shm"
    assert not wal.exists(),         "foreign WAL survived recover beside the restored db — "         "phantom-replay hazard (2026-11-30 rehearsal incident shape)"
    assert not shm.exists(),         "foreign SHM survived recover beside the restored db"
