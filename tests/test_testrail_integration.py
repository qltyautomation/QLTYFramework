import unittest
from unittest.mock import MagicMock, patch

import requests

from qlty.classes.core.test_runner_utils import TestRunnerUtils
from qlty.classes.integrations.testrail_integration import TestRailIntegration


def _result(status, case_ids, message='', results_dir=None):
    return {'status': status, 'test_case_ids': case_ids, 'message': message,
            'duration': None, 'results_dir': results_dir}


class OnRunEndTests(unittest.TestCase):
    """
    Unit tests for TestRailIntegration.on_run_end: results go in batches, skipped tests
    stay untested, and a failed test's other cases link to its first one.

    The class is instantiated via __new__ to skip __init__, which reads settings.TESTRAIL;
    every TestRail call is a mock.
    """

    def setUp(self):
        self.integration = TestRailIntegration.__new__(TestRailIntegration)
        self.integration.base_url = 'https://example.testrail.io'
        self.integration.create_test_run = MagicMock(return_value={'id': 29})
        self.integration.get_test_ids = MagicMock(return_value={101: 9001, 102: 9002, 201: 9003})
        self.integration.add_results_for_cases = MagicMock(
            side_effect=lambda run_id, batch: [{'id': 500 + n} for n in range(len(batch))])
        self.integration.add_result_for_case = MagicMock(return_value={'id': 700})
        self.integration.add_attachment_to_result = MagicMock()
        self.integration.add_attachment_to_run = MagicMock()
        config = patch('qlty.classes.integrations.testrail_integration.config')
        self.config = config.start()
        self.config.REPORT_ON_FAIL = True
        self.addCleanup(config.stop)

    def _run(self, test_results):
        self.integration.on_run_end(test_results, 'run-id', 10)
        return [result for call in self.integration.add_results_for_cases.call_args_list
                for result in call.args[1]]

    def test_posts_every_result_in_one_request(self):
        posted = self._run({'TestA': {'test_one': _result('passed', [101, 102]),
                                      'test_two': _result('passed', [201])}})

        self.assertEqual(self.integration.add_results_for_cases.call_count, 1)
        self.assertEqual([(r['case_id'], r['status_id']) for r in posted], [(101, 1), (102, 1), (201, 1)])
        self.assertEqual(posted[0]['comment'], 'Test: TestA.test_one')
        self.integration.add_result_for_case.assert_not_called()

    def test_skipped_tests_are_left_untested(self):
        # TestRail answers 400 to a result with status "untested"
        posted = self._run({'TestA': {'test_ran': _result('passed', [101]),
                                      'test_skipped': _result('untested', [102])}})

        self.assertEqual([r['case_id'] for r in posted], [101])

    def test_a_failure_wins_for_a_case_two_tests_share(self):
        # TestRail shows the last result posted for a case. Case 101 is checked in part by each
        # test: the pass of the second must not be posted over the failure of the first.
        posted = self._run({'TestA': {'test_first_half': _result('failed', [101], 'AssertionError: wrong title'),
                                      'test_second_half': _result('passed', [101, 102])}})

        self.assertEqual([(r['case_id'], r['status_id']) for r in posted], [(101, 5), (102, 1)])
        self.assertIn('TestA.test_first_half', posted[0]['comment'])

    def test_a_failure_wins_whichever_test_ran_first(self):
        posted = self._run({'TestA': {'test_first_half': _result('passed', [101, 102])},
                            'TestB': {'test_second_half': _result('failed', [101], 'AssertionError: wrong title')}})

        self.assertEqual([(r['case_id'], r['status_id']) for r in posted], [(102, 1), (101, 5)])

    def test_a_shared_case_that_passed_in_both_is_posted_for_both(self):
        posted = self._run({'TestA': {'test_first_half': _result('passed', [101]),
                                      'test_second_half': _result('passed', [101])}})

        self.assertEqual([(r['case_id'], r['status_id']) for r in posted], [(101, 1), (101, 1)])

    def test_a_failed_tests_other_cases_link_to_its_first(self):
        posted = self._run({'TestA': {'test_one': _result('failed', [101, 102], 'AssertionError: no')}})

        self.assertEqual(posted[0]['comment'], 'Test: TestA.test_one\n\nAssertionError: no')
        self.assertIn('[Screenshots and logs attached here](https://example.testrail.io/index.php?/tests/view/9001)',
                      posted[1]['comment'])

    def test_attachments_go_to_the_failed_tests_first_result(self):
        with patch('qlty.classes.integrations.testrail_integration.os.path') as path:
            path.join.side_effect = lambda *parts: '/'.join(parts)
            path.exists.return_value = True
            path.getsize.return_value = 1
            self._run({'TestA': {'test_pass': _result('passed', [101]),
                                 'test_fail': _result('failed', [102, 201], results_dir='/r')}})

        attached = {call.args for call in self.integration.add_attachment_to_result.call_args_list}
        # test_fail's results are the 2nd and 3rd sent (ids 501, 502): attachments go to 501 only
        self.assertEqual(attached, {(501, '/r/screenshot.png'), (501, '/r/system.log'), (501, '/r/page_source.txt')})

    def test_large_runs_are_sent_in_batches(self):
        self.integration.RESULTS_BATCH_SIZE = 2
        posted = self._run({'TestA': {'test_one': _result('passed', [1, 2, 3, 4, 5])}})

        self.assertEqual([len(call.args[1]) for call in self.integration.add_results_for_cases.call_args_list],
                         [2, 2, 1])
        self.assertEqual([r['case_id'] for r in posted], [1, 2, 3, 4, 5])

    def test_a_rejected_batch_is_posted_one_by_one(self):
        self.integration.add_results_for_cases.side_effect = requests.exceptions.HTTPError('400')
        self._run({'TestA': {'test_one': _result('passed', [101, 102])}})

        self.assertEqual([call.args[1] for call in self.integration.add_result_for_case.call_args_list], [101, 102])

    def test_no_links_when_the_runs_tests_cant_be_read(self):
        self.integration.get_test_ids.side_effect = requests.exceptions.HTTPError('500')
        posted = self._run({'TestA': {'test_one': _result('failed', [101, 102])}})

        self.assertEqual(len(posted), 2)
        self.assertNotIn('attached here', posted[1]['comment'])


class StatusIdTests(unittest.TestCase):

    def test_names_and_ids(self):
        self.assertEqual(TestRailIntegration.status_id('passed'), 1)
        self.assertEqual(TestRailIntegration.status_id('FAILED'), 5)
        self.assertEqual(TestRailIntegration.status_id('unknown'), 3)
        self.assertEqual(TestRailIntegration.status_id(4), 4)


class SplitTestNamesTests(unittest.TestCase):

    def test_one_name(self):
        self.assertEqual(TestRunnerUtils.split_test_names('TestLogin'), ['TestLogin'])

    def test_several_names(self):
        self.assertEqual(TestRunnerUtils.split_test_names('TestLogin, TestSignUp.test_valid,'),
                         ['TestLogin', 'TestSignUp.test_valid'])


if __name__ == "__main__":
    unittest.main()
