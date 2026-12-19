# Releasing

Releases are published by `.github/workflows/release.yml` using PyPI
[trusted publishing](https://docs.pypi.org/trusted-publishers/), so there is no PyPI
API token to create, store or rotate.

## One-time setup

Do these once, before the first release.

1. **Create GitHub environments.** In the repo, go to Settings → Environments and add
   `pypi` and `testpypi`. Optionally, give `pypi` a required reviewer (yourself), so every
   real release waits for a click before it uploads.
2. **Register the trusted publisher on PyPI.** Sign in at https://pypi.org, then go to
   Account settings → Publishing → *Add a new pending publisher*:
   - PyPI project name: `pytonal-unofficial`
   - Owner: `PittCaleb`
   - Repository name: `pytonal-unofficial`
   - Workflow name: `release.yml`
   - Environment name: `pypi`

   A *pending* publisher lets the first upload create the project, so nothing has to be
   uploaded by hand.
3. **Do the same on TestPyPI**, which is a separate site with a separate account, at
   https://test.pypi.org. Use environment name `testpypi`.

## Dry run on TestPyPI

Actions tab → **Release** → *Run workflow* (on `master`). It runs the tests, builds, and
uploads to TestPyPI only. Check the result in a throwaway virtualenv:

```bash
python -m venv /tmp/pytonal-test && /tmp/pytonal-test/bin/pip install \
  --index-url https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple/ \
  pytonal-unofficial
```

TestPyPI never accepts the same version twice either. A repeat dry run of a version
that's already there is skipped, not failed.

## Releasing a version

1. On a branch, bump `version` in `pyproject.toml` (for example `0.2.0`), then merge it
   through a PR as usual.
2. Tag the merge commit on `master` and push the tag:

   ```bash
   git switch master && git pull
   git tag -a v0.2.0 -m "v0.2.0"
   git push origin v0.2.0
   ```

3. The workflow checks that the tag matches `pyproject.toml`, runs the tests, builds,
   publishes to PyPI, and creates a GitHub release with generated notes and the built
   files.

PyPI never accepts the same version twice, and a published release can't be replaced.
To fix a bad release, publish a new patch version (and optionally *yank* the bad one on
PyPI). Stay on `0.x` while the API is still changing.
