# CI/CD

Defined in `.github/workflows/ci.yml`. It runs on pushes and pull requests to `main` and `develop`,
except changes that only touch `docs/`, `CLAUDE.md` or this file.

| Job | When | What it does |
|---|---|---|
| Lint and test | Every run | Pylint on `mymoney/` and `web/` (must be 10.00), pytest, and a Bandit scan that reports without blocking |
| Build Docker image | Push to `main`, after the tests pass | Raises the build number in `version.json`, commits it, and publishes the image to GitHub's container registry as `latest` |

After a push to `main`, pull before your next commit: the build adds a version commit.

To run the same checks locally:

```bash
pip install -r requirements-dev.txt bandit
```

```bash
python -m pylint mymoney/ web/ && python -m pytest
```
