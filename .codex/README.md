# Dot toolbox

This is the versioned home for reusable, publishable project tools, not the
machine's Codex state or a security boundary. This repository is public.
Keep credentials, private instructions, notes, real task records, and
source material outside Git. Never copy a local or home `.codex` directory here.

| Purpose | Location |
|---|---|
| Scoped handoff workflow, references, and prompt | [skills/scoped-handoff/](skills/scoped-handoff/SKILL.md) |
| Standalone taskflow CLI | [tools/taskflow.py](tools/taskflow.py) |
| Synthetic runnable fixture | [examples/task.json](examples/task.json) |
| Offline audio, reading and video analysis | [Agent skill](skills/av-perception/SKILL.md) · [CLI](tools/av.py) · [Linux / Windows setup](skills/av-perception/references/usage.md) · [Validation](skills/av-perception/references/validation.md) |
| Offline listening triage, native audio models and blind A/B | [Agent skill](skills/listening-review/SKILL.md) · [CLI](tools/listen.py) · [Blind trials](tools/listen_trial.py) · [Evidence](skills/listening-review/references/results.md) |

Run from the repository root:

```sh
python3 .codex/tools/taskflow.py plan .codex/examples/task.json
python3 -B -m unittest discover -s tests -v
```

Add future reusable tool source to `.codex/tools/` and canonical skill packages
to `.codex/skills/`. Add a short discovery entry under `.agents/skills/`
only when Codex should find the skill. Update this index and test the entry
point in a topic branch before requesting review. Project-specific code remains
in its own repository unless deliberately made generic and approved for
publication here. Nothing in this directory automatically grants access,
installs a service, changes runtime permissions, or launches a session.
