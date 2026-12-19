# Python package releases

The `pytrain-mcp` distribution contains the shared Python library, embedding API,
MCP server and terminal entry points. It does not bundle Qt, native speech binaries,
model weights, recordings or real `.env` files. PyCab's Mac application and Deck
Flatpak must pin the tested library version and provision their own platform
runtime. PyTrain remains optional here so a no-GPIO PyCab installation does not
accidentally install a second PyTrain distribution. The optional `native` extra
and source `requirements.txt` select `pytrain-ogr-nogpio>=2.20.1,<4`, matching Mac
and Deck clients. A host already using standard `pytrain-ogr` should install the
MCP base package (plus any needed cloud extras) without the `native` extra; the
two distributions provide the same `pytrain` module and must not be combined.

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
contracts enabled on Python 3.11–3.14 using `pytrain-ogr-nogpio==2.20.1`, runs Ruff,
builds a source archive and a wheel,
checks them with Twine and the artifact verifier, installs the wheel into a fresh
virtual environment, and smoke-tests the public API and all three terminal entry
points outside the checkout. The `python-distributions` artifact is retained for
review. Every test/build job checks out the immutable event commit. The no-GPIO
variant supplies the same PyTrain module used by the Mac/Deck clients without
requiring Raspberry Pi GPIO libraries on GitHub's desktop runners. Native contract
checks remain mandatory on every Python version.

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
2. Create and push a new tag `vVERSION`. The tag must exactly match the canonical
   package version. For example, `0.2.0a1` requires `v0.2.0a1`; PyPI recognizes
   its prerelease status from the version itself. Local versions and `.dev`
   versions are rejected by this public release workflow.
3. **Pushing that new tag automatically triggers validation and publication.**
   The tagged commit must belong to `master` history, and its version must match
   the tag. Ordinary branch pushes, tag deletions/updates and manual workflow runs
   do not publish. A GitHub release is optional and does not trigger this workflow.
4. The workflow reruns validation, builds and checks the distributions, then passes
   those exact artifacts to the isolated publish job. That job downloads artifacts
   without checking out or executing repository code, and uses PyPA's publish
   action with attestations enabled. It does not rebuild or silently skip existing
   versions. Follow the workflow result and verify the resulting PyPI release.

For the current package version `0.1.0`, after this workflow change is on `master`:

```bash
git tag v0.1.0
git push origin v0.1.0
```

Those commands initiate PyPI publication. No separate Publish release button is
required. Tag the tested commit containing the updated workflow. The workflow
file and `pypi` environment names are unchanged, so the existing Trusted Publisher
registration remains applicable.

Use prereleases while Mac and Deck hardware validation is underway. PyCab should
pin a specific tested version, including its prerelease suffix, in each application
build. Its end users install the application normally; they do not need pip or a
PyPI account. Android packaging and implementation remain deferred.
