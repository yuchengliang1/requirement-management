from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QVBoxLayout,
    QSpinBox,
    QLineEdit,
    QComboBox,
    QPlainTextEdit,
    QCheckBox,
    QTextBrowser,
    QFileDialog,
)
from platform_core.review import DECISIONS, REASONS
from .ui import label, row, button
from functools import partial
from pathlib import Path


def actions(dlg, layout, title, ok):
    cancel = button("取消")
    cancel.clicked.connect(dlg.reject)
    ok.setDefault(True)
    ok.clicked.connect(dlg.accept)
    layout.addLayout(row(None, cancel, ok))
    dlg.setWindowTitle(title)
    dlg.setMinimumWidth(400)
    return dlg.exec() == QDialog.DialogCode.Accepted


def editor(parent, r, span, prior):
    d = QDialog(parent)
    layout = QVBoxLayout(d)
    form = QFormLayout()
    name = QLineEdit(prior.label if prior else "手动标记")
    name.setMaxLength(60)
    form.addRow("事件名称", name)
    fields = []
    for text, x in zip(("开始采样点", "结束点（不含）"), span):
        f = QSpinBox()
        f.setRange(0, r.count)
        f.setValue(x)
        form.addRow(text, f)
        fields.append(f)
    summary = label("")
    ok = button("保存新修订" if prior else "添加事件", style="primary")

    def validate():
        a, b = (x.value() for x in fields)
        summary.setText(f"{a/r.rate:.5f} – {b/r.rate:.5f} 秒   ·   {b-a} 点")
        ok.setEnabled(a < b and bool(name.text().strip()))

    for f in fields:
        f.valueChanged.connect(validate)
    name.textChanged.connect(validate)
    validate()
    layout.addLayout(form)
    layout.addWidget(summary)
    if prior:
        layout.addWidget(label("原修订保留。新修订需重新复核，不继承定位。"))
    if actions(d, layout, "修订事件" if prior else "新增事件", ok):
        return fields[0].value(), fields[1].value(), name.text().strip()


def decide(parent, e, sel):
    d = QDialog(parent)
    layout = QVBoxLayout(d)
    layout.addWidget(label(f"{e.rev}   ·   [{e.start}, {e.end})   ·   {e.label}"))
    if parent.win.current_overlay:
        layout.addWidget(label("此处只冻结事件与 MRI。配准证据请在配准页单独冻结。"))
    form = QFormLayout()
    decision, reason = QComboBox(), QComboBox()
    for box, options in ((decision, DECISIONS), (reason, REASONS)):
        for key, value in options.items():
            box.addItem(value, key)
        box.setCurrentIndex(-1)
    form.addRow("复核意见", decision)
    form.addRow("理由", reason)
    layout.addLayout(form)
    include = QCheckBox("采纳定位  " + sel.point.result if sel.state == "mapped" else sel.message)
    include.setEnabled(sel.state == "mapped")
    include.setChecked(False)
    layout.addWidget(include)
    note = QPlainTextEdit()
    note.setPlaceholderText("请说明判断依据，如未采纳定位请说明原因。仅保存在本机。")
    layout.addWidget(note)
    ok = button("冻结复核快照", style="primary")

    def validate():
        ok.setEnabled(
            decision.currentIndex() >= 0
            and reason.currentIndex() >= 0
            and 0 < len(note.toPlainText().strip()) <= 500
        )

    decision.currentIndexChanged.connect(validate)
    reason.currentIndexChanged.connect(validate)
    note.textChanged.connect(validate)
    validate()
    if actions(d, layout, "复核当前修订", ok):
        return (
            sel.point.link if include.isChecked() else "",
            decision.currentData(),
            reason.currentData(),
            note.toPlainText().strip(),
        )


def history(win):
    session = win.session
    d = QDialog(win)
    d.resize(600, 500)
    d.setWindowTitle("复核快照  ·  只读")
    layout = QVBoxLayout(d)
    box = QComboBox()
    text = QTextBrowser()
    export = button("导出研究摘要…", style="primary")
    close = button("关闭")
    close.clicked.connect(d.reject)
    layout.addWidget(box)
    layout.addWidget(text)
    layout.addLayout(row(label("仅导出代号、区间、决定与证据字段"), None, close, export))
    seen = set()
    snaps = list(reversed(session.snapshots))
    for s in snaps:
        state = "历史" if s.event not in session.events or s.event.rev in seen else "当前"
        seen.add(s.event.rev)
        box.addItem(
            f"S{s.number:04}  ·  {state}   /   {s.event.rev}   /   {DECISIONS[s.decision]}   /   {s.when}"
        )

    def display(i):
        s = snaps[i]
        p = next((p for p in s.event.direct if p.link == s.chosen), None)
        e = s.event
        loc = (
            f"{p.result}   {p.frame}  {p.xyz} mm\n来源  {p.source}  ·  {p.method}\n变换  T@1  逆向"
            if p
            else "未采纳定位  ·  " + s.omitted
        )
        if p and p.fit:
            f = p.fit
            loc += f"\n模型  {f.algorithm}  /  {f.model}  /  {f.sites} 个位置\n模型摘要  {f.fingerprint}\n峰值点  {f.peak}    拟合 {f.score:.2%}    远处最佳 {f.distant:.2%}"
        affine = "\n".join(str(x) for x in s.affine)
        text.setPlainText(
            f"项目  {session.project.code}    /    {e.rev}    /    {e.label}\nS1  [{e.start}, {e.end})    {session.recording.rate:g} Hz\n\n{DECISIONS[s.decision]}  ·  {REASONS[s.reason]}\n{s.note}\n\n{loc}\n\nIJK → RAS+  (mm)\n{affine or '无影像'}\n\nEEG  SHA-256\n{s.recording}\nMRI  SHA-256\n{s.volume or '—'}"
        )
        export.setEnabled(s.decision != "PENDING")

    box.currentIndexChanged.connect(display)
    display(0)

    def send():
        s = snaps[box.currentIndex()]
        path, _ = QFileDialog.getSaveFileName(
            d, "选择全新的摘要文件", f"summary-S{s.number:04}.json", "JSON (*.json)"
        )
        if path:
            d.accept()
            win.submit(
                "正在校验证据并导出…",
                partial(win.projects.export, session, s, Path(path)),
                lambda doc: win.statusBar().showMessage(
                    "已导出历史摘要" if doc["historical"] else "已导出研究摘要", 6000
                ),
            )

    export.clicked.connect(send)
    d.exec()
