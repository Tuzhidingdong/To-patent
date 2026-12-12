from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("mode", "child_option"),
    [
        ("draft", "--paper"),
        ("revise", "--source"),
        ("audit", "--input"),
        ("submit", "--config"),
    ],
)
def test_top_level_cli_forwards_help_to_each_module(mode: str, child_option: str):
    result = subprocess.run(
        [sys.executable, "to_patent.py", "--mode", mode, "--help"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert child_option in result.stdout
    assert "Workflow mode" not in result.stdout


def test_top_level_cli_help_lists_modes():
    result = subprocess.run(
        [sys.executable, "to_patent.py", "--help"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert all(mode in result.stdout for mode in ("draft", "revise", "audit", "submit"))


def test_top_level_cli_forwards_browser_search_option():
    result = subprocess.run(
        [sys.executable, "to_patent.py", "--mode", "audit", "--help"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "--browser-search" in result.stdout
    assert "--browser-cdp-url" in result.stdout



@pytest.mark.parametrize("mode", ["draft", "revise"])
def test_draft_and_revise_cli_help_expose_browser_search_options(mode: str):
    result = subprocess.run(
        [sys.executable, "to_patent.py", "--mode", mode, "--help"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    for option in (
        "--browser-search",
        "--browser-cdp-url",
        "--browser-user-data-dir",
        "--browser-headed",
    ):
        assert option in result.stdout
