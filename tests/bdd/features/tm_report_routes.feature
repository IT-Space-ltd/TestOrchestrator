Feature: Test Management project report routes
  Report pages and downloads present the same permission-scoped results.

  Scenario: A test manager filters query metrics and exports the same rows
    Given a test manager is signed in to a project with report data
    When the user opens query metrics filtered to executions by "tester"
    Then the report lists the beta case but not the alpha case
    When the user exports the filtered query metrics report as CSV
    Then the CSV lists the beta case but not the alpha case

  Scenario: A test manager downloads a chart PNG for an empty milestone chart
    Given a test manager is signed in to a project with report data
    When the user downloads the milestone chart PNG
    Then a PNG chart download is returned
