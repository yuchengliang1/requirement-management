"""A1–A5. All project IO is serialized off the UI thread."""

from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, Signal, QSize, QSettings
from PySide6.QtGui import QAction, QImage, QKeySequence
from PySide6.QtWidgets import (
    QMainWindow,
    QDockWidget,
    QTabWidget,
    QToolBar,
    QSplitter,
    QScrollArea,
    QWidget,
    QVBoxLayout,
    QFileDialog,
    QMessageBox,
    QStackedWidget,
    QSizePolicy,
    QTextBrowser,
)

from platform_core.models import Problem, Project
from visualization.planes import PLANES, Slices
from visualization.view import Panel
from .sidebar import Sidebar, MUTED
from .signals import Signals
from .depth import DepthPage
from .regions import RegionPage
from .structures import ModelPage
from .fusion import FusionPage
from .image_dialogs import add_image
from .spatial import Spatial
from .ui import STYLE, label, button, icon, row, project_dialog


class Window(QMainWindow):
    completed = Signal(object, object)

    def __init__(self, projects, remember=True):
        super().__init__()
        self.projects = projects
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.completed.connect(self._finish, Qt.ConnectionType.QueuedConnection)
        self.settings = QSettings("ImageLead", "Workstation-v1") if remember else None
        self.busy = False
        self.session = self.index = self.slices = self.expanded = None
        self.active = 0
        self.resize(1460, 908)
        self.setMinimumSize(920, 635)
        self.setStyleSheet(STYLE)
        self.setWindowIcon(icon("brand", "#5bdeca"))
        self.setWindowTitle("Image Lead   ·   影像工作台")
        self.toolbar()
        self.make_workspace()
        self.make_dock()
        self.statusBar().addPermanentWidget(label("仅供研究   ·   非临床用途     ", MUTED))
        self.layout_memory(False)
        self.submit("正在准备合成体模…", self.projects.demo, self.display)

    def toolbar(self):
        bar = QToolBar("项目")
        bar.setObjectName("project.toolbar")
        bar.setMovable(False)
        bar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        bar.setIconSize(QSize(18, 18))
        self.addToolBar(bar)
        logo = label("")
        logo.setPixmap(icon("brand", "#57dbc9").pixmap(28, 28))
        bar.addWidget(logo)
        bar.addWidget(label(" Image Lead  ", "font:bold 17px 'Segoe UI'; color:#ecf6fc"))
        bar.addSeparator()

        def action(key, title, hotkey, fn, toggle=False):
            item = QAction(icon(key), title, self)
            item.setShortcut(QKeySequence(hotkey))
            item.setToolTip(f"{title}   {hotkey}")
            item.setCheckable(toggle)
            item.setChecked(toggle)
            item.triggered.connect(fn)
            bar.addAction(item)
            return item

        self.new_action = action("new", "新建项目", "Ctrl+N", self.create)
        bar.widgetForAction(self.new_action).setStyleSheet(
            "QToolButton{background:#204641;color:#a0f4e5;border:1px solid #2e665e}"
            "QToolButton:hover{background:#2d615b}"
        )
        self.open_action = action("folder", "打开项目", "Ctrl+O", self.open_dialog)
        self.import_action = action("import", "添加影像", "Ctrl+I", lambda: add_image(self))
        self.eeg_action = action("import", "导入 EEG", "Ctrl+E", self.eeg_dialog)
        self.example_action = action("new", "保存示例项目", "Ctrl+Shift+N", self.example)
        self.save_action = action("save", "保存位置", "Ctrl+S", self.save)
        self.close_action = action("back", "关闭项目", "Ctrl+W", self.close_project)
        spacer = QWidget()
        spacer.setStyleSheet("background:transparent")
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        bar.addWidget(spacer)
        self.badge = label(
            "", "color:#72e2cc;font-size:12px;background:#123737;padding:5px 9px;border-radius:4px"
        )
        bar.addWidget(self.badge)
        bar.addSeparator()
        self.lines = action("cross", "十字线", "C", self.toggle_lines, True)
        self.reset_action = action("reset", "重置", "Home", self.reset)
        self.panel_action = action("panel", "面板", "Ctrl+B", self.toggle_dock, True)
        self.bar = bar

    def make_workspace(self):
        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)
        self.empty = QWidget()
        layout = QVBoxLayout(self.empty)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(18)
        self.empty_title = label("正在加载…", "font-size:22px;font-weight:600")
        layout.addWidget(self.empty_title)
        layout.addWidget(label("三维 NIfTI   ·   本地 DICOM 序列   ·   连续 EDF", MUTED))
        self.choose = button("导入 MRI…", "import", "primary")
        self.choose.clicked.connect(self.import_dialog)
        self.sample = button("导入合成体模")
        self.sample.clicked.connect(lambda: self.inspect(None))
        extra = button("CT / DICOM…")
        extra.clicked.connect(lambda: add_image(self))
        layout.addLayout(row(self.choose, extra, self.sample))
        self.stack.addWidget(self.empty)
        self.tabs = QTabWidget()
        self.stack.addWidget(self.tabs)
        self.main_split = QSplitter(Qt.Orientation.Horizontal)
        self.secondary = QSplitter(Qt.Orientation.Vertical)
        self.joint = QSplitter(Qt.Orientation.Vertical)
        self.joint.setChildrenCollapsible(False)
        self.joint.addWidget(self.main_split)
        self.signal_panel = Signals(self)
        self.joint.addWidget(self.signal_panel)
        self.joint.setSizes([460, 325])
        self.tabs.addTab(self.joint, "联合复核")
        self.mode = button("仅看影像", style="link")
        self.mode.clicked.connect(self.toggle_eeg)
        self.tabs.setCornerWidget(self.mode)
        self.details = QTextBrowser()
        self.tabs.addTab(self.details, "影像信息")
        self.spatial = Spatial(self)
        self.tabs.addTab(self.spatial, "三维表面")
        self.fusion = FusionPage(self)
        self.tabs.addTab(self.fusion, "配准与融合")
        self.depth = DepthPage(self)
        self.tabs.addTab(self.depth, "电极与 SEEG")
        self.region = RegionPage(self)
        self.tabs.addTab(self.region, "测量与分区")
        self.models = ModelPage(self)
        self.tabs.addTab(self.models, "结构模型")
        self.overlay_button = button("隐藏融合", style="link")
        self.overlay_button.clicked.connect(self.toggle_layer)
        self.overlay_button.hide()
        self.statusBar().addPermanentWidget(self.overlay_button)
        self.current_overlay = None
        self.panels = []
        for i, plane in enumerate(PLANES):
            panel = Panel(plane)
            panel.full.setText("")
            panel.full.setIcon(icon("full"))
            panel.canvas.picked.connect(self.move_to)
            panel.canvas.activated.connect(partial(self.activate, i))
            panel.canvas.stepped.connect(partial(self.step, i))
            panel.canvas.maximize.connect(partial(self.expand, i))
            panel.slider.valueChanged.connect(partial(self.slide, i))
            (self.main_split if i == 0 else self.secondary).addWidget(panel)
            self.panels.append(panel)
        self.main_split.addWidget(self.secondary)
        for s in [self.main_split, self.secondary]:
            s.setChildrenCollapsible(False)
        self.main_split.setSizes([655, 475])
        self.secondary.setSizes([400, 400])

    def make_dock(self):
        self.dock = QDockWidget("检查与显示", self)
        self.dock.setObjectName("inspect")
        self.dock.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea
        )
        self.sidebar = Sidebar()
        scroll = QScrollArea()
        scroll.setMinimumWidth(252)
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.sidebar)
        self.dock_pages = QStackedWidget()
        self.dock_pages.addWidget(scroll)
        self.dock_pages.addWidget(self.fusion.scroll)
        self.dock_pages.addWidget(self.depth.scroll)
        self.dock_pages.addWidget(self.region.scroll)
        self.dock_pages.addWidget(self.models.scroll)
        self.dock.setWidget(self.dock_pages)
        self.tabs.currentChanged.connect(self.tab_changed)
        self.dock.visibilityChanged.connect(self.panel_action.setChecked)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.dock)
        self.resizeDocks([self.dock], [262], Qt.Orientation.Horizontal)
        self.sidebar.move.connect(self.move_to)
        self.sidebar.center.connect(self.center)
        self.sidebar.levels.connect(self.change_levels)
        self.sidebar.reset.connect(self.auto_levels)

    def toggle_dock(self, visible):
        self.dock.setVisible(visible)

    def tab_changed(self, *_):
        on = self.tabs.currentWidget() is self.fusion
        depth = self.tabs.currentWidget() is self.depth
        region = self.tabs.currentWidget() is self.region
        models = self.tabs.currentWidget() is self.models
        pages = {
            self.models: "模型与剖切",
            self.region: "区域与图层",
            self.depth: "电极与导联",
            self.fusion: "配准与显示",
        }
        page = self.tabs.currentWidget()
        if page in pages:
            self.dock_pages.setCurrentWidget(page.scroll)
        else:
            self.dock_pages.setCurrentIndex(0)
        self.dock.setWindowTitle(pages.get(page, "检查与显示"))
        if models:
            self.models.bind(self.session)
        if region:
            self.region.bind(self.session)
        if depth:
            self.depth.bind(self.session)
        on = on or depth or region or models
        self.lines.setEnabled(bool(not on and self.session and self.session.volume))
        self.mode.setVisible(
            bool(self.session and self.session.volume and self.session.recording and not on)
        )
        self.reset_action.setEnabled(bool(self.session and self.session.volume and not on))
        if on:
            self.dock.show()

    def clear_overlay(self):
        self.current_overlay = None
        self.signal_panel.set_links(None, ())
        self.spatial.set_overlay(None, None)
        self.overlay_button.hide()
        self.spatial.view.study_points = ()
        self.spatial.view.update()
        for p in self.panels:
            if p.canvas.layer:
                p.canvas.overlay(None)

    def install_overlay(self, ov, series, version, points):
        self.current_overlay = (ov, series, version, points)
        self.overlay_button.show()
        self.show_overlay(True)

    def toggle_layer(self):
        self.show_overlay(self.panels[0].canvas.layer is None)

    def show_overlay(self, visible):
        ov, s, n, points = self.current_overlay
        self.signal_panel.set_links(s if visible else None, points)
        self.spatial.set_overlay(ov if visible else None, s)
        self.overlay_button.setText(("隐藏 " if visible else "显示 ") + f"{s.name[:12]}  ·  #{n}")
        self.spatial.view.study_points = points if visible else ()
        self.spatial.view.update()
        for p in self.panels:
            p.canvas.overlay(ov if visible else None)

    def layout_memory(self, save):
        if not self.settings:
            return
        for name, getter, setter in [
            ("shell", self.saveGeometry, self.restoreGeometry),
            ("docks", lambda: self.saveState(1), lambda v: self.restoreState(v, 1)),
            ("horizontal", self.main_split.saveState, self.main_split.restoreState),
            ("vertical", self.secondary.saveState, self.secondary.restoreState),
        ]:
            if save:
                self.settings.setValue(name, getter())
            elif self.settings.contains(name):
                setter(self.settings.value(name))

    def submit(self, message, work, done):
        if self.busy:
            return
        self.busy = True
        self.fusion.scroll.setEnabled(False)
        self.depth.scroll.setEnabled(False)
        self.region.scroll.setEnabled(False)
        self.models.scroll.setEnabled(False)
        for w in [self.bar, self.stack, self.sidebar]:
            w.setEnabled(False)
        self.statusBar().showMessage(message)
        self.pool.submit(work).add_done_callback(lambda f: self.completed.emit(f, done))

    def _finish(self, future, done):
        self.busy = False
        self.bar.setEnabled(True)
        self.fusion.scroll.setEnabled(True)
        self.depth.scroll.setEnabled(True)
        self.region.scroll.setEnabled(True)
        self.models.scroll.setEnabled(True)
        self.stack.setEnabled(True)
        self.sidebar.setEnabled(self.slices is not None)
        self.statusBar().clearMessage()
        try:
            result = future.result()
        except Exception as exc:
            self.report(exc)
            return
        done(result)

    def report(self, exc):
        text = (
            str(exc)
            if isinstance(exc, Problem)
            else "操作未完成，请核对项目格式、磁盘空间和读写权限。"
        )
        QMessageBox.warning(self, "无法完成操作", text)

    def create(self):
        if not self.region.allow_replace():
            return
        values = project_dialog(self)
        if values:
            folder = QFileDialog.getExistingDirectory(self, "选择新项目的父目录")
            if folder:
                self.submit(
                    "正在创建项目…",
                    partial(self.projects.create, Path(folder), Project(*values), self.index),
                    self.display,
                )

    def open_dialog(self):
        if not self.region.allow_replace():
            return
        path, _ = QFileDialog.getOpenFileName(self, "打开项目", "", "Image Lead 项目 (*.ilproj)")
        if path:
            self.submit(
                "正在核对并打开项目…",
                partial(self.projects.open, Path(path), self.index),
                self.display,
            )

    def import_dialog(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "导入脱敏研究影像", "", "三维 NIfTI (*.nii *.nii.gz)"
        )
        if path:
            self.inspect(Path(path))

    def inspect(self, path):
        self.submit(
            "正在预检影像方向、尺寸与文件摘要…", partial(self.projects.inspect, path), self.confirm
        )

    def confirm(self, ticket):
        values = project_dialog(self, ticket)
        if not values:
            self.submit(
                "正在取消…",
                self.projects.cancel,
                lambda _: self.statusBar().showMessage("已取消导入"),
            )
            return
        self.submit(
            "正在保存项目影像副本…", partial(self.projects.confirm, ticket, *values), self.display
        )

    def save(self):
        self.submit(
            "正在保存…",
            partial(self.projects.save, self.index),
            lambda _: self.statusBar().showMessage("已保存当前十字线位置", 4000),
        )

    def marker(self, index):
        view = self.spatial.view
        view.marker = self.slices.geo.world(index) if index is not None else None
        view.update()
        for panel in self.panels:
            panel.canvas.mark = index
            panel.canvas.update()
        if index is not None:
            self.move_to(index)

    def toggle_eeg(self):
        self.arrange(self.signal_panel.isHidden())

    def arrange(self, combined):
        self.signal_panel.setVisible(combined)
        self.secondary.setOrientation(
            Qt.Orientation.Horizontal if combined else Qt.Orientation.Vertical
        )
        self.main_split.setSizes([380, 760] if combined else [655, 475])
        self.secondary.setSizes([400, 400])
        self.mode.setText("仅看影像   " if combined else "显示 EEG   ")
        self.tabs.setCurrentIndex(0)

    def example(self):
        if not self.region.allow_replace():
            return

        def opened(session):
            self.display(session)
            self.signal_panel.events.setCurrentRow(0)
            self.statusBar().showMessage(
                "示例副本已保存。选择事件可复核，拖动波形可新增标记。", 9000
            )

        folder = QFileDialog.getExistingDirectory(self, "选择示例项目的父目录")
        if folder:
            self.submit("创建可编辑合成项目…", partial(self.projects.example, Path(folder)), opened)

    def eeg_dialog(self):
        if self.session.volume and self.session.volume.synthetic:
            path = None
        else:
            name, _ = QFileDialog.getOpenFileName(self, "导入脱敏连续 EEG", "", "经典 EDF (*.edf)")
            if not name:
                return
            path = Path(name)
        self.submit(
            "正在核对 EDF 标定和采样率…",
            partial(self.projects.inspect_signal, path),
            self.confirm_eeg,
        )

    def confirm_eeg(self, ticket):
        values = project_dialog(self, ticket)
        if values:
            self.submit(
                "正在保存信号副本…",
                partial(self.projects.confirm_signal, ticket, *values, self.index),
                self.display,
            )
        else:
            self.submit("正在取消…", self.projects.cancel, lambda _: None)

    def close_project(self):
        if not self.region.allow_replace():
            return

        def work():
            demo = self.projects.demo()
            self.projects.close(self.index)
            return demo

        self.submit("正在关闭项目…", work, self.display)

    def display(self, session):
        self.depth.clear_project()
        self.models.clear_project()
        if self.region.s is None or self.region.s.volume is not session.volume:
            self.region.clear_project()
        self.clear_overlay()
        self.session = session
        self.fusion.bind(session)
        project, volume = session.project, session.volume
        r = session.recording
        self.example_action.setVisible(not project)
        self.eeg_action.setEnabled(bool(project and not r))
        self.eeg_action.setText(
            "导入合成 EEG" if project and volume and volume.synthetic and not r else "导入 EEG"
        )
        self.main_split.setVisible(bool(volume))
        self.tabs.setTabText(0, "联合复核" if r and volume else "信号与事件" if r else "三切面浏览")
        self.tabs.setTabEnabled(1, bool(volume))
        self.tabs.setTabEnabled(2, bool(volume))
        self.tabs.setTabEnabled(self.tabs.indexOf(self.region), bool(volume))
        self.tabs.setTabEnabled(self.tabs.indexOf(self.models), bool(volume))
        self.spatial.bind(volume)
        self.mode.setVisible(bool(volume and r))
        self.arrange(bool(r))
        self.expanded = None
        self.show_all()
        self.tabs.setCurrentIndex(0)
        self.badge.setText(
            "合成示例" if volume and volume.synthetic else ("已导入" if volume or r else "待导入")
        )
        self.setWindowTitle(
            f"Image Lead   ·   {project.code if project else '示例工作区'}   ·   联合复核"
        )
        self.import_action.setEnabled(bool(project))
        self.import_action.setToolTip("添加三维 NIfTI 或选择 DICOM 序列   Ctrl+I")
        self.close_action.setEnabled(bool(project))
        self.save_action.setEnabled(bool(project and volume))
        self.lines.setEnabled(bool(volume))
        self.reset_action.setEnabled(bool(volume))
        self.sidebar.bind(session)
        self.statusBar().showMessage(
            "合成演示只读   ·   点击「保存示例项目」后可标记和复核事件"
            if not project
            else "关闭或切换项目前自动保存十字线位置"
        )
        self.index = None
        self.details.clear()
        if not volume:
            self.slices = None
            for panel in self.panels:
                c = panel.canvas
                c.slices = c.index = c.pixels = None
                c.image = QImage()
            self.empty_title.setText("添加影像，或从工具栏导入 EEG")
            self.signal_panel.bind(session)
            self.tabs.setTabEnabled(0, bool(r))
            self.stack.setCurrentIndex(1 if r or session.fusion.series else 0)
            if session.fusion.series and not r:
                self.tabs.setCurrentWidget(self.fusion)
            return
        self.tabs.setTabEnabled(0, True)
        self.tabs.setCurrentIndex(0)
        self.slices = Slices(volume)
        self.sidebar.sync.setChecked(True)
        self.stack.setCurrentIndex(1)
        self.default_levels = (volume.limits[1] - volume.limits[0], sum(volume.limits) / 2)
        for panel in self.panels:
            panel.bind(self.slices, self.default_levels)
            panel.canvas.lines = self.lines.isChecked()
        self.activate(0)
        self.move_to(session.cursor)
        g = volume.geometry
        details = [
            "影像与空间信息",
            "",
            "来源      " + ("合成体模" if volume.synthetic else "NIfTI · 已核对文件摘要"),
            "体素矩阵   " + " × ".join(map(str, g.shape)),
            "体素间距   " + " × ".join(f"{n:.4f}" for n in g.spacing) + " mm",
            "",
            "显示约定   RAS+ 毫米，IJK 从 0 开始，整数索引定位体素中心。",
            "方向标识   R 右   L 左   A 前   P 后   S 上   I 下",
            "三切面按世界坐标重建。滚轮沿最接近切面法向的原始体素轴移动。",
            "",
            "IJK → RAS  仿射矩阵",
            "",
            np.array2string(g.affine, precision=5, suppress_small=True),
        ]
        if not volume.synthetic:
            details.extend(["", "影像 SHA-256", volume.digest])
        self.details.setPlainText("\n".join(details))
        if session.fusion.get("MR0"):
            mr = session.fusion.get("MR0")
            self.sidebar.exam.setText(
                f"{project.subject if project else 'DEMO'}   /   {mr.exam}   ·   {mr.name}"
            )
            self.sidebar.exam.setToolTip(self.sidebar.exam.text())
        self.signal_panel.bind(session)

    def move_to(self, index):
        if not self.slices:
            return
        self.index = index
        self.spatial.view.cursor = self.slices.geo.world(index)
        self.spatial.view.update()
        self.sidebar.position(index, self.slices.geo.world(index))
        for panel in self.panels:
            panel.show_index(index)

    def activate(self, i):
        self.active = i
        for k, panel in enumerate(self.panels):
            panel.highlight(i == k)
        self.sidebar.show_levels(self.panels[i])

    def slide(self, i, value):
        self.activate(i)
        index = list(self.index)
        index[self.panels[i].axis] = value
        self.move_to(tuple(index))

    def step(self, i, delta):
        panel = self.panels[i]
        panel.slider.setValue(panel.slider.value() + delta * panel.sign)

    def toggle_lines(self, checked):
        for panel in self.panels:
            panel.canvas.lines = checked
            panel.canvas.update()

    def change_levels(self, width, center):
        for i, panel in enumerate(self.panels):
            if i == self.active or self.sidebar.sync.isChecked():
                panel.canvas.window_level(width, center)

    def auto_levels(self):
        self.change_levels(*self.default_levels)
        self.sidebar.show_levels(self.panels[self.active])

    def center(self):
        self.move_to(self.slices.geo.center)

    def reset(self):
        self.show_all()
        self.tabs.setCurrentIndex(0)
        self.arrange(bool(self.session.recording))
        self.lines.setChecked(True)
        self.toggle_lines(True)
        self.sidebar.sync.setChecked(True)
        self.auto_levels()
        self.center()

    def show_all(self):
        self.expanded = None
        self.secondary.show()
        for panel in self.panels:
            panel.show()

    def expand(self, i):
        if self.expanded == i:
            self.show_all()
            return
        self.activate(i)
        self.expanded = i
        self.secondary.setVisible(i != 0)
        for k, panel in enumerate(self.panels):
            panel.setVisible(k == i)

    def closeEvent(self, event):
        if self.busy:
            event.ignore()
            self.statusBar().showMessage("请等待当前操作完成后关闭。")
            return
        if not self.region.allow_replace():
            event.ignore()
            return
        try:
            self.pool.submit(self.projects.close, self.index).result()
        except Exception as exc:
            self.report(exc)
            event.ignore()
            return
        self.fusion.shutdown()
        self.models.clear_project()
        self.depth.clear_project()
        self.signal_panel.serial += 1
        self.spatial.timer.stop()
        self.spatial.seq += 1
        self.pool.shutdown()
        self.show_all()
        self.layout_memory(True)
        event.accept()
