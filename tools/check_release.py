"""Validate project/tag identity and the distributable Python artifacts without publishing."""

from __future__ import annotations

import argparse
import subprocess
import tarfile
import tomllib
import zipfile
from email.parser import BytesParser
from pathlib import Path

from packaging.utils import canonicalize_name, parse_wheel_filename
from packaging.version import Version


def project_version(root: Path, *, public: bool = True) -> Version:
    config = tomllib.loads((root / "pyproject.toml").read_text())
    project = config["project"]
    if canonicalize_name(project["name"]) != "pytrain-mcp":
        raise ValueError("Unexpected distribution name.")
    if "version" in project.get("dynamic", []):
        from setuptools_scm import get_version

        scm = config["tool"]["setuptools_scm"]
        version = Version(
            get_version(
                root=str(root),
                version_scheme=scm["version_scheme"],
                fallback_version=scm["fallback_version"],
            )
        )
    else:
        version = Version(project["version"])
    if public and (version.local is not None or version.is_devrelease):
        raise ValueError("Public releases must not use local or development versions.")
    return version


def validate_tag(root: Path, tag: str, prerelease: bool | None = None) -> None:
    version = project_version(root)
    if tag != str(version):
        raise ValueError("Release tag must exactly match the package version without a prefix.")
    if prerelease is not None and prerelease is not version.is_prerelease:
        raise ValueError("Prerelease status must match the package version.")
    config = tomllib.loads((root / "pyproject.toml").read_text())
    if "version" in config["project"].get("dynamic", []):
        head = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"])
        tagged = subprocess.check_output(
            ["git", "-C", str(root), "rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}"]
        )
        if head != tagged:
            raise ValueError("The version tag must point to the checked-out commit.")


def _check_paths(names):
    for name in names:
        path = Path(name)
        if path.name == ".env" or path.suffix.lower() in {
            ".wav",
            ".mp3",
            ".flac",
            ".bin",
            ".so",
            ".dylib",
            ".dll",
            ".exe",
        }:
            raise ValueError(
                "Unexpected credential, audio, model or native binary in distribution."
            )


def _check_metadata(raw, version):
    metadata = BytesParser().parsebytes(raw)
    if (
        canonicalize_name(metadata["Name"]) != "pytrain-mcp"
        or Version(metadata["Version"]) != version
    ):
        raise ValueError("Artifact metadata does not match the project.")


def validate_artifacts(root: Path, dist: Path) -> None:
    version = project_version(root, public=False)
    wheels, sources = list(dist.glob("*.whl")), list(dist.glob("*.tar.gz"))
    if len(wheels) != 1 or len(sources) != 1 or len(list(dist.iterdir())) != 2:
        raise ValueError("Expected exactly one wheel and one source distribution.")
    name, built_version, _, tags = parse_wheel_filename(wheels[0].name)
    if (
        name != "pytrain-mcp"
        or built_version != version
        or {str(tag) for tag in tags} != {"py3-none-any"}
    ):
        raise ValueError("Expected the matching platform-independent Python wheel.")
    with zipfile.ZipFile(wheels[0]) as wheel:
        names = wheel.namelist()
        _check_paths(names)
        required = {
            "pytrain_mcp/api.py",
            "pytrain_mcp/interfaces.py",
            "pytrain_mcp/application.py",
            "pytrain_mcp/py.typed",
        }
        if not required <= set(names):
            raise ValueError("Wheel is missing the public embedding API or type marker.")
        metadata = [n for n in names if n.endswith(".dist-info/METADATA")]
        if len(metadata) != 1:
            raise ValueError("Wheel metadata is missing or ambiguous.")
        _check_metadata(wheel.read(metadata[0]), version)
    with tarfile.open(sources[0]) as source:
        names = source.getnames()
        _check_paths(names)
        metadata = [n for n in names if n.count("/") == 1 and n.endswith("/PKG-INFO")]
        if len(metadata) != 1:
            raise ValueError("Source distribution metadata is missing or ambiguous.")
        with source.extractfile(metadata[0]) as stream:
            _check_metadata(stream.read(), version)
        required = {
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
        relative = {n.split("/", 1)[1] for n in names if "/" in n}
        if not required <= relative:
            raise ValueError("Source distribution is missing required source or documentation.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--tag")
    parser.add_argument("--prerelease", choices=("true", "false"))
    parser.add_argument("--dist", type=Path)
    args = parser.parse_args(argv)
    project_version(args.root, public=args.tag is not None)
    if args.tag is not None:
        validate_tag(
            args.root,
            args.tag,
            None if args.prerelease is None else args.prerelease == "true",
        )
    if args.dist is not None:
        validate_artifacts(args.root, args.dist)
    print("Release metadata and requested artifacts verified; nothing was published.")


if __name__ == "__main__":
    main()
