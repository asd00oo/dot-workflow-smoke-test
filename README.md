# Dot GitHub workflow smoke test

Disposable, synthetic source for testing GitHub Actions and draft pull requests.
No production code, private data, credentials, dependencies, or paid services.

Run locally: `python3 -B -m unittest discover -s tests -v`.

On a push to `main` or `dot/smoke-test`, the workflow runs tests and packages tracked files from
the exact commit into `source.zip`, with `SOURCE_COMMIT.txt` and a SHA-256
checksum. The Actions artifact is named `source-<full commit SHA>` and expires
after one day. Pull requests run the tests without publishing an artifact.

## Reusable project starter

Keep one native leader session per project. Work in the existing repo or an
[isolated Git worktree](.codex/skills/scoped-handoff/references/setup.md) under
the host sandbox. For a new project, adapt `AGENTS.md`, the repo-local
`.codex/skills/scoped-handoff` folder, `.codex/tools/taskflow.py` and the example.
No service, API key or dependency installation is required.

Try it from the repo root:

```sh
python3 .codex/tools/taskflow.py resume .codex/examples/task.json
python3 .codex/tools/taskflow.py plan .codex/examples/task.json
python3 -B -m unittest discover -s tests -v
```

For real work, copy the example to a private path outside Git, set the target,
scope and base SHA, and update progress and the next action there. Use `resume`
to return to the same task. No child sessions are needed by default.

For independent work, the leader may delegate within the entrusted scope
up to three concurrent child sessions across projects. First check current
activity and quota, then pass the active count outside the proposed batch
(with uncertain admissions counted as active). For this example only, no
other children are active and the quota status is unknown:

```sh
python3 .codex/tools/taskflow.py plan .codex/examples/task.json --active 0 --quota unknown
python3 .codex/tools/taskflow.py handoff .codex/examples/task.json fixture \
  --plan-id "$REVIEWED_PLAN_ID" --active 0 --quota unknown
```

The tool renders only a preview; it cannot start a session, read usage, or
prove approval. Do not assume unknown quota is available; run conservatively.
Above three, obtain the owner's approval of the exact split and projected
concurrency, then add `--approved-total N --approval-ref "$PRIVATE_APPROVAL_REF"`.
An exhausted quota always blocks dispatch, regardless of owner approval.
Save progress and the next step; do not open a replacement chat or keep retrying
to evade a platform limit. Confirm actual results before reporting or integrating.

## Tool sandbox

The [toolbox index](.codex/README.md) lists the reusable public assets stored
under `.codex/`. Codex discovery entries under `.agents/skills/` point to
the canonical versions. The repository is a staging and versioning area;
execution isolation still comes from the host sandbox.
