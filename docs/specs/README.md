# Specs

Every feature starts as a spec in this folder, before any code. Files are
numbered in the order they were written: `001-shift-monitor.md`, and so on.

A spec is short. It has five parts.

1. **What it does**, in two or three sentences a non-engineer could follow.
2. **Rules it must never break.** For example: never two caregivers confirmed
   for one shift.
3. **Behaviour**, as a list of cases: "when X happens, the system does Y".
4. **Acceptance checks.** Numbered, in plain language. Each one becomes at least
   one test, and the test names the check it covers.
5. **Out of scope**, so nobody builds more than was agreed.

## The order of work

1. Write the spec. The owner of the project reads and approves it.
2. Write a failing test for each acceptance check.
3. Write code until the tests pass.
4. Tidy up with the tests still passing.
5. Write the week's debrief in `docs/learn/`.

If the code needs to do something the spec does not say, change the spec first.
