"""F3. Local, single-frame CT/MR series. Do not expose identifiers in descriptions."""

from dataclasses import dataclass
import hashlib
import warnings
import numpy as np
from pydicom import dcmread
from pydicom.uid import (
    CTImageStorage,
    MRImageStorage,
    ExplicitVRLittleEndian,
    ImplicitVRLittleEndian,
)
from platform_core.models import Header, Problem, Volume
from .nifti import digest


@dataclass(frozen=True, repr=False)
class Scan:
    files: tuple
    modality: str
    number: int
    acquired: str
    subject: str

    @property
    def title(self):
        return f"{self.modality}   ·   序列 {self.number}    {len(self.files)} 层    {self.acquired or '日期未知'}"


def header(path):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return dcmread(path, stop_before_pixels=True)


def scan(folder):
    groups = {}
    for path in folder.iterdir():
        if path.is_symlink() or not path.is_file():
            continue
        try:
            d = header(path)
            modality = {"MR": "MRI", "CT": "CT"}.get(d.Modality)
            key = (str(d.StudyInstanceUID), str(d.SeriesInstanceUID))
            if modality and all(key):
                groups.setdefault(key, []).append(path)
        except Exception:
            continue
    items = []
    for paths in groups.values():
        d = header(paths[0])
        date = str(d.get("StudyDate", ""))
        try:
            n = int(d.get("SeriesNumber", 0))
        except (ValueError, TypeError):
            n = 0
        items.append(
            Scan(
                tuple(paths),
                "MRI" if d.Modality == "MR" else "CT",
                n,
                date if len(date) == 8 and date.isdigit() else "",
                str(d.get("PatientID", "")),
            )
        )
    if not items:
        raise Problem("该目录未找到带标准文件头的 CT 或 MR 序列，请直接选择切片所在目录。")
    return tuple(items)


def check_scan(scan, validate):
    try:
        return _load(scan, validate)
    except Problem:
        raise
    except Exception as exc:
        raise Problem("DICOM 序列字段不完整或像素无法解析。") from exc


def _load(scan, validate):
    if not 2 <= len(scan.files) <= 1024:
        raise Problem("需要 2–1024 张单帧切片。")
    meta = []
    hashes = []
    seen = set()
    first = None
    for path in scan.files:
        if path.is_symlink() or path.stat().st_size > 64 * 1024**2:
            raise Problem("切片路径无效或文件过大。")
        hashes.append(digest(path))
        d = header(path)
        if (
            int(d.get("NumberOfFrames", 1)) != 1
            or d.SOPClassUID != (CTImageStorage if scan.modality == "CT" else MRImageStorage)
            or d.file_meta.TransferSyntaxUID not in (ExplicitVRLittleEndian, ImplicitVRLittleEndian)
            or d.PhotometricInterpretation != "MONOCHROME2"
            or int(d.SamplesPerPixel) != 1
            or "LOCALIZER" in str(d.get("ImageType", "")).upper()
            or "SCOUT" in str(d.get("ImageType", "")).upper()
        ):
            raise Problem("仅支持常规未压缩小端单帧灰度 CT/MR，不能使用定位片。")
        identity = (
            d.StudyInstanceUID,
            d.SeriesInstanceUID,
            d.get("FrameOfReferenceUID", ""),
            str(d.get("PatientID", "")),
            d.Modality,
            int(d.Rows),
            int(d.Columns),
        )
        if (
            identity[3] != scan.subject
            or identity[4] != ("CT" if scan.modality == "CT" else "MR")
            or (first and first != identity)
            or not d.SOPInstanceUID
            or d.SOPInstanceUID in seen
        ):
            raise Problem("检查、受试者、图像尺寸冲突或存在重复切片。")
        first = identity
        seen.add(d.SOPInstanceUID)
        if d.Rows * d.Columns * len(scan.files) > 64 * 1024**2:
            raise Problem("序列超过 64 Mi 体素。")
        pos = np.array(d.ImagePositionPatient, float)
        orient = np.array(d.ImageOrientationPatient, float).reshape(2, 3)
        spacing = np.array(d.PixelSpacing, float)
        if (
            pos.shape != (3,)
            or not np.isfinite(pos).all()
            or spacing.shape != (2,)
            or not np.all(spacing > 0)
            or not np.allclose(orient @ orient.T, np.eye(2), atol=1e-5)
        ):
            raise Problem("影像方向、位置或间距无效。")
        if not meta:
            directions, step = orient, spacing
            normal = np.cross(*directions)
        if not np.allclose(orient, directions, atol=1e-5) or not np.allclose(
            step, spacing, atol=1e-5
        ):
            raise Problem("序列内切片方向或间距冲突。")
        meta.append((float(pos @ normal), pos, path, hashes[-1]))
    meta.sort(key=lambda r: r[0])
    dz = np.diff([r[0] for r in meta])
    z = float(np.median(dz))
    if (
        z < 1e-5
        or not np.allclose(dz, z, atol=0.001, rtol=0.001)
        or any(
            not np.allclose(r[1] - meta[0][1], i * z * normal, atol=0.01)
            for i, r in enumerate(meta)
        )
    ):
        raise Problem("检测到重复层、缺层、非均匀间距或倾斜位移。")
    affine = np.eye(4)
    affine[:3, :3] = np.column_stack((directions[0] * step[1], directions[1] * step[0], normal * z))
    affine[:3, 3] = meta[0][1]
    affine = np.diag([-1.0, -1.0, 1.0, 1.0]) @ affine
    g = validate(Header((int(d.Columns), int(d.Rows), len(meta)), "float32", "mm", affine, affine))
    pixels = np.empty(g.shape, dtype=np.float32, order="F")
    hu = scan.modality == "CT"
    for k, (_, pos, path, sha) in enumerate(meta):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            ds = dcmread(path)
            if digest(path) != sha:
                raise Problem("切片在读取期间发生变化。")
            if "ModalityLUTSequence" in ds or ("RescaleSlope" in ds) != ("RescaleIntercept" in ds):
                raise Problem("切片的灰度标定不受支持。")
            slope = float(ds.get("RescaleSlope", 1))
            offset = float(ds.get("RescaleIntercept", 0))
            if not slope or not np.isfinite([slope, offset]).all():
                raise Problem("灰度标定无效。")
            hu = hu and "RescaleSlope" in ds and str(ds.get("RescaleType", "")).upper() == "HU"
            pixels[:, :, k] = ds.pixel_array.T.astype(np.float32) * slope + offset
    if not np.isfinite(pixels).all():
        raise Problem("影像包含无效灰度。")
    low, high = np.percentile(pixels.ravel(order="F")[:: max(1, pixels.size // 500000)], [1, 99.9])
    pixels.flags.writeable = False
    fingerprint = hashlib.sha256("".join(hashes).encode("ascii")).hexdigest()
    return Volume(g, pixels, (float(low), max(float(low) + 1, float(high))), fingerprint), (
        "HU" if hu else ""
    )
