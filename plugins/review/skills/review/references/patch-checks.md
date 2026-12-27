# Repair review checks

After cutoff on the active review, main records each check on the previous slate.
Keep the original base for full review on passes 1 and 2. From pass 3, use the prior snapshot.

```text
<gear> --host <host> converge converge fix-check <previous-slate> --claim <id> --outcome pass|fail --evidence "<checks and their result>"
```

Record `pass` only if the `fix` node's tests and checks passed and this slate has no finding. Upheld, refuted, and disputed assertions are not findings.
Otherwise record `fail` and mark the claim `revert` in the fix list.
On a full review, an independent finder may show that a current finding is unrelated to one source repair.
Use `review-check` with `repairs`: source slate, source claim, executed check, result, and each finding's relation.
Bind each relation to its exact current `finding_text` and independent evidence. Unknown relation still blocks passing the repair.
An unrelated finding stays open in the current review. It permits no change to its cutoff or disposition.
Ordinary patch verification remains strict. Keep repair ancestry separate from the full review base.
Run `<gear> --host <host> converge converge cutoff <previous-slate>` to refresh the previous result.
