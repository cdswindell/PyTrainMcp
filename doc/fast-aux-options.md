# Aux option-one and numeric key commands

The local voice/text path maps “Send Aux1,” “Send Aux2,” and “Send Aux3” to
`AUX1_OPTION_ONE`, `AUX2_OPTION_ONE`, and `AUX3_OPTION_ONE`, respectively. Spaces
are optional before the digit, and one/two/three may be spoken instead. “Auxiliary”
is also accepted. These are engine/train functions, not accessory on/off commands.

Use the selected engine/train, or name the target explicitly: “Send Aux one on
Biden,” “Send auxiliary two for my Amtrak switcher,” or “Send Aux three on train1.”
Targets resolve afresh through the existing command path. Other channels, option
two, on/off states, negative requests, and conditional instructions are not
silently substituted for the requested option-one command.

The existing static catalog already maps these exact enum members for Legacy,
TMCC and CAB-1 protocols. Normal scope/address/protocol checks, write permission,
selection guards and host approval policy remain in force. These nonmovement
commands do not add a confirmation prompt under the default approval policy.
Recognition model weights, vocabulary hints and audio capture are unchanged.


## Send, issue, or post a numeric key

The verbs “send,” “issue,” and “post” work for both the Aux commands above and
numeric keys: “Send numeric1,” “Issue number zero,” or “Post numeric nine.”
Only digits0–9 or the spoken words zero–nine are accepted. They map to the
existing engine/train `NUMERIC` enum via `numeric_numeric`, with the digit always
passed explicitly—including zero. A numeric key is not a TMCC target address.

Use an explicit owner when needed: “Issue numeric seven for Biden” or “Post
number zero on train one.” Existing resolution, protocol/address bounds, write
permissions and approval policy remain unchanged. No Aux on/off/option-two state
is inferred, and no timing/repetition/conditional suffix is silently discarded.
