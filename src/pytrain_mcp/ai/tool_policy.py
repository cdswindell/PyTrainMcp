"""Explicit layout controls available to natural-language interpretation."""

WRITE_TOOLS = frozenset(
    {
        "set_engine_speed",
        "set_railroad_speed",
        "stop_engine",
        "reset_engine",
        "set_engine_direction",
        "set_engine_bell",
        "blow_engine_horn",
        "start_engine",
        "shutdown_engine",
        "shutdown_all_engines",
        "stop_all_engines",
        "halt_layout",
        "set_engine_momentum",
        "set_train_brake",
        "control_engine_function",
        "control_engine_sound",
        "trigger_engine_dialogue",
        "set_engine_lighting",
        "control_engine_effect",
        "set_sound_sequence_control",
        "set_switch",
        "fire_route",
        "control_accessory",
    }
)

BROADCAST_TOOLS = frozenset({"shutdown_all_engines", "stop_all_engines"})

GLOBAL_TOOLS = BROADCAST_TOOLS | {"halt_layout"}
