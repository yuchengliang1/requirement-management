"""A. Review CT proposals, edit a complete contact sequence and explicitly map channels."""

from functools import partial
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QVBoxLayout,
    QLineEdit,
    QComboBox,
    QTableWidget,
    QTableWidgetItem,
    QDoubleSpinBox,
    QHeaderView,
    QAbstractItemView,
    QFileDialog,
    QSpinBox,
    QFormLayout,
    QMessageBox,
)
from platform_core.electrodes import Contact
from platform_core.models import Problem
from .ui import label, row, button
from .decisions import actions

TEAL = "color:#66dfcf;font-weight:bold"
NOTE = "color:#a1b7ce;font-size:12px"


def number(lo, hi, value, decimals=2):
    x = QDoubleSpinBox()
    x.setRange(lo, hi)
    x.setDecimals(decimals)
    x.setValue(value)
    x.setKeyboardTracking(False)
    return x


def reviewer(d, layout):
    user, why = QLineEdit(), QLineEdit()
    user.setPlaceholderText("操作者代号")
    user.setMaxLength(40)
    user.setMaximumWidth(160)
    why.setPlaceholderText("操作理由或研究意见（请勿填写身份信息）")
    why.setMaxLength(500)
    layout.addLayout(row(user, why))
    return user, why


def reason(parent, title, body, decision=False):
    d = QDialog(parent)
    d.setMinimumWidth(520)
    l = QVBoxLayout(d)
    text = label(body)
    text.setWordWrap(True)
    l.addWidget(text)
    box = QComboBox()
    if decision:
        box.addItems(["待定", "保留", "退回"])
        l.addWidget(box)
    u, n = reviewer(d, l)
    ok = button(title, style="primary")
    ok.setEnabled(False)
    for field in (u, n):
        field.textChanged.connect(
            lambda: ok.setEnabled(bool(u.text().strip() and n.text().strip()))
        )
    if actions(d, l, title, ok):
        values = (u.text().strip(), n.text().strip())
        return values + (box.currentText(),) if decision else values


def proposed(parent, manual, synthetic):
    d = QDialog(parent)
    l = QVBoxLayout(d)
    f = QFormLayout()
    n = QSpinBox()
    n.setRange(2, 64)
    n.setValue(7 if synthetic else 8)
    gap = number(0.1, 100, 8 if synthetic else 5)
    threshold = number(-100000, 1000000, 2500 if synthetic else 2300)
    f.addRow("触点数量", n)
    f.addRow("标称中心间距  /  mm", gap)
    f.addRow("CT 高亮阈值  /  原图单位", threshold)
    l.addWidget(label("按选取的首末点拟合" if manual else "在 CT 高亮区域中寻找近似等距直线", TEAL))
    l.addLayout(f)
    l.addWidget(label("结果仅供逐点复核。混入伪影或间距异常时请手工更正。", NOTE))
    if actions(d, l, "电极候选", button("提取候选", style="primary")):
        return n.value(), gap.value(), threshold.value()


class ShaftDialog(QDialog):
    def __init__(self, page, rows, pitch, old=None):
        super().__init__(page.win)
        self.page = page
        self.s = page.win.session
        self.old = old
        self.setWindowTitle("核对电极与触点")
        self.resize(862, 600)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        self.code = QLineEdit(old.code if old else "")
        self.code.setPlaceholderText("如 A")
        self.code.setReadOnly(bool(old))
        self.code.setMaxLength(8)
        self.code.setFixedWidth(84)
        self.model = QLineEdit(old.model if old else "")
        self.model.setMaxLength(50)
        self.model.setPlaceholderText("型号或研究模板代号")
        self.pitch = number(0.1, 100, pitch)
        layout.addLayout(
            row(
                label("电极代号"),
                self.code,
                label("型号"),
                self.model,
                label("中心间距  mm"),
                self.pitch,
            )
        )
        self.grid = QTableWidget(0, 7)
        self.grid.setHorizontalHeaderLabels(
            ["触点", "R  mm", "A  mm", "S  mm", "来源", "EDF 通道", "排除"]
        )
        self.grid.verticalHeader().hide()
        self.grid.verticalHeader().setDefaultSectionSize(40)
        self.grid.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.grid.setSelectionMode(QAbstractItemView.SingleSelection)
        self.grid.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.grid.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        for col, width in [(0, 76), (4, 94), (6, 60)]:
            self.grid.horizontalHeader().setSectionResizeMode(col, QHeaderView.Fixed)
            self.grid.setColumnWidth(col, width)
        self.grid.setStyleSheet(
            "QHeaderView::section{background:#223549;padding:6px;border:0;color:#c5d5e8} QTableWidget{gridline-color:#1f3044;background:#0d1724}"
        )
        layout.addWidget(self.grid, 1)
        self.summary = label("", TEAL)
        layout.addWidget(self.summary)
        tools = row()
        for title, fn in [
            ("取十字线", self.move_selected),
            ("插入点", self.insert),
            ("移除点", self.remove),
            ("反向编号", self.reverse),
            ("同名匹配", self.by_name),
            ("导入映射", self.read_csv),
        ]:
            b = button(title)
            b.clicked.connect(fn)
            tools.addWidget(b)
        layout.addLayout(tools)
        layout.addWidget(
            label(
                "坐标使用 CT 原图 RAS+ 毫米。插值或多点行需人工校正。排除后不参与信号计算。", NOTE
            )
        )
        self.user, self.note = reviewer(self, layout)
        self.confirm = QCheckBox("已核对侧别、顺序、坐标及颅内通道来源，确认保存这一版")
        self.save = button("保存新修订", style="primary")
        cancel = button("取消")
        cancel.clicked.connect(self.reject)
        self.save.clicked.connect(self.accept)
        self.save.setEnabled(False)
        layout.addLayout(row(self.confirm, None, cancel, self.save))
        self.confirm.toggled.connect(self.validate)
        for field in (self.user, self.note):
            field.textChanged.connect(self.validate)
        self.code.textChanged.connect(self.renumber)
        self.model.textChanged.connect(self.changed)
        self.pitch.valueChanged.connect(self.changed)
        self.set_rows(rows)
        self.grid.selectRow(0)

    def set_rows(self, rows):
        self.grid.setRowCount(0)
        for i, (p, tag) in enumerate(rows):
            self.grid.insertRow(i)
            self.grid.setItem(i, 0, QTableWidgetItem(""))
            for j, v in enumerate(p.xyz):
                field = number(-100000, 100000, v, 4)
                self.grid.setCellWidget(i, j + 1, field)
                field.valueChanged.connect(self.changed)
            self.grid.setItem(i, 4, QTableWidgetItem(tag))
            c = QComboBox()
            c.addItem("未关联", "")
            if self.s.recording:
                for ch in self.s.recording.channels:
                    c.addItem(ch, ch)
            c.setCurrentIndex(max(0, c.findData(p.channel)))
            c.currentIndexChanged.connect(self.changed)
            self.grid.setCellWidget(i, 5, c)
            x = QCheckBox()
            x.setChecked(p.excluded)
            x.setStyleSheet("padding-left:17px")
            x.toggled.connect(self.changed)
            self.grid.setCellWidget(i, 6, x)
        self.renumber()

    def rows(self):
        w = self.grid.cellWidget
        return [
            (
                Contact(
                    tuple(w(i, j).value() for j in (1, 2, 3)),
                    w(i, 5).currentData(),
                    w(i, 6).isChecked(),
                ),
                self.grid.item(i, 4).text(),
            )
            for i in range(self.grid.rowCount())
        ]

    def renumber(self, *_):
        for i in range(self.grid.rowCount()):
            self.grid.item(i, 0).setText(f"{self.code.text().upper()}{i+1:02d}")
        self.changed()

    def changed(self, *_):
        self.confirm.setChecked(False)
        contacts = [p for p, _ in self.rows()]
        self.summary.setText(f"{len(contacts)} 个触点")
        if len(contacts) >= 2:
            gaps, dev, ordered, diff = self.page.g.shaft_metrics(contacts, self.pitch.value())
            suffix = "" if ordered else "    请检查回折或重复"
            self.summary.setText(
                f"{len(contacts)} 个触点    /    轴向最大偏离 {dev:.2f} mm    /    间距 {min(gaps):.2f} – {max(gaps):.2f} mm    /    最大间距偏差 {diff:.2f} mm"
                + suffix
            )
        self.validate()

    def validate(self, *_):
        self.save.setEnabled(
            bool(
                self.code.text().strip()
                and self.model.text().strip()
                and self.confirm.isChecked()
                and self.user.text().strip()
                and self.note.text().strip()
                and self.grid.rowCount() >= 2
            )
        )

    def insert(self):
        data = self.rows()
        i = self.grid.currentRow() + 1
        if len(data) >= 64:
            return
        data.insert(i, (Contact(self.page.native_world()), "手工"))
        self.set_rows(data)
        self.grid.selectRow(i)

    def remove(self):
        i = self.grid.currentRow()
        if i >= 0:
            self.grid.removeRow(i)
            self.renumber()

    def move_selected(self):
        i = self.grid.currentRow()
        if i < 0:
            return
        for j, x in enumerate(self.page.native_world()):
            self.grid.cellWidget(i, j + 1).setValue(x)
        self.grid.item(i, 4).setText("校正")

    def reverse(self):
        self.set_rows(self.rows()[::-1])
        self.grid.selectRow(0)

    def by_name(self):
        for i in range(self.grid.rowCount()):
            c = self.grid.cellWidget(i, 5)
            c.setCurrentIndex(max(0, c.findData(self.grid.item(i, 0).text())))

    def read_csv(self):
        name, _ = QFileDialog.getOpenFileName(
            self, "导入两列映射  contact,channel", "", "CSV (*.csv)"
        )
        if not name:
            return
        try:
            data = self.page.win.pool.submit(
                self.page.g.import_map,
                self.s,
                Path(name),
                self.code.text().strip().upper(),
                self.grid.rowCount(),
            ).result()
        except Exception as exc:
            self.page.win.report(exc)
            return
        for i, ch in enumerate(data):
            c = self.grid.cellWidget(i, 5)
            c.setCurrentIndex(c.findData(ch))

    def params(self):
        def preserve(i, p):
            if self.old and i < len(self.old.contacts):
                old = self.old.contacts[i]
                if all(abs(x - y) <= 0.00005 for x, y in zip(old.xyz, p.xyz)):
                    return Contact(old.xyz, p.channel, p.excluded)
            return p

        return (
            self.code.text(),
            self.page.layer.key,
            self.model.text(),
            self.pitch.value(),
            [preserve(i, p) for i, (p, _) in enumerate(self.rows())],
            self.user.text().strip(),
            self.note.text().strip(),
            self.old.number if self.old else 0,
        )
