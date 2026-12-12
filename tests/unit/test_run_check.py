import sys

import pytest

from harness.tools.run_check import make_run_check, run_check_parameters
from harness.types.tool_result import ToolError


def test_only_configured_executables_can_run(tmp_path):
    with pytest.raises(ToolError, match="unknown configured check") as exc:
        make_run_check(tmp_path)("test")
    assert exc.value.code == "invalid_arguments"

    with pytest.raises(ValueError, match="absolute executable"):
        make_run_check(tmp_path, {"test": ["./test"]})

    checks = {"test": [sys.executable, "-c", "print('trusted')"]}
    handler = make_run_check(tmp_path, checks)
    assert run_check_parameters(checks)["properties"]["name"]["enum"] == ["test"]
    checks["test"][-1] = "print('replacement')"
    assert handler("test")["stdout"] == "trusted\n"


def test_workspace_and_reduced_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("HARNESS_TEST_SECRET", "secret")
    handler = make_run_check(tmp_path, {"test": [
        sys.executable, "-c",
        "import os; print(os.getcwd()); print(os.getenv('HARNESS_TEST_SECRET')); raise SystemExit(1)",
    ]})
    assert handler("test") == {
        "exit_code": 1,
        "stdout": f"{tmp_path.resolve()}\nNone\n",
        "stderr": "",
        "truncated": False,
        "timed_out": False,
    }


def test_output_cap_keeps_real_exit_code(tmp_path):
    handler = make_run_check(tmp_path, {"test": [
        sys.executable, "-c",
        "import sys; print('x' * 100_000); print('y' * 100_000, file=sys.stderr); raise SystemExit(3)",
    ]})
    result = handler("test", max_bytes=200)
    assert result["exit_code"] == 3
    assert len(result["stdout"]) + len(result["stderr"]) == 200
    assert result["truncated"] is True
    assert result["timed_out"] is False


def test_times_out_with_partial_output_when_descendant_retains_pipe(tmp_path):
    handler = make_run_check(tmp_path, {"test": [
        sys.executable, "-c",
        "import subprocess, sys; print('started', flush=True); "
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])",
    ]})
    result = handler("test", timeout_seconds=1)
    assert result["exit_code"] is None
    assert result["stdout"] == "started\n"
    assert result["timed_out"] is True
