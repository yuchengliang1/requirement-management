"""E4. SimpleITK operates on explicitly supplied RAS physical coordinates."""

import SimpleITK as sitk
import numpy as np
from platform_core.models import Problem


def as_image(v):
    g = v.geometry
    directions = g.affine[:3, :3] / g.spacing
    if not np.allclose(directions.T @ directions, np.eye(3), atol=1e-4):
        raise Problem("自动配准暂不支持剪切网格，请先核对影像几何。")
    img = sitk.GetImageFromArray(v.pixels.transpose(2, 1, 0))
    img.SetOrigin(g.affine[:3, 3].tolist())
    img.SetSpacing(g.spacing.tolist())
    img.SetDirection(directions.ravel().tolist())
    return img


def solve(fixed, moving, initial, stop, progress):
    def check():
        if stop.is_set():
            raise Problem("配准已取消，生效版保持不变。")

    check()
    if any(min(v.geometry.shape) < 8 or np.ptp(v.pixels) == 0 for v in (fixed, moving)):
        raise Problem("图像尺寸太小或缺少灰度变化，不能自动配准。")
    inverse = np.linalg.inv(initial)
    center = fixed.geometry.world((np.array(fixed.geometry.shape) - 1) / 2)
    start = sitk.Euler3DTransform()
    start.SetCenter(center.tolist())
    start.SetMatrix(inverse[:3, :3].ravel().tolist(), 1e-5)
    start.SetTranslation((inverse[:3, :3] @ center + inverse[:3, 3] - center).tolist())
    reg = sitk.ImageRegistrationMethod()
    reg.SetNumberOfThreads(4)
    reg.SetMetricAsMattesMutualInformation(numberOfHistogramBins=40)
    reg.SetMetricSamplingStrategy(reg.RANDOM)
    reg.SetMetricSamplingPercentage(min(1.0, 180000 / fixed.pixels.size), seed=7301)
    reg.SetInterpolator(sitk.sitkLinear)
    reg.SetOptimizerAsRegularStepGradientDescent(
        learningRate=1.5, minStep=0.012, numberOfIterations=80, relaxationFactor=0.65
    )
    reg.SetOptimizerScalesFromPhysicalShift()
    factors = [f for f in [4, 2, 1] if min(*fixed.geometry.shape, *moving.geometry.shape) >= 8 * f]
    reg.SetShrinkFactorsPerLevel(factors)
    reg.SetSmoothingSigmasPerLevel([f * 0.6 if f > 1 else 0 for f in factors])
    reg.SmoothingSigmasAreSpecifiedInPhysicalUnitsOn()
    reg.SetInitialTransform(start, inPlace=True)

    def tick():
        if stop.is_set():
            reg.StopRegistration()
        else:
            progress(
                min(
                    99,
                    int(
                        (reg.GetCurrentLevel() + reg.GetOptimizerIteration() / 80)
                        * 100
                        / len(factors)
                    ),
                )
            )

    reg.AddCommand(sitk.sitkIterationEvent, tick)
    try:
        a, b = as_image(fixed), as_image(moving)
        check()
        reg.Execute(a, b)
    except RuntimeError as exc:
        check()
        raise Problem("自动配准未完成，请核对图像覆盖与初始姿态后重试。") from exc
    check()
    if not np.isfinite(reg.GetMetricValue()) or reg.GetMetricNumberOfValidPoints() == 0:
        raise Problem("没有可靠的重叠采样。")
    result = np.eye(4)
    result[:3, :3] = np.array(start.GetMatrix()).reshape(3, 3)
    result[:3, 3] = start.TransformPoint((0.0, 0.0, 0.0))
    progress(100)
    return np.linalg.inv(result)


def bright_components(v, threshold):
    """Geometric candidates only. No automatic contact identities or channel mapping."""
    mask = v.pixels >= threshold
    count = np.count_nonzero(mask)
    if count == 0:
        return ()
    if count > min(v.pixels.size * 0.12, 300000):
        raise Problem("高亮体素太多，请提高阈值或使用手动标记。")
    # Bound memory for noisy inputs. Label only a cropped bounding box.
    ijk = np.column_stack(np.where(mask))
    origin = ijk.min(axis=0)
    local = mask[tuple(slice(a, b + 1) for a, b in zip(origin, ijk.max(axis=0)))]
    image = sitk.GetImageFromArray(local.transpose(2, 1, 0).astype(np.uint8))
    cc = sitk.ConnectedComponent(image)
    labels = sitk.GetArrayViewFromImage(cc)
    ids = labels[tuple((ijk - origin).T[::-1])]
    sizes = np.bincount(ids)
    keep = np.flatnonzero(sizes >= 2)
    if len(keep) > 500:
        raise Problem("候选超过 500 个，请调整阈值。")
    sums = np.stack([np.bincount(ids, weights=axis) for axis in ijk.T], axis=1)
    return tuple(
        (tuple(v.geometry.world(sums[i] / sizes[i]).tolist()), int(sizes[i])) for i in keep
    )


def synthetic_scan(reference):
    """Procedural contrast change and known pose. No transform is supplied to the optimizer."""
    x = reference.pixels
    val = np.where(x < 4, -980.0, np.where((x > 88) & (x < 131), 815.0, x * 0.56))
    a, b, c = np.ogrid[tuple(slice(0, n) for n in x.shape)]
    for sign in (1, -1):
        rad = (b - (106 + sign * 10)) ** 2 + (c - (83 + sign * 7)) ** 2
        val[(rad < 3) & ((a - 84) * sign > 14) & ((a - 84) * sign < 73)] = 1900
        val[(rad < 7) & ((a - 84) * sign > 14) & ((a - 84) * sign < 73) & (a % 8 < 4)] = 3000
    return np.asfortranarray(val, dtype=np.float32)
