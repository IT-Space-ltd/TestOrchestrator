Feature: Test Management copy routes
  Copy wizards enforce target rights, mandatory previews and visible reports.

  Scenario: A test manager pulls test cases through the copy wizard
    Given a test manager has source and target projects with a copyable case
    When the user opens the specification pull entry in the target project
    And chooses the source project for the pull copy
    And opens the preselected specification copy wizard
    And continues to the target and options step
    And reviews the mandatory specification dry run
    And confirms the specification copy
    Then the copied case exists in the target project
    And the copy report shows the source mapping

  Scenario: A designer without target create rights is refused
    Given a designer can read the source project but only view the target project
    When the designer tries to preview a copy into the target project
    Then the copy is refused with forbidden access
    And no copy run or target case is created
