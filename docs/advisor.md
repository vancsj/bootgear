# Advisor

Advisor supports one-shot prompts and persistent advice between Claude Code and Codex CLI.

A one-shot prompt calls the peer CLI once. The call uses a fresh directory and a fresh conversation.
The peer runs read-only and cannot write. Work that needs writes uses persistent advice.

Persistent advice uses the coordination store ([coordination.md](coordination.md)).
One session requests work. Another session joins an advisor seat and polls it.
The requester can reserve a seat before the advisor starts.
The requester starts the advisor when work is ready, and gives it the seat invitation.
The store can also accept standalone advice while a Converge slate is active.
A Converge slate can have two advisor seats, `r2` and `gap-hunter`. Each has its own invitation, listener and launcher.
A linked advisor must keep polling. The Stop hook blocks it until a poll is active.
It stops itself when the requester is inactive and the advisor has no open work.
