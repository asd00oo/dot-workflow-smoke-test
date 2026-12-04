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

If the owner approves the exact proposed count and division of work, the leader
may render one bounded prompt with:

```sh
python3 .codex/tools/taskflow.py handoff /path/to/task.json fixture \
  --approved-plan "$APPROVED_PLAN_ID" --approval-ref "$PRIVATE_APPROVAL_REF"
```

Only supply those values after checking the actual owner decision. The plan ID
detects a changed scope; the program does not verify consent or launch anything.
The bundled example and test approvals are synthetic.

## Tool sandbox

The [toolbox index](.codex/README.md) lists the reusable public assets stored
under `.codex/`. Codex discovery entries under `.agents/skills/` point to
the canonical versions. The repository is a staging and versioning area;
execution isolation still comes from the host sandbox.
