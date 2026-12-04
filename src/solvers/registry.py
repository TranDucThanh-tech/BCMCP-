from collections.abc import Callable
from typing import ClassVar


class Registry:
    """Lớp nền: mỗi lớp con có registry riêng, không dùng chung dict."""

    _registry: ClassVar[dict[str, object]] = {}

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        cls._registry = {}

    @classmethod
    def register(cls, name: str) -> Callable[[object], object]:
        """Return a decorator that registers an item under a name."""

        def decorator(item: object) -> object:
            cls._registry[name.lower()] = item
            return item

        return decorator

    @classmethod
    def get(cls, name: str) -> object:
        """Return a registered item, raising `ValueError` for unknown names."""
        item = cls._registry.get(name.lower())
        if item is None:
            raise ValueError(
                f"'{name}' không có trong {cls.__name__}. Hiện có: {cls.names()}"
            )
        return item

    @classmethod
    def names(cls) -> list[str]:
        """Return registered names in sorted order."""
        return sorted(cls._registry)

    @classmethod
    def all(cls) -> list[object]:
        """Return registered items in registry order."""
        return list(cls._registry.values())
