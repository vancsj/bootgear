---
name: start
description: Start an Engine run. Use when the user explicitly requests a new run.
disable-model-invocation: true
---

## Inputs and outcome

Take the user's original request. Leave the handback to `engine:clarify` and `engine:execute`.

## Procedure

If the request is empty or only whitespace, return usage: `engine:start <request>`.
Ask the user for the request. Do not invoke clarification or initialize a run.

Invoke `engine:clarify` with the original request. It settles the run and hands off to `engine:execute`.

## Host mechanics

Use the host skill interface.

### Pi

Start with `/skill:bootgear-engine-start <request>`. Use the advertised Bootgear skills by their Pi names.
