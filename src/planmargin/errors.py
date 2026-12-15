"""Errors that the command line turns into a short message and an exit code."""


class PlanMarginError(Exception):
    """A problem with the user's input (config, prices or logs)."""
