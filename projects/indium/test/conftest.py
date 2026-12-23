"""pytest configuration for indium's boot tests.

Registers the repository's `integration` and `unit` markers, so running this
directory's tests on its own does not warn about an unknown mark.
"""


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "integration: boots the guest image or builds a package (slow)")
    config.addinivalue_line(
        "markers", "unit: no guest, no build: runs in well under a second")
