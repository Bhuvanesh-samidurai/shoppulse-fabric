"""#150: CI publishes without refresh, runs DDL, then refreshes semantic models (a model may read DDL-made tables)."""
import pathlib
import sys

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "infra" / "ci"))
from deploy import parts_for, refresh_parts

JOBS = yaml.safe_load((ROOT / ".github" / "workflows" / "deploy.yml").read_text())["jobs"]


def runs(job):
    return [s.get("run", "") for s in JOBS[job]["steps"]]


def index(cmds, needle):
    hits = [i for i, c in enumerate(cmds) if needle in c]
    assert hits, f"no step runs {needle!r}"
    return hits[0]


@pytest.mark.parametrize("job,env", [("dev", "dev"), ("test", "test"), ("prod", "prod")])
def test_refresh_runs_after_ddl(job, env):
    cmds = runs(job)
    publish = index(cmds, f"deploy.py --env {env} --no-refresh")
    ddl = index(cmds, '--pattern "nb_ddl_*"')
    refresh = index(cmds, f"deploy.py --env {env} --refresh-only")
    assert publish < ddl < refresh
    plain = [c for c in cmds if f"deploy.py --env {env}" in c and not any(
        f in c for f in ("--no-refresh", "--refresh-only", "--dry-run"))]
    assert not plain, f"{job}: a deploy step would refresh before DDL: {plain}"


def test_test_job_refreshes_before_integration_tests():
    cmds = runs("test")
    assert index(cmds, "--refresh-only") < index(cmds, "tests/integration")


def test_only_bi_has_a_semantic_model_to_refresh():
    assert refresh_parts(parts_for("prod", None)) == ("bi",)
    assert refresh_parts(parts_for("feat", "ai")) == ()
