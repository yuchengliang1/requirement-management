"""Synthetic smoke executable for the shared Windows toolchain, not the product."""
import os
import sys
import traceback

SELF_TEST = "--self-test" in sys.argv
if SELF_TEST:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6 import QtCore, QtGui, QtWidgets as Q, __version__ as pyside_version
import numpy as np
import pyqtgraph as pg
from vtkmodules.util.numpy_support import numpy_to_vtk, vtk_to_numpy
from vtkmodules.vtkCommonCore import vtkVersion
from vtkmodules.vtkCommonDataModel import vtkImageData
from vtkmodules.vtkImagingCore import vtkImageReslice


def slice_image():
    volume = vtkImageData()
    volume.SetDimensions(64, 48, 40)
    data = np.zeros((40, 48, 64), dtype=np.uint8)
    data[15, 20, 25] = 255
    volume.GetPointData().SetScalars(numpy_to_vtk(data.ravel(), deep=True))
    plane = vtkImageReslice()
    plane.SetInputData(volume)
    plane.SetOutputDimensionality(2)
    plane.SetResliceAxesOrigin(0, 0, 15)
    plane.SetOutputExtent(0, 63, 0, 47, 0, 0)
    plane.SetOutputOrigin(0, 0, 0)
    plane.SetInterpolationModeToNearestNeighbor()
    plane.Update()
    pixels = vtk_to_numpy(plane.GetOutput().GetPointData().GetScalars())
    image = QtGui.QImage(pixels.data, 64, 48, 64, QtGui.QImage.Format.Format_Grayscale8).copy()
    if image.pixelColor(25, 20).red() != 255 or np.count_nonzero(pixels) != 1:
        raise RuntimeError("VTK slice mismatch at (25, 20, 15)")
    return image


def main():
    app = Q.QApplication([sys.argv[0]])
    window = Q.QMainWindow()
    window.resize(980, 540)
    window.setWindowTitle("Image Lead  |  团队环境验证工具")
    window.setStyleSheet("QMainWindow, QDockWidget, QStatusBar {background:#14243a; color:#ecf1fa;}"
                         "QLabel {padding:14px; background:#1d314b; color:#eff5ff; font-size:14px;}")
    dock = Q.QDockWidget("运行环境", window)
    dock.setObjectName("probe.versions")
    versions = [f"Python   {sys.version.split()[0]}", f"PySide6   {pyside_version}",
                f"Qt   {QtCore.qVersion()}", f"VTK   {vtkVersion.GetVTKVersion()}",
                f"PyQtGraph   {pg.__version__}", f"NumPy   {np.__version__}"]
    dock.setWidget(Q.QLabel("\n\n".join(versions)))
    left = QtCore.Qt.DockWidgetArea.LeftDockWidgetArea
    window.addDockWidget(left, dock)
    tabs = Q.QTabWidget()
    window.setCentralWidget(tabs)
    split = Q.QSplitter(QtCore.Qt.Orientation.Horizontal)
    tabs.addTab(split, "组件自检   /   合成波形与已知点")
    plot = pg.PlotWidget(background="#0c1c30")
    plot.setTitle("PyQtGraph   ·   8 通道合成信号")
    plot.showGrid(x=True, y=True, alpha=0.18)
    t = np.arange(2000) / 1000
    for i in range(8):
        plot.plot(t, i + 0.2 * np.sin(t * (i + 3) * 3.14), pen="#55ded7")
    split.addWidget(plot)
    target = Q.QLabel()
    target.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
    target.setPixmap(QtGui.QPixmap.fromImage(slice_image()).scaled(256, 192))
    split.addWidget(target)
    window.statusBar().showMessage("仅验证开发环境   ·   VTK 体素 (25, 20, 15)   ·   无患者数据   ·   非临床软件")
    window.show()
    if not SELF_TEST:
        return app.exec()
    app.processEvents()
    state = window.saveState(1)
    window.addDockWidget(QtCore.Qt.DockWidgetArea.RightDockWidgetArea, dock)
    if window.restoreState(state, 2) or not window.restoreState(state, 1):
        raise RuntimeError("Dock layout version check failed")
    if (window.dockWidgetArea(dock) != left or pg.Qt.QT_LIB != "PySide6"
            or len(plot.listDataItems()) != 8 or window.grab().isNull()):
        raise RuntimeError("Qt/plot integration failed")
    window.close()
    if sys.stdout:
        print("Desktop self-test OK:", ", ".join(versions))
    return 0


if __name__ == "__main__":
    try:
        result = main()
    except Exception:
        if not SELF_TEST:
            raise
        if sys.stderr:
            traceback.print_exc()
        result = 1
    sys.exit(result)
