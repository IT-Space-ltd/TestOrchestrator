Feature: Repository synchronization queueing
  Operators must be able to queue source repository synchronization only for
  projects they are allowed to administer.

  # Regression evidence: D-WIN-014/D-LNX-008 — synchronization must be explicit,
  # durable and permission-scoped before repository discovery runs.
  Scenario: A project operator queues repository synchronization
    Given a test manager is signed in with access to a repository binding
    When the operator requests repository synchronization
    Then synchronization is queued durably for that binding
    And the queue request is audited for the operator

  Scenario: An operator without project access cannot queue synchronization
    Given a test manager is signed in without access to a repository binding
    When the operator requests repository synchronization
    Then the request is forbidden and no synchronization is queued

  Scenario: A synchronization request for an unknown binding is rejected
    Given a test manager is signed in with access to a repository binding
    When the operator requests synchronization for an unknown binding
    Then the request is not found and no synchronization is queued
