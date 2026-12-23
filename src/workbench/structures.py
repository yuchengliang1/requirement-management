"""A. One physical cursor across a composite model and the three MRI views."""

from functools import partial
from pathlib import Path
from PySide6.QtCore import Qt, QSignalBlocker, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QWidget,
    QScrollArea,
    QVBoxLayout,
    QFileDialog,
    QBoxLayout,
    QListWidget,
    QListWidgetItem,
    QColorDialog,
    QCheckBox,
    QSplitter,
)
from platform_core.fusion import Display
from visualization.structures import ModelSlices, render_models
from visualization.surface import Projection
from .ui import label, row
from .depth import menu, wrap, action, textline, select
from .shaft_dialog import NOTE, TEAL
from .regions import slider
from .fusion_views import Inspection
from .model_tools import choose, derivation


PALETTE = (
    (147, 190, 242),
    (102, 221, 203),
    (220, 149, 255),
    (255, 159, 72),
    (251, 123, 148),
    (211, 229, 124),
)


class ModelPage(QWidget):
    ready = Signal(int, object)

    def __init__(self, win):
        super().__init__()
        self.win, self.g = win, win.projects
        self.seq, self.pending = 0, None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.draw)
        self.ready.connect(self.finish, Qt.QueuedConnection)
        self.make_panel()
        layout = QVBoxLayout(self)
        self.camera = menu(
            [
                ("斜视", (32, 24)),
                ("从上看", (0, 90)),
                ("从下看", (0, -90)),
                ("从左看", (-90, 0)),
                ("从右看", (90, 0)),
                ("从前看", (180, 0)),
                ("从后看", (0, 0)),
            ]
        )
        self.camera.setMinimumWidth(85)
        self.camera.activated.connect(self.orient)
        self.example_button = action("新建建模示例", self.example)
        self.stl = action("当前层 STL", lambda: self.export(True))
        self.bundle = action("可见层 OBJ 包", lambda: self.export(False), "primary")
        self.stl.setToolTip("导出列表中当前选中层的完整网格，包括隐藏层。坐标为 RAS+ 毫米。")
        self.bundle.setToolTip("导出全部勾选层的完整网格、材质与测量清单。剖切与触点不导出。")
        self.info = textline(TEAL)
        line = row(
            self.camera,
            action("复位", self.reset_view),
            self.info,
            self.example_button,
            self.stl,
            self.bundle,
        )
        line.setStretch(2, 1)
        layout.addLayout(line)
        self.split = QSplitter(Qt.Horizontal)
        self.split.setChildrenCollapsible(False)
        frame = QWidget()
        center = QVBoxLayout(frame)
        center.setContentsMargins(0, 0, 0, 0)
        self.view = Projection()
        self.view.setMinimumSize(235, 200)
        self.view.empty_text = "没有可见表面，请检查图层和剖切范围"
        self.view.picked.connect(self.pick)
        self.view.rotated.connect(self.rotate)
        self.empty = wrap(
            "先在「测量与分区」中保存区域，或新建包含 4 个区域与 14 个触点的合成示例。"
        )
        self.empty.setAlignment(Qt.AlignCenter)
        center.addWidget(self.empty, 1)
        center.addWidget(self.view, 1)
        self.view_note = wrap("拖动旋转，滚轮缩放，双击定位最前方可见表面。十字和触点是投影。")
        center.addWidget(self.view_note)
        self.split.addWidget(frame)
        self.viewer = Inspection()
        self.viewer.layout().setDirection(QBoxLayout.Direction.TopToBottom)
        self.viewer.changed.connect(self.move)
        self.split.addWidget(self.viewer)
        self.split.setSizes([740, 320])
        self.split.setStretchFactor(0, 2)
        self.split.setStretchFactor(1, 1)
        layout.addWidget(self.split, 1)
        self.position = textline()
        bottom = row(self.position, action("在联合复核中查看", self.to_main, "link"))
        bottom.setStretch(0, 1)
        layout.addLayout(bottom)
        self.clear_project()

    def make_panel(self):
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setMinimumWidth(246)
        w = QWidget()
        w.setMinimumWidth(222)
        w.setStyleSheet("QPushButton{padding:5px 6px}")
        self.scroll.setWidget(w)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(7)
        self.choose_button = action("选择版本…", self.choose_items, "link")
        lay.addLayout(row(label("区域图层", TEAL), None, self.choose_button))
        self.layers = QListWidget()
        self.layers.setFixedHeight(136)
        self.layers.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.layers.setStyleSheet(
            "QListWidget{background:#0b121c;border:1px solid #29394c;border-radius:5px;outline:none}"
            "QListWidget::item{height:32px;padding:0 4px}QListWidget::item:selected{background:#23384e}"
        )
        self.layers.currentRowChanged.connect(self.select_item)
        self.layers.itemChanged.connect(self.refresh)
        lay.addWidget(self.layers)
        self.color = action("颜色", self.recolor)
        self.solo = action("仅此层", lambda: self.visibility(True))
        lay.addLayout(row(self.color, self.solo, action("全显", lambda: self.visibility(False))))
        self.alpha = slider(100)
        self.alpha.setMinimum(1)
        self.alpha.valueChanged.connect(self.change_alpha)
        self.alpha_label = label("100%", NOTE)
        lay.addLayout(row(label("不透明度", NOTE), self.alpha, self.alpha_label))
        self.size_label = wrap("")
        lay.addWidget(self.size_label)
        self.centroid = action("定位质心", self.locate, "link")
        self.edit = action("打开分区", self.edit_region, "link")
        lay.addLayout(row(self.centroid, None, self.edit))
        lay.addWidget(label("剖切   /   跟随十字线", TEAL))
        self.clip = menu(
            [
                ("完整模型", None),
                ("轴位 · 保留下方", (2, -1)),
                ("轴位 · 保留上方", (2, 1)),
                ("冠状位 · 保留后方", (1, -1)),
                ("冠状位 · 保留前方", (1, 1)),
                ("矢状位 · 保留左侧", (0, -1)),
                ("矢状位 · 保留右侧", (0, 1)),
            ]
        )
        self.clip.currentIndexChanged.connect(self.schedule)
        lay.addWidget(self.clip)
        self.show_points = QCheckBox("显示触点投影")
        self.show_points.toggled.connect(self.toggle_contacts)
        self.contact = menu()
        self.contact.activated.connect(self.visit)
        lay.addLayout(row(self.show_points, self.contact))
        self.source = wrap("")
        lay.addWidget(self.source)
        lay.addWidget(label("区域比较   /   完整掩膜", TEAL))
        self.other = menu()
        self.other.currentIndexChanged.connect(self.compare)
        self.first = label("A", NOTE)
        lay.addLayout(row(self.first, label("与 B", NOTE), self.other))
        self.overlap = wrap("")
        lay.addWidget(self.overlap)
        self.derive = action("区域运算…", self.derive_region)
        lay.addWidget(self.derive)
        lay.addWidget(label("复查视图   /   JSON", TEAL))
        self.save_view = action("保存视图", self.write_view)
        self.restore_view = action("载入视图", self.read_view)
        lay.addLayout(row(self.save_view, self.restore_view))
        lay.addWidget(wrap("视图记录区域和相机。启用触点时包含坐标、配准版本及区域归属。"))
        lay.addStretch()

    def invalidate(self):
        self.seq += 1
        self.timer.stop()
        if self.pending:
            self.pending.cancel()
            self.pending = None
        self.view.bind(None)

    def clear_project(self):
        self.invalidate()
        self.s = self.stack = self.idx = None
        self.items, self.contacts, self.styles = (), (), {}
        self.view.cursor = self.view.marker = None
        self.view.study_points = ()
        self.viewer.setup(None, None)
        self.contact.clear()
        self.show_points.setChecked(False)
        self.clip.setCurrentIndex(0)
        self.reset_view()
        self.info.clear()
        self.position.clear()
        self.source.clear()
        self.choose_button.setEnabled(False)
        self.restore_view.setEnabled(False)
        self.set_items(())

    def example(self):
        if not self.win.region.allow_replace():
            return
        folder = QFileDialog.getExistingDirectory(self, "为合成建模示例选择父目录")
        if not folder:
            return

        def done(s):
            self.win.display(s)
            self.win.tabs.setCurrentWidget(self)

        self.win.submit(
            "创建合成 MRI、CT、电极和四个分区…",
            partial(self.g.depth_example, Path(folder), True),
            done,
        )

    def bind(self, s):
        if self.s is s or not s or not s.volume:
            return
        old = self.s
        if not old or old.volume is not s.volume:
            self.clear_project()
            self.idx = self.win.index or s.volume.geometry.center
            self.viewer.setup(s.volume, None)
        self.s = s
        self.contacts = self.g.model_contacts(s)
        self.contact.clear()
        self.contact.addItem("选触点")
        for name, *_ in self.contacts:
            self.contact.addItem(name)
        self.show_points.setEnabled(bool(self.contacts))
        self.contact.setEnabled(bool(self.contacts))
        self.records = tuple(r for r in s.regions if r.count)
        self.choose_button.setEnabled(bool(self.records))
        self.restore_view.setEnabled(bool(self.records))
        if not old or old.volume is not s.volume or old.regions != s.regions:
            self.set_items(())
            if self.records:
                self.load(tuple(r.number for r in self.records[-4:]))
        else:
            self.paint()

    def choose_items(self):
        numbers = choose(self, self.records, [a.region.number for a in self.items])
        if numbers:
            self.load(numbers)

    def load(self, numbers):
        self.win.submit(
            "校验区域版本与 MRI…", partial(self.g.structures, self.s, numbers), self.set_items
        )

    def set_items(self, items):
        self.invalidate()
        self.items = items
        available = bool(items)
        self.empty.setVisible(not available)
        self.view.setVisible(available)
        self.view_note.setVisible(available)
        for control in (
            self.solo,
            self.alpha,
            self.color,
            self.centroid,
            self.stl,
            self.edit,
            self.clip,
            self.save_view,
        ):
            control.setEnabled(available)
        self.stack = ModelSlices(self.s.volume, items) if self.s else None
        with QSignalBlocker(self.layers):
            self.layers.clear()
            for i, obj in enumerate(items):
                r = obj.region
                default = (
                    (94, 42, 98, 100) if self.s.volume.synthetic and r.author == "DEMO" else ()
                )
                if r.number not in self.styles:
                    self.styles[r.number] = (
                        PALETTE[(r.number - 1) % len(PALETTE)],
                        default[r.number - 1] if r.number <= len(default) else 100,
                    )
                entry = QListWidgetItem(f"  #{r.number:02}   {r.label}")
                entry.setToolTip(f"#{r.number}    {r.label}    /    {r.count:,} 体素")
                entry.setCheckState(Qt.Checked)
                entry.setForeground(QColor(*self.styles[r.number][0]))
                self.layers.addItem(entry)
            self.layers.setCurrentRow(len(items) - 1)
        self.select_item()
        self.refresh()

    def current(self):
        i = self.layers.currentRow()
        return self.items[i] if 0 <= i < len(self.items) else None

    def visible_styles(self):
        return tuple(
            (obj.region.number, *self.styles[obj.region.number])
            for i, obj in enumerate(self.items)
            if self.layers.item(i).checkState() == Qt.Checked
        )

    def select_item(self, *_):
        a = self.current()
        previous = self.other.currentData()
        with QSignalBlocker(self.other):
            self.other.clear()
            for i, b in enumerate(self.items):
                if b is not a:
                    self.other.addItem(f"#{b.region.number}   {b.region.label}", i)
            if previous is not None:
                select(self.other, previous)
            elif (
                a and a.region.number == 4 and a.region.author == "DEMO" and self.s.volume.synthetic
            ):
                for i, b in enumerate(self.items):
                    if b.region.number == 2:
                        select(self.other, i)
        self.compare()
        if not a:
            self.size_label.clear()
            self.first.setText("A")
            self.color.setStyleSheet("")
            return
        r = a.region
        self.first.setText(f"A  #{r.number}")
        color, alpha = self.styles[r.number]
        self.color.setStyleSheet(
            f"background:{QColor(*color).name()};color:#0b121c"
            if QColor(*color).lightness() > 125
            else f"background:{QColor(*color).name()};color:white"
        )
        with QSignalBlocker(self.alpha):
            self.alpha.setValue(alpha)
            self.alpha_label.setText(f"{alpha}%")
        vol = self.g.volume_mm3(self.s.volume.geometry, r.count) / 1000
        self.size_label.setText(
            f"{r.count:,} 体素    /    {vol:.3f} mL\n质心   "
            + ",  ".join(f"{x:+.1f}" for x in a.centroid)
            + " mm"
        )

    def recolor(self):
        a = self.current()
        if a:
            n = a.region.number
            color, alpha = self.styles[n]
            new = QColorDialog.getColor(
                QColor(*color), self, "区域颜色", QColorDialog.DontUseNativeDialog
            )
            if new.isValid():
                self.styles[n] = (new.getRgb()[:3], alpha)
                self.layers.currentItem().setForeground(new)
                self.select_item()

    def change_alpha(self, value):
        a = self.current()
        if a:
            n = a.region.number
            self.styles[n] = (self.styles[n][0], value)
            self.alpha_label.setText(f"{value}%")
            self.refresh()

    def visibility(self, single):
        with QSignalBlocker(self.layers):
            for i in range(len(self.items)):
                self.layers.item(i).setCheckState(
                    Qt.Checked if not single or self.layers.currentRow() == i else Qt.Unchecked
                )
        self.refresh()

    def compare(self, *_):
        a = self.current()
        i = self.other.currentData()
        self.derive.setEnabled(a is not None and i is not None)
        if a is None or i is None:
            self.overlap.setText("再载入一个区域即可比较。")
            return
        self.stats = self.g.compare_structures(a, self.items[i])
        common, union, _, dice = self.stats
        ml = self.g.volume_mm3(self.s.volume.geometry, common) / 1000
        self.overlap.setText(
            f"相交   {ml:.3f} mL    /    Dice   {dice:.3f}\nA 中重合   {common/a.region.count:.1%}    ·    并集 {union:,} 体素"
        )

    def derive_region(self):
        a, b = self.current().region, self.items[self.other.currentData()].region
        result = derivation(self, a, b, self.stats)
        if not result:
            return
        op, name, user, note = result

        def done(value):
            self.win.session, r = value
            self.s = self.win.session
            self.records = tuple(o for o in self.s.regions if o.count)
            selected = [o.region.number for o in self.items]
            if len(selected) == 6:
                selected.remove(next(n for n in selected if n not in (a.number, b.number)))
            self.load((*selected, r.number))

        self.win.submit(
            "保存派生区域…",
            partial(
                self.g.derive_region, self.s, a.number, b.number, op, name, self.idx, user, note
            ),
            done,
        )

    def edit_region(self):
        r = self.current().region
        page = self.win.region
        self.win.tabs.setCurrentWidget(page)
        page.open_version(page.saved.findData(r.number))

    def scene(self):
        layers = []
        for i, obj in enumerate(self.items):
            n = obj.region.number
            color, alpha = self.styles[n]
            layers.append([n, list(color), alpha, self.layers.item(i).checkState() == Qt.Checked])
        plane = self.clip.currentData()
        other = self.other.currentData()
        return dict(
            layers=layers,
            cursor=list(self.idx),
            camera=[self.yaw % 360, self.pitch, self.view.zoom],
            section=(plane[0] + 1) * plane[1] if plane else 0,
            active=self.current().region.number,
            compare=self.items[other].region.number if other is not None else 0,
            showContacts=self.show_points.isChecked(),
            contact=self.contact.currentIndex(),
        )

    def write_view(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "保存视图及启用的触点归属", "View.json", "模型视图 (*.json)"
        )
        if path:
            self.win.submit(
                "校验并保存复查视图…",
                partial(self.g.save_model_view, self.s, self.scene(), Path(path)),
                lambda _: self.win.statusBar().showMessage(
                    "视图已保存。请在包含对应区域版本的原项目中载入。", 7500
                ),
            )

    def read_view(self):
        path, _ = QFileDialog.getOpenFileName(self, "载入复查视图", "", "模型视图 (*.json)")
        if path:
            self.win.submit(
                "核对 MRI、区域与配准…",
                partial(self.g.load_model_view, self.s, Path(path)),
                self.apply_view,
            )

    def apply_view(self, result):
        items, scene = result
        for n, color, alpha, _ in scene["layers"]:
            self.styles[n] = (tuple(color), alpha)
        self.set_items(items)
        self.idx = tuple(scene["cursor"])
        self.yaw, self.pitch, self.view.zoom = scene["camera"]
        self.camera.setPlaceholderText("复查视角")
        self.camera.setCurrentIndex(-1)
        section = scene["section"]
        target = (abs(section) - 1, 1 if section > 0 else -1) if section else None
        self.clip.setCurrentIndex(
            next(i for i in range(self.clip.count()) if self.clip.itemData(i) == target)
        )
        numbers = [obj.region.number for obj in items]
        with QSignalBlocker(self.layers):
            for i, (_, _, _, shown) in enumerate(scene["layers"]):
                self.layers.item(i).setCheckState(Qt.Checked if shown else Qt.Unchecked)
            self.layers.setCurrentRow(numbers.index(scene["active"]))
        self.select_item()
        if scene["compare"]:
            select(self.other, numbers.index(scene["compare"]))
        self.contact.setCurrentIndex(scene["contact"])
        self.show_points.setChecked(scene["showContacts"])
        self.refresh()
        self.win.statusBar().showMessage("已核对输入并还原复查视图。", 7000)

    def export(self, single):
        if single:
            n = self.current().region.number
            styles = ((n, *self.styles[n]),)
            name, kind = f"Region_{n:03}.stl", "STL (*.stl)"
        else:
            styles = self.visible_styles()
            name, kind = "Models.zip", "OBJ + MTL + JSON (*.zip)"
        path, _ = QFileDialog.getSaveFileName(
            self, "导出完整区域，RAS+ 毫米，不含剖切与触点", name, kind
        )
        if path:
            self.win.submit(
                "重新校验掩膜并生成完整网格…",
                partial(self.g.export_models, self.s, styles, Path(path)),
                lambda n: self.win.statusBar().showMessage(
                    f"已导出 {len(styles)} 层，共 {n:,} 个三角面。坐标为主 MRI RAS+ mm。", 9500
                ),
            )

    def visit(self, i):
        if i:
            self.show_points.setChecked(True)
            self.move(self.contacts[i - 1][2], i)
        else:
            self.paint()

    def toggle_contacts(self, show):
        if not show:
            self.contact.setCurrentIndex(0)
        self.paint()

    def locate(self):
        idx = self.s.volume.geometry.index(self.current().centroid)
        if idx is not None:
            self.move(idx)

    def pick(self, world):
        if self.s and not self.pending and not self.timer.isActive():
            idx = self.s.volume.geometry.index(world)
            if idx is not None:
                self.move(idx)

    def move(self, idx, chosen=0):
        if not self.s:
            return
        self.idx = idx
        self.contact.setCurrentIndex(chosen)
        self.paint()
        if self.clip.currentData():
            self.schedule()

    def to_main(self):
        if self.idx:
            self.win.tabs.setCurrentIndex(0)
            self.win.move_to(self.idx)

    def refresh(self, *_):
        self.bundle.setEnabled(bool(self.visible_styles()))
        self.paint()
        self.schedule()

    def paint(self, *_):
        if self.stack is None:
            return
        self.stack.styles = self.visible_styles()
        selected = self.contact.currentIndex()
        v = self.s.volume
        pos = v.geometry.world(self.idx)
        self.stack.points = (
            tuple(
                (("•" if i == selected else "") + name, world)
                for i, (name, world, *_) in enumerate(self.contacts, 1)
            )
            if self.show_points.isChecked()
            else ()
        )
        self.view.study_points = self.stack.points
        self.view.cursor = pos
        self.view.update()
        if selected > 0:
            name, _, _, shaft, reg = self.contacts[selected - 1]
            self.source.setText(
                f"{name}    电极 #{shaft}    /    配准 #{reg}\n按最近 MRI 体素查询归属。"
            )
        else:
            self.source.setText(
                f"{len(self.contacts)} 个可用触点    ·    仅采用当前配准"
                if self.contacts
                else "暂无已配准且在视野内的有效触点。"
            )
        lo, hi = v.limits
        self.viewer.paint(
            "三切面",
            Display(self.idx, fixed_levels=(hi - lo, (hi + lo) / 2)),
            None,
            (),
            custom=self.stack,
        )
        for panel in self.viewer.items:
            panel.caption.setText(panel.plane.title)
        membership = "   ".join(f"#{a.region.number}" for a in self.items if a.mask[self.idx])
        self.position.setText(
            "RAS+ mm    "
            + "   ".join(f"{x:+.1f}" for x in pos)
            + f"     /     主 MRI    {v.pixels[self.idx]:.1f}     /     所属区域（含隐藏）    "
            + (membership or "无")
        )
        self.position.setToolTip(self.position.text())

    def reset_view(self):
        self.camera.setCurrentIndex(0)
        self.view.zoom = 1.14
        self.orient(0)

    def orient(self, i):
        self.yaw, self.pitch = self.camera.itemData(i)
        self.schedule()

    def rotate(self, dx, dy):
        self.yaw += dx
        self.pitch = min(90, max(-90, self.pitch + dy))
        self.camera.setCurrentIndex(-1)
        self.camera.setPlaceholderText("自由视角")
        self.schedule()

    def schedule(self, *_):
        self.seq += 1
        if self.items:
            self.info.setText("正在更新模型…")
            self.timer.start(72)
        else:
            self.info.setText("未载入区域")

    def draw(self):
        seq = self.seq
        if self.pending:
            self.pending.cancel()
        g = self.s.volume.geometry
        plane = self.clip.currentData()
        clip = (*plane, g.world(self.idx)[plane[0]]) if plane else None
        self.pending = self.win.pool.submit(
            render_models, g, self.items, self.visible_styles(), self.yaw, self.pitch, clip
        )
        self.pending.add_done_callback(lambda f: self.ready.emit(seq, f))

    def finish(self, seq, future):
        if seq != self.seq:
            return
        self.pending = None
        try:
            self.view.bind(future.result())
            self.info.setText(
                f"{len(self.visible_styles())} / {len(self.items)} 层    ·    方位 {self.yaw%360:.0f}°    俯仰 {self.pitch:.0f}°"
            )
        except Exception:
            self.view.bind(None)
            self.info.setText("预览失败，请减少图层后重试。")
