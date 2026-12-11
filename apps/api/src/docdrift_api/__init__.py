"""DocDrift HTTP API adapter."""

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .main import app, create_app

__all__ = ["app", "create_app"]


def __getattr__(name: str) -> Any:
    """Load the ASGI app only when callers request the package-level exports.

    Importing API submodules is also required by Alembic and the background
    worker. Eagerly importing ``main`` here starts API configuration
    validation in those processes, even though they have narrower settings.
    """
    if name not in __all__:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from .main import app, create_app

    globals().update(app=app, create_app=create_app)
    return globals()[name]
