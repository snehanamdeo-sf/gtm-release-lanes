"""Diff -> lane. Deterministic rules set the floor; an LLM may only raise it."""

from classifier.engine import classify, Classification  # noqa: F401
from classifier.policy import load_policy, Policy  # noqa: F401
