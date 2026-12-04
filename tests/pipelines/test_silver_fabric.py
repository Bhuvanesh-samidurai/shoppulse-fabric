"""Runs nb_silver_selftest (Spark unit tests for the Silver loads, #35) in a deployed workspace.

Skipped unless a workspace is given:

    $env:SHOPPULSE_PIPELINE_WORKSPACE = "shoppulse-feat-de1"
    $env:SHOPPULSE_SECRETS_FILE = "infra/secrets/sp-agent-de1.env"
    python -m pytest tests/pipelines/test_silver_fabric.py -q

The capacity must be running. The notebook writes only scratch tables and removes them.
"""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKSPACE = os.environ.get("SHOPPULSE_PIPELINE_WORKSPACE")
pytestmark = pytest.mark.skipif(not WORKSPACE, reason="set SHOPPULSE_PIPELINE_WORKSPACE to run the Fabric selftest")


def test_silver_selftest_passes_in_fabric():
    cmd = [sys.executable, str(ROOT / "infra/ci/run_notebooks.py"), "--workspace", WORKSPACE,
           "--pattern", "nb_silver_selftest"]
    if os.environ.get("SHOPPULSE_SECRETS_FILE"):
        cmd += ["--secrets-file", os.environ["SHOPPULSE_SECRETS_FILE"]]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=30 * 60, check=False)
    print(r.stdout, r.stderr)
    assert r.returncode == 0 and "Completed" in r.stdout
