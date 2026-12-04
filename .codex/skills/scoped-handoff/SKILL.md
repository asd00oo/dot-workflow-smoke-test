---
name: scoped-handoff
description: Prepare, resume or hand off a bounded repository task; check exact scope and approval before any child session or chat fork.
---

1. The leader owns the task record. Copy `.codex/examples/task.json` into a private working area outside the repo, fill in the verified base SHA, exact goal and acceptance criteria, and update progress/next step there.
2. Use `python3 .codex/tools/taskflow.py resume /path/to/task.json` to continue in the existing session. Prefer this over creating another chat.
3. Only if independent work benefits from parallelism, use `plan` and show the owner the proposed split, count and plan ID. Verify explicit approval in the original conversation. If any scope changes, request approval of the new plan.
4. Use `handoff` only after approval. The rendered prompt is a preview; it cannot approve, create or fork a session. If an authorized native session is available, give it only the necessary context. Otherwise proceed in the leader session.
5. Verify the result against acceptance criteria, then record tests, blocker or next action in the existing task record. See [setup and isolation](references/setup.md) when configuring a checkout.
