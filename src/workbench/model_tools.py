"""A. Revision selection and explicit, audited region derivation."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QVBoxLayout, QLineEdit, QListWidget, QListWidgetItem
from .decisions import actions
from .ui import label, button
from .shaft_dialog import reviewer, NOTE
from .depth import menu


def choose(parent, records, loaded):
    d = QDialog(parent)
    layout = QVBoxLayout(d)
    layout.addWidget(label("勾选 1 至 6 个版本。仅列出有体素的已保存区域。"))
    view = QListWidget()
    view.setMinimumSize(450, 270)
    for r in reversed(records):
        item = QListWidgetItem(
            f"#{r.number:02}    {r.label}    ·    {r.count:,} 体素    ·    {r.when[:10]}"
        )
        item.setData(Qt.UserRole, r.number)
        item.setToolTip(f"#{r.number}   {r.label}")
        item.setCheckState(Qt.Checked if r.number in loaded else Qt.Unchecked)
        view.addItem(item)
    layout.addWidget(view)

    def selection():
        return tuple(
            view.item(i).data(Qt.UserRole)
            for i in reversed(range(view.count()))
            if view.item(i).checkState() == Qt.Checked
        )

    ok = button("载入模型", style="primary")

    def update():
        ok.setEnabled(1 <= len(selection()) <= 6)

    view.itemChanged.connect(update)
    update()
    if actions(d, layout, "选择区域版本", ok):
        return selection()


def derivation(parent, a, b, stats):
    d = QDialog(parent)
    d.setMinimumWidth(480)
    layout = QVBoxLayout(d)
    layout.addWidget(label(f"A    #{a.number}   {a.label}\nB    #{b.number}   {b.label}"))
    layout.addWidget(label("使用完整掩膜，保留两个来源版本。显示剖切和透明度不参与运算。", NOTE))
    method = menu(
        [("交集    A ∩ B", "common"), ("并集    A ∪ B", "union"), ("差集    A − B", "subtract")]
    )
    layout.addWidget(method)
    summary = label("")
    layout.addWidget(summary)
    name = QLineEdit()
    name.setPlaceholderText("新区域代号")
    name.setMaxLength(40)
    layout.addWidget(name)
    user, note = reviewer(d, layout)
    note.setMaxLength(450)
    ok = button("保存为新区域", style="primary")

    def update():
        count = stats[method.currentIndex()]
        summary.setText(f"结果    {count:,} 体素" if count else "结果为空，请更换运算或区域。")
        ok.setEnabled(bool(count and all(f.text().strip() for f in (name, user, note))))

    for field in (user, name, note):
        field.textChanged.connect(update)
    method.currentIndexChanged.connect(update)
    update()
    if actions(d, layout, "区域运算", ok):
        return method.currentData(), name.text().strip(), user.text().strip(), note.text().strip()
