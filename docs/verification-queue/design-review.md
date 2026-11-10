# Independent design review disposition

The fresh CLI process returned model identity `claude-fable-5-1`. It reviewed
explicitly supplied architecture alternatives, the pinned producer activity
adapter and its contract document. It had no tools and ran no tests. The raw
review remains private. No file observation or runtime claim is accepted from it.

Candidate B was preferred. Birbforge owns its Python workflow and private HTTP
adapter. The TypeScript gateway remains the external action boundary. The
producer's FixtureWorkflow is not registered.

Warranted findings shaped the implementation. Workflow updates are synchronous,
validate installation bindings, and use digest-bound update IDs. Conflicting
payloads receive separate update IDs and hit the durable identity check. A
stable update ID alone cannot replace that check. Cancellation is an authorized
per-request command. Its acknowledgement is read back from the target manifest.
Queued cancellation creates no producer attempt. Dispatch cancellation before
acquisition waits for the SDK cancellation completion and a free target.

There is no availability signal. The queue reads the target through an activity.
A terminal manifest and current environment availability are separate fields.
Only the existing fixture supervisor operations can recover quarantine. Unknown
activity completion never causes automatic redispatch. Acquired attempt identity
comes from current_attempt at the target. The producer enforces its own attempt
budget; Birbforge dispatches once with no automatic activity retry in this proof.

Some review statements about the unseen runner were guesses. In particular the
real runner persists a cancellation manifest before returning. The integration
still reads the target result instead of relying on the activity return payload.
The review's concerns about FixtureWorkflow's signal and busy retry loop do not
apply to the new workflow. No producer changes were made.

This is a bounded 32-request fixture workflow. Continue-As-New and indefinite
operation are not claimed. A new installation run uses a disposable Temporal
server. Expired queued requests must not dispatch or invent producer evidence.
