"""F. Publish a complete new STL or a portable multi-object OBJ package."""

import json
import os
import struct
from uuid import uuid4
from zipfile import ZipFile, ZIP_DEFLATED
import numpy as np
from platform_core.models import Problem


def write_stl(out, mesh):
    out.write(b"Image Lead   RAS+ mm   research only".ljust(80, b" "))
    out.write(struct.pack("<I", len(mesh.faces)))
    for pos in range(0, len(mesh.faces), 16384):
        xyz = mesh.vertices[mesh.faces[pos : pos + 16384]]
        normal = np.cross(xyz[:, 1] - xyz[:, 0], xyz[:, 2] - xyz[:, 0])
        normal /= np.linalg.norm(normal, axis=1)[:, None]
        data = np.zeros(
            len(xyz), dtype=[("normal", "<f4", 3), ("points", "<f4", (3, 3)), ("extra", "<u2")]
        )
        data["normal"] = normal
        data["points"] = xyz
        out.write(data.tobytes())


def write_obj(out, models):
    entries = []
    materials = []
    base = 1
    with ZipFile(out, "w", ZIP_DEFLATED, compresslevel=3) as z:
        with z.open("regions.obj", "w") as stream:
            stream.write(b"# RAS+ mm, research only\nmtllib regions.mtl\n")
            for info, mesh in models:
                name = f"Region_{info['region']:03}"
                kd = " ".join(f"{x/255:.6f}" for x in info["rgb"])
                materials.append(f"newmtl {name}\nKd {kd}\nd {info['opacity']:.2f}\n")
                stream.write(f"o {name}\nusemtl {name}\n".encode("ascii"))
                np.savetxt(stream, mesh.vertices, fmt="v %.9g %.9g %.9g")
                np.savetxt(stream, mesh.faces + base, fmt="f %d %d %d")
                base += len(mesh.vertices)
                entries.append(
                    dict(info, object=name, vertices=len(mesh.vertices), faces=len(mesh.faces))
                )
        z.writestr("regions.mtl", "\n".join(materials))
        meta = dict(
            space="primary MRI RAS+",
            unit="mm",
            scope="full masks, no display clipping",
            method="binary isosurface 0.5, zero padding",
            researchOnly=True,
            models=entries,
        )
        z.writestr("regions.json", json.dumps(meta, allow_nan=False, indent=2))
    return sum(x["faces"] for x in entries)


def save_models(path, models, count):
    stl = path.suffix.lower() == ".stl"
    if (stl and count != 1) or (not stl and path.suffix.lower() != ".zip"):
        raise Problem("单个模型可用 .stl，多模型包请使用 .zip。")
    if path.exists() or path.is_symlink():
        raise Problem("文件已存在，请选择新文件名。")
    temp = path.with_name(uuid4().hex + ".part")
    try:
        with temp.open("xb") as out:
            if stl:
                _, mesh = next(models)
                write_stl(out, mesh)
                faces = len(mesh.faces)
            else:
                faces = write_obj(out, models)
        # Both operations fail if a concurrent writer has claimed the destination.
        if os.name == "nt":
            temp.rename(path)
        else:
            os.link(temp, path)
        return faces
    finally:
        temp.unlink(missing_ok=True)
