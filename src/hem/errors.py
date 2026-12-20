"""Errors a run reports to the Applicant rather than crashing on."""


class InputError(Exception):
    """A problem with the run's inputs, found before any model call."""
