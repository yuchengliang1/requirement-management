"""A. Primary MRI physical measurements, bounded masks and registered layer comparison."""

from functools import partial
from pathlib import Path
import numpy as np
from PySide6.QtWidgets import (
    QWidget,
    QScrollArea,
    QVBoxLayout,
    QFileDialog,
    QMessageBox,
    QLineEdit,
    QSlider,
)
from PySide6.QtCore import Qt, QSignalBlocker
from platform_core.fusion import Display
from platform_core.models import Problem
from visualization.region import LayerStack
from visualization.overlay import Overlay
from .ui import label, row
from .depth import action, menu, textline, wrap
from .shaft_dialog import TEAL, NOTE, reason, number
from .fusion_views import Inspection


def slider(v):
    w = QSlider(Qt.Horizontal)
    w.setRange(0, 100)
    w.setValue(v)
    return w


class RegionPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win, self.g = win, win.projects
        self.s = None
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setMinimumWidth(240)
        w = QWidget()
        w.setMinimumWidth(224)
        w.setStyleSheet("QPushButton{padding:6px 7px}")
        self.scroll.setWidget(w)
        panel = QVBoxLayout(w)
        panel.setContentsMargins(10, 10, 10, 10)
        self.radius = number(0.2, 80, 12)
        self.lower = number(-1000000, 1000000, 0)
        self.upper = number(-1000000, 1000000, 150)
        self.alpha = slider(42)
        self.alpha.valueChanged.connect(self.paint)
        self.points = [None, None]
        self.measure = wrap("")
        panel.addWidget(label("空间测距   /   主 MRI", TEAL))
        panel.addLayout(
            row(
                action("取点 A", lambda: self.endpoint(0)),
                action("取点 B", lambda: self.endpoint(1)),
                action("清除", self.clear_points, "link"),
            )
        )
        panel.addWidget(self.measure)
        panel.addWidget(label("三维区域   /   十字线为种子", TEAL))
        panel.addLayout(row(label("半径  mm"), self.radius))
        panel.addLayout(row(label("强度下限", NOTE), label("强度上限", NOTE)))
        panel.addLayout(row(self.lower, self.upper))
        panel.addWidget(action("阈值连通选取", lambda: self.draw("grow"), "primary"))
        panel.addLayout(
            row(
                action("加球体", lambda: self.draw("add")),
                action("减球体", lambda: self.draw("erase")),
            )
        )
        self.undo = action("撤销", lambda: self.history(False))
        self.redo = action("重做", lambda: self.history(True))
        panel.addLayout(row(self.undo, self.redo, action("清空", self.reset_mask)))
        panel.addLayout(row(label("区域不透明度", NOTE), self.alpha))
        self.limits = wrap("仅处理主 MRI。选区受半径与图像边界限制。")
        panel.addWidget(self.limits)
        self.layers = []
        for title in ("琥珀层", "青绿层"):
            combo = menu()
            alpha = slider(40)
            width = number(0.001, 1000000, 1, 3)
            center = number(-1000000, 1000000, 0, 3)
            panel.addWidget(label(title + "   /   已采用配准", TEAL))
            panel.addWidget(combo)
            panel.addLayout(row(label("不透明度", NOTE), alpha))
            panel.addLayout(row(label("窗宽", NOTE), label("窗位", NOTE)))
            panel.addLayout(row(width, center))
            self.layers.append((combo, alpha, width, center))
            combo.activated.connect(partial(self.set_layer, len(self.layers) - 1))
            for field in (alpha, width, center):
                field.valueChanged.connect(self.paint)
        panel.addStretch()
        main = QVBoxLayout(self)
        self.name = QLineEdit()
        self.name.setPlaceholderText("区域 / 测量代号")
        self.name.setMaxLength(40)
        self.saved = menu()
        self.saved.activated.connect(self.open_version)
        self.commit = action("保存新版本", self.save, "primary")
        self.loadfile = action("导入掩膜", self.load)
        self.export = action("导出 NIfTI", self.write)
        self.blank = action("新建", self.new)
        line = row(self.saved, self.blank, self.name, self.commit, self.loadfile, self.export)
        line.setStretch(0, 3)
        line.setStretch(2, 2)
        main.addLayout(line)
        self.status = textline(TEAL)
        self.position = textline()
        main.addWidget(self.status)
        self.viewer = Inspection()
        self.viewer.changed.connect(self.move)
        main.addWidget(self.viewer, 1)
        main.addWidget(self.position)
        self.context = wrap("")
        main.addWidget(self.context)
        self.clear_project()

    def clear_project(self):
        self.s = self.mask = self.stack = self.saved_region = None
        self.changes = []
        self.future = []
        self.dirty = False
        self.points = [None, None]
        self.viewer.setup(None, None)
        self.saved.clear()
        self.name.clear()
        self.measure.clear()
        self.status.clear()
        self.position.clear()
        self.context.clear()

    def bind(self, s):
        if not s or not s.volume:
            return
        if self.s is s:
            return
        still = self.s and self.s.volume is s.volume
        if not still:
            self.clear_project()
            self.idx = self.win.index or s.volume.geometry.center
            self.viewer.setup(s.volume, None)
            self.mask = np.zeros(s.volume.geometry.shape, dtype=np.uint8, order="F")
            self.stack = LayerStack(s.volume, self.mask)
            with QSignalBlocker(self.lower), QSignalBlocker(self.upper):
                self.lower.setValue(s.volume.limits[0])
                self.upper.setValue(s.volume.limits[1])
        self.s = s
        self.refresh_list()
        for combo, alpha, width, center in self.layers:
            old = combo.currentData() if still else 0
            combo.clear()
            combo.addItem("关闭", 0)
            for b in s.fusion.series:
                reg = s.fusion.active("MR0", b.key)
                if reg and b.volume:
                    combo.addItem(f"{b.modality}   {b.name}   #{reg.number}", reg.number)
                    if reg.number == old:
                        combo.setCurrentIndex(combo.count() - 1)
        self.loadfile.setEnabled(bool(s.project))
        self.paint()

    def refresh_list(self):
        self.saved.clear()
        self.saved.addItem("已保存区域与测量…", 0)
        for r in reversed(self.s.regions):
            self.saved.addItem(f"#{r.number:02d}   {r.label}  ·  {r.when[:10]}", r.number)
            if r == self.saved_region:
                self.saved.setCurrentIndex(self.saved.count() - 1)

    def set_layer(self, k, *_):
        combo, alpha, width, center = self.layers[k]
        n = combo.currentData()
        if n and self.layers[1 - k][0].currentData() == n:
            self.layers[1 - k][0].setCurrentIndex(0)
        if n:
            b = self.s.fusion.get(self.s.fusion.history[n - 1].moving)
            lo, hi = b.volume.limits
            with QSignalBlocker(width), QSignalBlocker(center):
                width.setValue(max(0.001, hi - lo))
                center.setValue((lo + hi) / 2)
        self.paint()

    def move(self, i):
        self.idx = i
        self.paint()

    def endpoint(self, i):
        self.points[i] = self.idx
        self.dirty = True
        self.paint()

    def clear_points(self):
        self.points = [None, None]
        self.dirty = True
        self.paint()

    def paint(self, *_):
        if not self.s:
            return
        v = self.s.volume
        geo = v.geometry
        self.stack.points = [
            (name, geo.world(pt)) for pt, name in zip(self.points, "AB") if pt is not None
        ]
        self.stack.opacity = self.alpha.value() / 100
        self.stack.layers = []
        extra = []
        for (combo, alpha, width, level), color in zip(self.layers, ("琥珀", "青绿")):
            n = combo.currentData()
            for f in (width, level, alpha):
                f.setEnabled(bool(n))
            if not n:
                continue
            reg = self.s.fusion.history[n - 1]
            b = self.s.fusion.get(reg.moving)
            if not b.volume or reg != self.s.fusion.active("MR0", b.key):
                continue
            settings = Display(
                self.idx, "融合", alpha.value(), color, moving_levels=(width.value(), level.value())
            )
            self.stack.layers.append(Overlay(b.volume, reg.matrix, settings))
            x = self.g.project_xyz(np.linalg.inv(reg.matrix), geo.world(self.idx))
            k = b.volume.geometry.index(x)
            value = f"{b.volume.pixels[k]:.2f}" if k is not None else "无覆盖"
            extra.append(f"{b.name} #{n}   {value}")
        lo, hi = v.limits
        self.viewer.paint(
            "三切面",
            Display(self.idx, fixed_levels=(hi - lo, (hi + lo) / 2)),
            None,
            (),
            custom=self.stack,
        )
        lines = [
            f"{name}   " + ", ".join(f"{x:.1f}" for x in pos) for name, pos in self.stack.points
        ]
        if all(p is not None for p in self.points):
            lines.append(f"三维直线距离   {self.g.distance(geo,*self.points):.2f} mm")
        self.measure.setText("\n".join(lines) or "在切面上选点，依次记录 A 和 B。")
        count = int(np.count_nonzero(self.mask))
        self.status.setText(
            f"主 MRI   /   {count:,} 个体素     {self.g.volume_mm3(geo,count)/1000:.3f} mL     /     "
            + ("未保存的编辑" if self.dirty else "已载入" if self.saved_region else "未选取区域")
        )
        self.position.setText(
            "RAS+ mm    "
            + ", ".join(f"{x:+.2f}" for x in geo.world(self.idx))
            + f"    /    主 MRI  {v.pixels[self.idx]:.2f}    "
            + "    ".join(extra)
        )
        self.undo.setEnabled(bool(self.changes))
        self.redo.setEnabled(bool(self.future))
        self.commit.setEnabled(
            bool(
                self.s.project and self.dirty and (count or all(p is not None for p in self.points))
            )
        )
        self.export.setEnabled(bool(self.saved_region and not self.dirty and count))
        self.context.setText(
            "选区只作用于主 MRI，额外图层用于目视对照。切换项目会丢失未保存编辑。"
            if self.s.project
            else "只读体模练习。先保存示例项目，才能保留区域和测量。"
        )
        if self.saved_region:
            r = self.saved_region
            self.context.setText(
                f"依据 #{r.number}  ·  {r.author}   /   {r.note}"
                + ("   ·   当前修改未保存" if self.dirty else "")
            )

    def apply(self, new):
        before = np.packbits(self.mask.ravel(order="F"))
        after = np.packbits(new.ravel(order="F"))
        if np.array_equal(before, after):
            return
        self.changes.append(before)
        self.changes = self.changes[-min(20, max(1, 48000000 // len(before))) :]
        self.future = []
        self.mask[:] = new
        self.dirty = True
        self.paint()

    def history(self, forward):
        src, dst = (self.future, self.changes) if forward else (self.changes, self.future)
        if src:
            dst.append(np.packbits(self.mask.ravel(order="F")))
            self.mask[:] = np.unpackbits(src.pop(), count=self.mask.size).reshape(
                self.mask.shape, order="F"
            )
            self.dirty = True
            self.paint()

    def draw(self, mode):
        def done(result):
            box, local, bounded = result
            new = self.mask.copy(order="F")
            new[box][local] = int(mode != "erase")
            if mode == "grow":
                self.limits.setText(
                    "选区触及搜索边界，可能不完整。请核对切面和半径。"
                    if bounded
                    else "完成局部六邻域选取。请逐层复核。"
                )
            self.apply(new)

        limits = (self.lower.value(), self.upper.value()) if mode == "grow" else None
        self.win.submit(
            "计算三维区域…",
            partial(self.g.region_area, self.s.volume, self.idx, self.radius.value(), limits),
            done,
        )

    def reset_mask(self):
        self.apply(np.zeros_like(self.mask))

    def save(self):
        name = self.name.text().strip()
        if not name:
            self.win.report(Problem("请先输入区域或测量代号。"))
            return
        args = reason(
            self, "保存区域与测量", "保留主 MRI 空间的二值掩膜和测量点。额外对照图层不会写入掩膜。"
        )
        if not args:
            return
        ends = tuple(pt for pt in self.points if pt is not None)

        def saved(result):
            self.s, self.saved_region = result
            self.win.session = self.s
            self.dirty = False
            self.refresh_list()
            self.paint()

        self.win.submit(
            "校验并保存区域…",
            partial(
                self.g.save_region,
                self.s,
                name,
                self.idx,
                ends,
                self.mask,
                *args,
                self.saved_region.number if self.saved_region else 0,
            ),
            saved,
        )

    def allow_replace(self):
        return (
            not self.dirty
            or QMessageBox.question(
                self.win,
                "尚未保存",
                "测量与分区存在未保存的修改，放弃这些编辑并继续？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            == QMessageBox.Yes
        )

    def new(self):
        if not self.allow_replace():
            return
        self.mask.fill(0)
        self.points = [None, None]
        self.name.clear()
        self.saved_region = None
        self.saved.setCurrentIndex(0)
        self.dirty = False
        self.changes.clear()
        self.future.clear()
        self.paint()

    def open_version(self, i):
        n = self.saved.itemData(i)
        self.saved.setCurrentIndex(
            max(0, self.saved.findData(self.saved_region.number if self.saved_region else 0))
        )
        if not n or not self.allow_replace():
            return
        r = self.s.regions[n - 1]

        def done(mask):
            self.mask[:] = mask
            self.idx = r.cursor
            self.points = list(r.endpoints) or [None, None]
            self.name.setText(r.label)
            self.saved_region = r
            self.saved.setCurrentIndex(i)
            self.dirty = False
            self.changes.clear()
            self.future.clear()
            self.paint()

        self.win.submit("校验并还原掩膜…", partial(self.g.region_mask, self.s, r), done)

    def load(self):
        path, _ = QFileDialog.getOpenFileName(self, "同空间二值掩膜", "", "NIfTI (*.nii *.nii.gz)")
        if (
            path
            and QMessageBox.question(
                self, "核对来源", "请核对受试者、主 MRI 及掩膜来源。导入将替换当前掩膜，可撤销。"
            )
            == QMessageBox.Yes
        ):
            self.win.submit(
                "读取二值掩膜…", partial(self.g.import_region, self.s, Path(path)), self.apply
            )

    def write(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "导出受控二值掩膜", "region.nii.gz", "NIfTI (*.nii.gz *.nii)"
        )
        if path:
            self.win.submit(
                "导出二值掩膜…",
                partial(self.g.export_region, self.s, self.saved_region, Path(path)),
                lambda _: self.win.statusBar().showMessage("已导出主 MRI 空间的二值掩膜。", 6500),
            )
