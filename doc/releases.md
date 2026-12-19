# Python package releases

The `pytrain-mcp` distribution contains the shared Python library, embedding API,
MCP server and terminal entry points. It does not bundle Qt, native speech binaries,
model weights, recordings or real `.env` files. PyCab's Mac application and Deck
Flatpak must pin the tested library version and provision their own platform
runtime. PyTrain remains optional here so a no-GPIO PyCab installation does not
accidentally install a second standard PyTrain distribution.

## Trusted Publisher

The owner registers these values on PyPI (a pending publisher for a new project):

| Field | Value |
| --- | --- |
| Project | `pytrain-mcp` |
| GitHub owner | `cdswindell` |
| Repository | `PyTrainMcp` |
| Workflow filename | `publish.yml` |
| Environment | `pypi` |

The workflow declares the GitHub environment `pypi`. Repository owners can configure
its deployment protections in GitHub Settings / Environments. No PyPI API token
or password is required; only the publish job receives `id-token: write` for OIDC.
See [PyPI Trusted Publishing](https://docs.pypi.org/trusted-publishers/using-a-publisher/).

## Build-only validation

Use Actions / Python package release / Run workflow to validate the current
commit. Manual dispatch cannot publish. It runs full tests with native and OpenAI
contracts enabled on Python 3.11–3.14, runs Ruff, builds a source archive and a wheel,
checks them with Twine and the artifact verifier, installs the wheel into a fresh
virtual environment, and smoke-tests the public API and all three terminal entry
points outside the checkout. The `python-distributions` artifact is retained for
review. Every test/build job checks out the immutable event commit.

Locally, the equivalent package validation is:

```bash
python -m ruff check .
python -m ruff format --check .
python -m tox -p
python -m build --outdir /tmp/pytrain-mcp-release-dist
python -m twine check --strict /tmp/pytrain-mcp-release-dist/*
python tools/check_release.py --dist /tmp/pytrain-mcp-release-dist
```

Use an empty output directory; the verifier requires exactly one wheel and one
source archive. Twine is a release-tool dependency installed separately, not an
application dependency. Building through `python -m build` also verifies that the
wheel can be built from the source archive. Source archives include the platform
build scripts, example configuration, vocabulary and deployment documentation.

## Publish a release

1. Select a version, update `[project].version` in `pyproject.toml`, run validation,
   and commit/push it to `master`. Keep application dependency pins and any private
   bundle manifests/launcher wheel references consistent when preparing a version
   change. This implementation does not change the current version or publish it.
2. Tag the tested commit as `vVERSION`. The tag must exactly match the canonical
   package version. For example, `0.2.0a1` requires `v0.2.0a1` and a GitHub
   prerelease; a final version requires a final GitHub release. Local versions and
   `.dev` versions are rejected by this public release workflow.
3. Publish the GitHub release for that tag. Draft creation, ordinary pushes and
   manual workflow runs do not publish to PyPI. The tagged commit must belong to
   `master` history; a version/tag/prerelease mismatch fails before publication.
4. The workflow reruns validation, builds and checks the distributions, then passes
   those exact artifacts to the isolated publish job. That job downloads artifacts
   without checking out or executing repository code, and uses PyPA's publish
   action with attestations enabled. It does not rebuild or silently skip existing
   versions. Follow the workflow result and verify the resulting PyPI release.

Use prereleases while Mac and Deck hardware validation is underway. PyCab should
pin a specific tested version, including its prerelease suffix, in each application
build. Its end users install the application normally; they do not need pip or a
PyPI account. Android packaging and implementation remain deferred.
