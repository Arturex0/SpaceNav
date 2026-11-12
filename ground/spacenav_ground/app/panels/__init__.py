"""The app's dockable panels. Each exposes refresh(model) (called a few
times a second) and, where it shows one vehicle, set_vehicle(vehicle_id)."""

from .commands import CommandsPanel
from .device import DevicePanel
from .events import EventsPanel
from .frames import FramesPanel
from .link import LinkPanel
from .plots import PlotsPanel
from .vehicle import VehiclePanel

__all__ = ["CommandsPanel", "DevicePanel", "EventsPanel", "FramesPanel", "LinkPanel", "PlotsPanel", "VehiclePanel"]
