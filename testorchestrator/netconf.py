"""Network configuration staged apply — Cheroot frontend era.

The Cheroot web tier renders listeners purely from stored settings at
service start — there is no intermediate config file to stage and no
external validator binary. Apply semantics therefore reduce to:

- snapshot ``previous_good_config`` for rollback (same contract as the
  Caddy era: the UI button or ``flask network-rollback`` restores it),
- bump ``network_config_version`` for audit traceability,
- report which changes need a service restart: listener binds
  (ports/host labels/http_mode) take effect on the next start;
  certificate changes are picked up live by the cert watcher.

Settings are validated upstream (``network.check_port_conflicts`` and
the form validators) before this is called — nothing here trusts
request input.
"""

from . import settings as settings_mod


class NetApplyError(RuntimeError):
    def __init__(self, message, stderr=""):
        super().__init__(message)
        self.stderr = stderr


_SNAPSHOT_KEYS = (
    "https_port", "http_port", "http_mode", "local_host",
    "external_enabled", "external_host", "certificate_mode",
)


def network_config_snapshot(settings: dict) -> dict:
    """Snapshot the listener/certificate keys used for apply and rollback."""
    return {key: settings[key] for key in _SNAPSHOT_KEYS if key in settings}


def apply_config(_app, settings: dict, *, commit: bool = True,
                 previous_settings: dict | None = None) -> dict:
    """Record the new network configuration as applied.

    Returns a result dict for the UI/audit log. ``restart_required``
    flags that listener settings only bind at service start — the
    Network page prompts a restart; certificates reload live."""
    # previous-good = the config the running service was last started with.
    # Mutation routes pass the exact pre-change snapshot because the
    # candidate is committed before apply is reported; reading current
    # settings here would make first-save rollback restore the candidate.
    pre_mutation = (
        network_config_snapshot(previous_settings)
        if previous_settings is not None
        else {key: settings_mod.get(key) for key in _SNAPSHOT_KEYS}
    )
    prev = dict(settings_mod.get("applied_network_config") or pre_mutation)
    prev["network_config_version"] = settings_mod.get(
        "network_config_version", 0)
    settings_mod.set("previous_good_config", prev)
    settings_mod.set(
        "applied_network_config",
        network_config_snapshot(settings))
    settings_mod.set(
        "network_config_version",
        int(settings.get("network_config_version", 0)) + 1,
    )
    if commit:
        settings_mod.db.session.commit()
    return {
        "status": "applied",
        "restart_required": True,
        "version": settings_mod.get("network_config_version"),
    }


def rollback_config(_app, *, commit: bool = True) -> dict:
    """Restore the last known good snapshot — takes effect on the next
    service start, same as any other network change."""
    prev = settings_mod.get("previous_good_config") or {}
    if not prev:
        raise NetApplyError("no previous good configuration to roll "
                            "back to")
    for key, value in prev.items():
        if key == "network_config_version":
            continue  # version only ever increments forward
        settings_mod.set(key, value)
    settings_mod.set(
        "network_config_version",
        int(settings_mod.get("network_config_version", 0)) + 1,
    )
    if commit:
        settings_mod.db.session.commit()
    return {"status": "rolled-back", "restored": prev}
