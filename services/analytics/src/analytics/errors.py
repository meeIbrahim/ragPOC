# Every command returns one of these: 0 success (warnings allowed), 1 problems found in the
# input, 2 usage or setup error.
EXIT_OK = 0
EXIT_PROBLEMS = 1
EXIT_USAGE = 2


class SetupError(Exception):
    """The environment or the command's inputs cannot be used at all (missing tool, missing or
    malformed manifest, bad paths); the CLI reports it and exits 2."""
