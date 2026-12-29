# Tests: no new test by default

A default: the project's own instructions or the brief win where they differ.

- Add no new test with a change, and none just to prove that a fix happened. The user's own
  trial verifies a fix; say in the report what to try.
- The exception is a regression the user has hit twice: cover it with one cheap unit-level check.
- Existing tests stay and still run. When intended behaviour changes, update the tests that
  describe it; never weaken or delete one to make it pass.
