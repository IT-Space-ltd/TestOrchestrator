# Frozen-artifact e2e — definitive arrangement, commit 5a028b9b

- Artifact: dist/testorchestrator-2.8.0rc1-linux-x86_64-frozen-5a028b9b.tar.gz
- Tested commit: 5a028b9b (contains the agentless-SSH frozen fixes)
- Environment: host Ubuntu, frozen install /tmp/to-inst on :8443,
  buildbot 4.3.0 master+2 internal workers, VM 10.97.0.3 as both
  buildbot execution worker and agentless-ssh target
- Command: pytest tests/e2e-ui -v --browser chromium (env in run log)
- Result: 39 passed / 6 failed / 1 skipped — see release report for triage
