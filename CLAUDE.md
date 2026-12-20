# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

QLTYFramework is a test automation framework supporting both mobile (Appium for iOS/Android) and web (Selenium for Chrome/Firefox) platforms. It provides a comprehensive testing solution with integrations for reporting, CI/CD, and cloud testing services.

## Development Commands

### Installation
```bash
pip install -e .
```

### Running Tests
```bash
# Run all tests
python -m qlty.qlty_tests -p [ios|android]

# Run single test (multiple formats supported)
python -m qlty.qlty_tests -p chrome -t TestClassName                      # All tests in class
python -m qlty.qlty_tests -p chrome -t TestClassName.test_method_name     # Specific test method
python -m qlty.qlty_tests -p chrome -t test_module.TestClassName          # Explicit module path
python -m qlty.qlty_tests -p chrome -t TestOne,TestTwo.test_method        # Several, comma-separated

# Run against a specific environment
python -m qlty.qlty_tests -p chrome -t TestClassName --env production

# Run with integrations
python -m qlty.qlty_tests -p android -s     # Enable Slack
python -m qlty.qlty_tests -p ios -l         # Enable SauceLabs
python -m qlty.qlty_tests -p android -r     # Enable TestRail
python -m qlty.qlty_tests -p ios -s -r      # Enable multiple integrations
```

### Command Line Arguments
- `-p, --platform`: Target platform [ios, android, android_web, ios_web, chrome, firefox] (required)
- `-s, --slack`: Enable Slack notifications
- `-t, --test`: Run specific tests: one name, or several separated by commas (e.g. `-t TestLogin,TestSignUp.test_valid`)
- `-f, --report-on-fail`: Generate reports even for failed tests
- `-l, --saucelabs`: Run tests on SauceLabs
- `-r, --testrail`: Enable TestRail integration for test result reporting
- `-d, --managed`: Enable managed driver functionality
- `--headless`: Run browser in headless mode (no UI) - useful for CI/CD pipelines
- `--env`: Target environment key from `settings.ENVIRONMENTS` (e.g. `staging`, `production`). Defaults to `PROJECT_CONFIG['ENVIRONMENT']` if omitted
- `--exclude`: Exclude test classes by name, comma-separated (e.g. `--exclude TestDynamic,TestOther`)
- `--tag`: Run only tests with this tag (e.g. `--tag production`). Bypasses `DEFAULT_EXCLUDE_TAGS`
- `--exclude-tag`: Exclude tests with this tag (e.g. `--exclude-tag production`)

## Architecture

### Core Components

**qlty/config.py**: Framework-wide configuration settings
- Platform selection
- Integration toggles (Slack, SauceLabs, TestRail)
- Environment selection (`CURRENT_ENVIRONMENT` - resolved from `--env` flag or `PROJECT_CONFIG['ENVIRONMENT']`)

**qlty/qlty_tests.py**: Main test runner entry point
- Orchestrates test discovery and execution
- Manages test lifecycle (setup → execute → report)
- Coordinates with TestReporter and TestRunnerUtils

### Package Structure

**qlty/classes/core/**
- `qlty_testcase.py`: Base test case class (extends unittest.TestCase)
  - Manages driver initialization and teardown
  - Handles result collection and log capture
- `test_runner_utils.py`: Test execution utilities
  - Platform detection helpers
  - Result aggregation and formatting
  - Integration orchestration (Slack, SauceLabs, TestRail)
- `test_reporter.py`: Test result collection and tracking
  - Registers test cases with metadata (target, feature)
  - Tracks execution status, duration, and messages
  - Associates test case IDs for external tracking
- `test_target.py`: Test target enum (UI, API)
- `run_record.py`: Per-run record in `test_results/<TEST_RUN_ID>/` (see "Run results on disk")

**qlty/classes/selenium/**
- `selenium_operations.py`: WebDriver interaction wrappers
- `web_element_operations.py`: Element manipulation utilities using `op_` prefix methods
  - `op_click_element(locator_key)`: Waits for element to be clickable and clicks it
  - `op_get_element(locator_key)`: Returns the WebElement for direct manipulation
  - `op_get_elements(locator_key)`: Returns all matching WebElements
  - `op_get_element_text(locator_key)`: Gets text content of element
  - `op_get_element_value(locator_key)`: Gets value attribute of element
  - `op_get_element_visibility(locator_key)`: Returns True if element is displayed
  - `op_get_element_enabled(locator_key)`: Returns True if element is enabled
  - `op_scroll_to_element(locator_key)`: Scrolls element into viewport (desktop web)
  - `op_select_dropdown_by_text(locator_key, text)`: Selects dropdown option by visible text
  - `op_select_dropdown_by_value(locator_key, value)`: Selects dropdown option by value attribute
  - `op_get_selected_dropdown_text(locator_key)`: Gets currently selected dropdown option text
  - `op_set_checkbox(locator_key, checked)`: Sets checkbox to checked/unchecked state
  - `op_is_checkbox_checked(locator_key)`: Returns True if checkbox is selected
  - `op_wait_for_text_in_elements(locator_key, text)`: Waits for text to appear in elements
  - `op_wait_for_element_to_not_be_visible(locator_key)`: Waits for element to disappear
  - `op_swipe_until_visible(locator_key)`: Swipes until element is visible (mobile)

**qlty/classes/integrations/**
- `slack_integration.py`: Slack notification integration
- `saucelabs_integration.py`: SauceLabs cloud testing integration
- `testrail_integration.py`: TestRail test management integration

**qlty/utilities/**
- `utils.py`: Common utilities (logging, screenshots, file operations)
- `argument_parser.py`: CLI argument parsing and validation
- `selenium_utils.py`: Driver initialization and management

### Test Case Workflow

1. **Initialization** (`QLTYTestCase.setUp()`)
   - Driver initialization based on platform and configuration
   - Platform-specific capabilities loaded from `settings.py`

2. **Execution** (Test method)
   - Use `self.get_driver()` to access WebDriver
   - Framework handles assertions through unittest

3. **Teardown** (`QLTYTestCase.tearDown()`)
   - Results registered with TestReporter
   - Logs and screenshots captured (if enabled)
   - SauceLabs result posting (if enabled)
   - Driver cleanup

4. **Cleanup** (`QLTYTestCase._close_drivers_left_open()`, registered with `addCleanup` in `setUp`)
   - unittest calls `tearDown` only when `setUp` finished. A project test whose own `setUp` skips
     or fails after `super().setUp()` created the driver gets no `tearDown`, so this closes any
     driver still open (no browser is left running)
   - A `setUp` that failed gets its logs and screenshot here; a skipped test gets none

How a test's status is recorded:
- **passed**: set in `tearDown` (`TestReporter.add_test_case_result`), unless unittest recorded a
  skip for the test. Inside `tearDown`, `_outcome.success` is True even after the test body called
  `skipTest`, so success alone is not enough
- **untested**: the starting status, kept by a test that skipped (in `setUp` or in its body). Its
  case IDs are not posted to TestRail
- **failed**: set after the run from unittest's failures and errors (`TestReporter.get_results`)

A TestRail case registered by more than one test is reported failed when any of those tests
failed: the other tests' passes for that case are not posted, since TestRail shows the last result
posted for a case.

5. **Reporting** (`TestRunnerUtils.report()`)
   - Slack notifications
   - SauceLabs results linking
   - TestRail test run creation and result submission
   - Console output

### Run results on disk

Every run keeps its own record in `test_results/<TEST_RUN_ID>/` (the folder name is final after the
integrations' `on_run_start`, e.g. a tenant suffix), so concurrent runs never share files:
- `run.log`: the whole console output (logger records, unittest's stderr, stdout), through reporting.
  It is the `log_path` given to integrations (TestRail attaches it to the run)
- `results.json`: run start/end, state (`running`/`finished`/`interrupted`/`aborted`), environment,
  command-line options, totals, unittest's last line and each test's status, duration, case IDs
  and failure/error traceback or skip reason
- `summary.txt`: the totals, unittest's last line and each failed, errored, interrupted or skipped test
- `<Class>/<method>/result.json`: that test's status (written for every test, also when setUp
  errored or skipped)

`results.json` and `summary.txt` are rewritten at each test's start and end, and once more on
finish, Ctrl-C or an early exit. Values of secret-looking settings and environment variables
(passwords, tokens, API keys, TOTP, card data) are masked as `***` in all of these files.

### Exit code

`qlty()` exits, after reporting, with `python -m unittest`'s codes: 0 when every test passed or
was skipped, 1 when a test failed or errored or the run could not execute, 5 when no tests ran
(`_exit_code` in `qlty_tests.py`). Integrations report before the exit, as before. The code is
also written to `results.json` (`exit_code`) and `summary.txt`.

### Configuration Requirements

Tests require a `settings.py` file in the test repository root with:

```python
# Debug level
DEBUG_LEVEL = logging.DEBUG

# Test run metadata
TEST_RUN_ID = None
PROJECT_CONFIG = {
    'PROJECT_NAME': 'YourProject',
    'RELEASE': '1.0',
    'ENVIRONMENT': 'STAGING',  # Default environment (used when --env is omitted)
    'SOURCE_REPO': 'https://github.com/...'
}

# Environment configurations (keyed by environment name, selected via --env flag)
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

# Selenium/Appium configuration
SELENIUM = {
    'TIMEOUT': 30,
    'APPIUM': {'URL': 'http://localhost:4723'},
    'CAPABILITIES': {
        'ios': {...},
        'android': {...},
        # Add _saucelabs variants if using SauceLabs
    }
}

# Integration settings (optional, based on flags used)
SLACK = {'SLACK_AUTH_TOKEN': os.getenv('SLACK_TOKEN'), 'CHANNEL_ID': 'C123456'}  # optional 'THREAD_TS' posts the report as a reply in that thread
SAUCELABS = {'USERNAME': '...', 'ACCESS_KEY': '...', 'URL': '...'}
TESTRAIL = {
    'BASE_URL': 'https://yourcompany.testrail.io',
    'USERNAME': 'your.email@company.com',
    'API_KEY': 'your_api_key',
    'PROJECT_ID': 1,
    'SUITE_ID': 1
}
GUS = {'ORG_ID': '...', 'URL': '...', 'PRODUCT_TAG': {...}, ...}
JENKINS = {'JOBS': {...}}
```

### Writing Tests

Create test classes extending `QLTYTestCase`:

```python
from qlty.classes.core.qlty_testcase import QLTYTestCase, tag
from qlty.classes.core.test_target import TestTarget
from qlty.qlty_tests import test_reporter
import settings
import qlty.config as config

class MyTestClass(QLTYTestCase):
    # Use config.CURRENT_ENVIRONMENT to read from the selected environment
    base_url = settings.ENVIRONMENTS[config.CURRENT_ENVIRONMENT]['BASE_URL']

    def setUp(self):
        super().setUp()
        # Register with reporter
        test_reporter.register_test_case(
            self,
            case_ids=[12345],  # External tracking IDs
            feature_name='Login',
            test_target=TestTarget.UI
        )

    def test_my_feature(self):
        driver = self.get_driver()
        driver.get(self.base_url)
        # Test implementation
```

### Test Tagging

Use the `@tag()` decorator to tag test classes for filtering:

```python
from qlty.classes.core.qlty_testcase import QLTYTestCase, tag

@tag('production')
class TestProductionFeature(QLTYTestCase):
    ...

@tag('smoke', 'fast')
class TestQuickChecks(QLTYTestCase):
    ...
```

**Filtering behavior (full suite runs only, `-t` bypasses tag filtering):**
1. `--tag production`: Run ONLY test classes tagged with `production`
2. `--exclude-tag production`: Exclude test classes tagged with `production`
3. No flag: Auto-exclude classes tagged with any tag in `settings.PROJECT_CONFIG['DEFAULT_EXCLUDE_TAGS']`

**`DEFAULT_EXCLUDE_TAGS`** in `settings.PROJECT_CONFIG` lists tags that are excluded from default runs. This avoids needing `--exclude` for environment-specific tests:

```python
PROJECT_CONFIG = {
    'PROJECT_NAME': 'YourProject',
    'DEFAULT_EXCLUDE_TAGS': ['production'],  # Auto-excluded unless --tag is used
}
```

### Important Notes

- All imports use `qlty` package name (not torch)
- Base test class is `QLTYTestCase` (not TorchTestCase)
- Argument parser is `QLTYArgumentParser`
- Main test runner function is `qlty()` in `qlty_tests.py`
- JAR files in `qlty/jars/` are included for Java-based integrations
- Platform detection uses `config.CURRENT_PLATFORM`
- Environment selection uses `config.CURRENT_ENVIRONMENT` (set via `--env` flag or defaults to `PROJECT_CONFIG['ENVIRONMENT']`)
- Tests should access environment data via `settings.ENVIRONMENTS[config.CURRENT_ENVIRONMENT]` instead of hardcoding environment keys
- Managed drivers mode bypasses default driver initialization
