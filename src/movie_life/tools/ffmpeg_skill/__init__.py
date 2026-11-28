"""Vendored ffmpeg-skill check.py (v4.26.1) + wrapper.

``check_delivery()`` is the delivery gate called after
``movie_life.render.self_review_render``; ``review_with_check()`` runs both.
See ``wrapper.py`` and ``README.md``.
"""

from .wrapper import PLATFORMS, check_delivery, review_with_check

__all__ = ["PLATFORMS", "check_delivery", "review_with_check"]
