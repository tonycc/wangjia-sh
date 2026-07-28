from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
WORKFLOW = ROOT / ".github/workflows/deploy.yml"


def test_deploy_workflow_verifies_builds_packages_and_deploys_sha_images() -> None:
    source = WORKFLOW.read_text(encoding="utf-8")
    for job in ("verify:", "build:", "package:", "deploy:"):
        assert job in source
    assert "git pull" not in source
    assert ":latest" not in source
    assert "environment: production" in source
    assert "PRODUCTION_BOOTSTRAPPED" in source
    assert "infra/production" in source
    assert "github.sha" in source
    assert "actions/upload-artifact" in source
    assert "actions/download-artifact" in source
    assert "smoke is executed inside deploy.sh" in source
    assert "npm run check:ai-render-retired-paths" in source
    assert "command_timeout: 30m" in source
    assert source.count("passphrase: ${{ secrets.DEPLOY_SSH_PASSPHRASE }}") == 2
