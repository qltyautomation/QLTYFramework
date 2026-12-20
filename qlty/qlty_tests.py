# Native libraries
import time
import os
import sys
import unittest
# Project libraries
from qlty.classes.core.test_runner_utils import TestRunnerUtils
from qlty.classes.core.test_reporter import TestReporter
from qlty.classes.core import run_record
from qlty.utilities.utils import setup_logger
import settings
import qlty.config as config
from qlty.utilities.argument_parser import QLTYArgumentParser


# Instance for collecting test case results
test_reporter = TestReporter()
# Logging instance for console output
logger = setup_logger(__name__, settings.DEBUG_LEVEL)
# Log capture state (initialized in _setup)
_log_path = None
_stop_capture = lambda: None
# Per-run record written to the run's results folder (initialized in _setup)
_record = None


def _setup():
    global _log_path, _stop_capture, _record
    # Start capturing console output first; it is held in memory until the run folder is known
    redactor = run_record.Redactor()
    _record = run_record.RunRecord(redactor)
    run_log, _stop_capture = run_record.start_capture(redactor)

    logger.info('Initializing test execution session')

    # Reset reporter state so a second qlty() call in the same process starts clean
    test_reporter.test_results = {}
    test_reporter.external_case_ids = {}

    logger.info('Processing command line parameters')
    QLTYArgumentParser()
    # Argument parsing can add credentials to settings (auto-generated environments)
    redactor.refresh()

    # Generate unique identifier for this test session
    settings.TEST_RUN_ID = TestRunnerUtils.generate_test_run_id()

    try:
        # Register lifecycle integrations and validate their config
        # (an integration's on_run_start may still rename the run, e.g. add a tenant name)
        _register_integrations()
    finally:
        # The run's name is final now: keep the log, results and summary in its own folder
        _start_run_record(run_log)


def _start_run_record(run_log):
    """Points the run log and the run record at this run's own results folder."""
    global _log_path
    run_dir = os.path.join(os.getcwd(), 'test_results', settings.TEST_RUN_ID)
    _record.set_run_dir(run_dir, settings.TEST_RUN_ID)
    _log_path = os.path.join(run_dir, run_record.LOG_FILE_NAME)
    run_log.attach(_log_path)
    environment = settings.ENVIRONMENTS.get(config.CURRENT_ENVIRONMENT, {}) \
        if isinstance(getattr(settings, 'ENVIRONMENTS', None), dict) else {}
    project = getattr(settings, 'PROJECT_CONFIG', {}) or {}
    _record.set_context(
        project=project.get('PROJECT_NAME'),
        release=project.get('RELEASE'),
        platform=config.CURRENT_PLATFORM,
        environment=config.CURRENT_ENVIRONMENT,
        base_url=environment.get('BASE_URL') if isinstance(environment, dict) else None,
        command=' '.join([os.path.basename(sys.argv[0])] + sys.argv[1:]),
        options={
            'platform': config.CURRENT_PLATFORM,
            'test': config.SINGLE_TEST_NAME,
            'env': config.CURRENT_ENVIRONMENT,
            'tag': config.INCLUDE_TAG,
            'exclude_tag': config.EXCLUDE_TAG,
            'exclude': config.EXCLUDE_TESTS or None,
            'headless': config.HEADLESS,
            'testrail': config.TESTRAIL_INTEGRATION,
            'slack': config.SLACK_REPORTING,
            'saucelabs': config.SAUCELABS_INTEGRATION,
            'report_on_fail': config.REPORT_ON_FAIL,
            'managed_drivers': config.MANAGED_DRIVERS,
        },
        working_directory=os.getcwd(),
        pid=os.getpid(),
    )
    _record.case_info = _case_info
    run_record.RecordingTestResult.record = _record
    _record.write()
    logger.info('Run log, results and summary: {}'.format(run_dir))


def _case_info(test):
    """What test_reporter knows about a test (case IDs, feature), if it registered."""
    return test_reporter.test_results.get(test.__class__.__qualname__, {}).get(
        getattr(test, '_testMethodName', None), {})


def _register_integrations():
    """Register enabled integrations and validate their config before tests run."""
    from qlty.classes.integrations import registry

    registry.clear()

    if config.TESTRAIL_INTEGRATION:
        from qlty.classes.integrations.testrail_integration import TestRailIntegration
        registry.register(TestRailIntegration())

    if config.SLACK_REPORTING:
        from qlty.classes.integrations.slack_integration import SlackIntegration
        registry.register(SlackIntegration())

    # Register project-level custom integrations from settings.CUSTOM_INTEGRATIONS.
    # Entries can be Integration instances or dotted path strings
    # (e.g. 'integrations.my_module.MyIntegration') to avoid circular imports.
    for entry in getattr(settings, 'CUSTOM_INTEGRATIONS', []):
        if isinstance(entry, str):
            module_path, class_name = entry.rsplit('.', 1)
            import importlib
            module = importlib.import_module(module_path)
            integration = getattr(module, class_name)()
        else:
            integration = entry
        registry.register(integration)

    # Validate all integrations — failed ones are deregistered,
    # required ones abort the run if they fail
    registry.on_run_start()


def _filter_excluded_tests(test_suite):
    """
    Recursively removes test cases whose class name is in config.EXCLUDE_TESTS.

    :param test_suite: unittest.TestSuite to filter
    :return: Filtered unittest.TestSuite
    """
    filtered = unittest.TestSuite()
    for test in test_suite:
        if isinstance(test, unittest.TestSuite):
            filtered.addTests(_filter_excluded_tests(test))
        else:
            if test.__class__.__name__ not in config.EXCLUDE_TESTS:
                filtered.addTest(test)
    return filtered


def _filter_by_tags(test_suite, _default_exclude=None):
    """
    Recursively filters test cases based on class-level tags set by the @tag() decorator.

    Filtering logic:
        1. If --tag is set: keep ONLY test classes whose _tags contain the specified tag
        2. Else if --exclude-tag is set: exclude test classes whose _tags contain the specified tag
        3. Else: auto-exclude test classes tagged with any tag in DEFAULT_EXCLUDE_TAGS

    :param test_suite: unittest.TestSuite to filter
    :return: Filtered unittest.TestSuite
    """
    if _default_exclude is None:
        _default_exclude = set(settings.PROJECT_CONFIG.get('DEFAULT_EXCLUDE_TAGS', []))

    filtered = unittest.TestSuite()
    for test in test_suite:
        if isinstance(test, unittest.TestSuite):
            filtered.addTests(_filter_by_tags(test, _default_exclude))
        else:
            test_tags = getattr(test.__class__, '_tags', set())
            if config.INCLUDE_TAG:
                # Include ONLY classes with the specified tag
                if config.INCLUDE_TAG in test_tags:
                    filtered.addTest(test)
            elif config.EXCLUDE_TAG:
                # Exclude classes with the specified tag
                if config.EXCLUDE_TAG not in test_tags:
                    filtered.addTest(test)
            else:
                # Auto-exclude classes tagged with any DEFAULT_EXCLUDE_TAGS
                if not test_tags.intersection(_default_exclude):
                    filtered.addTest(test)
    return filtered


def _execute():
    if config.SINGLE_TEST_NAME:
        logger.debug('Loading individual test(s): {}'.format(config.SINGLE_TEST_NAME))
        # For mobile web browser testing, verify the platform string contains 'web'
        if config.MOBILE_BROWSER:
            package = 'tests.mobile_web.'
        elif config.DESKTOP_BROWSER:
            package = 'tests.web.'
        else:
            package = 'tests.' + config.CURRENT_PLATFORM + '.'
        # -t takes one test or a comma-separated list, each formatted with its module prefix
        test_suite = unittest.TestLoader().loadTestsFromNames(
            [package + TestRunnerUtils.format_single_test_name(name)
             for name in TestRunnerUtils.split_test_names(config.SINGLE_TEST_NAME)])
    else:
        logger.debug('Loading full test collection')
        test_suite = unittest.TestLoader().discover(os.path.join(os.getcwd(), 'tests'))

    # Apply exclusion filter if --exclude was specified
    if config.EXCLUDE_TESTS:
        test_suite = _filter_excluded_tests(test_suite)
        logger.debug('Excluded test classes: {}'.format(', '.join(config.EXCLUDE_TESTS)))

    # Apply tag-based filtering (only for full suite runs, not single tests)
    if not config.SINGLE_TEST_NAME:
        test_suite = _filter_by_tags(test_suite)
        if config.INCLUDE_TAG:
            logger.debug('Filtering to tests tagged: {}'.format(config.INCLUDE_TAG))
        elif config.EXCLUDE_TAG:
            logger.debug('Excluding tests tagged: {}'.format(config.EXCLUDE_TAG))
        else:
            default_exclude = settings.PROJECT_CONFIG.get('DEFAULT_EXCLUDE_TAGS', [])
            if default_exclude:
                logger.debug('Auto-excluding tests tagged: {}'.format(', '.join(default_exclude)))

    # Begin timing test execution
    test_run_start_time = time.time()
    logger.debug('Starting test execution')
    execution_error = None
    try:
        results = unittest.TextTestRunner(verbosity=1, resultclass=run_record.RecordingTestResult).run(test_suite)
        logger.debug('Test execution completed successfully')
    except Exception as error:
        execution_error = 'Test execution encountered an error: {}'.format(str(error))
        logger.critical(execution_error)
        results = None

    # Calculate total execution duration
    test_run_elapsed_time = time.time() - test_run_start_time

    # Save the run's results and summary before reporting, so they exist whatever reporting does
    exit_code = _exit_code(results)
    _record.set_context(exit_code=exit_code)
    if results is not None:
        _record.finish('finished', unittest_result=results)
    else:
        _record.finish('aborted', error=execution_error)

    # Capture keeps running through reporting, so run.log also shows what the integrations did
    # (TestRail attaches run.log as it stands when it uploads). qlty() stops it at the end.
    if results is not None:
        _report(results, test_run_elapsed_time, _log_path)
    else:
        # Still attempt reporting so integrations can notify about the failure
        logger.warning('Test execution failed — attempting to report available results')
        test_reporter.test_results = test_reporter.test_results or {}
        TestRunnerUtils.report(test_reporter.test_results, settings.TEST_RUN_ID, test_run_elapsed_time, _log_path)

    # Reporting runs first, whatever the outcome (integrations decide for themselves whether to
    # report a failed run); then the process tells its caller (a shell, CI) how the run went
    if exit_code:
        logger.info('Exiting with code {}'.format(exit_code))
        sys.exit(exit_code)


def _exit_code(results):
    """
    The process exit code for a run, as `python -m unittest` gives it:
    0 every test passed or was skipped, 1 a test failed or errored (or the run could not
    execute), 5 no tests ran.

    :param results: unittest result, or None if the test run itself raised
    :return: Exit code
    :rtype: int
    """
    if results is None or not results.wasSuccessful():
        return 1
    if results.testsRun == 0 and not results.skipped:
        return 5
    return 0


def _report(results, test_run_elapsed_time, log_path=None):
    # Collect all test case results including failures and errors
    test_reporter.get_results(results)
    # Generate and distribute reports
    logger.debug('Generating test reports for results :\n{}'.format(test_reporter.test_results))
    TestRunnerUtils.report(test_reporter.test_results, settings.TEST_RUN_ID, test_run_elapsed_time, log_path)


def qlty():
    try:
        _setup()
        _execute()
    except KeyboardInterrupt:
        # Ctrl-C: keep what is known so far (no integration reporting, as before)
        _finish_record('interrupted', 'Interrupted (Ctrl-C)')
        raise
    except SystemExit as error:
        # A no-op when the run already finished and was recorded (e.g. sys.exit after reporting)
        _finish_record('aborted', 'Exited with code {}'.format(error.code))
        raise
    except BaseException as error:
        _finish_record('aborted', '{}: {}'.format(type(error).__name__, error))
        raise
    finally:
        _stop_capture()


def _finish_record(state, error):
    """Writes the run record on an early exit (a no-op once the run has already been recorded)."""
    if _record is not None:
        try:
            _record.finish(state, error=error)
        except Exception as record_error:
            sys.__stderr__.write('QLTY could not write the run record: {}\n'.format(record_error))
