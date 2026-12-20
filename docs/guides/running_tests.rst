=============================
Running tests
=============================
This section will show you how to run your tests and the available command line arguments


Test execution
==============

Run the python script :code:`test_runner.py` with the :code:`--platform=` parameter:

.. code-block:: bash

    python test_runner.py --platform=android

With this minimum setup the test runner will execute all available tests for the given platform

In order for a test to be discoverable, the test method name must have the prefix: :code:`test_`
For example: :code:`test_create_new_report`

Tests methods that do not have that prefix will not be recognized by the test runner as test methods

Configuration with local_settings.py
=====================================

.. note::

        All integrations require proper configuration in your :code:`local_settings.py` file.
        This file should be created from the :code:`local_settings.py.example` template in your test repository.
        Never commit :code:`local_settings.py` to version control as it contains sensitive credentials.

The framework uses a :code:`local_settings.py` file to manage all configuration and credentials. This approach:

- Keeps sensitive data out of version control
- Uses environment variables for CI/CD environments (Jenkins, GitHub Actions, etc.)
- Provides a consistent configuration pattern across all integrations

**Setting up local_settings.py:**

.. code-block:: bash

    # Copy the example file
    cp local_settings.py.example local_settings.py

    # Edit with your credentials
    # Add your API keys, tokens, and configuration values

The test runner validates that all required settings are present based on the flags you use. If any required configuration is missing, the framework will exit with an error message indicating which settings need to be added.


Command line arguments
======================

Test execution can be customized in many ways and integrations can also be enabled or disabled through
command line arguments. These options can be activated by the short flag or the full command name.

.. _arg-platform:

- **Platform** :code:`-p` or :code:`--platform` **(REQUIRED)**

    **Options:** :code:`ios`, :code:`android`, :code:`android_web`, :code:`ios_web`, :code:`chrome`, :code:`firefox`

    Defines the target platform for test execution.

    **Examples:**

    .. code-block:: bash

        # Mobile native apps
        python test_runner.py --platform=android
        python test_runner.py --platform=ios

        # Mobile web browsers
        python test_runner.py --platform=android_web
        python test_runner.py --platform=ios_web

        # Desktop browsers
        python test_runner.py --platform=chrome
        python test_runner.py --platform=firefox

    Test classes or test methods should be decorated with platform-specific decorators:

    .. code-block:: python

        @unittest.skipUnless(TestRunnerUtils.running_on_android(),
                           TestRunnerUtils.running_on_android_message)
        def test_offline_visit(self):
            # Test implementation

.. _arg-test:

- **Specific tests** :code:`-t` or :code:`--test`

    **Default:** :code:`None` (runs all tests)

    Execute specific tests instead of running the entire test suite: one name, or several
    separated by commas. Multiple formats are supported:

    **Examples:**

    .. code-block:: bash

        # Run all tests in a class (simplest format)
        python test_runner.py -p chrome -t TestHomepage

        # Run a specific test method
        python test_runner.py -p chrome -t TestHomepage.test_login

        # Explicit module path (if needed)
        python test_runner.py -p chrome -t test_homepage.TestHomepage.test_login

        # Several classes or methods in one run (and one TestRail run with -r)
        python test_runner.py -p chrome -t TestHomepage,TestSearch.test_filters

    The framework automatically converts class names to module names (e.g., ``TestHomepage`` → ``test_homepage.TestHomepage``).

.. _arg-slack:

- **Slack integration** :code:`-s` or :code:`--slack`

    **Default:** :code:`False`

    Enables Slack notifications for test results. Posts test execution summaries to a configured Slack channel.

    **Required configuration in local_settings.py:**

    .. code-block:: python

        SLACK = {
            'SLACK_AUTH_TOKEN': os.getenv('SLACK_TOKEN', None),
            'CHANNEL_ID': 'C123456789',
            # Optional: post the report as a reply in this thread of CHANNEL_ID.
            # The value is the message's ts string exactly as Slack returns it,
            # e.g. '1795193000.123456', never a number. Threading usually wants
            # -f (REPORT_ON_FAIL) too: without it a run with failures posts
            # nothing, and its absence from the thread reads as running or passed.
            'THREAD_TS': os.getenv('SLACK_THREAD_TS', None),
        }

        PROJECT_CONFIG = {
            'PROJECT_NAME': 'My Project',
            'RELEASE': '1.0.0',
            'ENVIRONMENT': 'QA',
        }

    **Example:**

    .. code-block:: bash

        python test_runner.py -p android -s

.. _arg-testrail:

- **TestRail integration** :code:`-r` or :code:`--testrail`

    **Default:** :code:`False`

    Enables TestRail integration to create test runs and report results automatically.
    The run holds the cases the executed tests registered. Results are sent in batches of
    250 per request; if TestRail rejects a batch, its results are sent one at a time. Cases
    of tests that were skipped stay untested, since TestRail doesn't accept "untested" as a
    result.

    **Required configuration in local_settings.py:**

    .. code-block:: python

        TESTRAIL = {
            'BASE_URL': 'https://yourcompany.testrail.io',
            'USERNAME': os.getenv('TESTRAIL_USERNAME', None),
            'API_KEY': os.getenv('TESTRAIL_API_KEY', None),
            'PROJECT_ID': 1,
            'SUITE_ID': 1,
        }

    **Example:**

    .. code-block:: bash

        python test_runner.py -p android -r

.. _arg-saucelabs:

- **SauceLabs integration** :code:`-l` or :code:`--saucelabs`

    **Default:** :code:`False`

    Executes tests on SauceLabs cloud platform using virtual or real devices.

    **Required configuration in local_settings.py:**

    .. code-block:: python

        SAUCELABS = {
            'USERNAME': os.getenv('SAUCELABS_USERNAME', None),
            'ACCESS_KEY': os.getenv('SAUCELABS_ACCESS_KEY', None),
            'URL': 'https://{}:{}@ondemand.us-west-1.saucelabs.com:443/wd/hub',
        }

        # Also requires platform-specific capabilities with _saucelabs suffix
        SELENIUM = {
            'CAPABILITIES': {
                'android_saucelabs': {...},
                'ios_saucelabs': {...},
            }
        }

    **Example:**

    .. code-block:: bash

        python test_runner.py -p android -l

.. _arg-report-on-fail:

- **Report on fail** :code:`-f` or :code:`--report-on-fail`

    **Default:** :code:`False`

    By default, reports are only sent on successful test runs. This flag enables reporting regardless of test outcome.
    Automatically activates Slack integration.

    **Example:**

    .. code-block:: bash

        python test_runner.py -p android -s -f

    .. note::

        Without this flag, Slack reports are only sent when all tests pass. Use :code:`-f` to receive notifications
        for both passing and failing test runs.

.. _arg-managed:

- **Managed drivers** :code:`-d` or :code:`--managed`

    **Default:** :code:`False`

    Enables automated driver management for browser-based testing. The framework will automatically download and
    manage WebDriver binaries.

    **Example:**

    .. code-block:: bash

        python test_runner.py -p chrome -d

.. _arg-headless:

- **Headless mode** :code:`--headless`

    **Default:** :code:`False`

    Runs the browser in headless mode (no visible UI). Useful for CI/CD pipelines where no display is available.

    **Example:**

    .. code-block:: bash

        python test_runner.py -p chrome --headless

.. _arg-env:

- **Environment selection** :code:`--env`

    **Default:** Value of :code:`PROJECT_CONFIG['ENVIRONMENT']` in :code:`settings.py` (typically :code:`STAGING`)

    Selects which environment configuration to use from :code:`settings.ENVIRONMENTS`. The value is case-insensitive
    and will be uppercased automatically. The framework validates that the specified environment key exists in
    :code:`settings.ENVIRONMENTS` and exits with an error listing available environments if it does not.

    **Required configuration in settings.py:**

    .. code-block:: python

        ENVIRONMENTS = {
            'STAGING': {
                'BASE_URL': 'https://staging.example.com/',
                'USERNAME': os.getenv('STAGING_USERNAME'),
                'PASSWORD': os.getenv('STAGING_PASSWORD'),
            },
            'PRODUCTION': {
                'BASE_URL': 'https://production.example.com/',
                'USERNAME': os.getenv('PROD_USERNAME'),
                'PASSWORD': os.getenv('PROD_PASSWORD'),
            }
        }

    Tests access environment data dynamically via :code:`config.CURRENT_ENVIRONMENT`:

    .. code-block:: python

        import settings
        import qlty.config as config

        class MyTestClass(QLTYTestCase):
            base_url = settings.ENVIRONMENTS[config.CURRENT_ENVIRONMENT]['BASE_URL']

    **Examples:**

    .. code-block:: bash

        # Uses default environment (from PROJECT_CONFIG['ENVIRONMENT'])
        python test_runner.py -p chrome -t TestHomepage

        # Explicitly target staging
        python test_runner.py -p chrome -t TestHomepage --env staging

        # Target production
        python test_runner.py -p chrome -t TestProductionDeployments --env production

.. _arg-exclude:

- **Exclude tests** :code:`--exclude`

    **Default:** :code:`None` (no tests excluded)

    Excludes specific test classes from execution by name. Accepts a comma-separated list of class names.
    Useful for running the full test suite while skipping certain tests (e.g., production-only tests when
    running against staging).

    The filter applies to both full suite discovery and single test execution. It matches against the
    test class name exactly (case-sensitive).

    **Examples:**

    .. code-block:: bash

        # Run all tests except one class
        python test_runner.py -p chrome --exclude TestDynamicRegistration

        # Exclude multiple test classes
        python test_runner.py -p chrome --exclude TestDynamicRegistration,TestProductionDeployments

        # Combine with other flags for a full staging run
        python test_runner.py -p chrome --env staging -r -s -f --exclude TestDynamicRegistration

.. _arg-tag:

- **Tag filter** :code:`--tag`

    **Default:** :code:`None`

    Run only test classes decorated with the specified tag. Use the :code:`@tag()` decorator on test classes
    to assign tags:

    .. code-block:: python

        from qlty.classes.core.qlty_testcase import QLTYTestCase, tag

        @tag('production')
        class TestProductionFeature(QLTYTestCase):
            ...

        @tag('smoke', 'fast')
        class TestQuickChecks(QLTYTestCase):
            ...

    When :code:`--tag` is used, only classes whose tags contain the specified value are included.
    This bypasses :code:`DEFAULT_EXCLUDE_TAGS`.

    Only applies to full suite runs — using :code:`-t` to run a specific test bypasses all tag filtering.

    **Examples:**

    .. code-block:: bash

        # Run only production-tagged tests
        python test_runner.py -p chrome --tag production --env production

        # Run only smoke tests
        python test_runner.py -p chrome --tag smoke

.. _arg-exclude-tag:

- **Exclude tag** :code:`--exclude-tag`

    **Default:** :code:`None`

    Exclude test classes decorated with the specified tag. The inverse of :code:`--tag`.

    **Example:**

    .. code-block:: bash

        # Run all tests except those tagged 'slow'
        python test_runner.py -p chrome --exclude-tag slow

.. _default-exclude-tags:

- **Default exclude tags** :code:`PROJECT_CONFIG['DEFAULT_EXCLUDE_TAGS']`

    Tags listed in :code:`settings.PROJECT_CONFIG['DEFAULT_EXCLUDE_TAGS']` are automatically excluded
    from full suite runs when neither :code:`--tag` nor :code:`--exclude-tag` is specified.
    This avoids needing :code:`--exclude` for environment-specific tests.

    **Configuration in settings.py:**

    .. code-block:: python

        PROJECT_CONFIG = {
            'DEFAULT_EXCLUDE_TAGS': ['production'],  # Auto-excluded from default runs
        }

    With this configuration, :code:`@tag('production')` classes are skipped during default runs
    but included when using :code:`--tag production`.

**Combining flags:**

Multiple flags can be combined to enable different features:

.. code-block:: bash

    # Run on Android with Slack and TestRail integrations
    python test_runner.py -p android -s -r

    # Run specific test on Chrome with Slack notifications
    python test_runner.py -p chrome -t tests.web.test_login.TestLogin.test_valid_credentials -s

    # Run on SauceLabs with all integrations and report on failure
    python test_runner.py -p ios -l -s -r -f


Exit code
=========

After reporting, the runner exits with the same codes as :code:`python -m unittest`, so a shell
script or CI job can tell a failed run from a passing one:

- :code:`0` - every test passed or was skipped
- :code:`1` - a test failed or errored (including a test that could not be loaded), or the run
  could not execute
- :code:`5` - no tests ran (for example a :code:`--tag` that matches no test class)

Integrations still report first, as before: TestRail and Slack decide for themselves whether to
report a failed run (see :code:`-f`). The code is also written to the run's :code:`results.json`
and :code:`summary.txt`. A run stopped with Ctrl-C exits as Python does on an interrupt.


Run results on disk
===================

Each run writes its own record into :code:`test_results/<run name>/`, next to the per-test
folders, so a run's outcome can be read afterwards even when several runs happen at once:

- :code:`run.log` - everything the run printed (logger output, unittest output), including reporting.
  TestRail attaches this file to its run when :code:`-r` is used
- :code:`results.json` - machine-readable: start and end time, state (finished, interrupted,
  aborted), environment, command-line options, totals and, for each test, its status
  (passed, failed, error, skipped, interrupted), duration, TestRail case IDs and message
- :code:`summary.txt` - the totals, unittest's last line (:code:`OK` / :code:`FAILED (...)`) and each
  failed, errored, interrupted or skipped test with its message
- :code:`<TestClass>/<test_method>/result.json` - that test's own status

The summary and results are updated as each test starts and ends, so an interrupted run
(Ctrl-C) still records what ran. Passwords, tokens, API keys and other secret-looking values
from the settings are written as :code:`***`.


ChromeDriver Management
=======================

The framework includes a utility to automatically download the correct ChromeDriver version
matching your installed Chrome browser. This is useful when Chrome auto-updates and you need
a matching ChromeDriver.

.. code-block:: bash

    # Check Chrome and ChromeDriver versions
    ./scripts/fetch_chromedriver.sh --check

    # Download matching ChromeDriver to ./drivers
    ./scripts/fetch_chromedriver.sh

    # Download to custom directory
    ./scripts/fetch_chromedriver.sh --output /path/to/drivers

The ``--chromedriver`` flag can also be passed during installation to fetch ChromeDriver automatically:

.. code-block:: bash

    curl -fsSL https://raw.githubusercontent.com/qltyautomation/QLTYFramework/main/install.sh | bash -s -- --repo https://bitbucket.org/your-org/your-tests.git --chromedriver
