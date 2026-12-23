"""Presentation helpers and dialogs for de-identified research projects."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)


PATHS = {
    "brand": "M2 8 12 3 22 8 12 13Z M2 12l10 5 10-5 M2 16l10 5 10-5",
    "new": "M4 3h10l5 5v13H4Z M14 3v6h5 M8 14h7 M11.5 10.5v7",
    "folder": "M3 18V5h7l3 3h8v3 M3 19h16l3-8H6Z",
    "import": "M12 3v12 M7 10l5 5 5-5 M4 15v5h16v-5",
    "save": "M4 3h13l3 3v15H4Z M8 3v6h8V3 M8 21v-7h8v7",
    "reset": "M3 5v6h6 M3 11a9 9 0 1 1 2 7",
    "cross": "M12 2v6 M12 16v6 M2 12h6 M16 12h6 M4 12a8 8 0 1 0 16 0 8 8 0 1 0-16 0",
    "panel": "M3 4h18v16H3Z M9 4v16",
    "back": "M14 6l-6 6 6 6",
    "full": "M4 10V4h6 M14 4h6v6 M20 14v6h-6 M10 20H4v-6",
    "dot": "M5 12a7 7 0 1 0 14 0 7 7 0 1 0-14 0 M10 12h4 M12 10v4",
}


def icon(name, color="#c0d1e1"):
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        f'<path fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" '
        f'stroke-linejoin="round" d="{PATHS[name]}"/></svg>'
    )
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    return QIcon(pixmap)


STYLE = """
QWidget {background:#101720; color:#e2ebf4; font-family:'Microsoft YaHei UI'; font-size:13px;}
QMainWindow {background:#090f17}
QLabel {background:transparent}
QToolBar {background:#141e2a; border-bottom:1px solid #2b3847; spacing:5px; padding:9px 12px}
QToolBar::separator {background:#344355; width:1px; margin:5px 8px}
QToolButton, QPushButton {background:transparent; border:1px solid transparent; border-radius:5px; padding:6px 9px; color:#d7e3f1}
QToolButton:hover,QPushButton:hover {background:#263648}
QToolButton:checked {color:#6ce6d5;background:#193b40}
QToolButton:disabled,QPushButton:disabled {color:#63778c}
QPushButton {background:#213044; border:1px solid #344358; padding:7px 13px}
QPushButton#primary {background:#50dbc8; border:1px solid #50dbc8; color:#072720; font-weight:600}
QPushButton#primary:hover {background:#85eddd}
QPushButton#primary:disabled {background:#294047; border-color:#294047; color:#809ba1}
QPushButton#link {color:#60d7c7; background:transparent; border:none; padding:2px; font-size:12px}
QPushButton#link:hover {background:#1a393e}
QLineEdit,QSpinBox,QDoubleSpinBox{background:#0b121c; border:1px solid #324052; padding:5px; border-radius:4px; selection-background-color:#1e8079}
QSpinBox,QDoubleSpinBox{font:13px Consolas}
QLineEdit:focus,QSpinBox:focus,QDoubleSpinBox:focus {border-color:#54d4c3}
QCheckBox {spacing:7px; font-size:12px; color:#b3c5d6}
QCheckBox::indicator {width:13px;height:13px;border:1px solid #4c6079;border-radius:3px;background:#101720}
QCheckBox::indicator:checked {background:#53d8c4;border:3px solid #24554f;width:9px;height:9px}
QSlider::groove:horizontal {height:3px; background:#334253; border-radius:1px}
QSlider::sub-page:horizontal {background:#50cdbb; border-radius:1px}
QSlider::handle:horizontal {width:10px;margin:-4px 0; border-radius:5px; background:#dbe8ef}
QSplitter::handle,QMainWindow::separator {background:#0a1019;width:6px;height:6px}
QSplitter::handle:hover,QMainWindow::separator:hover {background:#36766f}
QTabWidget::pane {border:0; background:#0a1019; padding-top:6px}
QTabBar::tab {padding:8px 16px; background:#101720; color:#96a9c0; border-bottom:2px solid transparent}
QTabBar::tab:selected {border-bottom:2px solid #54d4c3;color:#f0f8fc;background:#182432}
QTabBar::tab:hover {background:#1e2c3c}
QStatusBar {background:#131e2b;color:#a7bacd;font-size:12px;padding:2px}
QStatusBar::item {border:0}
QToolTip {background:#1e3045;border:1px solid #354b62;padding:5px;color:#eef7ff}
QScrollArea{border:none}
QTextBrowser{border:none; padding:20px; color:#d8e4f0}
QMenu {background:#172434; border:1px solid #314158; padding:5px}
QMenu::item {padding:6px 22px}
QMenu::item:selected {background:#234d51}
QComboBox,QPlainTextEdit {background:#162333; border:1px solid #304156; border-radius:4px;padding:5px;color:#d1dfeb}
QComboBox QAbstractItemView {selection-background-color:#204641}
"""


def label(text, style=""):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if style:
        widget.setStyleSheet(style)
    return widget


def row(*items):
    layout = QHBoxLayout()
    layout.setSpacing(7)
    for item in items:
        if item is None:
            layout.addStretch()
        else:
            layout.addWidget(item)
    return layout


def button(text, key=None, style=None):
    b = QPushButton(text)
    if key:
        b.setIcon(icon(key, "#10262a" if style == "primary" else "#bbccdc"))
    if style:
        b.setObjectName(style)
    return b


def project_dialog(parent, ticket=None):
    dialog = QDialog(parent)
    dialog.setWindowTitle("导入预检" if ticket else "新建研究项目")
    dialog.setMinimumWidth(425)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(24, 22, 24, 22)
    layout.setSpacing(16)
    layout.addWidget(
        label("核对数据与检查归属" if ticket else "建立独立项目", "font-size:19px;font-weight:600")
    )
    if ticket and hasattr(ticket, "recording"):
        r = ticket.recording
        layout.addWidget(
            label(f"{len(r.channels)} 通道   ·   {r.rate:g} Hz   ·   {r.count/r.rate:g} s   ·   µV")
        )
        layout.addWidget(label("文件摘要  " + r.digest[:16]))
        notice = "请核对脱敏 EDF 的归属。项目会保留原始文件副本，包括文件头。"
    elif ticket:
        g = ticket.volume.geometry
        layout.addWidget(
            label(
                "  ×  ".join(map(str, g.shape))
                + "   ·   "
                + " × ".join(f"{x:.2f}" for x in g.spacing)
                + " mm",
                "color:#65ddcd; font:14px Consolas",
            )
        )
        detail = (
            "内置合成体模" if ticket.volume.synthetic else "文件摘要  " + ticket.volume.digest[:16]
        )
        layout.addWidget(
            label(f"{detail}\n项目  {ticket.project.code}    检查  {ticket.project.exam}")
        )
        notice = "NIfTI 不能自动证明检查归属。请根据来源填写代号，核对无误后再导入。"
    else:
        notice = "请使用研究代号，不要填写姓名。下一步选择父目录，软件将在其中新建项目文件夹。"
    tip = label(notice, "color:#a8bcd0")
    tip.setWordWrap(True)
    layout.addWidget(tip)
    form = QFormLayout()
    form.setSpacing(12)
    fields = []
    prompts = [("受试者代号", "SUB-001"), ("检查代号", "MR-001")]
    if not ticket:
        prompts.insert(0, ("项目代号", "STUDY-001"))
    for title, hint in prompts:
        edit = QLineEdit()
        edit.setMaxLength(40)
        edit.setPlaceholderText(hint)
        form.addRow(title, edit)
        fields.append(edit)
    if ticket and ticket.path is None:
        fields[0].setText(ticket.project.subject)
        fields[1].setText(ticket.project.exam)
    layout.addLayout(form)
    cancel, ok = button("取消"), button("确认导入" if ticket else "选择父目录…", style="primary")
    ok.setDefault(True)
    ok.clicked.connect(dialog.accept)
    cancel.clicked.connect(dialog.reject)
    layout.addLayout(row(None, cancel, ok))

    def update():
        ok.setEnabled(all(field.text().strip() for field in fields))

    for field in fields:
        field.textChanged.connect(update)
    update()
    if dialog.exec() == QDialog.DialogCode.Accepted:
        return [field.text().strip() for field in fields]
