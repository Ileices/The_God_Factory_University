"""Tests use databases that are thrown away: they need not wait for the disk after every change."""
import os

os.environ.setdefault("GFU_THROWAWAY", "1")
