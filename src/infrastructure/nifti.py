import hashlib
from pathlib import Path

import nibabel as nib
import numpy as np

from platform_core.models import Header, Problem, Volume
from .phantom import phantom


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def write_demo(path, volume):
    image = nib.Nifti1Image(volume.pixels, volume.geometry.affine)
    image.header.set_xyzt_units("mm")
    image.set_qform(volume.geometry.affine, code=1)
    image.set_sform(volume.geometry.affine, code=1)
    nib.save(image, path)


class NiftiReader:
    @staticmethod
    def scan(folder):
        from .dicom import scan

        return scan(folder)

    @staticmethod
    def read_series(source, validate):
        from .dicom import check_scan

        return check_scan(source, validate)

    def read(self, path: Path | None, validate):
        if path is None:
            pixels, affine = phantom()
            geometry = validate(Header(pixels.shape, "float32", "mm", affine, affine))
            fingerprint = "demo"
        else:
            try:
                if not path.name.lower().endswith((".nii", ".nii.gz")):
                    raise Problem("请选择单文件 NIfTI（.nii 或 .nii.gz）。")
                if not path.is_file() or path.stat().st_size > 512 * 1024**2:
                    raise Problem("文件不存在或超过本版 512 MiB 上限。")
                fingerprint = digest(path)
                image = nib.load(path, mmap=False)
                if not isinstance(image, (nib.Nifti1Image, nib.Nifti2Image)):
                    raise Problem("只支持 NIfTI-1 或 NIfTI-2 单文件影像。")
                h = image.header
                geometry = validate(
                    Header(
                        tuple(map(int, image.shape)),
                        h.get_data_dtype().str,
                        h.get_xyzt_units()[0],
                        h.get_qform(coded=True)[0],
                        h.get_sform(coded=True)[0],
                    )
                )
                pixels = np.asfortranarray(image.get_fdata(dtype=np.float32, caching="unchanged"))
                if fingerprint != digest(path):
                    raise Problem("影像在读取期间发生变化，请重新预检。")
            except Problem:
                raise
            except Exception as exc:
                raise Problem("无法读取 NIfTI。请检查文件完整性、权限和头信息。") from exc
        if not np.isfinite(pixels).all():
            raise Problem("影像包含非有限数值，无法显示。")
        low, high = np.percentile(
            pixels.ravel(order="F")[:: max(1, pixels.size // 500000)], [1, 99.8]
        )
        if high <= low:
            low, high = pixels.min(), pixels.max()
        pixels.flags.writeable = False
        return Volume(
            geometry,
            pixels,
            (float(low), float(high) if high > low else float(low) + 1),
            fingerprint,
            path is None,
        )
