"""Reset a user's password on an installed instance using the PRODUCT's
own hasher — never werkzeug directly (argon2 InvalidHashError incident,
ledger 2026-11-30). Usage on the install host:
  sudo PYTHONPATH=/opt/arktos-cryosphere /opt/arktos-cryosphere/venv/bin/python \
      scripts/reset_password.py USERNAME NEWPASSWORD [DBPATH]
"""
import sqlite3
import sys

sys.path.insert(0, "/opt/arktos-cryosphere")


def main():
    user, pw = sys.argv[1], sys.argv[2]
    dbpath = sys.argv[3] if len(sys.argv) > 3 else \
        "/var/lib/arktos-cryosphere/testorchestrator.db"
    from testorchestrator.models import _ph
    conn = sqlite3.connect(dbpath)
    cur = conn.execute("update users set password_hash=?, "
                       "must_change_password=0 where username=?",
                       (_ph.hash(pw), user))
    conn.commit()
    if cur.rowcount != 1:
        raise SystemExit(f"user {user!r} not found (rowcount={cur.rowcount})")
    print(f"password reset for {user} using product hasher")


if __name__ == "__main__":
    main()
