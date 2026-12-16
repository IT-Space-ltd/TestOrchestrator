"""Test Management REST API token persistence (main spec §7.17 API-02).

TM API tokens are user-owned credentials, deliberately separate from the
Test Orchestrator CI/CD ``api_tokens`` table: their authority is always the
current TM access, project membership and role of the owning user, while
the token row itself carries only expiry, read-only intent, revocation and
use metadata. Only a SHA-256 digest is stored; the bearer value is shown
once at creation and is unrecoverable afterwards.
"""

import hashlib
import secrets
from datetime import timezone

from ..extensions import db
from .models import new_id, utcnow

TOKEN_PREFIX = "tmak_"


class TMAPIToken(db.Model):
    """API-02 self-service token row.

    ``read_only=True`` is a credential ceiling only. A writable token does
    not widen the owner's project role; every write endpoint re-evaluates
    the fixed permission matrix on each request.
    """

    __tablename__ = "tm_api_tokens"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"),
                        nullable=False, index=True)
    name = db.Column(db.String(128), nullable=False)
    token_hash = db.Column(db.String(64), nullable=False, unique=True)
    read_only = db.Column(db.Boolean, nullable=False, default=False)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)
    last_used_at = db.Column(db.DateTime(timezone=True), nullable=True)
    revoked_at = db.Column(db.DateTime(timezone=True), nullable=True)

    owner = db.relationship("User", lazy="joined")

    @staticmethod
    def digest(value: str) -> str:
        return hashlib.sha256(value.encode()).hexdigest()

    @staticmethod
    def new_secret() -> str:
        # 32 urlsafe random bytes — no part of the value is persisted.
        return TOKEN_PREFIX + secrets.token_urlsafe(32)

    @property
    def active(self) -> bool:
        return self.revoked_at is None

    @property
    def expired(self) -> bool:
        # SQLite round-trips DateTime(timezone=True) as naive values while
        # PostgreSQL keeps aware values; compare in a representation-neutral
        # way for token-state rendering and checks.
        expires = self.expires_at
        now = utcnow()
        if expires is not None and getattr(expires, "tzinfo", None) is None:
            expires = expires.replace(tzinfo=timezone.utc)
        return bool(expires is not None and expires <= now)
