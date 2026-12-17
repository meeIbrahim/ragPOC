class SetupError(Exception):
    """The environment or the command's inputs cannot be used at all (missing tool, missing or
    malformed manifest, bad paths); the CLI reports it and exits 2."""
