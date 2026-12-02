# Deferred metadata publication

- [x] Confirm the production failure and review the existing import rules.
- [x] Agree to publish registered models and retain unregistered models for retry.
- [x] Preserve schema, identity, bootstrap, and repository validation during partial publication.
- [x] Persist deferred files and identifiers independently of the discovery cursor.
- [x] Retry deferred files after registration without duplicate revisions.
- [x] Verify publication and synchronization on disposable PostgreSQL.
      All 232 tests from the metadata CI suite passed; no migration changes.
      Actual PR 2673 payload: 636 initial publications, 45 deferred models across
      28 files, then 681 publications and 681 revisions after local registration.
- [x] Review the diff and report deployment status.
      Independent review completed. Added regression tests for newer partial
      publications and identity preservation. No production changes, commits,
      or pushes for this task.

## Production deployment, 2026-11-13

- [x] Confirm merged PR #586 and deployment target with `eb list`.
- [x] Deploy merge commit `2100c78c` to `Brain-score-web-prod-updated`
      (`e-j3bcpswe3u`), version `metadata-defer-prod-2100c78c-20261113`.
- [x] Confirm EB Ready/Green and HTTP 200 from the homepage and both leaderboards.
- [x] Run the normal synchronization command under its existing flock.
- [x] Verify 636 production publications and revisions for vision PR #2673,
      with 45 models across 28 files retained in Redis for retry.
- [x] Verify CloudWatch `RunSuccessful=1` at 16:12 UTC.
