import io
import unittest

from qlty.qlty_tests import _exit_code


class _Cases(unittest.TestCase):
    def test_pass(self):
        pass

    def test_fail(self):
        self.fail('expected failure for the exit code check')

    def test_skip(self):
        self.skipTest('skipped for the exit code check')


# Kept out of the module's namespace so test discovery does not run them on their own
CASES = (_Cases,)
del _Cases


def _run(*names):
    suite = unittest.TestSuite(CASES[0](name) for name in names)
    return unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)


class ExitCodeTests(unittest.TestCase):
    """The runner's exit code follows `python -m unittest`: 0 OK, 1 failed, 5 no tests ran."""

    def test_passed_run_exits_0(self):
        self.assertEqual(0, _exit_code(_run('test_pass')))

    def test_all_skipped_run_exits_0(self):
        self.assertEqual(0, _exit_code(_run('test_skip')))

    def test_failed_run_exits_1(self):
        self.assertEqual(1, _exit_code(_run('test_pass', 'test_fail', 'test_skip')))

    def test_run_that_could_not_execute_exits_1(self):
        self.assertEqual(1, _exit_code(None))

    def test_run_with_no_tests_exits_5(self):
        self.assertEqual(5, _exit_code(_run()))


if __name__ == '__main__':
    unittest.main()
