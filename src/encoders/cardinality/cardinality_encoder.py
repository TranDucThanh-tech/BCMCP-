from abc import ABC, abstractmethod
from collections.abc import Hashable

from src.variables.variable_manager import VariableManager


class CardinalityEncoder(ABC):
    """Base class for encodings of cardinality constraints."""

    def __init__(self, vm: VariableManager) -> None:
        """Create an encoder using the shared variable manager."""
        self.vm = vm

    def get_var(self, key: Hashable) -> int:
        """Return the SAT variable ID associated with a key."""
        return self.vm.get_var(key)

    def encode_given(self, key: Hashable) -> list[list[int]]:
        """Encode a key as a required-true unit clause."""
        return [[self.get_var(key)]]

    def encode_alo(self, keys: list[Hashable]) -> list[list[int]]:
        """Encode an at-least-one constraint over the supplied keys."""
        variables = [self.get_var(key) for key in keys]

        return [variables] if variables else [[]]

    @abstractmethod
    def encode_amo(self, keys: list[Hashable]) -> list[list[int]]:
        """Encode an at-most-one constraint over the supplied keys."""

    def encode_exactly_one(self, keys: list[Hashable]) -> list[list[int]]:
        """Combine at-least-one and at-most-one constraints."""
        return self.encode_alo(keys) + self.encode_amo(keys)
