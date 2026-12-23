"""A5. Choose matched EEG inputs and inspect estimates before changing the project."""

from functools import partial
from pathlib import Path
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QFileDialog,
    QCheckBox,
    QComboBox,
    QScrollArea,
    QFrame,
)
from platform_core.models import Problem
from visualization.fit import FitChart
from .ui import label, row, button

MUTED = "font-size:12px;color:#abc0d4"
GOLD = "font-size:13px;color:#ffcc84"
TITLE = "font-size:18px;font-weight:600;color:#e6eff9"


def instruction(text, style=MUTED):
    item = label(text, style)
    item.setWordWrap(True)
    return item


def choose_model(panel, session):
    win = panel.win
    d = QDialog(win)
    d.setWindowTitle("脑源估计  /  正向模型")
    d.setMinimumWidth(540)
    box = QVBoxLayout(d)
    box.setSpacing(13)
    box.addWidget(label("选择与本次 EEG 和 MRI 匹配的模型", TITLE))
    box.addWidget(
        instruction(
            "仅支持共参考头皮 EEG。需要已配准到主 MRI 的电极坐标和球模型，或三方向导联场。不可输入双极导联、颅内电极或 CT 标记。"
        )
    )
    models = QComboBox()
    models.addItem("选择本地正向模型 JSON…", "")
    seen = set()
    for event in session.events:
        for p in event.direct:
            f = p.fit
            if f and f.fingerprint not in seen:
                seen.add(f.fingerprint)
                models.addItem(
                    f"项目内  ·  {f.model}  /  {len(f.channels)} 导  /  {f.fingerprint[:12]}",
                    f.fingerprint,
                )
    box.addWidget(models)
    confirm = QCheckBox("已核对电极位置、通道顺序、共参考方式和坏道排除")
    box.addWidget(confirm)
    box.addWidget(
        instruction(
            "缺少模型时，可导出本项目模板。补齐毫米坐标和模型参数后重新计算。模板含文件摘要和通道名称，仅限本地使用。",
            GOLD,
        )
    )
    export = button("导出模型模板")
    run = button("继续计算", style="primary")
    run.setEnabled(False)
    confirm.toggled.connect(run.setEnabled)
    cancel = button("取消")
    cancel.clicked.connect(d.reject)
    export.clicked.connect(lambda: d.done(2))
    run.clicked.connect(d.accept)
    box.addLayout(row(export, None, cancel, run))
    code = d.exec()
    if code == 2:
        path, _ = QFileDialog.getSaveFileName(
            win, "生成本地模型模板", "forward-template.json", "JSON (*.json)"
        )
        if path:
            win.submit(
                "正在生成模型模板…",
                partial(panel.g.source_template, session, Path(path)),
                lambda _: win.statusBar().showMessage("已保存模板，补齐参数后再选择此文件。", 7000),
            )
    if code != 1:
        return None
    if models.currentData():
        return None, models.currentData()
    path, _ = QFileDialog.getOpenFileName(win, "选择头皮 EEG 正向模型", "", "JSON (*.json)")
    return (Path(path), "") if path else None


def metric(name, value, colour):
    block = QFrame()
    block.setObjectName("sourceValue")
    block.setStyleSheet(
        "QFrame#sourceValue{background:#162537;border:1px solid #263d54;border-radius:6px}"
    )
    layout = QVBoxLayout(block)
    layout.setContentsMargins(14, 9, 14, 9)
    layout.addWidget(label(name, MUTED))
    layout.addWidget(label(value, f"font: bold 18px Consolas;color:{colour}"))
    return block


class FitDialog(QDialog):
    def __init__(self, parent, session, event, point, stored=False):
        super().__init__(parent)
        self.setWindowTitle("脑源估计  /  单个等效电流偶极子")
        self.resize(730, 560)
        f, rate = point.fit, session.recording.rate
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(22, 18, 22, 18)
        tag = "合成练习" if session.recording.synthetic else "仅供研究"
        layout.addLayout(row(label("脑源候选    " + event.rev, TITLE), None, label(tag, GOLD)))
        model = "均匀球模型  ·  4 mm 网格" if f.model == "sphere" else "外部导联场"
        layout.addWidget(
            label(
                f"{model}    /    {f.sites:,} 个位置    /    {len(f.channels)} 导平均参考    /    {f.fingerprint[:12]}",
                MUTED,
            )
        )
        values = QHBoxLayout()
        values.addWidget(
            metric("主 MRI    RAS+  /  mm", "   ".join(f"{n:+.2f}" for n in point.xyz), "#66e5ce"),
            4,
        )
        values.addWidget(metric("最佳拟合度", f"{f.score:.2%}", "#e4eefb"), 2)
        values.addWidget(metric("相距 ≥ 20 mm 的最佳拟合", f"{f.distant:.2%}", "#ffc278"), 3)
        layout.addLayout(values)
        layout.addLayout(
            row(
                label("通道电位   /   µV", "font-weight:600"),
                None,
                label("●  实测", "color:#5edcc8"),
                label("◆  拟合", "color:#ffbd6c"),
            )
        )
        chart = FitChart(f)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setWidget(chart)
        area.setMinimumHeight(150)
        layout.addWidget(area, 1)
        layout.addWidget(
            label(
                f"全局场功率峰值   {f.peak/rate:.5f} s   ·   {f.gfp:.2f} µV      取样   [{f.first}, {f.last})      基线   [{f.baseline}, {event.start})",
                MUTED,
            )
        )
        warning = ""
        if (f.score - f.distant) < 0.01:
            warning += "远处候选与最佳拟合相差不足 1 个百分点，空间区分度低。"
        if f.edge:
            warning += "结果接近球模型搜索边界。"
        if f.first == event.start or f.last == event.end:
            warning += "峰值窗口触及事件边界。"
        layout.addWidget(
            instruction(
                warning + "拟合度仅描述波形解释程度，不代表位置置信度。单源假设不能确定致痫区。",
                GOLD,
            )
        )
        close = button("关闭" if stored or not session.project else "放弃候选")
        close.clicked.connect(self.reject)
        if stored or not session.project:
            text = (
                "已存候选，复核意见另行保存。"
                if stored
                else "当前为只读示例，保存示例项目后可关联候选。"
            )
            layout.addLayout(row(label(text, MUTED), None, close))
        else:
            self.save = button("关联到事件", style="primary")
            self.save.clicked.connect(self.accept)
            self.save.setAutoDefault(False)
            layout.addLayout(
                row(
                    label("保存模型与候选，保留原修订。仍需单独复核。", MUTED),
                    None,
                    close,
                    self.save,
                )
            )


def compute(panel):
    win = panel.win
    session, event = win.session, panel.current
    if not event:
        return
    if session.recording.synthetic and session.recording.channels[0] == "A01":
        win.report(Problem("电极练习为颅内记录。请使用「电极与 SEEG」复核对应触点和导联。"))
        return
    if not session.volume:
        win.report(Problem("请先添加主参考 MRI，再计算脑源。"))
        return
    options = (None, "") if session.recording.synthetic else choose_model(panel, session)
    if options is None:
        return

    def saved(result):
        new_session, revision, link = result
        panel.updated((new_session, revision))
        panel.choice.setCurrentIndex(panel.choice.findData(link))
        win.statusBar().showMessage("脑源候选已关联，金色圆圈显示估计位置。请独立复核。", 7000)

    def preview(point):
        if win.session is not session or panel.current is not event:
            return
        if FitDialog(win, session, event, point).exec() and session.project:
            win.submit(
                "核对影像及信号并保存脑源候选…",
                partial(panel.g.attach_source, session, event, point),
                saved,
            )
        elif session.project:
            win.submit("放弃候选…", partial(panel.g.discard_source, point), lambda _: None)

    win.submit(
        "正在核对数据并拟合脑源位置…", partial(panel.g.estimate, session, event, *options), preview
    )
