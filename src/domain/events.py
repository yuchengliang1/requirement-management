"""B4/B6. One recording R@1, one segment S1 and one MRI reference RAS-A."""

import math
import re
import numpy as np
from platform_core.models import Problem
from platform_core.review import Event, Point, Selection
from .intervals import interval


def check(ok):
    if not ok:
        raise Problem("事件包存在无效版本、重复或悬空引用、标定或来源不一致。")


def title(value, limit=60):
    check(
        isinstance(value, str)
        and 1 <= len(value.strip()) <= len(value) <= limit
        and value.isprintable()
    )
    return value


def check_event(r, e):
    interval(r, e.start, e.end)
    title(e.label)
    check(type(e.version) is int and e.version >= 1 and re.fullmatch(r"[\w-]{1,40}", e.key))
    check(len(set(e.channels)) == len(e.channels) and set(e.channels) <= set(r.channels))
    for p in e.direct + e.groups:
        check(
            p.frame in ("RAS-A", "DEVICE-1")
            and len(p.xyz) == 3
            and all(type(i) in (int, float) and math.isfinite(i) and abs(i) < 1e8 for i in p.xyz)
        )
        check(bool(p.group) == (p in e.groups))
        title(p.source, 256)
        title(p.method)
        if p.fit:
            f = p.fit
            check(
                f.algorithm == "ecd-gfp-v1"
                and f.model in ("sphere", "leadfield")
                and p.frame == "RAS-A"
                and not p.group
                and p.link.startswith("local:")
                and f.recording == r.digest
                and re.fullmatch("[0-9a-f]{64}", f.fingerprint)
                and 0 <= f.baseline < e.start <= f.first <= f.peak < f.last <= e.end
                and 0 <= f.distant < f.score <= 1
                and math.isfinite(f.gfp)
                and f.gfp > 0
                and 8
                <= len(f.channels)
                == len(set(f.channels))
                == len(f.observed)
                == len(f.predicted)
                and set(f.channels) <= set(r.channels)
                and all(math.isfinite(v) for v in f.observed + f.predicted)
            )
    return e


def select(e, volume, link=""):
    if link and not any(p.link == link for p in e.direct):
        raise Problem("所选定位不属于该事件修订。")
    if not e.direct:
        return Selection("none", "仅有组级结果，未叠加" if e.groups else "没有直接定位")
    if len(e.direct) > 1 and not link:
        return Selection("choose", f"{len(e.direct)} 个候选，请选择")
    p = next(p for p in e.direct if not link or link == p.link)
    if not volume or p.frame != "RAS-A":
        return Selection("blocked", "缺少影像或坐标变换，禁止叠加", p)
    index = volume.geometry.index(p.xyz)
    if index is None:
        return Selection("blocked", "定位超出影像范围", p)
    return Selection("mapped", "已映射至 MRI · RAS+ mm", p, index)


def parse_bundle(doc, session):
    try:
        return _parse(doc, session)
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, IndexError) as exc:
        raise Problem("事件包格式无效。请按 M1 v1 模板核对各字段。") from exc


def _parse(doc, session):
    r = session.recording
    pr = session.project
    check(type(doc["schemaVersion"]) is int and doc["schemaVersion"] == 1)
    if (doc["projectId"], doc["subjectId"], doc["examId"]) != (pr.code, pr.subject, pr.exam):
        raise Problem("事件包的项目、受试者或检查代号不匹配。")
    # A name alone cannot identify a specific recording.
    rec = doc["recording"]
    check(
        rec["rev"] == "R@1"
        and rec["segments"] == [dict(id="S1", startSec=0, count=r.count, rateHz=r.rate, gaps=[])]
    )
    check(rec["channels"] == [dict(id=c, unit="uV") for c in r.channels])
    if rec.get("sha256") != r.digest:
        raise Problem("事件包缺少当前 EEG 摘要或摘要不匹配。请从项目生成模板。")
    if doc["results"]:
        v = session.volume
        if not v:
            raise Problem("请先添加参考 MRI，再导入带定位的事件包。")
        m = doc["volume"]
        check(
            m["rev"] == "V@1"
            and m["frameId"] == "RAS-A"
            and m["unit"] == "mm"
            and m["affineRev"] == "T@1"
        )
        check(
            m["shape"] == list(v.geometry.shape)
            and m["sha256"] == v.digest
            and m["voxelFrame"] == "IJK-A"
            and m["axes"] == ["i", "j", "k"]
        )
        a = np.asarray(m["affine"], dtype=float)
        check(a.shape == (4, 4) and np.allclose(a, v.geometry.affine, rtol=0, atol=1e-6))
    seen = set()

    def collection(key):
        rows = doc[key]
        check(isinstance(rows, list) and len(rows) <= 2000)
        out = {}
        for row in rows:
            rev = row["rev"]
            check(re.fullmatch(r"[\w-]{1,40}@1", rev) and rev not in seen)
            seen.add(rev)
            out[rev] = row
        return out

    events = collection("events")
    sets = collection("eventSets")
    results = collection("results")
    links = collection("links")
    check(events and isinstance(doc["provenance"], dict))
    for group in sets.values():
        members = group["members"]
        check(
            isinstance(members, list)
            and members
            and len(members) == len(set(members))
            and set(members) <= events.keys()
        )
    direct = {e: [] for e in events}
    groups = {e: [] for e in events}
    used = set()
    total = 0
    for name, row in links.items():
        target, scope, pid = row["targetRev"], row["scope"], row["resultRev"]
        check((scope == "event" and target in events) or (scope == "set" and target in sets))
        check((target, pid) not in used)
        used.add((target, pid))
        item = results[pid]
        check(
            item["origin"] == "external"
            and item["unit"] == "mm"
            and item["payload"]["type"] == "point"
        )
        p = Point(
            pid,
            name,
            item["frameId"],
            tuple(item["payload"]["xyz"]),
            doc["provenance"][item["provenanceRef"]],
            item["method"],
            target if scope == "set" else "",
        )
        members = sets[target]["members"] if scope == "set" else [target]
        total += len(members)
        check(total <= 5000)
        for e in members:
            (groups if scope == "set" else direct)[e].append(p)
    check({pid for _, pid in used} == results.keys())
    out = []
    for rev, row in events.items():
        check(
            row["recordingRev"] == "R@1"
            and row["segmentId"] == "S1"
            and row["origin"] == "external"
            and isinstance(row["channelIds"], list)
        )
        e = Event(
            rev[:-2],
            1,
            row["start"],
            row["end"],
            row["label"],
            tuple(row["channelIds"]),
            tuple(direct[rev]),
            tuple(groups[rev]),
        )
        out.append(check_event(r, e))
    return tuple(out)


def template(session):
    r, p, v = session.recording, session.project, session.volume
    rec = dict(
        rev="R@1",
        sha256=r.digest,
        channels=[dict(id=c, unit="uV") for c in r.channels],
        segments=[dict(id="S1", count=r.count, rateHz=r.rate, startSec=0, gaps=[])],
    )
    doc = dict(
        schemaVersion=1,
        projectId=p.code,
        subjectId=p.subject,
        examId=p.exam,
        recording=rec,
        events=[],
        eventSets=[],
        results=[],
        links=[],
        provenance={},
    )
    if v:
        doc["volume"] = dict(
            rev="V@1",
            frameId="RAS-A",
            unit="mm",
            voxelFrame="IJK-A",
            axes=list("ijk"),
            shape=list(v.geometry.shape),
            affineRev="T@1",
            affine=v.geometry.affine.tolist(),
            sha256=v.digest,
        )
    return doc


def samples():
    def point(i, xyz, group=""):
        return Point(f"P{i:02}@1", f"L{i:02}@1", "RAS-A", xyz, "内置合成数据", "synthetic", group)

    group = (point(4, (-10, -20, 15), "SET@1"),)
    return (
        Event("E01", 1, 12500, 12600, "标记 A", ("F4",), (point(1, (10, -20, 15)),), group),
        Event("E02", 1, 13200, 13300, "标记 B", ("T7",), (), group),
        Event(
            "E03",
            1,
            14500,
            14600,
            "标记 C",
            ("Fp2",),
            (point(2, (12, -18, 15)), point(3, (4, 6, -3))),
        ),
        Event("E04", 1, 20450, 20560, "脑源练习", ()),
    )
