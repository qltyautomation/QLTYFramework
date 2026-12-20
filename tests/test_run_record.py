import io
import json
import logging
import os
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

from qlty.classes.core import run_record


class _Sample(unittest.TestCase):
    def test_pass(self):
        pass

    def test_fail(self):
        self.assertEqual(1, 2, 'one is not two')

    def test_error(self):
        raise RuntimeError('boom with sekret-value-123')

    def test_skip(self):
        self.skipTest('not on this tenant')


class _SkipInSetUp(unittest.TestCase):
    def setUp(self):
        self.skipTest('skipped in setUp')

    def test_never_runs(self):
        pass


class _BrokenClass(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raise ValueError('class set-up failed')

    def test_a(self):
        pass


class _ErrorInSetUp(unittest.TestCase):
    def setUp(self):
        raise RuntimeError('driver did not start')

    def test_b(self):
        pass


class _Interrupted(unittest.TestCase):
    def test_first(self):
        pass

    def test_second(self):
        raise KeyboardInterrupt


# Kept out of the module's namespace so test discovery does not run them on their own
SAMPLES = (_Sample, _SkipInSetUp, _BrokenClass, _Interrupted, _ErrorInSetUp)
del _Sample, _SkipInSetUp, _BrokenClass, _Interrupted, _ErrorInSetUp


def _suite(*names_by_class):
    suite = unittest.TestSuite()
    for cls, names in names_by_class:
        for name in names:
            suite.addTest(cls(name))
    return suite


class RunRecordTests(unittest.TestCase):
    """Runs small in-process suites through RecordingTestResult and reads back what is written."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run_dir = os.path.join(self.tmp.name, 'run 1 · Tenant')
        fake_settings = types.SimpleNamespace(
            ENVIRONMENTS={'STAGING': {'BASE_URL': 'https://x/', 'PASSWORD': 'sekret-value-123'}},
            TOTP_SECRET='JBSWY3DPEHPK3PXP')
        patcher = patch.dict(sys.modules, {'settings': fake_settings, 'local_settings': None})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        self.redactor = run_record.Redactor()
        self.redactor.refresh()
        self.record = run_record.RunRecord(self.redactor)
        self.record.set_run_dir(self.run_dir, 'run 1 · Tenant')
        self.record.set_context(environment='STAGING', command='test_runner.py -p chrome')
        self.record.case_info = lambda test: {'test_case_ids': [11, 12]} if test._testMethodName == 'test_fail' else {}
        run_record.RecordingTestResult.record = self.record
        self.addCleanup(setattr, run_record.RecordingTestResult, 'record', None)

    def _run(self, suite):
        runner = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0,
                                         resultclass=run_record.RecordingTestResult)
        return runner.run(suite)

    def _read(self, *parts):
        with open(os.path.join(self.run_dir, *parts), encoding='utf-8') as opened_file:
            return opened_file.read()

    def test_records_each_outcome_and_writes_files(self):
        sample, skip_in_setup, broken_class, _, error_in_setup = SAMPLES
        result = self._run(_suite((sample, ['test_pass', 'test_fail', 'test_error', 'test_skip']),
                                  (skip_in_setup, ['test_never_runs']),
                                  (broken_class, ['test_a']),
                                  (error_in_setup, ['test_b'])))
        self.record.finish('finished', unittest_result=result)

        data = json.loads(self._read('results.json'))
        statuses = {test['id'].rsplit('.', 2)[-2] + '.' + test['id'].rsplit('.', 1)[-1]
                    if test['kind'] == 'test' else test['id']: test['status'] for test in data['tests']}
        self.assertEqual('passed', statuses['_Sample.test_pass'])
        self.assertEqual('failed', statuses['_Sample.test_fail'])
        self.assertEqual('error', statuses['_Sample.test_error'])
        self.assertEqual('skipped', statuses['_Sample.test_skip'])
        self.assertEqual('skipped', statuses['_SkipInSetUp.test_never_runs'])
        self.assertEqual('error', statuses['_ErrorInSetUp.test_b'])
        fixture = [test for test in data['tests'] if test['kind'] == 'fixture']
        self.assertEqual(1, len(fixture))
        self.assertEqual('error', fixture[0]['status'])
        self.assertIn('class set-up failed', fixture[0]['message'])

        self.assertEqual({'ran': 6, 'passed': 1, 'failed': 1, 'errors': 3, 'skipped': 2,
                          'interrupted': 0, 'running': 0}, data['totals'])
        self.assertEqual('FAILED (failures=1, errors=3, skipped=2)', data['unittest_result'])
        self.assertEqual('finished', data['state'])
        failed = [test for test in data['tests'] if test['status'] == 'failed'][0]
        self.assertEqual([11, 12], failed['test_case_ids'])
        self.assertIn('one is not two', failed['message'])
        self.assertIn('Traceback', failed['message'])

        per_test = json.loads(self._read('_Sample', 'test_fail', 'result.json'))
        self.assertEqual('failed', per_test['status'])
        self.assertEqual('skipped', json.loads(self._read('_SkipInSetUp', 'test_never_runs', 'result.json'))['status'])

        # A test that errors in setUp (so tearDown never makes its folder) still gets one
        self.assertIn('driver did not start',
                      json.loads(self._read('_ErrorInSetUp', 'test_b', 'result.json'))['message'])

        summary = self._read('summary.txt')
        self.assertIn('Result:      FAILED (failures=1, errors=3, skipped=2)', summary)
        self.assertIn('- _Sample.test_fail', summary)
        self.assertIn('C11, C12', summary)
        self.assertIn('not on this tenant', summary)

        # The secret from settings is masked everywhere
        for name in ('results.json', 'summary.txt', os.path.join('_Sample', 'test_error', 'result.json')):
            self.assertNotIn('sekret-value-123', self._read(name))
        self.assertIn('boom with ***', summary)

    def test_interrupt_keeps_what_ran_so_far(self):
        with self.assertRaises(KeyboardInterrupt):
            self._run(_suite((SAMPLES[3], ['test_first', 'test_second'])))
        self.record.finish('interrupted', error='Interrupted (Ctrl-C)')

        data = json.loads(self._read('results.json'))
        self.assertEqual('interrupted', data['state'])
        self.assertEqual(['passed', 'interrupted'], [test['status'] for test in data['tests']])
        self.assertTrue(data['unittest_result'].startswith('INTERRUPTED'))
        self.assertIn('INTERRUPTED (1)', self._read('summary.txt'))

    def test_finish_only_counts_once(self):
        self.record.finish('finished')
        self.record.finish('aborted', error='later exit')
        self.assertEqual('finished', json.loads(self._read('results.json'))['state'])

    def test_tests_with_the_same_id_each_count(self):
        # A module named twice that fails to import: two _FailedTest errors with one id
        name = 'tests.qlty_record_no_such_module'
        suite = unittest.TestLoader().loadTestsFromNames([name, name])
        result = self._run(suite)
        self.record.finish('finished', unittest_result=result)

        data = json.loads(self._read('results.json'))
        self.assertEqual(2, len(data['tests']))
        self.assertEqual(1, len({test['id'] for test in data['tests']}))
        self.assertEqual(2, data['totals']['errors'])
        self.assertEqual('FAILED (errors=2)', data['unittest_result'])
        self.assertIn('errors 2', self._read('summary.txt'))

    def test_a_new_record_ignores_keys_left_by_an_earlier_one(self):
        test = SAMPLES[0]('test_pass')
        self.record.start_test(test)
        self.record.stop_test(test)
        later = run_record.RunRecord(self.redactor)
        other = SAMPLES[0]('test_fail')
        later.start_test(other)
        later.start_test(test)
        self.assertEqual(2, len(later.tests()))


class RunLogTests(unittest.TestCase):

    def test_tee_leaves_log_records_to_the_root_handler(self):
        run_log = run_record.RunLog(lambda text: text)
        tee = run_record.TeeStream(io.StringIO(), run_log)
        handler = logging.StreamHandler(tee)
        logger = logging.getLogger('qlty.test_run_record.tee')
        logger.addHandler(handler)
        logger.propagate = False
        self.addCleanup(logger.removeHandler, handler)
        logger.warning('from a handler')
        tee.write('from unittest\n')
        self.assertEqual(['from unittest\n'], run_log._buffer)
        self.assertIn('from a handler', tee.original.getvalue())

    def test_holds_output_until_attached_and_masks_secrets(self):
        with patch.dict(sys.modules, {'settings': types.SimpleNamespace(SLACK={'SLACK_AUTH_TOKEN': 'xoxb-abcdef'})}):
            redactor = run_record.Redactor()
            redactor.refresh()
        with tempfile.TemporaryDirectory() as tmp:
            run_log = run_record.RunLog(redactor)
            run_log.write('before token xoxb-abcdef\n')
            path = os.path.join(tmp, 'run.log')
            run_log.attach(path)
            run_log.write('after\n')
            run_log.close()
            run_log.write('ignored after close\n')
            with open(path, encoding='utf-8') as opened_file:
                self.assertEqual('before token ***\nafter\n', opened_file.read())


if __name__ == '__main__':
    unittest.main()
