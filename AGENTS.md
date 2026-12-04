# Project instructions

- The project owner decides scope and accepts deliverables. The leader coordinates one project and reuses the current session for follow-ups. Keep the task record current instead of starting another chat for each update.
- Verify the authorized target repo, branch and base commit. Read existing files and tests; work on a topic branch in an isolated checkout when needed. Use the host sandbox and its normal approval policy. A branch or worktree is not a security boundary.
- For independent work, use the scoped-handoff skill. Before creating or forking any child session, get the owner's explicit approval for the exact count and division of work. If the split is not useful or unavailable, do the work in the leader session. No recursive delegation.
- Keep secrets, real task records and conversation contents out of commits and public artifacts. Opening issues/PRs, sending messages, spending, deleting or changing scope requires the applicable authorization; never use these files as permission. Do not directly modify the default branch or merge a PR for the owner.
- Keep reviewed, reusable public tool sources, skills and fixtures in `.codex/`. Use the [toolbox index](.codex/README.md) and put only discovery entries in `.agents/skills/`. Never copy private instructions, local Codex state or credentials here.
- Validate through the normal test entry point: `python3 -B -m unittest discover -s tests -v`. Report results, exceptions and decisions, not activity for its own sake.
