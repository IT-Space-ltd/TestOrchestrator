"""Assignments (spec §7.11): plan entries assigned to users per build
and platform."""

from datetime import datetime, timezone

from ..extensions import db


def utcnow_naive():
    """UTC server-clock value for the legacy timezone-naive column."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class TMAssignment(db.Model):
    """ASG-01: one assignee per (entry, build, platform) combination."""

    __tablename__ = "tm_assignments"

    id = db.Column(db.String(32), primary_key=True,
                   default=lambda: __import__("uuid").uuid4().hex)
    entry_id = db.Column(db.String(32), db.ForeignKey("tm_plan_entries.id"),
                         nullable=False, index=True)
    build_id = db.Column(db.String(32), db.ForeignKey("tm_builds.id"),
                         nullable=False, index=True)
    platform_id = db.Column(db.String(32), db.ForeignKey("tm_platforms.id"),
                            nullable=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"),
                        nullable=False, index=True)
    due_date = db.Column(db.String(10), nullable=False, default="")
    assigned_by = db.Column(db.String(64), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False,
                           default=utcnow_naive)

    __table_args__ = (
        db.UniqueConstraint("entry_id", "build_id", "platform_id",
                            name="uq_tm_assignment_combo"),
    )


def assignments_for_entry(entry_id):
    return TMAssignment.query.filter_by(entry_id=entry_id).all()


def assignment_for(entry_id, build_id, platform_id):
    q = TMAssignment.query.filter_by(entry_id=entry_id, build_id=build_id)
    if platform_id:
        q = q.filter_by(platform_id=platform_id)
    else:
        q = q.filter(TMAssignment.platform_id.is_(None))
    return q.first()


def copy_assignments_for_entries(entry_id_map):
    """PLAN-05: copy assignments for copied entries, matching builds in
    the new plan by name (builds are copied with identical names)."""
    from .models import TMBuild, TMPlanEntry
    for old_entry_id, new_entry_id in entry_id_map.items():
        new_entry = db.session.get(TMPlanEntry, new_entry_id)
        if new_entry is None:
            continue
        for row in TMAssignment.query.filter_by(
                entry_id=old_entry_id).all():
            old_build = db.session.get(TMBuild, row.build_id)
            new_build = TMBuild.query.filter_by(
                plan_id=new_entry.plan_id,
                name=old_build.name if old_build else "").first()
            if new_build is None:
                continue
            db.session.add(TMAssignment(
                entry_id=new_entry_id, build_id=new_build.id,
                platform_id=row.platform_id, user_id=row.user_id,
                due_date=row.due_date, assigned_by=row.assigned_by))
