"""In-app object watching data model (Delta2 MON-01..05).

Feed rows are per watcher rather than a shared notification stream: read
state is personal, project visibility is re-evaluated at read time, and the
retention sweep can prune old rows without touching the watched objects.
"""

from ..extensions import db
from .models import USERS_ID_FK, new_id, utcnow

WATCH_OBJECT_TYPES = (
    "case",
    "requirement",
    "requirement_specification",
)

WATCH_EVENT_TYPES = (
    "new_version",
    "status_change",
    "link",
    "unlink",
    "coverage_change",
    "review_comment",
    "relation_change",
    "removal",
)

WATCH_EVENT_LABELS = {
    "new_version": "New version",
    "status_change": "Status change",
    "link": "Linked",
    "unlink": "Unlinked",
    "coverage_change": "Coverage change",
    "review_comment": "Review comment",
    "relation_change": "Relation change",
    "removal": "Removal",
}

WATCH_OBJECT_LABELS = {
    "case": "Test case",
    "requirement": "Requirement",
    "requirement_specification": "Requirement specification",
}

MAX_WATCHES_PER_USER = 1000
DEFAULT_RETENTION_DAYS = 90


class TMWatch(db.Model):
    """One user's watch subscription for one watchable TM object.

    Rows are deactivated rather than deleted on unwatch. That makes the
    unwatch decision durable for automatic ownership watching: an object the
    user deliberately stopped watching is not silently re-added while its
    ownership remains unchanged.
    """

    __tablename__ = "tm_watches"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    user_id = db.Column(db.Integer, db.ForeignKey(USERS_ID_FK),
                        nullable=False, index=True)
    object_type = db.Column(db.String(32), nullable=False, index=True)
    object_id = db.Column(db.String(32), nullable=False, index=True)
    project_id = db.Column(db.String(32), nullable=False, index=True)
    active = db.Column(db.Boolean, nullable=False, default=True,
                       server_default="1")
    automatic = db.Column(db.Boolean, nullable=False, default=False,
                          server_default="0")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow, onupdate=utcnow)

    __table_args__ = (
        db.UniqueConstraint("user_id", "object_type", "object_id",
                            name="uq_tm_watch_user_object"),
    )


class TMWatchFeedEntry(db.Model):
    """One in-app feed entry for one watcher.

    Object metadata is copied onto the row so a removal entry remains
    understandable after the watched object itself is gone. No outbound
    notification of any kind is derived from these rows.
    """

    __tablename__ = "tm_watch_feed_entries"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    watch_id = db.Column(db.String(32), db.ForeignKey("tm_watches.id"),
                         nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey(USERS_ID_FK),
                        nullable=False, index=True)
    project_id = db.Column(db.String(32), nullable=False, index=True)
    object_type = db.Column(db.String(32), nullable=False, index=True)
    object_id = db.Column(db.String(32), nullable=False, index=True)
    object_identifier = db.Column(db.String(128), nullable=False, default="")
    object_title = db.Column(db.String(255), nullable=False, default="")
    event_type = db.Column(db.String(32), nullable=False, index=True)
    summary = db.Column(db.String(512), nullable=False, default="")
    actor = db.Column(db.String(64), nullable=False, default="system")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow, index=True)
    read_at = db.Column(db.DateTime(timezone=True), nullable=True)

    watch = db.relationship("TMWatch", lazy="joined")

    @property
    def unread(self) -> bool:
        return self.read_at is None
