"""D. Contact order is physical order. Coordinates are always native CT RAS mm."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Contact:
    xyz: tuple
    channel: str = ""
    excluded: bool = False


@dataclass(frozen=True)
class Shaft:
    number: int
    code: str
    series: str
    digest: str
    model: str
    pitch: float
    contacts: tuple[Contact, ...]
    operator: str
    reason: str
    stamp: str
    retired: bool = False

    def name(self, i):
        return f"{self.code}{i+1:02d}"


@dataclass(frozen=True)
class Settings:
    montage: str = "bipolar"
    highpass: float = 0
    lowpass: float = 0
    notch: int = 0


@dataclass(frozen=True)
class Evidence:
    number: int
    shaft: int
    registration: int
    recording: str
    event: str
    start: int
    end: int
    first: int
    last: int
    settings: Settings
    pair: tuple
    operator: str
    reason: str
    decision: str
    stamp: str


@dataclass(frozen=True)
class Lab:
    shafts: tuple[Shaft, ...] = ()
    reviews: tuple[Evidence, ...] = ()

    def current(self, code):
        return next((a for a in reversed(self.shafts) if a.code == code), None)

    def live(self):
        heads = {a.code: a for a in self.shafts}
        return tuple(a for a in heads.values() if not a.retired)


@dataclass(frozen=True, eq=False)
class Trace:
    names: tuple
    pairs: tuple
    values: object
    start: int
    end: int
    rate: float
    settings: Settings
