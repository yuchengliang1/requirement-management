"""A2. Explicitly bind every additional series and every registration decision."""

from functools import partial
from pathlib import Path
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QInputDialog,
    QCheckBox,
    QLineEdit,
    QVBoxLayout,
    QMenu,
    QPlainTextEdit,
)
from PySide6.QtGui import QCursor
from .ui import label, button, row
from .decisions import actions


def add_image(win):
    menu = QMenu(win)
    primary = menu.addAction("参考 MRI   ·   三维 NIfTI") if not win.session.volume else None
    extra = menu.addAction("添加序列   ·   CT / MR / CTA / PET / SPECT   ·   NIfTI")
    directory = menu.addAction("选择 DICOM 切片目录…")
    selected = menu.exec(QCursor.pos())
    if not selected:
        return
    if selected is primary:
        win.import_dialog()
        return

    def inspect(source, kind):
        win.submit(
            "正在核对序列方向、灰度与覆盖…",
            partial(win.projects.inspect_series, win.session, source, kind),
            partial(confirm_image, win),
        )

    if selected is extra:
        name, _ = QFileDialog.getOpenFileName(
            win, "选择已脱敏的三维序列", "", "NIfTI (*.nii *.nii.gz)"
        )
        if name:
            kind, ok = QInputDialog.getItem(
                win, "模态", "请核对实际来源", ["CT", "MRI", "CTA", "PET", "SPECT"], 0, False
            )
            if ok:
                inspect(Path(name), kind)
    elif selected is directory:

        def choose(items):
            names = [f"{n+1}  /  {s.title}" for n, s in enumerate(items)]
            name, ok = QInputDialog.getItem(
                win, "序列预检", "选择一组脱敏的常规单帧序列", names, 0, False
            )
            if ok:
                item = items[names.index(name)]
                inspect(item, item.modality)

        folder = QFileDialog.getExistingDirectory(win, "选择脱敏 DICOM 序列所在目录")
        if folder:
            win.submit(
                "正在按检查和序列分组…", partial(win.projects.scan_series, Path(folder)), choose
            )


def confirm_image(win, ticket):
    d = QDialog(win)
    layout = QVBoxLayout(d)
    g = ticket.volume.geometry
    layout.addWidget(
        label(
            f"{ticket.modality}    {' × '.join(map(str,g.shape))}     {' × '.join(f'{x:.3g}' for x in g.spacing)} mm"
        )
    )
    layout.addWidget(
        label(
            "首份 MRI 将用于联合复核。请核对检查来源与受试者代号。"
            if not win.session.volume and ticket.modality == "MRI"
            else "此序列将保留其原始空间。添加后需另行核对配准。"
        )
    )
    layout.addWidget(label("仅允许脱敏数据。请勿输入姓名等身份信息。"))
    form = QFormLayout()
    subject, exam, name = QLineEdit(), QLineEdit(), QLineEdit()
    stage = QComboBox()
    stage.addItems(["未知", "植入前", "植入后", "随访"])
    name.setText(f"{ticket.modality}-{len(win.session.fusion.series)+1:02}")
    for title, widget in (
        ("核对受试者", subject),
        ("本次检查代号", exam),
        ("序列代号", name),
        ("采集阶段", stage),
    ):
        form.addRow(title, widget)
    layout.addLayout(form)
    ok = button("确认添加", style="primary")
    if actions(d, layout, "添加影像", ok):

        def done(s):
            win.display(s)
            win.tabs.setCurrentWidget(win.fusion)

        job = partial(
            win.projects.confirm_series,
            ticket,
            subject.text().strip(),
            exam.text().strip(),
            name.text().strip(),
            stage.currentText(),
        )
        win.submit("正在保存影像副本…", job, done)
    else:
        win.submit("已取消", win.projects.cancel, lambda _: None)


DECISION = {
    "DRAFT": "保存草稿",
    "ACCEPT": "确认采用",
    "REJECT": "退回候选",
    "REVOKE": "撤销生效版",
    "FREEZE": "冻结快照",
}


def decision(parent, action, summary):
    dlg = QDialog(parent)
    layout = QVBoxLayout(dlg)
    text = label(summary)
    text.setWordWrap(True)
    layout.addWidget(text)
    checks = []
    if action == "ACCEPT":
        for title in (
            "已逐层核对三个切面的方向与侧别",
            "已核对重叠区及视野边界",
            "关键区域可评价，已检查局部不一致和伪影",
        ):
            b = QCheckBox(title)
            checks.append(b)
            layout.addWidget(b)
    author = QLineEdit()
    author.setMaxLength(40)
    author.setPlaceholderText("操作者代号")
    note = QPlainTextEdit()
    note.setFixedHeight(85)
    note.setPlaceholderText("填写本次研究用途、适用范围与限制，或操作理由")
    layout.addWidget(author)
    layout.addWidget(note)
    ok = button(DECISION[action], style="primary")

    def validate():
        ok.setEnabled(
            bool(
                author.text().strip()
                and 0 < len(note.toPlainText().strip()) <= 500
                and all(c.isChecked() for c in checks)
            )
        )

    for b in checks:
        b.clicked.connect(validate)
    author.textChanged.connect(validate)
    note.textChanged.connect(validate)
    validate()
    if actions(dlg, layout, DECISION[action], ok):
        return (
            author.text().strip(),
            note.toPlainText().strip(),
            tuple(c.isChecked() for c in checks),
        )


def point_dialog(parent, layer, recording, xyz):
    d = QDialog(parent)
    layout = QVBoxLayout(d)
    layout.addWidget(label(f"原图  {layer.name}    /    {layer.exam}"))
    layout.addWidget(label("RAS mm    " + ", ".join(f"{z:.3f}" for z in xyz)))
    name = QLineEdit()
    name.setPlaceholderText("标记代号")
    name.setMaxLength(32)
    channel = QComboBox()
    channel.addItem("不关联信号通道", "")
    if recording:
        for c in recording.channels:
            channel.addItem("人工关联  ·  " + c, c)
    layout.addWidget(name)
    layout.addWidget(channel)
    if actions(d, layout, "保存原图研究标记", button("确认标记", style="primary")):
        return name.text().strip(), channel.currentData()


def correct_point(page, old, pos):
    from .shaft_dialog import reviewer

    d = QDialog(page)
    d.setMinimumWidth(520)
    layout = QVBoxLayout(d)
    s = page.win.session
    if old:
        name = QLineEdit(old.name)
        name.setMaxLength(32)
        channels = QComboBox()
        channels.addItem("不关联信号通道", "")
        if s.recording:
            for ch in s.recording.channels:
                channels.addItem(ch, ch)
        channels.setCurrentIndex(max(0, channels.findData(old.channel)))
        layout.addLayout(row(name, channels))
        layout.addWidget(label("原位置   " + ", ".join(f"{v:.2f}" for v in old.xyz) + " mm"))
        move = QCheckBox("移至当前十字线   " + ", ".join(f"{x:.2f}" for x in pos) + " mm")
        remove = QCheckBox("撤回此标记，保留历史快照")
        for w in (move, remove):
            layout.addWidget(w)
        for w in (move, name, channels):
            remove.toggled.connect(w.setDisabled)
        user, note = reviewer(d, layout)
    else:
        layout.addWidget(label("先从列表选择标记，再点击「修订标记」可改名、移动或撤回。"))
    layout.addWidget(label("本序列修订记录   ·   CT / MRI 原图 RAS mm"))
    log = QPlainTextEdit()
    log.setReadOnly(True)
    log.setMaximumHeight(175)
    layout.addWidget(log)
    items = []
    for item in page.win.pool.submit(page.g.marker_log, s).result():
        a, b = item["before"], item["after"]
        if a["series"] != page.b.key:
            continue

        def text(p):
            return (
                (p["name"] + "  " + p["channel"] + "  " + ", ".join(f"{v:.2f}" for v in p["xyz"]))
                if p
                else "已撤回"
            )

        items.append(
            f"{item['when'][:19]}  {item['author']}  {item['reason']}\n{text(a)}  →  {text(b)}"
        )
    log.setPlainText("\n\n".join(items) or "暂无记录")
    if not old:
        d.setWindowTitle("标记历史")
        d.exec()
        return
    if actions(d, layout, "修订研究标记", button("保存修订", style="primary")):
        return (
            pos if move.isChecked() else old.xyz,
            name.text().strip(),
            channels.currentData(),
            user.text().strip(),
            note.text().strip(),
            remove.isChecked(),
        )
