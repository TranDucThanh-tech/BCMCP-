from collections.abc import Hashable
from dataclasses import dataclass


@dataclass(frozen=True)
class Variable:
    """
    Biểu diễn một biến SAT.

    id:
        Số nguyên dương dùng trong công thức CNF.

    key:
        Thông tin nhận diện biến trong bài toán.
    """

    id: int
    key: Hashable
