Feature: Network and certificate administration
  Administrators configure listener ports and certificate trust material
  through audited, recoverable network settings flows.

  # Regression evidence: D-LNX-001/D-WIN-009 — network save actions must not
  # fail through missing mandatory-audit-reason handling; rollback must retain
  # the pre-change configuration rather than the just-saved candidate.
  Scenario: An administrator saves port settings and can roll them back
    Given network address detection is isolated
    When an administrator saves replacement port settings with a valid reason
    Then the replacement port settings are stored and applied
    And the network settings and apply audits carry the submitted reason
    And the previous good snapshot preserves the original HTTPS port
    When the administrator rolls back the network configuration with a valid reason
    Then the original HTTPS port is restored
    And the rollback audit carries the submitted reason

  Scenario: A network port save without a reason changes nothing
    Given network address detection is isolated
    When an administrator saves replacement port settings without a reason
    Then the missing-reason error is shown
    And the original HTTPS port remains unchanged
    And no port-settings audit is written

  Scenario: An administrator generates a local certificate authority
    Given network address detection is isolated
    When an administrator generates a local certificate for localhost with a valid reason
    Then local certificate material is written with a protected private key
    And certificate settings record local mode
    And the certificate-generation audit carries the submitted reason
    And the public CA download excludes private key material

  Scenario: An administrator imports a valid localhost certificate chain
    Given network address detection is isolated
    And a valid localhost certificate chain exists
    When the administrator imports the certificate chain with a valid reason
    Then certificate settings record imported mode
    And the certificate files match the submitted chain and key
    And the certificate-import audit carries the submitted reason

  Scenario: A rejected certificate import preserves existing certificate material
    Given network address detection is isolated
    And existing local certificate material is installed
    And a valid localhost certificate chain exists
    When the administrator imports the chain with a mismatched key and a valid reason
    Then the certificate rejection is shown
    And the existing certificate material is unchanged
    And the certificate rejection audit is written

  Scenario: A non-administrator cannot change network settings
    When a tester submits replacement port settings
    Then the network settings change is forbidden
