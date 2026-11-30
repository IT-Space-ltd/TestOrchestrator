"""SSO external-auth foundations (2.8.0) — OIDC first per owner decision.

Invariant framing (ratified by owner):
- existing local users and API tokens keep working unchanged;
- account linkage is by (issuer, subject) stable pair — NEVER by email;
- deactivated users lose sessions AND API tokens;
- exactly one local break-glass admin must always survive — the
  enforce-SSO setting refuses to save when it would orphan the instance;
- on SSO login, mappings re-evaluate and overwrite local role/project
  edits (IdP authoritative); converting a user to local is the escape.

This module currently holds the schema foundation only (slice 1 start):
identity linkage table. Provider configuration, the login flow, mapping
preview and the lockout guard follow on this branch.
"""
from __future__ import annotations

from .extensions import db
from .execution import new_id, utcnow


class ExternalIdentity(db.Model):
    """Links a local user to an external IdP subject.

    UNIQUE(issuer, subject) is the only linkage key — email and display
    name are profile data, never keys: an IdP reassigning an email must
    not transfer a product account."""

    __tablename__ = "external_identities"
    __table_args__ = (
        db.UniqueConstraint("issuer", "subject",
                            name="uq_external_identities_issuer_subject"),
    )
    id = db.Column(db.String(32), primary_key=True, default=new_id)
    user_id = db.Column(db.String(32), db.ForeignKey("users.id"),
                        nullable=False)
    issuer = db.Column(db.String(512), nullable=False)
    subject = db.Column(db.String(512), nullable=False)
    email = db.Column(db.String(256), nullable=False, default="")
    display_name = db.Column(db.String(256), nullable=False, default="")
    linked_at = db.Column(db.DateTime(timezone=True), default=utcnow)
    last_login_at = db.Column(db.DateTime(timezone=True), nullable=True)
    user = db.relationship("User", backref=db.backref(
        "external_identities", cascade="all, delete-orphan"))
