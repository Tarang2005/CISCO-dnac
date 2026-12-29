"""Stable types for cached resources across Streamlit script reruns."""
import threading
from dataclasses import dataclass

from .clock import Clock, VirtualClock
from .config import Settings
from .db import Database
from .engine import SelfHealingEngine
from .sim.model import Network


@dataclass
class LiveRuntime:
    settings: Settings
    clock: VirtualClock
    db: Database
    net: Network
    engine: SelfHealingEngine
    lock: threading.RLock


@dataclass
class ServiceRuntime:
    settings: Settings
    db: Database
    clock: Clock
