"""Per-CI fixture tests — each env-var dump produces exactly one
expected envelope. These are the stand-in fixtures; live-pipeline
captures remain authoritative where arranged (jenkins/gitlab)."""
import pytest

from tools.ingest_client_load import load_client

client = load_client()


def test_azure():
    env = {"TF_BUILD": "True", "SYSTEM_DEFINITIONNAME": "mainpipe",
           "SYSTEM_JOBDISPLAYNAME": "testjob", "BUILD_BUILDNUMBER": "2024.1",
           "SYSTEM_JOBATTEMPT": "2", "SYSTEM_COLLECTIONURI": "https://az/",
           "SYSTEM_TEAMPROJECT": "proj", "BUILD_BUILDID": "88",
           "BUILD_SOURCEVERSION": "deadbeef"}
    assert client.detect_ci(env) == "azure-devops"
    out = client.build_envelope("azure-devops", env)
    assert out["job"] == "mainpipe/testjob"
    assert out["build_number"] == "2024.1"
    assert out["attempt"] == 2
    assert "buildId=88" in out["url"]
    assert out["vcs_revision"] == "deadbeef"


def test_github():
    env = {"GITHUB_ACTIONS": "true", "GITHUB_WORKFLOW": "ci",
           "GITHUB_JOB": "unit", "GITHUB_RUN_NUMBER": "99",
           "GITHUB_RUN_ATTEMPT": "3", "GITHUB_SERVER_URL": "https://github.com",
           "GITHUB_REPOSITORY": "o/r", "GITHUB_RUN_ID": "555",
           "GITHUB_SHA": "cafe"}
    out = client.build_envelope("github-actions", env)
    assert out["job"] == "ci/unit"
    assert out["attempt"] == 3
    assert out["url"] == "https://github.com/o/r/actions/runs/555"
    assert out["extra"]["run_id"] == "555"


def test_gitlab_retry_count():
    env = {"GITLAB_CI": "true", "CI_JOB_NAME": "test", "CI_PIPELINE_IID": "17",
           "CI_JOB_RETRY_COUNT": "1", "CI_JOB_URL": "https://gl/job/1",
           "CI_COMMIT_SHA": "bead", "CI_JOB_STAGE": "test",
           "CI_JOB_ID": "900", "CI_PIPELINE_ID": "4444"}
    out = client.build_envelope("gitlab-ci", env)
    assert out["attempt"] == 2
    assert out["build_number"] == "17"
    assert out["extra"]["job_id"] == "900"


def test_gitlab_pre19_fallback():
    env = {"GITLAB_CI": "true", "CI_JOB_NAME": "t", "CI_PIPELINE_IID": "1"}
    assert client.build_envelope("gitlab-ci", env)["attempt"] == 1


def test_circleci():
    env = {"CIRCLECI": "true", "CIRCLE_JOB": "build", "CIRCLE_BUILD_NUM": "7",
           "CIRCLE_BUILD_URL": "https://c/7", "CIRCLE_SHA1": "aaa",
           "CIRCLE_WORKFLOW_WORKSPACE_ID": "ws1"}
    out = client.build_envelope("circleci", env)
    assert out["attempt"] == 1  # reruns are new workflow ids
    assert out["extra"]["workspace_id"] == "ws1"


def test_teamcity():
    env = {"TEAMCITY_VERSION": "2024", "TEAMCITY_BUILDCONF_NAME": "bt",
           "BUILD_NUMBER": "42", "BUILD_URL": "https://tc/42",
           "BUILD_VCS_NUMBER": "def", "TEAMCITY_BUILD_ID": "1001"}
    out = client.build_envelope("teamcity", env)
    assert out["job"] == "bt"
    assert out["extra"]["build_id"] == "1001"


def test_bitbucket_step_name_passed_vs_fallback():
    env = {"BITBUCKET_BUILD_NUMBER": "5", "BITBUCKET_STEP_RUN_NUMBER": "2",
           "STEP_NAME": "unit-tests", "BITBUCKET_COMMIT": "aa"}
    out = client.build_envelope("bitbucket-pipelines", env)
    assert out["job"] == "unit-tests"
    assert out["attempt"] == 2
    env2 = {"BITBUCKET_BUILD_NUMBER": "5", "BITBUCKET_STEP_UUID": "{xyz}"}
    assert client.build_envelope("bitbucket-pipelines", env2)["job"] == "{xyz}"


def test_harness():
    env = {"HARNESS_BUILD_ID": "77", "HARNESS_PIPELINE_ID": "pipe",
           "HARNESS_STAGE_ID": "stg", "DRONE_COMMIT_SHA": "cc",
           "HARNESS_ORG_IDENTIFIER": "org", "HARNESS_PROJECT_IDENTIFIER": "proj"}
    assert client.detect_ci(env) == "harness"
    out = client.build_envelope("harness", env)
    assert out["job"] == "pipe/stg"
    assert out["build_number"] == "77"
    assert out["vcs_revision"] == "cc"


def test_envelope_matches_server_validation(monkeypatch):
    """Every builder output must pass the server's envelope validation."""
    import sys
    monkeypatch.syspath_prepend(".")
    from testorchestrator.ingest import _validate_envelope
    fixtures = [
        ("azure-devops", {"TF_BUILD": "1", "SYSTEM_DEFINITIONNAME": "p",
                          "BUILD_BUILDNUMBER": "1"}),
        ("github-actions", {"GITHUB_ACTIONS": "true", "GITHUB_WORKFLOW": "w",
                            "GITHUB_JOB": "j", "GITHUB_RUN_NUMBER": "1"}),
        ("gitlab-ci", {"GITLAB_CI": "true", "CI_JOB_NAME": "t",
                       "CI_PIPELINE_IID": "1"}),
        ("circleci", {"CIRCLECI": "true", "CIRCLE_JOB": "b",
                      "CIRCLE_BUILD_NUM": "1"}),
        ("teamcity", {"TEAMCITY_VERSION": "x", "TEAMCITY_BUILDCONF_NAME": "b",
                      "BUILD_NUMBER": "1"}),
        ("bitbucket-pipelines", {"BITBUCKET_BUILD_NUMBER": "1",
                                 "STEP_NAME": "s"}),
        ("harness", {"HARNESS_BUILD_ID": "1", "HARNESS_PIPELINE_ID": "p"}),
    ]
    for system, env in fixtures:
        env_out = client.build_envelope(system, env)
        assert _validate_envelope(env_out) is None, \
            f"{system}: server rejects client envelope — {_validate_envelope(env_out)}"
