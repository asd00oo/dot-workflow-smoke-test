---
name: scoped-handoff
description: Prepare, resume or hand off a bounded task; check scope, quota and the three-session standing limit before dispatch.
---

1. The leader owns the task record. Copy `.codex/examples/task.json` to a private working area outside Git. Set the authorized goal, write scope, exact commit and acceptance checks. Keep decisions, progress and next steps current.
2. Prefer resuming the same task: `python3 .codex/tools/taskflow.py resume /path/to/task.json`. Do simple work in the leader session. Delegate to a child or Codex only if it has a separate, verifiable result and improves execution. Avoid overlap and recursive dispatch.
3. Check native session status and current usage signals before dispatch. Count running children across the leader's projects (including pending or uncertain admissions as occupied); exclude from `--active` any child counted in the same batch. Preview with `plan <record> --active N --quota available|unknown|exhausted` using the actual state. The standing limit is three total concurrent children, not three per project. If a fourth is needed, first ask the owner with the exact split, total and reason. Pause at a platform limit, including any five-hour limit; capture the handoff point, don't evade it via another session. If usage is unknown, avoid unneeded parallel work.
4. Render one scoped brief with `handoff <record> <worker> --plan-id ID --active N --quota STATUS`. For a verified exception above three add `--approved-total N --approval-ref PRIVATE_REF`; never commit the reference. Recheck the split and counts against actual status before using a native dispatch tool. Rendering never grants consent, starts a chat or changes permissions.
5. Track each child and review its changes, reproduce relevant tests, then integrate only what meets the acceptance checks. Proactively report deliverables, blockers or decisions, record the next step, and continue any unaffected work. See [setup and isolation](references/setup.md).
