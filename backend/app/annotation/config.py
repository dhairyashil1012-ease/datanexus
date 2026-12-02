"""Configuration alias for annotation module, wrapping unified Settings."""

from app.core.config import get_settings


class AnnotationSettingsWrapper:
    """Provides uppercase attribute access for legacy annotation code."""

    def __init__(self):
        self._s = get_settings()

    def __getattr__(self, name: str):
        # First check uppercase as-is
        if hasattr(self._s, name):
            return getattr(self._s, name)
        # Check lowercase
        lower_name = name.lower()
        if hasattr(self._s, lower_name):
            val = getattr(self._s, lower_name)
            if name == "SUPPORTED_IMAGE_EXTENSIONS" and isinstance(val, str):
                return self._s.supported_extensions_set
            if name == "EXCLUDED_PATTERNS" and isinstance(val, str):
                return self._s.excluded_patterns_list
            return val
        raise AttributeError(f"Settings has no attribute '{name}'")


settings = AnnotationSettingsWrapper()
