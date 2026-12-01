# Jenkins lab — real-pipeline ingestion evidence

Host: multipass VM `to-jenkins` at 10.97.0.172 (bridge network, no external exposure).

## Pins
- Jenkins LTS **2.528.3** (war), sha256 `bfa31f1e3aacebb5bce3d5076c73df97bf0c0567eeb8d8738f54f6bac48abd74`,
  size 95,454,146 bytes — matches the mirror content-length exactly. Source: Tsinghua mirror of
  jenkins war-stable (official downloads timed out repeatedly in this environment; the
  hash above is the pinned artifact — any future re-download MUST match it).
- Plugins installed from the Jenkins update center via the instance's own CLI, versions locked at
  install time (full list below). The update center delivers signed metadata; the recorded versions
  are the pin of record. Direct .hpi hashes ARE now recorded — sha256 of every installed plugin file,
  captured from the VM before shutdown: `evidence/jenkins-lab/plugin-hashes-sha256.txt`
  (50 plugins). These are the content pins of record; combined with the version list
  the lab is reproducible and verifiable.

## Evidence captured (2026-11-30 / 2026-12-01 UTC)
Real pipeline runs against a product instance serving the ingestion endpoint on the host bridge
(10.97.0.1:8088, scratch instance, product code unmodified, gates configured for the bridge):

| job | build | result | push outcome |
|---|---|---|---|
| evidence-pass | #3 | SUCCESS | results pushed → execution `f7fbd9d9f2d74c89a7eeae9071dd0e06`, verdict "new" |
| evidence-fail | #1 | FAILURE (by design) | results STILL pushed in post/always → execution `b202616b6f814da29b71145dee4415a1`, verdict "new"; status-only push → verdict "recorded" |

Server-side verification: both executions present in the instance database with provenance
`{system: jenkins, job: evidence-pass/evidence-fail, build_number, attempt: 1}`.

The failed-build requirement — "a failed build still pushing" — is proven by evidence-fail #1:
the test stage exited 1, the build is FAILURE, and post/always still executed both pushes.

## Incidents during provisioning (honest record)
1. Declarative pipeline initially missing: `pipeline-model-definition` was absent after the first
   workflow-aggregator deploy ("No such DSL method 'pipeline'"). Fixed by explicit install + restart.
2. First push attempt returned an HTML 403 — the instance's network gate (loopback-only until setup
   completed + external access) rejected the bridge host before routing. Correct product behavior;
   the lab instance was configured (setup_completed, external_enabled, allowed_hosts) as a real
   deployment would be.
3. During this work a REAL PRODUCT DEFECT was found and fixed (commit 76cb925a): the ingest
   blueprint was not CSRF-exempt, so real bearer-only clients were rejected with 400. The in-process
   test suite missed it because tests disable CSRF; a regression test with CSRF enabled now guards it.

## Plugin versions (pin of record)
```
apache-httpcomponents-client-4-api 4.5.14-269.vfa_2321039a_83
asm-api 9.11.1-226.vff833a_e4c58e
bouncycastle-api 2.30.1.86.2-310.v4655f6742752
branch-api 2.1303.v9f3b_95dc329d
caffeine-api 3.3.1-214.v18eb_56b_34920
cloudbees-folder 6.1107.v31f8955765c8
commons-lang3-api 3.21.0-122.v6a_ea_4fd34049
commons-text-api 1.15.0-218.va_61573470393
credentials 1496.vf6821f162d4e
credentials-binding 728.v902a_273b_8947
display-url-api 2.226.vff1391f4a_9c4
durable-task 686.v80ff80875b_82
instance-identity 203.v15e81a_1b_7a_38
ionicons-api 94.vcc3065403257
jackson2-api 2.22.4-449.v4ee9f4ec4123
jackson-annotations2-api 2.23-28.v3db_d0f5f2387
jakarta-activation-api 2.1.4-1
jakarta-mail-api 2.1.5-1
jakarta-xml-bind-api 4.0.9-19.v2b_a_5b_44d9a_1c
javax-activation-api 1.2.0-8
jaxb 2.3.9-143.v5979df3304e6
joda-time-api 2.15.1-211.ve499f52b_da_33
json-api 20260814-226.v20f9685d642c
mailer 534.v1b_36f5864073
pipeline-build-step 605.v00486e8f4b_3e
pipeline-groovy-lib 798.v5cc688825312
pipeline-input-step 568.v0c9db_2652741
pipeline-milestone-step 152.v6e22b_8cfc66c
pipeline-model-api 2.2293.v6e7193cec599
pipeline-model-definition 2.2293.v6e7193cec599
pipeline-model-extensions 2.2293.v6e7193cec599
pipeline-stage-step 345.va_96187909426
pipeline-stage-tags-metadata 2.2293.v6e7193cec599
plain-credentials 199.v9f8e1f741799
scm-api 732.v830c71a_cfed3
script-security 1436.1438.v3dc5ef7d16f2
snakeyaml-api 2.7-152.vc672728cf536
ssh-credentials 372.va_250881b_08cd
structs 362.va_b_695ef4fdf9
variant 70.va_d9f17f859e0
woodstox-core-api 7.3.0-16.v017f30ed004c
workflow-api 1384.vdc05a_48f535f
workflow-basic-steps 1098.v808b_fd7f8cf4
workflow-cps 4400.v300cf4f6cef5
workflow-durable-task-step 1479.v56e587f413a_7
workflow-job 1571.1585.v21fce07cd04d
workflow-multibranch 841.vec5b_9e1806ec
workflow-scm-step 487.v41313a_96b_65d
workflow-step-api 724.v538c2362b_dfb_
workflow-support 1015.v785e5a_b_b_8b_22
```

## Shutdown record (owner item 4)
Evidence preserved in `evidence/jenkins-lab/`: job config XMLs for both pipelines,
full console logs of evidence-pass #3 (SUCCESS) and evidence-fail #1 (FAILURE with
post/always pushes), and the 50-plugin sha256 manifest. VM `to-jenkins` stopped
after capture; the host-side ingestion target (port 8088, scratch instance — NOT
the owner's instance, which is the demo instance on 8090) terminated the same day.
