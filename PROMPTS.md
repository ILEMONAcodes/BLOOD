# Prompts to copy

## First session
Read CLAUDE.md, docs/01-review.md, docs/02-architecture.md and tasks/PROGRESS.md.
Do not write code. In under 300 words tell me what we are building, what is unclear,
and your plan for task 1.1. Then wait.

## Each task
Read CLAUDE.md and tasks/PROGRESS.md. Do task <ID> from tasks/<phase file>.
Read the specs it names. Plan first and wait for my "go". Then write code and tests,
run make check, show the output, and update PROGRESS.md.

## Review (use a fresh chat)
Act as a sceptical reviewer of the last commit. Check it against CLAUDE.md and the task's
"Done when". Look for money-loss bugs, floats, duplicate processing, unhandled unknown
states, leaked secrets and tests that prove nothing. List findings by severity. Do not edit.

## Bug
Here is the error: <paste>. Find the root cause, write a failing test that reproduces it,
then fix it. Explain the cause in plain English.

## When the AI drifts
Stop. Re-read CLAUDE.md. Tell me which rule or task boundary you crossed, then propose the smallest correction.
