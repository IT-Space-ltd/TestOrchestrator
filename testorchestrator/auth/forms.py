from flask_wtf import FlaskForm
from wtforms import BooleanField, PasswordField, StringField, ValidationError
from wtforms.validators import DataRequired, EqualTo, Length


class LoginForm(FlaskForm):
    username = StringField("Username", validators=[DataRequired(), Length(max=64)])
    password = PasswordField("Password", validators=[DataRequired()])


def _strong_password(form, field):
    """Bootstrap replacement policy (v1.8 §2): strong, and never 'Admin'."""
    pw = field.data or ""
    errors = []
    if len(pw) < 12:
        errors.append("at least 12 characters")
    if pw.lower() == "admin":
        errors.append("must differ from the bootstrap password")
    if not any(c.isupper() for c in pw):
        errors.append("at least one uppercase letter")
    if not any(c.islower() for c in pw):
        errors.append("at least one lowercase letter")
    if not any(c.isdigit() for c in pw):
        errors.append("at least one digit")
    if errors:
        raise ValidationError("Password must contain " + "; ".join(errors))


class ChangePasswordForm(FlaskForm):
    current_password = PasswordField("Current password",
                                     validators=[DataRequired()])
    new_password = PasswordField(
        "New password",
        validators=[DataRequired(), _strong_password],
    )
    confirm_password = PasswordField(
        "Confirm new password",
        validators=[
            DataRequired(),
            EqualTo("new_password", message="Passwords do not match."),
        ],
    )


class AccountForm(FlaskForm):
    """My Account — self-service display preferences. A preference
    change never alters role or project membership."""
    timezone = StringField(
        "Display time zone",
        validators=[DataRequired(), Length(max=64)],
        description="IANA zone name — the shown offset varies by date.")
    tm_auto_watch = BooleanField(
        "Automatically watch Arktos Drumlin objects I create or own")

    def validate_timezone(self, field):
        from ..usertz import valid_zone
        if not valid_zone((field.data or "").strip()):
            raise ValidationError(
                "Unknown time zone — pick an IANA name such as "
                "Europe/Budapest or UTC.")


class LicenceActivationForm(FlaskForm):
    licence_code = StringField("Licence code",
                               validators=[DataRequired(), Length(max=8192)])
    website = StringField("Website")   # honeypot — must stay empty
