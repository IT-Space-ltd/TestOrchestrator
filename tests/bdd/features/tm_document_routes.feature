Feature: Test Management generated document routes
  Specification documents are delivered safely and generated-document
  visibility follows project and plan permissions.

  Scenario: A test manager generates a selected specification document
    Given a test manager belongs to a project with documented cases
    When the user opens the specification document form
    And requests an HTML document for the selected suite
    Then the document is delivered as a safe attachment
    And the document contains the selected case but not the excluded case

  Scenario: A plan-restricted member cannot open a hidden generated document
    Given a plan-restricted member has visible and hidden generated documents
    When the member opens the generated document list
    Then the visible document is shown and the hidden document is not
    And direct access to the hidden generated document is not found
