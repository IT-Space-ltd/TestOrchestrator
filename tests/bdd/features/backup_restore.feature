Feature: Administrator backup and restore
  Backup archives must contain the complete Test Management database and
  local file payload, and unsafe archives must be refused before mutation.

  # Regression evidence: D-WIN-005 — incomplete Drumlin backup scope was silent data loss.
  Scenario: An administrator downloads a complete Test Management backup
    Given an administrator is signed in for backup administration
    And a Test Management project with local file evidence exists
    When the administrator creates an encrypted backup through the interface
    Then the response is an encrypted backup download
    And the archive contains every Test Management section exactly once
    And the archive embeds the local attachment bytes with checksum metadata
    And the backup creation is audited without the passphrase

  # Regression evidence: D-WIN-005 — restore must re-create rows, bytes and evidence together.
  Scenario: An administrator restores a validated backup and receives evidence
    Given an administrator is signed in for backup administration
    And a Test Management project with local file evidence exists
    And the administrator has downloaded a backup archive
    When the administrator uploads the archive for restore validation
    And the administrator applies the staged restore
    Then the restore report shows Test Management rows and local files restored
    And immutable post-restore validation evidence is pending

  # Regression evidence: D-WIN-005 — corrupt archives must never partially apply.
  Scenario: A corrupted archive is rejected before any restore mutation
    Given an administrator is signed in for backup administration
    And a Test Management project with local file evidence exists
    And the administrator has downloaded a backup archive
    When the administrator uploads a corrupted copy of the archive
    Then the archive validation failure is shown and audited
    And the existing Test Management project remains unchanged

  Scenario: A non-administrator cannot use backup administration actions
    Given a tester is signed in for backup administration
    When the tester attempts backup administration actions
    Then every backup administration action is forbidden
