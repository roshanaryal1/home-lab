"""Exercise the shell lint commands used in CI and documented for local use."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from textwrap import dedent

import pytest

ROOT = Path(__file__).resolve().parent.parent
VERSION = "v0.0.0-test"


@pytest.fixture
def lint_step() -> str:
    workflow = (ROOT / ".github/workflows/shell-lint.yml").read_text()
    step = workflow.split("      - name: Syntax and static analysis of tracked shell scripts\n")[1]
    return dedent(step.split("        run: |\n", 1)[1].split("\n      - ", 1)[0])


@pytest.fixture
def local_instructions() -> str:
    guide = (ROOT / "docs/SHELL-VALIDATION.md").read_text()
    return guide.split("```bash\n", 1)[1].split("```", 1)[0]


def executable(path: Path, script: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{script}\n")
    path.chmod(0o755)


def run_lint(script: str, tmp_path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", "--noprofile", "--norc", "-c", script],
        cwd=tmp_path,
        env={
            "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.defpath}",
            "RUNNER_TEMP": str(tmp_path),
            "SHELLCHECK_OPTS": "--exclude=SC2086",
            "TMPDIR": str(tmp_path),
            "VERSION": VERSION,
        },
        capture_output=True,
        text=True,
        timeout=10,
    )


@pytest.mark.parametrize("commands", ["lint_step", "local_instructions"])
def test_git_failure_rejects_partial_file_list(
    commands: str, request: pytest.FixtureRequest, tmp_path: Path
) -> None:
    (tmp_path / "ok.sh").write_text("#!/bin/sh\n")
    executable(tmp_path / "bin/git", "printf '%s\\0' ok.sh\nexit 42")
    executable(tmp_path / "bin/shellcheck", "echo shellcheck-ran")
    executable(tmp_path / f"shellcheck-{VERSION}/shellcheck", "echo shellcheck-ran")

    result = run_lint(request.getfixturevalue(commands), tmp_path)

    assert result.returncode == 42, result
    assert "shellcheck-ran" not in result.stdout


@pytest.mark.parametrize("installed", [False, True])
def test_ci_fails_when_verified_binary_cannot_run(
    installed: bool, lint_step: str, tmp_path: Path
) -> None:
    (tmp_path / "ok.sh").write_text("#!/bin/sh\n")
    executable(tmp_path / "bin/git", "printf '%s\\0' ok.sh")
    executable(tmp_path / "bin/shellcheck", "echo fallback-ran")
    verified = tmp_path / f"shellcheck-{VERSION}/shellcheck"
    if installed:
        executable(verified, "exit 0")
        verified.chmod(0o644)

    result = run_lint(lint_step, tmp_path)

    assert result.returncode != 0, result
    assert str(verified) in result.stderr
    assert "fallback-ran" not in result.stdout


@pytest.mark.parametrize("commands", ["lint_step", "local_instructions"])
def test_shellcheck_gets_all_paths_with_explicit_options(
    commands: str, request: pytest.FixtureRequest, tmp_path: Path
) -> None:
    (tmp_path / "-a script.sh").write_text("#!/bin/sh\n")
    (tmp_path / "line\nbreak.sh").write_text("#!/bin/bash\n")
    executable(tmp_path / "bin/git", "printf '%s\\0' '-a script.sh' 'line\nbreak.sh'")
    capture = '''printf 'opts=[%s]\\n' "${SHELLCHECK_OPTS-}"
printf 'arg=[%s]\\n' "$@"'''
    executable(tmp_path / "bin/shellcheck", capture)
    executable(tmp_path / f"shellcheck-{VERSION}/shellcheck", capture)

    result = run_lint(request.getfixturevalue(commands), tmp_path)

    assert result.returncode == 0, result
    assert "opts=[]\n" in result.stdout
    assert "arg=[--norc]\n" in result.stdout
    assert "arg=[--]\narg=[./-a script.sh]\narg=[./line\nbreak.sh]\n" in result.stdout
    if commands == "lint_step":
        assert "checking: $'./line\\nbreak.sh'\n" in result.stdout
