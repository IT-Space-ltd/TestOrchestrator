"""Break-glass invariant tests."""
import pytest

from testorchestrator.sso_guard import BreakGlassError, assert_not_orphaned


class TestBreakGlassInvariant:
    def test_enforce_with_zero_local_admins_refused(self):
        with pytest.raises(BreakGlassError, match="orphan"):
            assert_not_orphaned(0, enforce_sso=True)

    def test_enforce_with_one_local_admin_allowed(self):
        assert_not_orphaned(1, enforce_sso=True)  # no raise

    def test_non_enforce_always_allowed(self):
        assert_not_orphaned(0, enforce_sso=False)  # no raise

    def test_exactly_one_is_the_boundary(self):
        # zero refuses, one passes — the invariant is a floor not a target
        with pytest.raises(BreakGlassError):
            assert_not_orphaned(0, enforce_sso=True)
        assert_not_orphaned(1, enforce_sso=True)
