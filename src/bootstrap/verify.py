"""Run the actual application on synthetic NIfTI inputs, including after packaging."""

from pathlib import Path
import tempfile
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox
import nibabel as nib
import numpy as np

from platform_core.models import Project


def exercise(app, window, assemble):
    def require(ok, message):
        if not ok:
            raise RuntimeError(message)

    def wait():
        until = time.monotonic() + 25
        while window.busy:
            app.processEvents()
            if time.monotonic() > until:
                raise TimeoutError("UI did not finish loading")
            time.sleep(0.01)
        app.processEvents()

    # A GUI warning would otherwise wait for a click on a headless runner.
    errors = []
    QMessageBox.warning = lambda *args: errors.append(args[-1])
    wait()
    require(not errors and window.index is not None, "Startup failed")
    review = window.signal_panel
    require(review.span == (12500, 12600), "Wrong sample span")
    require(all(p.canvas.mark == window.index for p in window.panels), "MRI marker missing")
    review.events.setCurrentRow(1)
    require(all(p.canvas.mark is None for p in window.panels), "Stale marker")
    review.events.setCurrentRow(2)
    require(review.sel.state == "choose", "Ambiguous evidence mapped")
    review.choice.setCurrentIndex(2)
    require(np.allclose(window.slices.geo.world(window.index), (4, 6, -3)), "Chosen point mismatch")
    window.tabs.setCurrentWidget(window.spatial)
    until = time.monotonic() + 20
    while review.pending or window.spatial.view.buffer is None:
        app.processEvents()
        if time.monotonic() > until:
            raise TimeoutError("Surface or EEG did not load")
        time.sleep(0.01)
    require(review.plot.bounds and review.plot.shade.isVisible(), "No waveform")
    require(np.isfinite(window.spatial.view.buffer[-1]).any(), "Surface is empty")
    fusion = window.fusion
    window.tabs.setCurrentWidget(fusion)
    fusion.auto.click()
    until = time.monotonic() + 40
    while fusion.stop is not None:
        app.processEvents()
        if time.monotonic() > until:
            raise TimeoutError("Registration did not return")
        time.sleep(0.01)
    require(np.allclose(fusion.t[:3, 3], (9, -6, 4), atol=0.8), "Registration failed")
    require(window.current_overlay is None, "Candidate leaked into joint review")
    fusion.kind.setCurrentIndex(1)
    require(all(not item.canvas.image.isNull() for item in fusion.viewer.items), "Empty comparison")
    transform = fusion.t.copy()
    window.tabs.setCurrentIndex(0)
    projects = assemble()
    with tempfile.TemporaryDirectory() as workspace:
        folder = Path(workspace)
        try:
            project = Project("TEST", "SUB-01", "MRI-01")
            projects.create(folder, project)
            source = folder / "input.nii.gz"
            data = np.zeros((64, 48, 40), dtype=np.int16)
            data[25, 20, 15] = 200
            affine = np.array([[2, 0, 0, -40], [0, 2, 0, -60], [0, 0, 3, -30], [0, 0, 0, 1.0]])
            image = nib.Nifti1Image(data, affine)
            image.header.set_xyzt_units("mm")
            nib.save(image, source)
            ticket = projects.inspect(source)
            session = projects.confirm(ticket, project.subject, project.exam)
            window.display(session)
            window.move_to((25, 20, 15))
            require(np.allclose(window.slices.geo.world(window.index), (10, -20, 15)), "Wrong RAS")
            for panel in window.panels:
                x, y = window.slices.position(panel.plane, window.index)
                require(panel.canvas.pixels[round(y), round(x)] == 200, "Wrong plane point")
            require(not window.grab().isNull(), "No image")
            window.expand(1)
            window.expand(1)
            window.step(0, 1)
            require(window.index == (25, 20, 16), "Slice navigation failed")
            projects.close(window.index)
            source.unlink()
            session = projects.open(folder / project.code / "project.ilproj")
            require(session.cursor == window.index, "Position not restored")
            window.display(session)
            state = window.saveState(1)
            window.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, window.dock)
            require(
                window.restoreState(state, 1)
                and window.dockWidgetArea(window.dock) == Qt.DockWidgetArea.LeftDockWidgetArea,
                "Dock not restored",
            )
            projects.close()
            session = projects.example(folder)
            from platform_core.fusion import Display
            from visualization.surface import surface
            from infrastructure.dicom import scan

            require(scan is not None, "Missing DICOM dependencies")
            pair = session.fusion.series
            state = Display(session.cursor)
            session = projects.record(
                session,
                pair[0].key,
                pair[1].key,
                "ACCEPT",
                transform,
                "self-test",
                state,
                "test",
                "synthetic",
                (True, True, True),
            )
            img = pair[1].volume
            inverse = img.geometry.inverse @ np.linalg.inv(transform)
            colors = surface(session.volume, 32, 20, 130, 144, layer=(img, inverse, 1100, 0.8))[
                0
            ].astype(float)
            require((colors[:, :, 0] - colors[:, :, 2] > 30).any(), "No projected overlay")
            e = session.events[0]
            trial = session.events[3]
            point = projects.estimate(session, trial)
            require(
                point.fit.peak == 20500 and np.linalg.norm(np.array(point.xyz) - (29, -19, 35)) < 6,
                "Synthetic dipole recovery failed",
            )
            session, fitted, link = projects.attach_source(session, trial, point)
            state, snap = projects.review(
                session, e, e.direct[0].link, "ACCEPT", "OTHER", "local note", 0, "test"
            )
            projects.edit(state, e, e.start + 1, e.end, e.label)
            projects.close()
            reopened = projects.open(folder / session.project.code / "project.ilproj")
            require(reopened.snapshots == (snap,), "Snapshot not restored")
            require(
                reopened.events[3] == fitted and fitted.direct[0].link == link, "Lost source fit"
            )
            require(reopened.fusion.active("MR0", pair[1].key).number == 1, "Lost registration")
            report = projects.export(reopened, snap, folder / "summary.json")
            require(
                report["historical"] and report["sampleRange"] == [12500, 12600], "History mismatch"
            )
            projects.close()
            trial = projects.depth_example(folder)
            path = projects.store.path
            projects.close()
            trial = projects.open(path)
            view = trial.lab.reviews[0]
            _, shaft, _, points, trace = projects.replay_joint(trial, view)
            require(len(points) == 2 and trace.values.shape == (6, 2000), "SEEG replay failed")
            require(
                projects.export_joint(trial, view, folder / "joint.html")["contacts"] == [3, 4],
                "Wrong contacts",
            )
            window.display(trial)
            window.tabs.setCurrentWidget(window.depth)
            until = time.monotonic() + 20
            while window.depth.task or window.signal_panel.pending:
                app.processEvents()
                if time.monotonic() > until:
                    raise TimeoutError("SEEG display timeout")
                time.sleep(0.01)
            require(
                window.depth.pair == (2, 3) and window.depth.trace is not None,
                "SEEG selection failed",
            )
            window.depth.chart.setCurrentIndex(2)
            window.depth.render()
            require(bool(window.depth.plots.tf.getPlotItem().items), "Spectrogram missing")
            window.tabs.setCurrentWidget(window.region)
            mask = np.zeros(trial.volume.geometry.shape, dtype=np.uint8, order="F")
            idx = trial.volume.geometry.center
            box, local, _ = projects.region_area(trial.volume, idx, 4.0, (0, 10000))
            mask[box] = local
            require(mask[idx] == 1, "Region is empty")
            current, roi = projects.save_region(trial, "QA", idx, (), mask, "QA", "sample")
            projects.export_region(current, roi, folder / "mask.nii.gz")
            require(
                np.array_equal(projects.import_region(current, folder / "mask.nii.gz"), mask),
                "Mask round trip changed",
            )
            from visualization.structures import render_models

            obj = projects.structures(current, (roi.number,))
            styles = ((roi.number, (20, 200, 180), 85),)
            result = render_models(current.volume.geometry, obj, styles, 20, 32, size=96)
            require(np.isfinite(result[-1]).any(), "Model projection failed")
            for ext in ("stl", "zip"):
                require(
                    projects.export_models(current, styles, folder / ("surface." + ext)) > 0,
                    "Mesh export failed",
                )
        finally:
            projects.close()
            window.close()
    require(not errors, "Unexpected warning")
