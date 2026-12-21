"""Release identity, artifact contents and the publish-only workflow boundary."""

import io
import tarfile
import zipfile
from pathlib import Path

import pytest
import yaml

from tools.check_release import project_version, validate_artifacts, validate_tag


@pytest.fixture
def project(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "pytrain-mcp"\nversion = "0.2.0a1"\n'
    )
    return tmp_path


def distributions(root, extra=None, omit=None):
    dist = root / "dist"
    dist.mkdir()
    metadata = b"Name: pytrain-mcp\nVersion: 0.2.0a1\n"
    wheel_files = {
        "pytrain_mcp/api.py": b"",
        "pytrain_mcp/interfaces.py": b"",
        "pytrain_mcp/application.py": b"",
        "pytrain_mcp/py.typed": b"",
        "pytrain_mcp-0.2.0a1.dist-info/METADATA": metadata,
    }
    if extra:
        wheel_files[extra] = b"fixture"
    if omit:
        wheel_files.pop(omit)
    with zipfile.ZipFile(dist / "pytrain_mcp-0.2.0a1-py3-none-any.whl", "w") as archive:
        for name, data in wheel_files.items():
            archive.writestr(name, data)
    source_files = {
        "PKG-INFO",
        "pyproject.toml",
        "src/pytrain_mcp/py.typed",
        "src/pytrain_mcp/api.py",
        "tools/check_release.py",
        "tools/build-whisper-metal.sh",
        "tools/mac-voice-launcher.c",
        "cli/mac-voice/run-pycab-voice-pilot.sh",
        "cli/deck-speech/run-pycab-voice-pilot.sh",
        "doc/shared-interfaces.md",
        "doc/releases.md",
    }
    with tarfile.open(dist / "pytrain_mcp-0.2.0a1.tar.gz", "w:gz") as archive:
        for name in source_files:
            data = metadata if name == "PKG-INFO" else b"fixture"
            entry = tarfile.TarInfo("pytrain_mcp-0.2.0a1/" + name)
            entry.size = len(data)
            archive.addfile(entry, io.BytesIO(data))
    return dist


def test_release_prerelease_identity_and_portable_artifacts(project):
    # Tag pushes derive prerelease status directly from the package version.
    validate_tag(project, "0.2.0a1")
    validate_tag(project, "0.2.0a1", True)
    validate_artifacts(project, distributions(project))
    with pytest.raises(ValueError, match="status"):
        validate_tag(project, "0.2.0a1", False)
    with pytest.raises(ValueError, match="exactly match"):
        validate_tag(project, "0.2.0", True)


@pytest.mark.parametrize("version", ["0.2.0+private", "0.2.0.dev1"])
def test_private_build_versions_cannot_be_published(project, version):
    path = project / "pyproject.toml"
    path.write_text(path.read_text().replace("0.2.0a1", version))
    with pytest.raises(ValueError, match="local or development"):
        project_version(project)


@pytest.mark.parametrize("extra", [".env", "recording.wav", "model.bin", "native/lib.so"])
def test_release_rejects_local_credentials_recordings_weights_and_native_binaries(project, extra):
    with pytest.raises(ValueError, match="Unexpected credential"):
        validate_artifacts(project, distributions(project, extra=extra))


def test_release_requires_type_marker_and_matching_metadata(project):
    dist = distributions(project, omit="pytrain_mcp/py.typed")
    with pytest.raises(ValueError, match="public embedding API"):
        validate_artifacts(project, dist)
    path = project / "pyproject.toml"
    path.write_text(path.read_text().replace("0.2.0a1", "0.2.0a2"))
    with pytest.raises(ValueError, match="matching platform-independent"):
        validate_artifacts(project, dist)


def test_publish_requires_a_new_version_tag_and_uses_only_verified_artifacts():
    root = Path(__file__).resolve().parents[1]
    workflow = yaml.load(
        (root / ".github/workflows/publish.yml").read_text(), Loader=yaml.BaseLoader
    )
    assert workflow["on"]["push"] == {"tags": ["[0-9]*"]}
    assert "release" not in workflow["on"]
    assert "workflow_dispatch" in workflow["on"]
    assert workflow["permissions"] == {"contents": "read"}
    verify, build, publish = (workflow["jobs"][name] for name in ("verify", "build", "publish"))
    assert verify["strategy"]["matrix"]["python-version"] == ["3.11", "3.12", "3.13", "3.14"]
    assert any(
        step.get("run") == 'python -m pip install ".[dev,openai]" "pytrain-ogr-nogpio==2.20.2"'
        for step in verify["steps"]
    )
    test_step = next(step for step in verify["steps"] if step.get("run") == "python -m pytest")
    assert test_step["env"] == {
        "PYTRAIN_MCP_REQUIRE_NATIVE_TESTS": "1",
        "PYTRAIN_MCP_REQUIRE_OPENAI_TESTS": "1",
    }
    assert build["needs"] == "verify" and publish["needs"] == "build"
    assert verify["if"] == (
        "github.event_name == 'workflow_dispatch' || "
        "(github.event.created == true && github.event.deleted == false)"
    )
    guard = next(
        step for step in verify["steps"] if step.get("name", "").startswith("Verify release")
    )
    assert guard["if"] == "github.event_name == 'push'"
    assert guard["env"] == {"RELEASE_TAG": "${{ github.ref_name }}"}
    assert 'python tools/check_release.py --tag "$RELEASE_TAG"' in guard["run"]
    assert "git merge-base --is-ancestor HEAD origin/master" in guard["run"]
    # Every validation/build job uses the immutable event commit, not a movable tag.
    assert verify["steps"][0]["with"]["ref"] == "${{ github.sha }}"
    assert build["steps"][0]["with"]["ref"] == "${{ github.sha }}"
    assert build["steps"][0]["with"]["fetch-depth"] == "0"
    assert publish["if"] == (
        "github.event_name == 'push' && github.event.created == true "
        "&& github.event.deleted == false && startsWith(github.ref, 'refs/tags/') "
        "&& github.repository == 'cdswindell/PyTrainMcp'"
    )
    assert publish["environment"]["name"] == "pypi"
    assert publish["permissions"] == {"id-token": "write"}
    assert "permissions" not in verify and "permissions" not in build
    assert all("run" not in step for step in publish["steps"])
    assert "download-artifact" in publish["steps"][0]["uses"]
    assert publish["steps"][0]["with"]["name"] == "python-distributions"
    assert publish["steps"][-1]["uses"] == "pypa/gh-action-pypi-publish@release/v1"
    assert publish["steps"][-1]["with"] == {"attestations": "true"}


def test_final_version_tag_does_not_require_a_github_release(project):
    path = project / "pyproject.toml"
    path.write_text(path.read_text().replace("0.2.0a1", "0.2.0"))
    validate_tag(project, "0.2.0")
    with pytest.raises(ValueError, match="exactly match"):
        validate_tag(project, "v0.2.1")


def test_git_tag_defines_package_version_without_manual_metadata(tmp_path):
    import subprocess

    config = tmp_path / "pyproject.toml"
    config.write_text(
        '[project]\nname = "pytrain-mcp"\ndynamic = ["version"]\n'
        '[tool.setuptools_scm]\nversion_scheme = "only-version"\nfallback_version = "0.0.0"\n'
    )

    def git(*args):
        return subprocess.check_output(["git", "-C", str(tmp_path), *args], stderr=subprocess.PIPE)

    git("init")
    git("config", "user.name", "Release test")
    git("config", "user.email", "release-test@example.invalid")
    git("config", "commit.gpgsign", "false")
    git("add", "pyproject.toml")
    git("commit", "-m", "Prepare tag-based release")
    git("tag", "0.9.0")
    assert str(project_version(tmp_path)) == "0.9.0"
    validate_tag(tmp_path, "0.9.0")
    with pytest.raises(ValueError, match="without a prefix"):
        validate_tag(tmp_path, "v0.9.0")
    config.write_text(config.read_text() + "\n# Development change\n")
    with pytest.raises(ValueError, match="local or development"):
        validate_tag(tmp_path, "0.9.0")
    assert project_version(tmp_path, public=False).local is not None
