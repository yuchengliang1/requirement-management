"""Value objects shared by the project, volume reader and orthogonal views."""

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, Callable

import numpy as np
from .review import Event, Snapshot
from .region import Region
from .electrodes import Lab, Shaft, Evidence
from .fusion import Fusion, Series, Entry, Marker


class Problem(Exception):
    """Only show these curated messages in the UI, never a parser exception."""


Index = tuple[int, int, int]


@dataclass(frozen=True)
class Project:
    code: str
    subject: str
    exam: str


@dataclass(frozen=True)
class Header:
    shape: tuple[int, ...]
    dtype: str
    unit: str
    qform: np.ndarray | None
    sform: np.ndarray | None


@dataclass(frozen=True, eq=False)
class Geometry:
    shape: Index
    affine: np.ndarray
    inverse: np.ndarray

    @property
    def center(self) -> Index:
        return tuple(n // 2 for n in self.shape)

    @property
    def spacing(self) -> np.ndarray:
        return np.linalg.norm(self.affine[:3, :3], axis=0)

    def world(self, index: Index) -> np.ndarray:
        return self.affine[:3, :3] @ index + self.affine[:3, 3]

    def index(self, world) -> Index | None:
        xyz = self.inverse[:3, :3] @ world + self.inverse[:3, 3]
        if not np.all((xyz >= -0.5) & (xyz < np.array(self.shape) - 0.5)):
            return None
        return tuple(int(i) for i in np.floor(xyz + 0.5))


@dataclass(frozen=True, eq=False)
class Volume:
    geometry: Geometry
    pixels: np.ndarray
    limits: tuple[float, float]
    digest: str
    synthetic: bool = False


@dataclass(frozen=True, eq=False)
class Recording:
    channels: tuple[str, ...]
    rate: float
    count: int
    digest: str
    synthetic: bool
    read: Callable[[int, int, tuple[int, ...]], np.ndarray]
    gaps: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True)
class SignalTicket:
    path: Path | None
    project: Project
    serial: int
    recording: Recording
    depth_demo: bool = False


@dataclass(frozen=True)
class Session:
    project: Project | None
    volume: Volume | None
    cursor: Index | None
    recording: Recording | None = None
    events: tuple[Event, ...] = ()
    snapshots: tuple[Snapshot, ...] = ()
    fusion: Fusion = Fusion()
    lab: Lab = Lab()
    regions: tuple[Region, ...] = ()


@dataclass(frozen=True)
class Ticket:
    path: Path | None
    project: Project
    serial: int
    volume: Volume


class Reader(Protocol):
    def read(self, path: Path | None, validate) -> Volume: ...


class SignalReader(Protocol):
    def depth(self) -> Recording: ...
    def read(self, path: Path | None, synthetic: bool = False) -> Recording: ...


class Store(Protocol):
    project: Project
    source: Path | None
    digest: str
    synthetic: bool
    cursor: Index | None

    def commit(self, ticket: Ticket) -> None: ...
    def store_series(self, series: Series, source: Path | None) -> Series: ...
    def restore_fusion(self, primary: Volume | None, reader: Reader, validate) -> Fusion: ...
    def append_entry(self, entry: Entry) -> None: ...
    def append_marker(self, marker: Marker) -> None: ...
    def revise_marker(self, old, new, user, reason, stamp) -> None: ...
    def append_shaft(self, shaft: Shaft) -> None: ...
    def append_joint(self, item: Evidence) -> None: ...
    def load_lab(self) -> tuple: ...
    def channel_map(self, path: Path) -> dict: ...
    def marker_history(self) -> list: ...
    def report(self, path: Path, text: str) -> None: ...
    def regions(self) -> tuple[Region, ...]: ...
    def append_region(self, obj: Region, bits: bytes) -> None: ...
    def region_bytes(self, n: int) -> bytes: ...
    def save_mask(self, path: Path, mask: np.ndarray, affine: np.ndarray) -> None: ...
    def save_models(self, path: Path, models, count: int) -> int: ...
    def verify_series(self, series: Series) -> None: ...
    def commit_signal(
        self, ticket: SignalTicket, events: tuple[Event, ...], reader: SignalReader
    ) -> Recording: ...
    def restore(
        self, reader: SignalReader
    ) -> tuple[Recording | None, tuple[Event, ...], tuple[Snapshot, ...]]: ...
    def append_events(self, events: list[Event] | tuple[Event, ...]) -> None: ...
    def read_forward(self, path: Path) -> dict: ...
    def saved_forward(self, fingerprint: str) -> dict: ...
    def append_source(self, event: Event, fingerprint: str, doc: dict) -> None: ...
    def freeze(self, snapshot: Snapshot) -> None: ...
    def verify_assets(self, r: str, v: str) -> None: ...
    def bundle(self, path: Path) -> dict: ...
    def publish(self, path: Path, body: dict) -> None: ...
    def save(self, cursor: Index | None) -> None: ...
    def close(self) -> None: ...
