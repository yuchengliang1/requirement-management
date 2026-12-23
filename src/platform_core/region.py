"""D. Only index immutable annotation metadata in memory."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Region:
    number: int
    label: str
    volume: str
    cursor: tuple
    endpoints: tuple
    count: int
    digest: str
    author: str
    note: str
    when: str
    parent: int = 0


@dataclass(frozen=True, eq=False)
class Structure:
    region: Region
    mask: object
    centroid: tuple
    bounds: tuple  # inclusive IJK foreground extent


@dataclass(frozen=True, eq=False)
class Mesh:
    vertices: object  # RAS+ mm
    faces: object  # zero-based, outward winding
