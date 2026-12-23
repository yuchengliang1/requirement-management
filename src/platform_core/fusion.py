"""D. Physical transforms map moving RAS mm to reference RAS mm."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .models import Volume


@dataclass(frozen=True)
class Series:
    key: str
    exam: str
    modality: str
    name: str
    stage: str
    unit: str
    digest: str
    volume: "Volume | None"
    acquired: str = ""


@dataclass(frozen=True)
class Marker:
    series: str
    name: str
    xyz: tuple
    channel: str = ""


@dataclass(frozen=True)
class Display:
    index: tuple
    mode: str = "融合"
    alpha: int = 65
    palette: str = "琥珀"
    fixed_levels: tuple = ()
    moving_levels: tuple = ()
    plane: int = 0


@dataclass(frozen=True)
class Entry:
    number: int
    fixed: str
    moving: str
    fixed_sha: str
    moving_sha: str
    action: str
    matrix: tuple
    method: str
    author: str
    note: str
    stamp: str
    view: Display
    previous: int
    markers: tuple
    checks: tuple = ()
    initial: tuple = ()
    landmarks: tuple = ()


@dataclass(frozen=True)
class Fusion:
    series: tuple[Series, ...] = ()
    history: tuple[Entry, ...] = ()
    markers: tuple[Marker, ...] = ()

    def get(self, key):
        return next((s for s in self.series if s.key == key), None)

    def active(self, fixed, moving):
        for e in reversed(self.history):
            if (e.fixed, e.moving) == (fixed, moving) and e.action in ("ACCEPT", "REVOKE"):
                return e if e.action == "ACCEPT" else None
        return None


@dataclass(frozen=True)
class Acquisition:
    volume: "Volume"
    session: object
    path: object
    modality: str
    unit: str = ""
    acquired: str = ""
    source: object = None
