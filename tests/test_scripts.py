"""The development scripts are standalone, so shared definitions are checked for equality."""

import importlib.util
import inspect
import sys
from pathlib import Path
from types import ModuleType

import httpx
import pytest

from tests import conftest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"scripts_{name}", SCRIPTS / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def record_fixtures() -> ModuleType:
    return script("record_fixtures")


def test_the_recorder_files_fixtures_under_the_key_the_tests_replay_them_by(
    record_fixtures: ModuleType,
) -> None:
    assert record_fixtures.SECRET_PARAMS == conftest.SECRET_PARAMS
    requests = [
        httpx.Request("GET", "https://example.org/a?b=2&a=1&key=secret&token=x"),
        httpx.Request("POST", "https://example.org/search", content=b"id=0"),
        httpx.Request("GET", "https://example.org/"),
    ]

    assert [record_fixtures.fixture_key(r) for r in requests] == [
        conftest.fixture_key(r) for r in requests
    ]


def test_the_probe_scripts_find_chrome_the_same_way() -> None:
    probe = script("probe_access").chrome_for_testing
    check = script("check_load_window").chrome_for_testing

    assert inspect.getsource(probe) == inspect.getsource(check)
