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
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"),
                        nullable=False)
    issuer = db.Column(db.String(512), nullable=False)
    subject = db.Column(db.String(512), nullable=False)
    email = db.Column(db.String(256), nullable=False, default="")
    display_name = db.Column(db.String(256), nullable=False, default="")
    linked_at = db.Column(db.DateTime(timezone=True), default=utcnow)
    last_login_at = db.Column(db.DateTime(timezone=True), nullable=True)
    user = db.relationship("User", backref=db.backref(
        "external_identities", cascade="all, delete-orphan"))

class SsoProvider(db.Model):
    """External identity provider configuration. client_secret is NEVER
    stored inline — secret_ref names the entry in the encrypted secret
    store. Mapping config is JSON: claim names for groups/role/projects;
    the mapping-preview evaluates drafts before saving (mandatory)."""

    __tablename__ = "sso_providers"
    id = db.Column(db.String(32), primary_key=True, default=new_id)
    type = db.Column(db.String(8), nullable=False)  # oidc|ldap|saml
    name = db.Column(db.String(128), nullable=False)
    enabled = db.Column(db.Boolean, nullable=False, default=False)
    issuer = db.Column(db.String(512), nullable=False, default="")
    client_id = db.Column(db.String(256), nullable=False, default="")
    secret_ref = db.Column(db.String(128), nullable=False, default="")
    preset = db.Column(db.String(32), nullable=False, default="")  # entra|google|generic
    mapping_json = db.Column(db.Text, nullable=False, default="{}")
    # Directory/provisioning connection — separate from login connectivity.
    # "" means no discovery possible; "scim" enables read-only SCIM 2.0
    # search. directory_subject_attr names the SCIM attribute correlated
    # with the OIDC login subject (commonly externalId).
    directory_type = db.Column(db.String(16), nullable=False, default="")
    directory_url = db.Column(db.String(512), nullable=False, default="")
    directory_secret_ref = db.Column(db.String(128), nullable=False, default="")
    directory_subject_attr = db.Column(db.String(64), nullable=False,
                                       default="externalId")
    # LDAP connection configuration (login + directory). The service-account
    # bind password is the provider secret_ref — never inline here.
    ldap_server_url = db.Column(db.String(512), nullable=False, default="")
    ldap_base_dn = db.Column(db.String(512), nullable=False, default="")
    ldap_bind_dn = db.Column(db.String(512), nullable=False, default="")
    ldap_user_attr = db.Column(db.String(64), nullable=False,
                               default="sAMAccountName")
    ldap_starttls = db.Column(db.Boolean, nullable=False, default=False)
    # SAML connection configuration (2.8.0 S4). The IdP signing certificate
    # is PUBLIC key material — not a secret — so inline storage is correct;
    # there is no client credential in the SAML redirect binding profile.
    saml_idp_sso_url = db.Column(db.String(512), nullable=False, default="")
    saml_idp_cert_pem = db.Column(db.Text, nullable=False, default="")
    saml_sp_entity_id = db.Column(db.String(512), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)

