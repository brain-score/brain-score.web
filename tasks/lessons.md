# Local lessons

- Do not add `docs/plans` files unless the user explicitly requests them.
- Never commit or push without user authorization for the current change.
- Jenkins uses the populated `web_tests` database through ExistingDatabaseTestRunner.
  Tests must compare operation-specific changes against a baseline instead of
  assuming global table counts start at zero. Verify new tests with unrelated
  existing rows as well as a disposable database.
