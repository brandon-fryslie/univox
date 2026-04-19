"""
Configuration Management for Univox

Provides hierarchical configuration with environment variables,
CLI arguments, and file-based configuration with validation.
"""

from .settings import Settings, get_settings
from .validators import ConfigValidator

__all__ = ["Settings", "get_settings", "ConfigValidator"]
