"""pytest plugin: pytest's own collection warnings fail the run (AGAST #5011).

A full ritz0 unit run on main printed 12 warnings, all of them pytest
complaining about the suite's own shape:

- PytestCollectionWarning: a `Test*` class pytest could not collect
  (`TestBuildError` in test_runner.py, an Exception, so it has an
  `__init__`).  The class was renamed to `BuildFailedError`.
- PytestRemovedIn10Warning: `@pytest.mark.parametrize` handed a generator
  (`_cases()` in two test modules), which pytest 10 will reject.  Both now
  build a list.

Each was harmless on its own, and each would have gone on printing until the
warnings summary was too long for anyone to read (the Ghost Doctrine: a
warning is a bug).  This plugin makes both classes errors, so the next one
fails the run that adds it.  It is a plugin, not a `filterwarnings` ini line,
because neither ritz0/ nor projects/ritz has a pytest ini (tools/pytest.ini
says why), and so test_warnings_gate.py can load it in a nested session
with `-p warnings_gate`.

Loaded by ritz0/conftest.py and tools/conftest.py (`pytest_plugins`).
"""

# `error::<class>` filters, applied to every test and to collection.  These
# are pytest's own warning classes: a run's third-party warnings are a
# separate question, not settled here.
ERRORS = (
    "error::pytest.PytestCollectionWarning",
    "error::pytest.PytestRemovedIn10Warning",
)


def pytest_configure(config):
    for line in ERRORS:
        config.addinivalue_line("filterwarnings", line)
