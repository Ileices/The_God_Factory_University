"""Video rendering. The functions are loaded when they are used: the scene workers (segment.py) are started many times
and need neither the database nor the settings."""

__all__ = ["render_lecture", "batch_render_all", "reorder_and_render", "storyboard"]


def __getattr__(name: str):
    if name in __all__:
        from media.video import encoder
        return getattr(encoder, name)
    raise AttributeError(name)
