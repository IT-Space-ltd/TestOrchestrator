"""Text-template persistence for Delta2 TPL-01..06."""

from sqlalchemy.orm import validates

from ..extensions import db
from .models import TM_PROJECTS_ID_FK, USERS_ID_FK, new_id, utcnow
from .rich_text import sanitize_markdown_source

TEMPLATE_TARGET_FIELDS = {
    "case_summary": "test case summary",
    "case_preconditions": "test case preconditions",
    "case_postconditions": "test case postconditions",
    "step_action": "test step action",
    "step_expected": "test step expected result",
    "requirement_description": "requirement description",
    "plan_description": "test plan description",
    "build_description": "build description",
    "execution_notes": "execution notes",
}
TEMPLATE_SCOPES = ("global", "project", "personal")


class TMTextTemplate(db.Model):
    """One reusable rich-text template (TPL-01).

    ``scope_owner_key`` is the normalized ownership component of the scope:
    ``global``, ``project:<id>`` or ``user:<id>``. It makes the natural
    name uniqueness rule portable across databases while keeping the real
    project/user foreign keys visible and indexable. Content is portable
    Markdown source and is canonicalised by the same rich-text storage
    sanitiser as every other TM rich-text field (TPL-05).
    """

    __tablename__ = "tm_text_templates"

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    name = db.Column(db.String(128), nullable=False)
    target_field = db.Column(db.String(32), nullable=False, index=True)
    content = db.Column(db.Text, nullable=False, default="")
    scope = db.Column(db.String(16), nullable=False, index=True)
    project_id = db.Column(db.String(32), db.ForeignKey(TM_PROJECTS_ID_FK),
                           nullable=True, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey(USERS_ID_FK),
                        nullable=True, index=True)
    scope_owner_key = db.Column(db.String(80), nullable=False, index=True)
    is_default = db.Column(db.Boolean, nullable=False, default=False)
    created_by = db.Column(db.String(64), nullable=False, default="")
    updated_by = db.Column(db.String(64), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=utcnow, onupdate=utcnow)

    project = db.relationship(
        "TMProject", lazy="joined",
        backref=db.backref("text_templates", cascade="all, delete-orphan"))
    user = db.relationship(
        "User", lazy="joined",
        backref=db.backref("tm_text_templates", cascade="all, delete-orphan"))

    __table_args__ = (
        db.UniqueConstraint("scope_owner_key", "target_field", "name",
                            name="uq_tm_text_template_owner_target_name"),
        db.CheckConstraint(
            "scope IN ('global', 'project', 'personal')",
            name="ck_tm_text_template_scope"),
        db.CheckConstraint(
            "target_field IN ('case_summary', 'case_preconditions', "
            "'case_postconditions', 'step_action', 'step_expected', "
            "'requirement_description', 'plan_description', "
            "'build_description', 'execution_notes')",
            name="ck_tm_text_template_target_field"),
        db.CheckConstraint(
            "(scope = 'global' AND project_id IS NULL AND user_id IS NULL) OR "
            "(scope = 'project' AND project_id IS NOT NULL AND user_id IS NULL) OR "
            "(scope = 'personal' AND project_id IS NULL AND user_id IS NOT NULL)",
            name="ck_tm_text_template_scope_owner"),
        db.Index(
            "uq_tm_text_template_single_default", "scope_owner_key",
            "target_field", unique=True,
            sqlite_where=db.text("is_default = 1"),
            postgresql_where=db.text("is_default")),
    )

    @validates("content")
    def _sanitize_template_markdown(self, _key, value):
        return sanitize_markdown_source(value)

    @property
    def target_label(self) -> str:
        return TEMPLATE_TARGET_FIELDS.get(self.target_field,
                                          self.target_field)
