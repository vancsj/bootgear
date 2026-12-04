# Advisor

Advisor connects Claude Code and Codex CLI for second opinions, rewrites, and scoped review.
Either host can request advice or listen for work.

Direct advice runs the peer CLI once with a full prompt.
Persistent advice uses the shared coordination store.
The Converge planner creates tracked assignments. Main uses messages for questions and reminders.
Poll acknowledgement marks delivery. `complete aN` closes assigned work.
Advisors send questions and blockers to main. They do not ask the end user.

See the [Advisor skill](skills/advisor/SKILL.md) for host instructions and handbacks.
