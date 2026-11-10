# Durable verification integration workflow

- [x] Read the Principles section of the poteto-mode skill.
- [ ] Phase A: Frame
- [ ] Phase B: Design the workflow
- [ ] Phase C: Run the loop
- [ ] Phase D: Keep the audit trail
- [ ] Phase E: Verify and hand back

## Definition of done

The nine integration journeys in the owner brief execute against the pinned real
producer activity, with authenticated shared UI actions and durable Temporal
history. Source review closes substantive findings. Public evidence binds final
source and dependency content hashes. Native device and deployment journeys stay
explicitly pending. No merge is authorized.

## Units and throughput checkpoint

1. Contract and worker arrangement proof. Validate producer fixtures and JSON
   transport before queue or UI implementation.
2. Durable admission and environment workflow. Exercise loss, cancellation,
   quarantine and target-confirmed recovery before projecting state.
3. Shared gateway/controller and native-compatible UI. Exercise a running browser
   and shared/native checks.
4. Independent source review, closure, evidence hashes, documentation and draft PR.

The riskiest unknown is producer activity recovery after worker loss. Stop adding
UI if the coordination proof cannot retain quarantine and actual attempt identity.
This is approximately four integration units across Python coordination,
TypeScript gateway/controller, UI, and scripts/documentation. Runtime checks and
independent source review are separate high-rigor gates.

## Base and dependencies

Base 33d47201fbe9967dd9642f6c836cd2e768bd00c1 on review/first-milestone-ui.
Remote owner branch checked before creating integration/durable-verification-queue.
Birbverify a70315a276837ffdde32049fdb77670a3468e151 is exported privately.
Birbcrew remains 88b219c18adeb352d2f291f099ede990a3190a58.

## Architecture candidates

A. TypeScript Temporal workflow plus Python producer worker. This adds a second
SDK and repeats Python model normalization in JavaScript.
B. Birbforge-owned Python Temporal workflow and private HTTP adapter behind the
existing TypeScript gateway. This reuses producer Pydantic normalization and SDK
while keeping the new queue in Birbforge. The TypeScript gateway and shared
native controller consume authoritative AG-UI snapshots over JSON.

Proposed B minimizes serialization and dependency changes. The queue is one
workflow per installed fixture environment. Admission uses supported workflow
updates, with canonical request identity and command acknowledgements stored in
history. Only activities read target state. Recovery wakeups cannot mark an
environment free. A queued request has no attempt identity until the target
actually acquires it. Running cancellation cancels the activity using
WAIT_CANCELLATION_COMPLETED. Activity errors block dispatch until target state
and immutable result are reconciled. No automatic rerun after a terminal result.
The producer FixtureWorkflow is never registered by Birbforge.
