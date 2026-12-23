"""D1. Immutable review input, revisions and local decisions."""

from dataclasses import dataclass


@dataclass(frozen=True)
class DipoleFit:
    algorithm: str
    model: str
    fingerprint: str
    recording: str
    volume: str
    channels: tuple[str, ...]
    baseline: int
    peak: int
    first: int
    last: int
    gfp: float
    score: float
    distant: float
    sites: int
    edge: bool
    observed: tuple[float, ...]
    predicted: tuple[float, ...]


@dataclass(frozen=True)
class Point:
    result: str
    link: str
    frame: str
    xyz: tuple[float, float, float]
    source: str
    method: str
    group: str = ""
    fit: DipoleFit | None = None


@dataclass(frozen=True)
class Event:
    key: str
    version: int
    start: int
    end: int
    label: str
    channels: tuple[str, ...]
    direct: tuple[Point, ...] = ()
    groups: tuple[Point, ...] = ()

    @property
    def rev(self):
        return f"{self.key}@{self.version}"


@dataclass(frozen=True)
class Snapshot:
    number: int
    event: Event
    chosen: str
    decision: str
    reason: str
    note: str
    omitted: str
    command: str
    previous: int
    recording: str
    volume: str
    when: str
    affine: tuple = ()


@dataclass(frozen=True)
class Selection:
    state: str
    message: str
    point: Point | None = None
    index: tuple | None = None


DECISIONS = {"ACCEPT": "确认", "REJECT": "驳回", "PENDING": "待定"}
REASONS = {
    "CONSISTENT": "证据一致",
    "CONFLICT": "证据冲突",
    "INSUFFICIENT": "信息不足",
    "OTHER": "其他",
}
