# Python package releases

The `pytrain-mcp` distribution contains the shared Python library, embedding API,
MCP server and terminal entry points. It does not bundle Qt, native speech binaries,
model weights, recordings or real `.env` files. PyCab's Mac application and Deck
Flatpak must pin the tested library version and provision their own platform
runtime. PyTrain remains optional here so a no-GPIO PyCab installation does not
accidentally install a second PyTrain distribution. The optional `native` extra
and source `requirements.txt` select `pytrain-ogr-nogpio>=2.20.2,<4`, matching Mac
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
contracts enabled on Python 3.11–3.14 using `pytrain-ogr-nogpio==2.20.2`, runs Ruff,
builds a source archive and a wheel,
checks them with Twine and the artifact verifier, installs the wheel into a fresh
virtual environment, and smoke-tests the public API and all three terminal entry
points outside the checkout, including their MCP/PyTrain version flags. The `python-distributions` artifact is retained for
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

1. Commit and push the tested source to `master`. Package version metadata is
   dynamic: `setuptools-scm` derives it from Git, matching the other PyTrain
   projects. There is no `[project].version` field to edit before each release.
2. Create and push a new numeric version tag, **without a `v` prefix**. For
   example, tag `0.9.0` builds package version `0.9.0`; tag `0.9.1a1` builds a
   prerelease recognized by PyPI. Local versions and `.dev` versions are rejected
   for publication. Both verification and build fetch full Git history and tags.
3. **Pushing that new tag automatically triggers validation and publication.**
   The tag must point at the checked-out commit in `master` history, and the
   Git-derived version must exactly match its canonical tag. Ordinary branch
   pushes, tag deletions/updates and manual workflow runs do not publish. A GitHub
   release is optional and does not trigger this workflow.
4. The workflow reruns validation, builds and checks the distributions, then passes
   those exact artifacts to the isolated publish job. That job downloads artifacts
   without checking out or executing repository code, and uses PyPA's publish
   action with attestations enabled. It does not rebuild or silently skip existing
   versions. Follow the workflow result and verify the resulting PyPI release.

For the first planned release, after this workflow change is on `master`:

```bash
git tag 0.9.0
git push origin 0.9.0
```

Those commands initiate PyPI publication. No separate Publish release button or
manual version bump is required. The workflow file and `pypi` environment names
are unchanged, so the existing Trusted Publisher registration remains applicable.

Untagged checkouts may build versions with a Git/local suffix for private validation.
Manual workflow runs allow those development artifacts but cannot publish them.
Source archives retain version metadata so building their wheels does not require
Git. Private Mac/Deck launchers accept the supplied MCP wheel version, including
older private bundles, rather than hard-coding one release filename.

Use prereleases while Mac and Deck hardware validation is underway. PyCab should
pin a specific tested version, including its prerelease suffix, in each application
build. Its end users install the application normally; they do not need pip or a
PyPI account. Android packaging and implementation remain deferred.


## Hugging Face Hub 2 compatibility

The optional `local-voice` extra accepts `huggingface-hub>=1,<3`, including the
validated 1.33.0 and 2.8.0 releases. Hub 2 uses HTTPX2 internally; the shared
model downloader uses the public `snapshot_download` API and does not install
custom HTTP clients or depend on transport-specific exception types. Pinned
revisions, selective repair, hash verification, and network-free verified cache
hits remain in place. This dependency update does not change the local speech
model or transcription backend.

PyCab must pin a release containing this dependency update before upgrading its
voice environment to Hub 2. An older `pytrain-mcp[local-voice]` release requiring
Hub `<2` cannot resolve alongside Hub 2.

## OpenAI SDK 3 compatibility

OpenAI extras require `openai>=3.74.1,<4` ([SDK release](https://pypi.org/project/openai/3.74.1/)).
The Responses, model-access preflight,
and multipart transcription API contracts remain unchanged in our adapters.
Custom test transports now use HTTPX2, the SDK's default transport. Successful
HTTPX2 requests follow the same debug-only logging policy as HTTPX; errors remain
visible. SDK retries remain disabled so a transport failure cannot replay a
possibly submitted command. The default tox matrix installs the SDK extra and
requires its real in-memory HTTP contract tests on every supported Python version.

Flatpak lock generation must resolve the new SDK and HTTPX2 dependency closure;
regenerate its target lock rather than copying old HTTPX wheel/hash entries.
This SDK migration changes cloud API integration, not the local Whisper model,
GPU runtime, or transcription performance. No live API requests are needed for
compatibility tests.
