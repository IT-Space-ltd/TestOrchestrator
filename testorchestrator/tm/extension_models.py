"""Extension discovery and lifecycle persistence (Delta2 PLG).

The table stores administrator intent and health only. Extension code itself
is never uploaded or stored in the database: packages are installed on the
server and discovered through Python packaging entry points.
"""

import json

from ..extensions import db
from .models import utcnow

STATE_ENABLED = "enabled"
STATE_DISABLED = "disabled"
STATE_INCOMPATIBLE = "incompatible"
STATE_ERROR = "error"
STATE_AUTO_DISABLED = "auto-disabled"
STATE_UNINSTALLED = "uninstalled"

EXTENSION_STATES = (
    STATE_ENABLED, STATE_DISABLED, STATE_INCOMPATIBLE, STATE_ERROR,
    STATE_AUTO_DISABLED, STATE_UNINSTALLED,
)


class TMExtension(db.Model):
    """One discovered server-side Python extension package."""

    __tablename__ = "tm_extensions"

    key = db.Column(db.String(80), primary_key=True)
    distribution_name = db.Column(db.String(160), nullable=False, default="")
    display_name = db.Column(db.String(160), nullable=False, default="")
    version = db.Column(db.String(64), nullable=False, default="")
    author = db.Column(db.String(255), nullable=False, default="")
    compatible_versions = db.Column(db.String(255), nullable=False,
                                    default="")
    capabilities_json = db.Column(db.Text, nullable=False, default="[]")
    settings_schema_json = db.Column(db.Text, nullable=False, default="[]")
    enabled = db.Column(db.Boolean, nullable=False, default=True)
    state = db.Column(db.String(32), nullable=False, default=STATE_DISABLED,
                      index=True)
    incompatibility_reason = db.Column(db.String(512), nullable=False,
                                       default="")
    last_error = db.Column(db.String(1024), nullable=False, default="")
    failure_count = db.Column(db.Integer, nullable=False, default=0)
    signature_state = db.Column(db.String(64), nullable=False,
                                default="unsigned")
    installed = db.Column(db.Boolean, nullable=False, default=True,
                          index=True)
    first_seen_at = db.Column(db.DateTime(timezone=True), nullable=False,
                              default=utcnow)
    last_seen_at = db.Column(db.DateTime(timezone=True), nullable=False,
                             default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow, onupdate=utcnow)

    def capabilities(self) -> list[str]:
        try:
            value = json.loads(self.capabilities_json or "[]")
        except (TypeError, ValueError):
            return []
        return [str(item) for item in value] if isinstance(value, list) else []

    def settings_schema(self) -> list[dict]:
        try:
            value = json.loads(self.settings_schema_json or "[]")
        except (TypeError, ValueError):
            return []
        return [row for row in value if isinstance(row, dict)] \
            if isinstance(value, list) else []

    def as_dict(self) -> dict:
        return {
            "key": self.key,
            "distribution_name": self.distribution_name,
            "name": self.display_name,
            "version": self.version,
            "author": self.author,
            "compatible_versions": self.compatible_versions,
            "capabilities": self.capabilities(),
            "state": self.state,
            "enabled": self.enabled,
            "incompatibility_reason": self.incompatibility_reason,
            "last_error": self.last_error,
            "failure_count": self.failure_count,
            "signature_state": self.signature_state,
            "installed": self.installed,
        }
