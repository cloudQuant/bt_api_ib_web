"""Re-export canonical stream lifecycle primitives from bt_api_base."""
from __future__ import annotations

from bt_api_base.feeds.base_stream import BaseDataStream, ConnectionState

__all__ = ['BaseDataStream', 'ConnectionState']
