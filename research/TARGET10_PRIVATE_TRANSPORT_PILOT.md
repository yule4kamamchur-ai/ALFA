# Private A/B/C transport: limited three-native-cycle pilot

Fixed private repository ALFA-SHADOW-LOG (ID 1505167913), branch
target10-abc-v1, target10/checkpoint.json, initialized once with empty books.
Use only the existing owner-authorized fine-grained private-log credential
in the existing main-only environment. The credential is never printed or
placed in a scanner step. A scope check confirms exactly one accessible
private repository, and a fixed synthetic write/readback must succeed first.
No new private Actions jobs, public artifacts, or parallel primary process.

On ordinary main workflow dispatch with persist=true:
1. Restore existing public primary and independently verify the private
   destination, permission proof and checkpoint. Failure leaves primary
   on the existing stock path, does not bootstrap private books.
2. Execute the normal primary exactly once. Only after local success, use
   its captured scanner inputs for A/B/C. Keep private output in owned runner
   temp; never Git checkout/artifacts/logs. A/B/C are simulated only.
3. The existing public persist step must succeed. Bind private checkpoint
   to exact committed state bytes, remote alfa-runtime HEAD, validated
   instance and run identity. For records 2 and 3 require consecutive
   public commit parents. Write via Contents SHA CAS, confirm immutable
   commit readback and current checkpoint; a lost acknowledgment never
   triggers blind re-write. If a public cycle succeeded but private did not,
   hold rather than fabricate a consecutive receipt.
4. Stop advancing the private books at three confirmed source cycles.
   The cap is intentional: continuous release needs size/retention and
   data-readback review plus a credential with sufficient lifetime. Existing
   short-lived canary expiry is not changed by this pilot.

No trade-policy changes to primary. C only collects and plans; no C
adaptive execution. Report actual private commit/run IDs after verified
readback; synthetic permission proof and initial checkpoint never count
as market receipts. Disable by removing optional steps (no ledger deletion).
