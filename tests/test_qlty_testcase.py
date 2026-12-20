import io
import unittest
from unittest.mock import MagicMock, patch

from qlty.classes.core import qlty_testcase
from qlty.classes.core.qlty_testcase import QLTYTestCase


def _sample_tests():
    """
    The test classes the checks below run. They are built here, not at module level, so that
    test discovery does not collect them and run them against a real driver.
    """

    class Skips(QLTYTestCase):
        """Like a test that only applies to one tenant: its own setUp skips after the driver exists."""

        def setUp(self):
            super().setUp()
            self.skipTest('not on this tenant')

        def test_something(self):
            pass

    class FailsInSetUp(QLTYTestCase):
        """Like a test whose sign-in fails: its own setUp raises after the driver exists."""

        def setUp(self):
            super().setUp()
            raise AssertionError('Logging in did not leave /sign-in')

        def test_something(self):
            pass

    class Passes(QLTYTestCase):

        def test_something(self):
            pass

    class SkipsInBody(QLTYTestCase):

        def test_something(self):
            self.skipTest('nothing to check today')

    return {'skips': Skips, 'fails in setUp': FailsInSetUp, 'passes': Passes, 'skips in body': SkipsInBody}


class DriverCleanupTests(unittest.TestCase):
    """
    Unit tests for QLTYTestCase closing its drivers. unittest calls tearDown only when setUp
    finished, so a test whose own setUp skips or fails after the driver was created used to
    leave its browser running: the drivers are now also closed in a cleanup.

    The driver is a mock, and so are the reporter and the functions that write a test's logs
    and screenshot to disk.
    """

    def setUp(self):
        self.driver = MagicMock(name='driver')
        self.reporter = MagicMock(name='test_reporter')
        self.reporter.test_results = {}
        self.reporter.was_skipped.side_effect = \
            lambda test: any(skipped is test for skipped, _ in test._outcome.result.skipped)
        for name, replacement in (
                ('initialize_driver', lambda test, platform, force_driver_creation=True: test.drivers.append(self.driver)),
                ('test_reporter', self.reporter),
                ('dump_test_results', MagicMock(name='dump_test_results', return_value='/results/Class/test')),
                ('dump_logs', MagicMock(name='dump_logs')),
                ('dump_screenshot', MagicMock(name='dump_screenshot'))):
            patcher = patch.object(qlty_testcase, name, replacement)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)

    def _run(self, which):
        return unittest.TextTestRunner(stream=io.StringIO()).run(
            unittest.TestLoader().loadTestsFromTestCase(_sample_tests()[which]))

    def test_a_skip_in_setup_closes_the_driver(self):
        result = self._run('skips')

        self.assertEqual(len(result.skipped), 1)
        self.driver.quit.assert_called_once_with()
        # Nothing ran, so there is nothing worth saving
        self.dump_test_results.assert_not_called()
        self.dump_screenshot.assert_not_called()

    def test_a_failure_in_setup_closes_the_driver_and_keeps_its_evidence(self):
        result = self._run('fails in setUp')

        self.assertEqual(len(result.failures), 1)
        self.driver.quit.assert_called_once_with()
        # tearDown, which normally saves these, never ran
        self.dump_logs.assert_called_once_with('/results/Class/test', self.driver)
        self.dump_screenshot.assert_called_once()

    def test_a_test_that_ran_closes_its_driver_once(self):
        result = self._run('passes')

        self.assertTrue(result.wasSuccessful())
        # tearDown closed it; the cleanup must not close it again
        self.driver.quit.assert_called_once_with()
        self.dump_test_results.assert_called_once()
        self.reporter.add_test_case_result.assert_called_once()

    def test_a_skip_in_the_test_body_still_goes_through_teardown(self):
        self._run('skips in body')

        self.driver.quit.assert_called_once_with()
        self.reporter.add_test_case_result.assert_called_once()

    def test_a_driver_that_will_not_close_does_not_break_the_run(self):
        self.driver.quit.side_effect = RuntimeError('the browser is already gone')

        result = self._run('skips')

        # The skip is still a skip: the cleanup's own trouble is logged, not raised
        self.assertEqual((len(result.skipped), len(result.errors)), (1, 0))


if __name__ == "__main__":
    unittest.main()
