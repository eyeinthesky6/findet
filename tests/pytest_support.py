"""Keep pytest-only modules discoverable on a standard-library installation."""

import unittest

try:
    import pytest as pytest
except ModuleNotFoundError as exc:
    if exc.name != "pytest":
        raise
    raise unittest.SkipTest("This module uses pytest fixtures. Run it in the pytest job.") from exc
