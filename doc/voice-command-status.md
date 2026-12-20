# Voice command receipts

The PyCab voice console renders a successful native startup or shutdown receipt
as “Shutdown sent to Engine 737...” (or the corresponding startup/train text).
It replaces the ellipsis with “Confirmed” when a matching received command echo
is observed. The repeated physical-execution sentence is omitted from this UI
status. Other terminal/provider messages retain their existing behavior.

“Sent” means the command was handed to PyTrain. “Confirmed” means a matching
command was observed in the received command stream; it does not measure an
engine's physical state. Simulation remains explicitly simulated.

The native backend arms an optional borrowed observer before submission, then
opens its receive window immediately before sending. The observer subscribes to
the exact command scope, full address, decoded native command and data when
applicable, and also compares the complete wire bytes. Only events explicitly
marked `is_tmcc_rx` qualify. Outgoing optimistic dispatcher notifications do not
confirm a request. This works with provenance-preserving Base3 receive envelopes;
raw Ser2 events without that receive flag cannot supply this confirmation.

Observation lasts at most ten seconds and retains at most 32 records. Missing
subscriptions, unsupported receive provenance, timeouts or observer failures leave
the message pending. They never prevent, repeat or retry a control. Completed and
canceled subscriptions are cleaned up; failed cleanup ownership is retained for
an explicit retry without gating application shutdown.

The wire protocol has no transaction nonce. An identical delayed command or a
matching command from another controller arriving within the observation window
cannot be uniquely attributed to this sender. Confirmation is command observation,
not a stronger delivery or physical-state guarantee.

Voice events carry a receipt ID and command generation. The worker and Qt host
reject mismatches and stale generations, including initial events already queued
when a new recording begins. New utterances, cancellations and external selections
cannot be overwritten by an old confirmation. A fast echo arriving while the
send call is still returning is retained and may display Confirmed immediately.
