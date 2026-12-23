"""Check ARCH-001 design tables and synthetic examples, without product code."""
from graphlib import TopologicalSorter
import json
import math
from pathlib import Path
import re
import tempfile
import unittest

from tools.check_arch import RULES, check


ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT / "docs/design"
GROUPS = "ABCDEFGHI"


def document(name):
    return (DESIGN / name).read_text(encoding="utf-8")


def table(name, pattern):
    rows = {}
    for line in document(name).splitlines():
        if not line.startswith("|"):
            continue
        key, *fields = (field.strip() for field in line.strip("|").split("|"))
        if re.fullmatch(pattern, key):
            if key in rows:
                raise ValueError(f"{name}: duplicate {key}")
            rows[key] = fields
    return rows


def ids(prefix, count):
    return {f"{prefix}{i:02d}" for i in range(1, count + 1)}


class DesignDocuments(unittest.TestCase):
    def test_links_and_diagram_fences(self):
        docs = list(DESIGN.glob("*.md")) + list((ROOT / "architecture").glob("ADR-[0-9]*.md"))
        docs.extend([ROOT / "README.md", ROOT / "docs/team-environment.md",
                     ROOT / "docs/iteration-01.md"])
        for path in docs:
            with self.subTest(path=path.name):
                body = path.read_text(encoding="utf-8")
                for target in re.findall(r"\]\(([^)#]+)", body):
                    if "://" not in target:
                        self.assertTrue((path.parent / target).is_file(), target)
                fences = re.findall(r"^~~~(\w*)$", body, re.M)
                self.assertEqual(len(fences) % 2, 0)
                for opening, closing in zip(fences[::2], fences[1::2]):
                    self.assertTrue(opening)
                    self.assertEqual(closing, "")

    def test_technology_experiments_reference_existing_modules_and_cases(self):
        choices = table("09-technology.md", r"T\d+")
        experiments = table("09-technology.md", r"POC-\d+")
        modules = table("04-dependencies.md", r"[A-I]\d+")
        cases = table("02-functions.md", r"A\d+")
        self.assertEqual(set(choices), ids("T", 12))
        referenced = set()
        for key, (topic, decision, owners, checks) in choices.items():
            self.assertTrue(all((topic, decision, owners, checks)), key)
            self.assertLessEqual(set(owners.split()), set(modules), key)
            referenced.update(checks.split())
        self.assertEqual(referenced, set(experiments))
        covered = set()
        for key, (name, procedure, criteria) in experiments.items():
            self.assertTrue(all((name, procedure, criteria)), key)
            if criteria != "独立核查":
                covered.update(criteria.split())
        self.assertEqual(covered, set(cases))

    def test_primary_matrix_matches_rules(self):
        matrix = table("04-dependencies.md", "[A-I]")
        self.assertEqual(set(GROUPS), set(matrix))
        packages = {key: fields[0] for key, fields in matrix.items()}
        self.assertEqual(set(RULES) - {"bootstrap"}, set(packages.values()))
        self.assertEqual(set(RULES["bootstrap"]), set(packages.values()))
        for key, (package, *cells) in matrix.items():
            expected = ["·" if other == key else str(int(packages[other] in RULES[package]))
                        for other in GROUPS]
            self.assertEqual(cells, expected, package)
        list(TopologicalSorter(RULES).static_order())

    def test_secondary_matrix_is_complete_allowed_and_acyclic(self):
        rows = table("04-dependencies.md", r"[A-I]\d+")
        groups = table("04-dependencies.md", "[A-I]")
        sizes = dict(zip(GROUPS, (6, 8, 7, 8, 6, 6, 4, 4, 4)))
        self.assertEqual(set(rows), {f"{g}{i}" for g, n in sizes.items()
                                     for i in range(1, n + 1)})
        graph = {}
        for src, (_, refs, _) in rows.items():
            deps = [] if refs == "-" else refs.split()
            self.assertEqual(len(deps), len(set(deps)), src)
            for dst in deps:
                self.assertIn(dst, rows, src)
                if dst[0] != src[0]:
                    self.assertIn(groups[dst[0]][0], RULES[groups[src[0]][0]], (src, dst))
            graph[src] = deps
        self.assertEqual(set(TopologicalSorter(graph).static_order()), set(rows))

    def test_adr_import_examples(self):
        for owner, target, allowed in [
            ("visualization", "application", False),
            ("visualization", "computing", False),
            ("platform_core", "infrastructure", False),
            ("domain", "computing", False),
            ("computing", "domain", False),
            ("application", "domain", True),
            ("application", "computing", True),
        ]:
            with self.subTest(owner=owner, target=target), tempfile.TemporaryDirectory() as tmp:
                src = Path(tmp) / owner / "example.py"
                src.parent.mkdir()
                src.write_text(f"import {target}\n", encoding="utf-8")
                count, errors = check(Path(tmp))
                self.assertEqual(1, count)
                self.assertEqual(allowed, not errors, errors)

    def test_requirement_coverage(self):
        requirements = table("02-functions.md", r"R\d+")
        cases = table("02-functions.md", r"A\d+")
        modules = table("04-dependencies.md", r"[A-I]\d+")
        ports = table("06-interfaces.md", r"P\d+")
        self.assertEqual(set(requirements), ids("R", 9))
        self.assertEqual(set(cases), ids("A", 16))
        self.assertEqual(set(ports), ids("P", 16))
        used_ports, used_cases = set(), set()
        for key, (action, owners, apis, checks, result) in requirements.items():
            self.assertTrue(all([action, owners, apis, checks, result]), key)
            self.assertLessEqual(set(owners.split()), set(modules), key)
            used_ports.update(apis.split())
            used_cases.update(checks.split())
        self.assertEqual(used_ports, set(ports))
        self.assertEqual(used_cases, set(cases))
        for key, fields in ports.items():
            self.assertEqual(len(fields), 5, key)
            self.assertTrue(all(fields), key)
            self.assertLessEqual(set(fields[1].split()), set(modules), key)


def transform(matrix, point):
    """Independent forward check against known asymmetric points."""
    vector = [*point, 1]
    return [sum(a * b for a, b in zip(row, vector)) for row in matrix]


class SyntheticContract(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(document("examples/m1.json"))
        self.edges = json.loads(document("examples/edge-cases.json"))
        self.recording = self.data["recording"]
        self.volume = self.data["volume"]
        self.events = {item["rev"]: item for item in self.data["events"]}
        self.results = {item["rev"]: item for item in self.data["results"]}
        self.links = self.data["links"]
        self.expected = self.data["expect"]

    def test_edge_case_ids(self):
        cases = table("02-functions.md", r"A\d+")
        for suite in self.edges.values():
            self.assertTrue(suite)
            for row in suite:
                self.assertIn(row["case"], cases)

    def test_binding_and_mapping_exceptions(self):
        for row in self.edges["bindingCases"]:
            same = all(row[k] == self.data[k] for k in ("subjectId", "examId"))
            self.assertEqual(row["expect"], "ok" if same else "IDENTITY", row)
        for row in self.edges["mappingCases"]:
            if not row["registered"]:
                expected = "REF"
            elif row["frame"] != self.volume["frameId"] or row["inverseRev"] != self.volume["affineRev"]:
                expected = "blocked"
            else:
                expected = "mapped"
            self.assertEqual(row["expect"], expected, row)

    def test_window_boundary_examples(self):
        count = self.recording["segments"][0]["count"]
        for row in self.edges["windowCases"]:
            start, end = row["range"]
            gap = row["gap"]
            if not 0 <= start < end <= count:
                expected = "OUTSIDE"
            elif gap and start < gap[1] and end > gap[0]:
                expected = "GAP"
            else:
                expected = "ok"
            self.assertEqual(row["expect"], expected, row)

    def test_replayed_selection_keys(self):
        requests = {}
        active = marker = None
        for row in self.edges["selectionTrace"]:
            key = row["key"]
            if "select" in row:
                self.assertNotIn(key, requests)
                self.assertIn(row["select"], self.events)
                requests[key] = row["select"]
                active, marker = key, None
            else:
                self.assertEqual(row["reply"], requests[key])
                if key == active:
                    selection = self.expected[row["reply"]]
                    marker = selection["ids"][0] if selection["state"] == "mapped" else None
            self.assertEqual(marker, row["marker"], row)

    def test_binding_and_references(self):
        binding = ("SYNTH-A", "SYNTH-SUBJECT", "EXAM-A")
        keys = ("projectId", "subjectId", "examId")
        self.assertEqual(tuple(self.data[k] for k in keys), binding)
        all_revs = [self.volume["rev"], self.volume["affineRev"], self.recording["rev"]]
        for group in ("events", "eventSets", "results", "links"):
            all_revs.extend(item["rev"] for item in self.data[group])
        self.assertEqual(len(all_revs), len(set(all_revs)))
        sets = {}
        for group in self.data["eventSets"]:
            members = group["members"]
            self.assertTrue(members)
            self.assertEqual(len(members), len(set(members)))
            self.assertLessEqual(set(members), set(self.events))
            sets[group["rev"]] = members
        for link in self.links:
            self.assertIn(link["targetRev"], {"event": self.events, "set": sets}[link["scope"]])
            self.assertIn(link["resultRev"], self.results)
        for point in self.results.values():
            self.assertIn(point["provenanceRef"], self.data["provenance"])
            self.assertEqual(point["frameId"], self.volume["frameId"])
            self.assertEqual(point["unit"], "mm")
            self.assertEqual(len(point["payload"]["xyz"]), 3)
            self.assertTrue(all(math.isfinite(v) for v in point["payload"]["xyz"]))

    def test_segment_and_time_oracle(self):
        segment, = self.recording["segments"]
        channels = {channel["id"] for channel in self.recording["channels"]}
        self.assertEqual(segment["rateHz"], 1000)
        for rev, event in self.events.items():
            self.assertEqual(event["recordingRev"], self.recording["rev"])
            self.assertEqual(event["segmentId"], segment["id"])
            self.assertLessEqual(set(event["channelIds"]), channels)
            start, end = event["start"], event["end"]
            self.assertTrue(0 <= start < end <= segment["count"])
            for lo, hi in segment["gaps"]:
                self.assertTrue(end <= lo or start >= hi, rev)
        event = self.events["E01@1"]
        expected = self.expected["E01@1"]
        seconds = [segment["startSec"] + event[key] / segment["rateHz"]
                   for key in ("start", "end")]
        self.assertEqual(seconds, [12.5, 12.6])
        self.assertEqual(seconds, expected["seconds"])
        self.assertEqual(event["end"] - event["start"], expected["count"])
        self.assertEqual(expected["count"], 100)

    def test_known_points_and_laterality(self):
        probe = self.data["orientationProbe"]
        cases = [(self.volume["affine"], self.expected["E01@1"]["ijk"], [10, -20, 15]),
                 (probe["affine"], probe["ijk"], [12, 11, 34])]
        self.assertEqual(self.results["P01@1"]["payload"]["xyz"], cases[0][2])
        self.assertEqual(probe["xyz"], cases[1][2])
        for matrix, ijk, xyz in cases:
            self.assertEqual(len(matrix), 4)
            self.assertTrue(all(len(row) == 4 for row in matrix))
            self.assertEqual(matrix[3], [0, 0, 0, 1])
            self.assertEqual(transform(matrix, ijk), [*xyz, 1])
            mirrored = [[-v for v in matrix[0]], *matrix[1:]]
            self.assertNotEqual(transform(mirrored, ijk), [*xyz, 1])

    def test_group_is_never_counted_as_direct(self):
        self.assertEqual(set(self.events), set(self.expected))
        group, = self.data["eventSets"]
        self.assertIn("E02@1", group["members"])
        self.assertTrue(any(link["scope"] == "set" and link["targetRev"] == group["rev"]
                            for link in self.links))
        for rev, expected in self.expected.items():
            direct = [link["resultRev"] for link in self.links
                      if link["scope"] == "event" and link["targetRev"] == rev]
            self.assertEqual(direct, expected["ids"], rev)
            self.assertEqual(expected["state"], ["none", "mapped", "choose"][min(len(direct), 2)])
        self.assertEqual(self.expected["E02@1"]["state"], "none")

    def test_p10_documented_exchange(self):
        block, = re.findall(r"~~~json\n(.*?)\n~~~", document("06-interfaces.md"), re.S)
        exchange = json.loads(block)
        req, res = exchange["request"], exchange["response"]
        rev = req["eventRev"]
        event = self.events[rev]
        groups = {g["rev"] for g in self.data["eventSets"] if rev in g["members"]}
        self.assertEqual(req["selectionKey"], res["selectionKey"])
        self.assertEqual(req["referenceVolumeRev"], self.volume["rev"])
        self.assertEqual(res["range"], [event["start"], event["end"]])
        self.assertEqual(res["directLinks"], [l["rev"] for l in self.links if l["targetRev"] == rev])
        self.assertEqual(res["groupLinks"], [l["rev"] for l in self.links if l["targetRev"] in groups])
        self.assertEqual(res["state"], self.expected[rev]["state"])
        self.assertEqual(res["point"], {"xyz": self.expected[rev]["ijk"],
                                        "frameId": self.volume["voxelFrame"], "unit": "voxel"})
        self.assertEqual(res["origin"], self.results[self.expected[rev]["ids"][0]]["origin"])
        self.assertEqual(res["usedChain"], [{"rev": self.volume["affineRev"], "direction": "inverse"}])
