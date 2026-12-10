"""A toolset whose prerequisite check hangs must not leak a thread on every refresh.

Production (holmes, 42 days up) ran out of threads: each periodic refresh built a new
pool and abandoned the worker stuck in the hung check, one thread per cycle.
"""

import threading
import time

import pytest

from holmes.core.tools import (
    CallablePrerequisite,
    Toolset,
    ToolsetStatusEnum,
    ToolsetTag,
)
from holmes.core.toolset_manager import ToolsetManager


@pytest.fixture
def hung_check():
    release = threading.Event()
    calls: list[str] = []

    def hang(_config):
        calls.append("hang")
        release.wait(timeout=30)
        return True, ""

    yield hang, release, calls
    release.set()
    time.sleep(0.2)


def _toolset(name, fn):
    # A refresh builds fresh Toolset objects every time, so the guard cannot live on the instance.
    return Toolset(
        name=name,
        description="d",
        enabled=True,
        tools=[],
        tags=[ToolsetTag.CORE],
        prerequisites=[CallablePrerequisite(callable=fn)],
    )


def _refresh(hang):
    toolsets = [
        _toolset("slow-datasource", hang),
        _toolset("fine", lambda _c: (True, "")),
    ]
    ToolsetManager.check_toolset_prerequisites(
        toolsets, silent=True, timeout_seconds=0.2
    )
    return {t.name: t for t in toolsets}


def test_a_hung_check_is_not_started_again_while_it_is_still_running(hung_check):
    hang, _release, calls = hung_check

    for _ in range(5):
        _refresh(hang)

    assert calls == ["hang"]


def test_the_thread_count_stays_flat_across_refreshes(hung_check):
    hang, _release, _calls = hung_check
    _refresh(hang)
    time.sleep(0.2)
    baseline = threading.active_count()

    for _ in range(5):
        _refresh(hang)
    time.sleep(0.2)

    assert threading.active_count() <= baseline


def test_the_skipped_toolset_is_failed_and_named_and_healthy_ones_are_unaffected(
    hung_check, caplog
):
    hang, _release, _calls = hung_check
    _refresh(hang)

    with caplog.at_level("WARNING"):
        result = _refresh(hang)

    assert result["slow-datasource"].status == ToolsetStatusEnum.FAILED
    assert "still running" in (result["slow-datasource"].error or "")
    assert result["fine"].status == ToolsetStatusEnum.ENABLED
    assert "slow-datasource" in caplog.text


def test_once_the_hung_check_finishes_the_toolset_is_checked_again(hung_check):
    hang, release, calls = hung_check
    _refresh(hang)

    release.set()
    time.sleep(0.3)
    result = _refresh(hang)

    assert len(calls) == 2
    assert result["slow-datasource"].status == ToolsetStatusEnum.ENABLED
