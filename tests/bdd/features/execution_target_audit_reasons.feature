Feature: Execution-target security actions require audit reasons
  Security-sensitive target actions render a mandatory reason, refuse incomplete
  input without changing state, and persist the reason with the audited mutation.

  # Regression evidence: D-LNX-004/D-LNX-005 — real forms previously lacked reason input.
  Scenario: Reissuing a Buildbot worker password persists the audited reason
    Given an administrator is signed in for target administration
    And a Buildbot worker target exists with a current password
    When the administrator reissues the worker password with a valid reason
    Then the replacement password is shown once and stored encrypted
    And the password reissue audit record carries the submitted reason

  Scenario: Approving an SSH host key pins only the displayed fingerprint
    Given an administrator is signed in for target administration
    And an SSH target is awaiting approval of its displayed host key
    And the current host-key probe returns the displayed fingerprint
    When the administrator approves the displayed host key with a valid reason
    Then the displayed fingerprint is pinned
    And the host-key approval audit record carries the submitted reason

  Scenario: A missing reason refuses worker password reissue atomically
    Given an administrator is signed in for target administration
    And a Buildbot worker target exists with a current password
    When the administrator reissues the worker password without a reason
    Then the request is refused and the current password remains valid

  Scenario: A blank reason refuses SSH host-key approval atomically
    Given an administrator is signed in for target administration
    And an SSH target is awaiting approval of its displayed host key
    And the current host-key probe returns the displayed fingerprint
    When the administrator approves the displayed host key with a blank reason
    Then the request is refused and no fingerprint is pinned
