Feature: Administrator licence activation
  Licence activation outcomes must be persisted and honestly reported.

  # Regression evidence: D-WIN-013 — activation flashed success without committing.
  Scenario: A valid activated licence survives application restart
    Given an administrator is signed in to an isolated installation
    When the administrator activates a valid licence
    Then the licence administration page shows status "valid"
    And the licence and its activation audit survive application restart

  # Regression evidence: D-WIN-013 — date-state rendering must match persisted licences.
  Scenario: An expired licence is recorded with expired status
    Given an administrator is signed in to an isolated installation
    When the administrator activates an expired licence
    Then the licence administration page shows status "expired"
    And the expired licence remains stored

  # Regression evidence: D-WIN-013 — future renewals must not be shown as currently valid.
  Scenario: A future licence is recorded with not-yet-valid status
    Given an administrator is signed in to an isolated installation
    When the administrator activates a future licence
    Then the licence administration page shows status "not-yet-valid"
    And the future licence remains stored

  # Regression evidence: D-WIN-013 — rejected input must not create partial activation state.
  Scenario: A tampered licence is rejected without persistence
    Given an administrator is signed in to an isolated installation
    When the administrator submits a tampered licence code
    Then the activation is rejected and no licence is stored

  # Regression evidence: D-WIN-013 — success must never be reported for a rolled-back activation.
  Scenario: Audit failure refuses licence activation atomically
    Given an administrator is signed in to an isolated installation
    And audit writes are forced to fail
    When the administrator activates a valid licence
    Then the activation request fails and no licence is stored
