Feature: Test Management CSV import and export routes
  CSV case exchange uses an explicit preview and confirmation while enforcing
  fixed project permissions and private-project visibility.

  Scenario: A test manager previews, confirms and exports imported cases
    Given a test manager belongs to a project ready for CSV import
    When the user opens the CSV import form
    And uploads a two-case CSV for preview
    Then the preview shows both rows for creation
    When the user explicitly confirms the preview
    Then both imported cases exist with generated project identifiers
    And the CSV export downloads those cases and writes audit evidence

  Scenario: A tester cannot exchange cases and hidden projects stay invisible
    Given a tester is a project member but outside another private project
    When the tester tries the import and export routes in the member project
    Then both member-project exchange routes are forbidden
    When the tester tries the exchange routes in the hidden private project
    Then both hidden-project exchange routes are indistinguishable from missing
