Feature: Unassisted buildbot rename upgrade
  Operators upgrading through the product-rename layout must not hand-edit
  absolute Buildbot links before the normal provisioning upgrade can run.

  # Regression evidence: D-WIN-010 — a migrated absolute master.cfg symlink
  # pointed into the pre-rename tree and broke the unassisted upgrade.
  Scenario: An operator reruns provisioning after the data tree rename
    Given a buildbot home migrated from the legacy product path
    And the master configuration link still points into the legacy path
    And a persisted run specification contains legacy paths
    When the operator reruns buildbot provisioning unassisted
    Then upgrade-master runs only after the master configuration link is canonical
    And the persisted run specification uses the renamed home
