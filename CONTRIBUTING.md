# Contributing

## Branches
- `main` always works. Don't commit to it directly.
- Create a short branch from `main`: `feat/...`, `fix/...`, `docs/...`, `test/...`, `chore/...`.
- Open a pull request and merge it once the checks pass.

## Commits
Use [Conventional Commits](https://www.conventionalcommits.org): `type: what changed`.
One logical change per commit. Example: `fix: enforce the upload limit`.

## Releases
Update `CHANGELOG.md`, then tag `main` using [semantic versioning](https://semver.org):
`git tag -a v1.2.0 -m "v1.2.0"` and `git push origin v1.2.0`.

## Checks
    pip install -r requirements-dev.txt
    ruff check .
    pytest
