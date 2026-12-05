"""Contract tests for IBW-12 GitHub Actions workflows, pytest markers, and docs."""
from __future__ import annotations

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_ci_and_publish_workflows_enforce_permissions_timeouts_and_targets() -> None:
    ci_data = yaml.safe_load(
        (REPO_ROOT / '.github' / 'workflows' / 'ci.yml').read_text(encoding='utf-8')
    )
    assert ci_data['permissions'] == {'contents': 'read'}
    triggers = ci_data.get('on') or ci_data.get(True)
    assert 'dev' in triggers['push']['branches']
    assert 'dev' in triggers['pull_request']['branches']
    for job_name, job in ci_data['jobs'].items():
        assert 'timeout-minutes' in job, f'{job_name} missing timeout-minutes'

    publish_data = yaml.safe_load(
        (REPO_ROOT / '.github' / 'workflows' / 'publish.yml').read_text(encoding='utf-8')
    )
    assert publish_data['permissions']['contents'] == 'read'
    assert publish_data['jobs']['build']['timeout-minutes'] == 15
    step_names = [s.get('name') for s in publish_data['jobs']['build']['steps']]
    assert 'Publish to TestPyPI' in step_names
    assert 'Publish to PyPI' in step_names


def test_bilingual_docs_document_tls_default_and_boundaries() -> None:
    readme = (REPO_ROOT / 'README.md').read_text(encoding='utf-8')
    docs_index = (REPO_ROOT / 'docs' / 'index.md').read_text(encoding='utf-8')

    for content in (readme, docs_index):
        assert 'verify_ssl=True' in content
        assert 'IB_WEB_VERIFY_SSL=false' in content
        assert 'ServiceExecutionSession' in content
