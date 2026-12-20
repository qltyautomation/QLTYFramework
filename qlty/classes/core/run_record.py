"""
Per-run record of a QLTY test run, kept in the run's own results folder
(``test_results/<TEST_RUN_ID>/``) so a run's outcome can be read from disk afterwards:

- ``run.log``       every line the run printed (logger output, unittest's stderr, stdout)
- ``results.json``  machine-readable record: run times, environment, command-line options,
                    totals and each test's status, duration, case IDs and message
- ``summary.txt``   the totals, unittest's last line (OK / FAILED (...)) and each failed,
                    errored or skipped test with its message
- ``<Class>/<method>/result.json``  that one test's status

results.json and summary.txt are rewritten after every test (atomically), so an interrupted
or killed run still leaves what was known up to that point. Values of secret-looking
settings (passwords, tokens, API keys, TOTP seeds, card data) are masked in all of them.
"""
# Native libraries
import datetime
import json
import logging
import os
import re
import sys
import threading
import time
import unittest

#: File names written into the run folder
LOG_FILE_NAME = 'run.log'
RESULTS_FILE_NAME = 'results.json'
SUMMARY_FILE_NAME = 'summary.txt'
TEST_RESULT_FILE_NAME = 'result.json'

#: Mask written in place of a secret value
REDACTED = '***'
#: A settings key (or any key above it) matching this marks its values as secret
_SECRET_KEY_PATTERN = re.compile(
    r'PASS|TOKEN|SECRET|API_?KEY|ACCESS_?KEY|PRIVATE|TOTP|OTP|CREDENTIAL|COOKIE|SESSION|CARD|CVC|CVV',
    re.IGNORECASE)
#: Shorter values are not masked: masking a 3-character value would garble unrelated text
_MIN_SECRET_LENGTH = 6

#: Statuses a test can end with
PASSED = 'passed'
FAILED = 'failed'
ERROR = 'error'
SKIPPED = 'skipped'
EXPECTED_FAILURE = 'expected_failure'
UNEXPECTED_SUCCESS = 'unexpected_success'
RUNNING = 'running'
INTERRUPTED = 'interrupted'

# Worse statuses win when a test reports more than once (e.g. a failure, then a tearDown error)
_STATUS_RANK = {RUNNING: 0, PASSED: 1, EXPECTED_FAILURE: 1, SKIPPED: 2, UNEXPECTED_SUCCESS: 3,
                FAILED: 4, ERROR: 5, INTERRUPTED: 6}


def _now():
    return datetime.datetime.now().astimezone()


def _iso(moment):
    return moment.isoformat(timespec='seconds') if moment else None


def _readable_duration(seconds):
    seconds = int(seconds or 0)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return '{}h {}m {}s'.format(hours, minutes, secs)
    if minutes:
        return '{}m {}s'.format(minutes, secs)
    return '{}s'.format(secs)


def _atomic_write(path, text):
    """Writes `text` to `path` through a temp file, so a reader never sees half a file."""
    tmp_path = '{}.{}.tmp'.format(path, os.getpid())
    with open(tmp_path, 'w', encoding='utf-8') as opened_file:
        opened_file.write(text)
    os.replace(tmp_path, path)


class Redactor:
    """
    Masks the values of secret-looking settings in text. The secrets are collected from the
    project's `settings` module (and `local_settings`, if loaded) and from environment
    variables, by key name: see _SECRET_KEY_PATTERN.
    """

    def __init__(self):
        self._secrets = []

    def refresh(self):
        """Re-reads the secret values (settings can gain some while arguments are parsed)."""
        found = set()
        for module_name in ('settings', 'local_settings'):
            module = sys.modules.get(module_name)
            if module is None:
                continue
            for name in dir(module):
                if name.isupper():
                    self._collect(getattr(module, name, None), bool(_SECRET_KEY_PATTERN.search(name)), found)
        for name, value in os.environ.items():
            if _SECRET_KEY_PATTERN.search(name):
                self._collect(value, True, found)
        # Longest first, so a secret that contains another is masked whole
        self._secrets = sorted(found, key=len, reverse=True)

    def _collect(self, value, secret, found, depth=0):
        if depth > 8:
            return
        if isinstance(value, dict):
            for key, item in value.items():
                self._collect(item, secret or bool(_SECRET_KEY_PATTERN.search(str(key))), found, depth + 1)
        elif isinstance(value, (list, tuple, set)):
            for item in value:
                self._collect(item, secret, found, depth + 1)
        elif secret and isinstance(value, (str, int)) and not isinstance(value, bool):
            text = str(value)
            if len(text) >= _MIN_SECRET_LENGTH:
                found.add(text)

    def __call__(self, text):
        if not text or not self._secrets:
            return text
        for secret in self._secrets:
            if secret in text:
                text = text.replace(secret, REDACTED)
        return text

    def data(self, value):
        """Masks secrets in every string of a JSON-ready structure."""
        if isinstance(value, str):
            return self(value)
        if isinstance(value, dict):
            return {key: self.data(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self.data(item) for item in value]
        return value


class RunLog:
    """
    Collects a run's console output into the run folder's run.log. Output written before the
    run folder is known (argument parsing, integration checks) is held in memory and written
    out by attach(). Every write is flushed, so the file is complete up to the last line even
    if the process is killed.
    """

    def __init__(self, redactor):
        self._redact = redactor
        self._lock = threading.RLock()
        self._buffer = []
        self._file = None
        self._closed = False
        self.path = None

    def write(self, text):
        if not text or self._closed:
            return
        with self._lock:
            if self._file is None:
                self._buffer.append(text)
            else:
                self._file.write(self._redact(text))
                self._file.flush()

    def flush(self):
        with self._lock:
            if self._file is not None:
                self._file.flush()

    def attach(self, path):
        """Starts writing to `path`, first writing out everything held so far."""
        with self._lock:
            if self._file is not None or self._closed:
                return
            self._file = open(path, 'a', encoding='utf-8')
            self.path = path
            self._file.write(self._redact(''.join(self._buffer)))
            self._file.flush()
            self._buffer = []

    def close(self):
        with self._lock:
            self._closed = True
            if self._file is not None:
                self._file.close()


class TeeStream:
    """Writes to both the original stream and the run log."""

    def __init__(self, original, run_log):
        self.original = original
        self.run_log = run_log
        self._active = True

    def write(self, data):
        written = self.original.write(data)
        # Log records reach the run log through the root logger's handler, in plain text; a
        # logging handler that writes to this stream (a colored console handler created after
        # capture started) would otherwise add every record a second time
        if self._active and sys._getframe(1).f_globals.get('__name__') != 'logging':
            self.run_log.write(data)
        return written

    def flush(self):
        self.original.flush()
        if self._active:
            self.run_log.flush()

    def stop(self):
        """Stop writing to the run log."""
        self._active = False

    def __getattr__(self, name):
        # isatty(), fileno(), encoding... come from the original stream
        return getattr(self.original, name)


def start_capture(redactor):
    """
    Starts copying all console output (root logger records, stderr, stdout) into a RunLog.

    :return: (RunLog, stop function). The stop function is safe to call more than once.
    """
    run_log = RunLog(redactor)
    handler = logging.StreamHandler(run_log)
    handler.setFormatter(logging.Formatter(
        '%(asctime)s - %(levelname)s | :%(name)s:%(message)s', datefmt='%m/%d %H:%M:%S'))
    logging.getLogger().addHandler(handler)

    stderr_tee = TeeStream(sys.stderr, run_log)
    stdout_tee = TeeStream(sys.stdout, run_log)
    sys.stderr = stderr_tee
    sys.stdout = stdout_tee
    stopped = []

    def stop():
        if stopped:
            return
        stopped.append(True)
        for tee, name in ((stderr_tee, 'stderr'), (stdout_tee, 'stdout')):
            tee.stop()
            if getattr(sys, name) is tee:
                setattr(sys, name, tee.original)
        logging.getLogger().removeHandler(handler)
        handler.close()
        run_log.close()

    return run_log, stop


class RunRecord:
    """
    What is known about one test run: its context, and each test's outcome as it ends.
    Writes results.json, summary.txt and each test's result.json into the run folder.
    """

    def __init__(self, redactor):
        self.redact = redactor
        self.run_dir = None
        self.run_id = None
        self.state = RUNNING
        self.error = None
        self.started_at = _now()
        self.ended_at = None
        self.context = {}
        self.unittest_result = None
        self.case_info = lambda test: {}
        self._tests = {}
        self._order = []
        self._held_keys = {}
        self._lock = threading.RLock()

    # -- set-up --------------------------------------------------------------------------

    def set_run_dir(self, run_dir, run_id):
        self.run_dir = run_dir
        self.run_id = run_id
        os.makedirs(run_dir, exist_ok=True)

    def set_context(self, **context):
        self.context.update(context)

    # -- test outcomes (called by RecordingTestResult) -----------------------------------

    def _entry(self, test):
        # One entry per test object, not per id: unittest can run several tests with the same id
        # (a module named twice in -t that fails to import gives two _FailedTest errors), and
        # each must count. The key is stored on the object, since unittest frees finished tests
        # and Python reuses their id() values.
        tag = getattr(test, '_qlty_record_key', None)
        # A tag is (record, key): a tag left by another record (an earlier run) does not count
        key = tag[1] if isinstance(tag, tuple) and tag[0] is self else None
        if key is None:
            held = self._held_keys.get(id(test))
            key = held[1] if held and held[0] is test else None
        entry = self._tests.get(key) if key is not None else None
        if entry is None:
            key = len(self._order)
            try:
                test._qlty_record_key = (self, key)
            except AttributeError:
                # Cannot be tagged: keep a reference, so its id() is not reused while held
                self._held_keys[id(test)] = (test, key)
            test_id = test.id()
            is_fixture = not isinstance(test, unittest.TestCase)
            entry = {
                'id': test_id,
                'class': None if is_fixture else test.__class__.__qualname__,
                'method': None if is_fixture else getattr(test, '_testMethodName', None),
                'kind': 'fixture' if is_fixture else 'test',
                'status': RUNNING,
                'started_at': None,
                'ended_at': None,
                'duration_seconds': None,
                'test_case_ids': [],
                'feature': None,
                'message': '',
                'results_dir': None,
                '_start': None,
            }
            self._tests[key] = entry
            self._order.append(key)
        return entry

    def start_test(self, test):
        with self._lock:
            entry = self._entry(test)
            entry['started_at'] = _iso(_now())
            entry['_start'] = time.monotonic()
            # results.json also shows which test is running now
            self.write()

    def add_outcome(self, test, status, message=''):
        with self._lock:
            entry = self._entry(test)
            if _STATUS_RANK[status] >= _STATUS_RANK[entry['status']]:
                entry['status'] = status
            if message:
                entry['message'] = (entry['message'] + '\n' + message).strip('\n') if entry['message'] else message
            if entry['kind'] == 'fixture':
                # setUpClass / setUpModule errors never reach stop_test
                entry['ended_at'] = _iso(_now())
                self.write()

    def stop_test(self, test):
        with self._lock:
            entry = self._entry(test)
            entry['ended_at'] = _iso(_now())
            if entry['_start'] is not None:
                entry['duration_seconds'] = round(time.monotonic() - entry['_start'], 1)
            # A test still 'running' here reported no outcome: unittest was interrupted inside it
            # (KeyboardInterrupt). finish() marks it as interrupted.
            try:
                info = self.case_info(test) or {}
            except Exception:
                info = {}
            entry['test_case_ids'] = list(info.get('test_case_ids') or [])
            entry['feature'] = info.get('feature_name') or None
            self._write_test_result(entry)
            self.write()

    def _write_test_result(self, entry):
        if not self.run_dir or entry['kind'] != 'test':
            return
        try:
            test_dir = os.path.join(self.run_dir, entry['class'], entry['method'])
            os.makedirs(test_dir, exist_ok=True)
            entry['results_dir'] = test_dir
            _atomic_write(os.path.join(test_dir, TEST_RESULT_FILE_NAME),
                          json.dumps(self.redact.data(self._public(entry)), indent=2) + '\n')
        except Exception as error:
            sys.__stderr__.write('QLTY could not write the result of {}: {}\n'.format(entry['id'], error))

    # -- end of run ----------------------------------------------------------------------

    def finish(self, state, unittest_result=None, error=None):
        """
        Marks the run as ended and writes the files. Only the first call counts, so a later
        handler (e.g. for the SystemExit that follows) cannot overwrite the real outcome.
        """
        with self._lock:
            if self.ended_at is not None:
                return
            self.state = state
            self.error = error
            self.ended_at = _now()
            if unittest_result is not None:
                self.unittest_result = unittest_result
            # Tests that never reported an outcome did not get to finish
            for entry in self._tests.values():
                if entry['status'] == RUNNING:
                    entry['status'] = INTERRUPTED
                    entry['ended_at'] = entry['ended_at'] or _iso(self.ended_at)
                    self._write_test_result(entry)
            self.write()

    # -- output --------------------------------------------------------------------------

    @staticmethod
    def _public(entry):
        return {key: value for key, value in entry.items() if not key.startswith('_')}

    def tests(self):
        return [self._public(self._tests[key]) for key in self._order]

    def totals(self):
        tests = self.tests()
        count = lambda *statuses: sum(1 for test in tests if test['status'] in statuses)
        return {
            'ran': sum(1 for test in tests if test['kind'] == 'test'),
            'passed': count(PASSED, EXPECTED_FAILURE),
            'failed': count(FAILED, UNEXPECTED_SUCCESS),
            'errors': count(ERROR),
            'skipped': count(SKIPPED),
            'interrupted': count(INTERRUPTED),
            'running': count(RUNNING),
        }

    def unittest_line(self):
        """unittest's own last line: OK / FAILED (failures=1, errors=2, skipped=3) / NO TESTS RAN."""
        result = self.unittest_result
        if self.state == INTERRUPTED:
            prefix = 'INTERRUPTED'
        elif self.state != 'finished' or result is None:
            prefix = self.state.upper()
        elif result.testsRun == 0 and not result.skipped:
            return 'NO TESTS RAN'
        else:
            prefix = 'OK' if result.wasSuccessful() else 'FAILED'
        if result is None:
            totals = self.totals()
            counts = [('failures', totals['failed']), ('errors', totals['errors']),
                      ('skipped', totals['skipped'])]
        else:
            counts = [('failures', len(result.failures)), ('errors', len(result.errors)),
                      ('skipped', len(result.skipped)),
                      ('expected failures', len(result.expectedFailures)),
                      ('unexpected successes', len(result.unexpectedSuccesses))]
        infos = ['{}={}'.format(name, number) for name, number in counts if number]
        return '{} ({})'.format(prefix, ', '.join(infos)) if infos else prefix

    def to_dict(self):
        ended = self.ended_at
        duration = ((ended or _now()) - self.started_at).total_seconds()
        return {
            'run_id': self.run_id,
            'state': self.state,
            'error': self.error,
            'started_at': _iso(self.started_at),
            'ended_at': _iso(ended),
            'duration_seconds': round(duration, 1),
            'unittest_result': self.unittest_line(),
            'totals': self.totals(),
            **self.context,
            'files': {'log': LOG_FILE_NAME, 'summary': SUMMARY_FILE_NAME},
            'tests': self.tests(),
        }

    def summary_text(self):
        data = self.to_dict()
        totals = data['totals']
        lines = [
            'QLTY run: {}'.format(data['run_id']),
            'State:       {}{}'.format(data['state'], ' - {}'.format(data['error']) if data['error'] else ''),
            'Started:     {}'.format(data['started_at']),
            'Ended:       {}'.format(data['ended_at'] or '(still running)'),
            'Duration:    {}'.format(_readable_duration(data['duration_seconds'])),
        ]
        if data.get('environment'):
            lines.append('Environment: {}{}'.format(
                data['environment'], ' ({})'.format(data['base_url']) if data.get('base_url') else ''))
        if data.get('command'):
            lines.append('Command:     {}'.format(data['command']))
        total_line = 'ran {ran}, passed {passed}, failed {failed}, errors {errors}, skipped {skipped}'.format(**totals)
        if totals['interrupted']:
            total_line += ', interrupted {}'.format(totals['interrupted'])
        if totals['running']:
            total_line += ', running {}'.format(totals['running'])
        lines += ['Totals:      {}'.format(total_line),
                  'Result:      {}'.format(data['unittest_result'])]
        if data.get('exit_code') is not None:
            lines.append('Exit code:   {}'.format(data['exit_code']))
        lines.append('Log:         {}'.format(LOG_FILE_NAME))

        sections = [('FAILED', (FAILED, UNEXPECTED_SUCCESS)), ('ERROR', (ERROR,)),
                    ('INTERRUPTED', (INTERRUPTED,)), ('SKIPPED', (SKIPPED,))]
        for title, statuses in sections:
            tests = [test for test in data['tests'] if test['status'] in statuses]
            if not tests:
                continue
            lines += ['', '{} ({})'.format(title, len(tests))]
            for test in tests:
                name = '{}.{}'.format(test['class'], test['method']) if test['kind'] == 'test' else test['id']
                details = []
                if test['duration_seconds'] is not None:
                    details.append('{}s'.format(test['duration_seconds']))
                if test['test_case_ids']:
                    details.append(', '.join('C{}'.format(case_id) for case_id in test['test_case_ids']))
                lines.append('- {}{}'.format(name, '  [{}]'.format(' | '.join(details)) if details else ''))
                for message_line in (test['message'] or '').rstrip().splitlines():
                    lines.append('    {}'.format(message_line))
        return '\n'.join(lines) + '\n'

    def write(self):
        """(Re)writes results.json and summary.txt. Never raises: a run must not fail over its record."""
        if not self.run_dir:
            return
        with self._lock:
            try:
                _atomic_write(os.path.join(self.run_dir, RESULTS_FILE_NAME),
                              json.dumps(self.redact.data(self.to_dict()), indent=2, default=str) + '\n')
                _atomic_write(os.path.join(self.run_dir, SUMMARY_FILE_NAME), self.redact(self.summary_text()))
            except Exception as error:
                sys.__stderr__.write('QLTY could not write the run record: {}\n'.format(error))


class RecordingTestResult(unittest.TextTestResult):
    """TextTestResult that also tells the run's RunRecord about each test as it happens."""

    #: Set by qlty_tests before the run starts
    record = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.record:
            # Known to the record even if the run is interrupted before run() returns
            self.record.unittest_result = self

    def startTest(self, test):
        super().startTest(test)
        if self.record:
            self.record.start_test(test)

    def stopTest(self, test):
        super().stopTest(test)
        if self.record:
            self.record.stop_test(test)

    def _add(self, test, status, err=None, message=''):
        if self.record:
            if err is not None:
                message = self._exc_info_to_string(err, test)
            self.record.add_outcome(test, status, message)

    def addSuccess(self, test):
        super().addSuccess(test)
        self._add(test, PASSED)

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._add(test, FAILED, err)

    def addError(self, test, err):
        super().addError(test, err)
        self._add(test, ERROR, err)

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self._add(test, SKIPPED, message=reason)

    def addExpectedFailure(self, test, err):
        super().addExpectedFailure(test, err)
        self._add(test, EXPECTED_FAILURE, err)

    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self._add(test, UNEXPECTED_SUCCESS, message='Unexpected success')

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is not None and self.record:
            status = FAILED if issubclass(err[0], test.failureException) else ERROR
            self.record.add_outcome(test, status, '{}\n{}'.format(subtest, self._exc_info_to_string(err, test)))
