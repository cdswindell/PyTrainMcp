/* Copyright (c) 2026 Dave Swindell; SPDX-License-Identifier: LGPL-3.0-only */
/* Run the selected virtual environment inside a real Mac app permission identity. */
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>

int main(int argc, char **argv) {
    if (argc < 4) {
        fputs("Usage: PyCabVoice LIBPYTHON VENV_PYTHON SCRIPT [ARGS...]\n", stderr);
        return 2;
    }
    void *library = dlopen(argv[1], RTLD_NOW | RTLD_GLOBAL);
    if (!library) {
        fprintf(stderr, "Could not load the pilot Python runtime: %s\n", dlerror());
        return 1;
    }
    int (*run_python)(int, char **) = (int (*)(int, char **))dlsym(library, "Py_BytesMain");
    if (!run_python) {
        fputs("The selected Python runtime does not export Py_BytesMain.\n", stderr);
        return 1;
    }
    unsetenv("__PYVENV_LAUNCHER__");
    return run_python(argc - 2, argv + 2);
}
