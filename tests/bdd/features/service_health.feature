Feature: Service health state reporting
  Administrators need the health page to show the service manager's honest
  per-service state rather than inferring health from process liveness alone.

  # Regression evidence: D-WIN-006 — service state was previously misreported;
  # this journey pins the operator-visible state propagation at the manager
  # boundary.
  Scenario: An administrator sees distinct systemd service states
    Given three managed user systemd services
    And systemd reports active inactive and not-installed states
    When an administrator opens service health
    Then the health page shows the web service as active
    And the health page shows the worker service as inactive
    And the health page shows the missing service as not installed

  Scenario: A non-administrator cannot open service health
    When a tester opens service health
    Then service health is forbidden
