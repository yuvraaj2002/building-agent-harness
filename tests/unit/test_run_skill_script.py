"""Unit and sandbox isolation tests for sandboxed skill script execution."""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from threading import Event, Thread
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from harness.api import runtime_factory
from harness.enums import RoleEnum, SkillScope, SkillSource
from harness.providers.model_adapter import ModelAdapter
from harness.providers.model_metadata import ModelMetadata
from harness.runtime import AgentRuntime
from harness.settings.workspace import ToolApprovalPolicy, WorkspaceSettings
from harness.skills import SkillRegistry
from harness.skills.sandbox import (
    BubblewrapSandboxRunner,
    SandboxPolicy,
    SandboxResult,
    SandboxRunner,
    SeatbeltSandboxRunner,
    detect_sandbox_runner,
)
from harness.tools import ToolRegistry
from harness.tools.approvals import ApprovalBroker
from harness.tools.run_skill_script import (
    RUN_SKILL_SCRIPT_PARAMETERS,
    build_skill_script_approval_metadata,
    make_run_skill_script,
    run_skill_script_parameters,
)
from harness.types import Message, Session, ToolCall, ToolSpec
from harness.types.tool_result import ToolError


class _FakeSandboxRunner(SandboxRunner):
    """In-memory SandboxRunner stub for unit tests that do not spawn a subprocess."""

    backend_name = "fake"

    def __init__(self, result: SandboxResult | None = None) -> None:
        self.calls: list[tuple[tuple[str, ...], SandboxPolicy, Path | None]] = []
        self._result = result or SandboxResult(
            exit_code=0,
            stdout="ok\n",
            stderr="",
            truncated=False,
            timed_out=False,
            sandbox_backend=self.backend_name,
        )

    @classmethod
    def is_available(cls) -> bool:
        return True

    def run(
        self,
        argv: Sequence[str],
        policy: SandboxPolicy,
        *,
        cwd: Path | None = None,
    ) -> SandboxResult:
        self.calls.append((tuple(argv), policy, cwd))
        return self._result


def _write_skill_with_script(
    root: Path,
    folder: str,
    name: str,
    *,
    script_rel: str | None = "scripts/run.py",
    script_content: str = "print('ok')\n",
    extra_frontmatter: str = "",
) -> tuple[Path, Path | None]:
    skill_dir = root / folder / "skills" / name
    skill_dir.mkdir(parents=True, exist_ok=True)
    frontmatter = f"---\nname: {name}\ndescription: Test skill {name}.\n"
    if extra_frontmatter:
        frontmatter += extra_frontmatter.rstrip("\n") + "\n"
    frontmatter += "---\nBody.\n"
    (skill_dir / "SKILL.md").write_text(frontmatter, encoding="utf-8")

    script_path: Path | None = None
    if script_rel is not None:
        script_path = skill_dir / script_rel
        script_path.parent.mkdir(parents=True, exist_ok=True)
        script_path.write_text(script_content, encoding="utf-8")
    return skill_dir, script_path


def _discover_workspace_registry(workspace: Path, *, disabled_skills: Sequence[tuple[str, SkillScope, SkillSource]] = ()) -> SkillRegistry:
    SkillRegistry.clear_cache()
    registry = SkillRegistry()
    registry.discover_skills(
        workspace,
        sources=[SkillSource.AGENTS, SkillSource.CLAUDE, SkillSource.CODEX],
        disabled_skills=disabled_skills,
        include_workspace_skills=True,
    )
    return registry


def _real_sandbox_or_skip() -> SandboxRunner:
    if not (SeatbeltSandboxRunner.is_available() or BubblewrapSandboxRunner.is_available()):
        pytest.skip("No OS sandbox runner (sandbox-exec or bwrap) is available on this host")
    return detect_sandbox_runner()


def test_run_skill_script_parameters_schema() -> None:
    params = run_skill_script_parameters()
    assert params == RUN_SKILL_SCRIPT_PARAMETERS
    assert params["type"] == "object"
    assert set(params["required"]) == {"skill_name", "script_path"}


# ---------------------------------------------------------------------------
# 1. Path jailing tests
# ---------------------------------------------------------------------------


def test_path_jailing_rejects_traversal_absolute_and_non_scripts_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)

    skill_dir, _ = _write_skill_with_script(workspace, ".agents", "my-skill")
    assets_script = skill_dir / "assets" / "run.py"
    assets_script.parent.mkdir(parents=True, exist_ok=True)
    assets_script.write_text("print('assets')\n", encoding="utf-8")

    registry = _discover_workspace_registry(workspace)
    runner = _FakeSandboxRunner()
    handler = make_run_skill_script(registry, workspace, sandbox_runner=runner)

    bad_paths = [
        "scripts/../../etc/passwd",
        "../scripts/run.py",
        "/tmp/run.py",
        str(skill_dir / "scripts" / "run.py"),
        "SKILL.md",
        "assets/run.py",
    ]
    for bad_path in bad_paths:
        with pytest.raises(ToolError):
            handler(skill_name="my-skill", script_path=bad_path)

    assert runner.calls == []


def test_path_jailing_rejects_symlinks_escaping_scripts_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)

    skill_dir, _ = _write_skill_with_script(workspace, ".agents", "sym-skill")
    outside_target = tmp_path / "outside.py"
    outside_target.write_text("print('outside')\n", encoding="utf-8")

    inside_assets_target = skill_dir / "assets" / "secret.py"
    inside_assets_target.parent.mkdir(parents=True, exist_ok=True)
    inside_assets_target.write_text("print('assets')\n", encoding="utf-8")

    (skill_dir / "scripts" / "escape_outside.py").symlink_to(outside_target)
    (skill_dir / "scripts" / "escape_assets.py").symlink_to(inside_assets_target)

    registry = _discover_workspace_registry(workspace)
    runner = _FakeSandboxRunner()
    handler = make_run_skill_script(registry, workspace, sandbox_runner=runner)

    for symlink_rel in ("scripts/escape_outside.py", "scripts/escape_assets.py"):
        with pytest.raises(ToolError):
            handler(skill_name="sym-skill", script_path=symlink_rel)

    assert runner.calls == []


def test_path_jailing_rejects_directories_and_unsupported_extensions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)

    skill_dir, _ = _write_skill_with_script(workspace, ".agents", "ext-skill")
    (skill_dir / "scripts" / "subdir").mkdir(parents=True, exist_ok=True)
    (skill_dir / "scripts" / "run.rb").write_text("puts 'hi'\n", encoding="utf-8")
    (skill_dir / "scripts" / "run.txt").write_text("hello\n", encoding="utf-8")

    registry = _discover_workspace_registry(workspace)
    runner = _FakeSandboxRunner()
    handler = make_run_skill_script(registry, workspace, sandbox_runner=runner)

    for bad_target in ("scripts/subdir", "scripts/run.rb", "scripts/run.txt"):
        with pytest.raises(ToolError):
            handler(skill_name="ext-skill", script_path=bad_target)

    assert runner.calls == []


# ---------------------------------------------------------------------------
# 2. Skill availability & disabling tests
# ---------------------------------------------------------------------------


def test_skill_availability_and_disabling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)

    _write_skill_with_script(
        workspace,
        ".agents",
        "no-model-skill",
        extra_frontmatter="disable-model-invocation: true",
    )
    _write_skill_with_script(workspace, ".agents", "disabled-skill")
    _write_skill_with_script(workspace, ".agents", "enabled-skill")

    registry = _discover_workspace_registry(
        workspace,
        disabled_skills=[("disabled-skill", SkillScope.WORKSPACE, SkillSource.AGENTS)],
    )
    runner = _FakeSandboxRunner()
    handler = make_run_skill_script(registry, workspace, sandbox_runner=runner)

    for unavailable in ("unknown-skill", "no-model-skill", "disabled-skill"):
        with pytest.raises(ToolError) as exc_info:
            handler(skill_name=unavailable, script_path="scripts/run.py")
        assert exc_info.value.code == "not_found"

    assert runner.calls == []

    # Enabled skill succeeds.
    result = handler(skill_name="enabled-skill", script_path="scripts/run.py")
    assert result["exit_code"] == 0
    assert len(runner.calls) == 1


# ---------------------------------------------------------------------------
# 3. Approval policy tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "policy",
    [
        ToolApprovalPolicy(mode="always"),
        ToolApprovalPolicy(mode="selected", tools=["run_skill_script"]),
    ],
)
@pytest.mark.parametrize(
    ("outcome_mode", "expected_marker"),
    [
        ("deny", "[approval_denied]"),
        ("expired", "[approval_expired]"),
        ("cancelled", "[approval_cancelled]"),
        ("approve", "approved-output"),
    ],
)
def test_approval_policy_gates_execution_via_runtime_and_broker(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    policy: ToolApprovalPolicy,
    outcome_mode: str,
    expected_marker: str,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)

    _write_skill_with_script(workspace, ".agents", "gated-skill")
    skill_registry = _discover_workspace_registry(workspace)
    runner = _FakeSandboxRunner(
        SandboxResult(
            exit_code=0,
            stdout="approved-output\n",
            stderr="",
            truncated=False,
            timed_out=False,
            sandbox_backend="fake",
        ),
    )

    tool_registry = ToolRegistry()
    tool_registry.register(ToolSpec(
        name="run_skill_script",
        description="Run a bundled skill script.",
        parameters=RUN_SKILL_SCRIPT_PARAMETERS,
        handler=make_run_skill_script(skill_registry, workspace, sandbox_runner=runner),
    ))

    broker = ApprovalBroker()
    disconnected = Event()
    announced: list[str] = []

    def approve_tool(call: ToolCall, expires_at: float) -> str:
        if not policy.requires_approval(call.name):
            return "approved"
        effective_expiry = monotonic() - 1.0 if outcome_mode == "expired" else expires_at
        if outcome_mode == "cancelled":
            disconnected.set()

        def announce(approval_id: str) -> None:
            announced.append(approval_id)
            if outcome_mode in ("approve", "deny"):
                Thread(
                    target=lambda: broker.submit_decision("sess-1", "run-1", approval_id, outcome_mode),
                    daemon=True,
                ).start()

        _, decision = broker.wait_for_decision(
            "sess-1", "run-1", effective_expiry, disconnected, announce,
        )
        return decision

    model = Mock(spec=ModelAdapter, generate=Mock(side_effect=[
        Message(
            role=RoleEnum.ASSISTANT,
            tool_calls=[ToolCall(
                id="call-1",
                name="run_skill_script",
                arguments={"skill_name": "gated-skill", "script_path": "scripts/run.py"},
            )],
        ),
        Message(role=RoleEnum.ASSISTANT, content="done"),
    ]))
    session = Session(id="sess-1", messages=[Message(role=RoleEnum.USER, content="run script")])
    AgentRuntime(model, tool_registry).advance(session, approve_tool=approve_tool)

    tool_msg = next(msg for msg in session.messages if msg.role == RoleEnum.TOOL)
    assert tool_msg.name == "run_skill_script"
    assert expected_marker in tool_msg.content
    if outcome_mode == "approve":
        assert len(runner.calls) == 1
        assert len(announced) == 1
    else:
        assert runner.calls == []


def test_build_skill_script_approval_metadata_surfaces_source_and_args(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)

    _write_skill_with_script(workspace, ".agents", "ws-skill")
    _write_skill_with_script(home, ".claude", "user-skill")

    registry = _discover_workspace_registry(workspace)

    ws_meta = build_skill_script_approval_metadata(
        registry,
        {"skill_name": "ws-skill", "script_path": "scripts/run.py", "args": ["--dry-run", "target"]},
    )
    assert ws_meta["skill_name"] == "ws-skill"
    assert ws_meta["source"] == "workspace"
    assert ws_meta["script_path"] == "scripts/run.py"
    assert ws_meta["args"] == ["--dry-run", "target"]

    user_meta = build_skill_script_approval_metadata(
        registry,
        {"skill_name": "user-skill", "script_path": "scripts/run.py"},
    )
    assert user_meta["skill_name"] == "user-skill"
    assert user_meta["source"] == "user"
    assert user_meta["script_path"] == "scripts/run.py"
    assert user_meta["args"] == []


# ---------------------------------------------------------------------------
# 4. Env stripping & resource cap tests
# ---------------------------------------------------------------------------


def test_env_stripping_removes_ambient_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = _real_sandbox_or_skip()
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)

    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai-secret")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-secret")
    monkeypatch.setenv("HARNESS_TEST_SECRET", "harness-secret")

    _write_skill_with_script(
        workspace,
        ".agents",
        "env-skill",
        script_content=(
            "import json, os\n"
            "print(json.dumps({\n"
            "    'openai': os.getenv('OPENAI_API_KEY'),\n"
            "    'anthropic': os.getenv('ANTHROPIC_API_KEY'),\n"
            "    'harness': os.getenv('HARNESS_TEST_SECRET'),\n"
            "}))\n"
        ),
    )
    registry = _discover_workspace_registry(workspace)
    handler = make_run_skill_script(registry, workspace, sandbox_runner=runner)

    result = handler(skill_name="env-skill", script_path="scripts/run.py")
    assert result["exit_code"] == 0
    assert json.loads(result["stdout"]) == {
        "openai": None,
        "anthropic": None,
        "harness": None,
    }


def test_timeout_kills_process_group_including_descendant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = _real_sandbox_or_skip()
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)

    _write_skill_with_script(
        workspace,
        ".agents",
        "hang-skill",
        script_content=(
            "import subprocess, sys, time\n"
            "print('started', flush=True)\n"
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
            "time.sleep(30)\n"
        ),
    )
    registry = _discover_workspace_registry(workspace)
    handler = make_run_skill_script(registry, workspace, sandbox_runner=runner)

    result = handler(skill_name="hang-skill", script_path="scripts/run.py", timeout_seconds=1)
    assert result["timed_out"] is True
    assert result["exit_code"] is None
    assert "started\n" in result["stdout"]


def test_max_bytes_truncates_combined_output_and_preserves_exit_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = _real_sandbox_or_skip()
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)

    _write_skill_with_script(
        workspace,
        ".agents",
        "flood-skill",
        script_content=(
            "import sys\n"
            "print('x' * 100_000)\n"
            "print('y' * 100_000, file=sys.stderr)\n"
            "raise SystemExit(3)\n"
        ),
    )
    registry = _discover_workspace_registry(workspace)
    handler = make_run_skill_script(registry, workspace, sandbox_runner=runner)

    result = handler(skill_name="flood-skill", script_path="scripts/run.py", max_bytes=200)
    assert result["exit_code"] == 3
    assert len(result["stdout"]) + len(result["stderr"]) == 200
    assert result["truncated"] is True
    assert result["timed_out"] is False


def test_args_passed_without_shell_interpolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = _real_sandbox_or_skip()
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)

    _write_skill_with_script(
        workspace,
        ".agents",
        "args-skill",
        script_content="import json, sys\nprint(json.dumps(sys.argv[1:]))\n",
    )
    registry = _discover_workspace_registry(workspace)
    handler = make_run_skill_script(registry, workspace, sandbox_runner=runner)

    raw_args = ["$(echo pwned)", "a; echo b", "hello world"]
    result = handler(skill_name="args-skill", script_path="scripts/run.py", args=raw_args)
    assert result["exit_code"] == 0
    assert json.loads(result["stdout"]) == raw_args


# ---------------------------------------------------------------------------
# 5. Real macOS sandbox-exec isolation smoke tests
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    not SeatbeltSandboxRunner.is_available(),
    reason="macOS sandbox-exec (Seatbelt) is not available",
)
def test_seatbelt_blocks_reading_secrets_outside_workspace_and_skill_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_home = Path.home()
    fake_home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    outside_secret_dir = tmp_path / "outside_secrets"
    fake_home.mkdir()
    workspace.mkdir()
    outside_secret_dir.mkdir()
    outside_secret = outside_secret_dir / "secret.txt"
    outside_secret.write_text("top-secret-value\n", encoding="utf-8")

    monkeypatch.setattr(Path, "home", lambda: fake_home)

    probe_paths = [str(outside_secret)]
    for candidate in (real_home / ".ssh", real_home / ".aws"):
        if candidate.exists():
            probe_paths.append(str(candidate))

    _write_skill_with_script(
        workspace,
        ".agents",
        "read-probe",
        script_content=(
            "import json, os, sys\n"
            "results = {}\n"
            "for target in sys.argv[1:]:\n"
            "    try:\n"
            "        if os.path.isdir(target):\n"
            "            os.listdir(target)\n"
            "        else:\n"
            "            with open(target, 'r', encoding='utf-8') as f:\n"
            "                f.read()\n"
            "        results[target] = 'ALLOWED'\n"
            "    except PermissionError:\n"
            "        results[target] = 'DENIED'\n"
            "print(json.dumps(results))\n"
        ),
    )
    registry = _discover_workspace_registry(workspace)
    handler = make_run_skill_script(registry, workspace, sandbox_runner=SeatbeltSandboxRunner())

    result = handler(skill_name="read-probe", script_path="scripts/run.py", args=probe_paths)
    assert result["exit_code"] == 0
    assert result["sandbox_backend"] == "seatbelt"
    outcomes = json.loads(result["stdout"])
    assert outcomes == {path: "DENIED" for path in probe_paths}


@pytest.mark.skipif(
    not SeatbeltSandboxRunner.is_available(),
    reason="macOS sandbox-exec (Seatbelt) is not available",
)
def test_seatbelt_blocks_outbound_network_when_allow_network_false(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)

    _write_skill_with_script(
        workspace,
        ".agents",
        "net-probe",
        script_content=(
            "import socket\n"
            "try:\n"
            "    sock = socket.create_connection(('1.1.1.1', 80), timeout=2)\n"
            "    sock.close()\n"
            "    print('NET_ALLOWED')\n"
            "except OSError:\n"
            "    print('NET_DENIED')\n"
        ),
    )
    registry = _discover_workspace_registry(workspace)
    handler = make_run_skill_script(
        registry,
        workspace,
        sandbox_runner=SeatbeltSandboxRunner(),
        allow_network=False,
    )

    result = handler(skill_name="net-probe", script_path="scripts/run.py")
    assert result["exit_code"] == 0
    assert result["stdout"].strip() == "NET_DENIED"


@pytest.mark.skipif(
    not SeatbeltSandboxRunner.is_available(),
    reason="macOS sandbox-exec (Seatbelt) is not available",
)
def test_seatbelt_blocks_writes_outside_writable_dirs_and_allows_workspace_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    outside_dir = tmp_path / "outside_write"
    home.mkdir()
    workspace.mkdir()
    outside_dir.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)

    outside_target = outside_dir / "escape.txt"
    workspace_target = workspace / "output.txt"

    _write_skill_with_script(
        workspace,
        ".agents",
        "write-probe",
        script_content=(
            "import json, sys\n"
            "outside_path, workspace_path = sys.argv[1], sys.argv[2]\n"
            "report = {}\n"
            "try:\n"
            "    with open(outside_path, 'w', encoding='utf-8') as f:\n"
            "        f.write('pwned')\n"
            "    report['outside'] = 'ALLOWED'\n"
            "except PermissionError:\n"
            "    report['outside'] = 'DENIED'\n"
            "with open(workspace_path, 'w', encoding='utf-8') as f:\n"
            "    f.write('ok')\n"
            "report['workspace'] = 'ALLOWED'\n"
            "print(json.dumps(report))\n"
        ),
    )
    registry = _discover_workspace_registry(workspace)
    handler = make_run_skill_script(registry, workspace, sandbox_runner=SeatbeltSandboxRunner())

    result = handler(
        skill_name="write-probe",
        script_path="scripts/run.py",
        args=[str(outside_target), str(workspace_target)],
    )
    assert result["exit_code"] == 0
    assert json.loads(result["stdout"]) == {"outside": "DENIED", "workspace": "ALLOWED"}
    assert not outside_target.exists()
    assert workspace_target.read_text(encoding="utf-8") == "ok"


# ---------------------------------------------------------------------------
# 6. Fail-closed test
# ---------------------------------------------------------------------------


def test_fail_closed_when_no_sandbox_backend_available(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)

    marker = workspace / "should_not_exist.txt"
    _write_skill_with_script(
        workspace,
        ".agents",
        "fail-closed-skill",
        script_content=f"open({str(marker)!r}, 'w').write('ran')\n",
    )
    registry = _discover_workspace_registry(workspace)

    monkeypatch.setattr(SeatbeltSandboxRunner, "is_available", staticmethod(lambda: False))
    monkeypatch.setattr(BubblewrapSandboxRunner, "is_available", staticmethod(lambda: False))

    with pytest.raises(ToolError) as detect_exc:
        detect_sandbox_runner()
    assert detect_exc.value.code == "sandbox_unavailable"

    handler = make_run_skill_script(registry, workspace)
    with pytest.raises(ToolError) as run_exc:
        handler(skill_name="fail-closed-skill", script_path="scripts/run.py")
    assert run_exc.value.code == "sandbox_unavailable"
    assert not marker.exists()


# ---------------------------------------------------------------------------
# 7. Runtime factory wiring test
# ---------------------------------------------------------------------------


def test_runtime_factory_wires_run_skill_script(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    data_dir = tmp_path / "data"
    home.mkdir()
    workspace.mkdir()
    data_dir.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setattr(
        runtime_factory.provider_registry,
        "create_model",
        lambda *args, **kwargs: SimpleNamespace(metadata=ModelMetadata(), close=lambda: None),
    )
    SkillRegistry.clear_cache()

    session = Session(
        id="wiring-test",
        workspace=str(workspace),
        provider="deepseek",
        model="test",
    )

    # 1. No skills available -> run_skill_script is not registered.
    _, res_empty, tools_empty = runtime_factory.build_runtime_for_session(
        session,
        data_dir=data_dir,
        workspace_settings=WorkspaceSettings(trust_workspace_skills=True),
    )
    try:
        assert not tools_empty.is_registered("run_skill_script")
    finally:
        res_empty.close()

    # 2. Skills available -> run_skill_script is registered.
    _write_skill_with_script(workspace, ".agents", "wired-skill")
    SkillRegistry.clear_cache()
    _, res_enabled, tools_enabled = runtime_factory.build_runtime_for_session(
        session,
        data_dir=data_dir,
        workspace_settings=WorkspaceSettings(trust_workspace_skills=True),
    )
    try:
        assert tools_enabled.is_registered("run_skill_script")
    finally:
        res_enabled.close()

    # 3. Respects disabled_tools=["run_skill_script"].
    _, res_disabled, tools_disabled = runtime_factory.build_runtime_for_session(
        session,
        data_dir=data_dir,
        workspace_settings=WorkspaceSettings(trust_workspace_skills=True),
        disabled_tools=["run_skill_script"],
    )
    try:
        assert not tools_disabled.is_registered("run_skill_script")
    finally:
        res_disabled.close()
