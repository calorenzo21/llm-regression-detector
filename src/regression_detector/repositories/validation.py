"""Pydantic's validation errors, worded for the person who has to fix the file."""

from pydantic import ValidationError


def describe(error: ValidationError) -> str:
    """Each problem pydantic found, on a line of its own, after the field it is in."""
    lines = []
    for problem in error.errors():
        location = ".".join(str(part) for part in problem["loc"])
        lines.append(f"  {location}: {problem['msg']}" if location else f"  {problem['msg']}")
    return "\n".join(lines)
