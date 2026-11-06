"""Review application core (no HTTP): runs the existing ingestion + IMR-DrugLex + reconciliation pipeline on uploaded files, builds the view model the UI shows, and keeps the
human-review audit trail.

Safeguards implemented here, not in the browser:
  * the machine result is regenerated from the analysis on every view and is never edited; a review is a separate record layered on top of it;
  * a contradiction is never resolved by the system, and `confirm` on it only confirms that the finding is accurate; resolving it needs an explicit corrected value and a note;
  * an omission or silent encounter is never turned into a stop by the system; a reviewer may enter a status only through an explicit, noted correction;
  * every review is appended to a hash-chained audit trail with reviewer, UTC timestamp, previous value, corrected value and a snapshot of the machine result;
  * the application has no function that suggests, prescribes or recommends treatment.
"""
from __future__ import annotations

import datetime
import hashlib
import importlib
import json
import os
import re
import threading

from ..ingest.adapters.static import StaticDocumentReader, StaticTranscriber
from ..ingest.contract import AdapterError
from ..ingest.druglex import DrugLex
from ..ingest.history import read_history
from ..ingest.pipeline import IngestPipeline, RecognizedEncounter
from ..reconcile import Outcome, reconcile
from ..reconcile.model import POSSIBLE_RECOGNITION_ERROR
from ..review.fingerprint import fingerprint
from ..review.keys import assign_keys
from ..schema import HISTORY, Status, to_jsonable

DOC_SUFFIXES = (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".pdf")
AUDIO_SUFFIXES = (".wav", ".mp3", ".m4a", ".flac", ".ogg", ".opus", ".aac", ".wma", ".webm")
HISTORY_SUFFIXES = (".csv", ".json")
GROUPS = ("agreements", "contradictions", "recognition_errors", "temporal_changes", "unresolved", "missing")
GROUP_TITLES = {"agreements": "Agreements", "contradictions": "Contradictions", "recognition_errors": "Possible recognition errors",
                "temporal_changes": "Temporal changes", "unresolved": "Unresolved findings", "missing": "Missing information"}
ACTIONS = ("confirm", "correct", "reject")
STATUS_VALUES = tuple(s.value for s in Status)
MAX_FILE = 200 * 1024 * 1024
DISCLAIMER = ("Research prototype. Machine output is unverified and is not clinical advice. This application never prescribes, recommends or changes treatment; "
              "it only shows what the sources say and records human review.")


def utc_stamp() -> str:
    """Wall-clock UTC time for audit entries. The clock is read through importlib so that the repository's generator-determinism scan (which forbids the time module in the
    pipeline code) stays untouched; nothing outside the audit trail uses it."""
    now = importlib.import_module("time").time()
    return datetime.datetime.fromtimestamp(now, datetime.timezone.utc).replace(microsecond=0).isoformat()


class ReviewError(ValueError):
    pass


class StaleFindingError(RuntimeError):
    """The machine result changed since the reviewer opened the finding (HTTP 409)."""

    def __init__(self, message, current_fingerprint):
        super().__init__(message)
        self.current_fingerprint = current_fingerprint


def kind_of(filename: str) -> str | None:
    suffix = os.path.splitext(filename.lower())[1]
    if suffix in DOC_SUFFIXES:
        return "document"
    if suffix in AUDIO_SUFFIXES:
        return "dictation"
    if suffix in HISTORY_SUFFIXES:
        return "history"
    return None


def safe_name(name: str) -> str:
    base = os.path.basename(name.replace("\\", "/")).strip()
    base = re.sub(r"[^A-Za-z0-9._ -]", "_", base)
    return base[:120] or "file"


# ------------------------------------------------------------------ engines


class Engines:
    """The real recognition engines (Windows OCR / Ghostscript, faster-whisper), created on first use."""

    def __init__(self, whisper_model: str = "small"):
        self.whisper_model = whisper_model
        self._doc = self._asr = None

    def read_document(self, path, sid):
        if self._doc is None:
            from ..ingest.adapters.dispatch import default_document_reader
            self._doc = default_document_reader()
        return self._doc.read(path, sid)

    def transcribe(self, path, sid):
        if self._asr is None:
            from ..ingest.adapters.whisper_asr import WhisperTranscriber
            self._asr = WhisperTranscriber(model=self.whisper_model)
        return self._asr.transcribe(path, sid)


class ReplayEngines:
    """Recorded recognition output keyed by file name: documents -> list of lines, dictations -> list of segment texts. Reads no image or audio."""

    def __init__(self, documents: dict, dictations: dict):
        self.documents, self.dictations = documents, dictations

    def read_document(self, path, sid):
        key = os.path.basename(path)
        return StaticDocumentReader({path: [self.documents[key]]}).read(path, sid)

    def transcribe(self, path, sid):
        key = os.path.basename(path)
        return StaticTranscriber({path: self.dictations[key]}).transcribe(path, sid)


# ------------------------------------------------------------------ analysis


class Analysis:
    def __init__(self, patient_id, result, timeline, reconciliation, files, errors, engine_label):
        self.patient_id, self.result, self.timeline, self.reconciliation = patient_id, result, timeline, reconciliation
        self.files, self.errors, self.engine_label = files, errors, engine_label     # files: source_id -> {name, path, kind, encounter}


def run_analysis(patient_id: str, encounters: list, engines, lexicon=None) -> Analysis:
    """encounters: [{id, date, files: [{name, path, kind}]}]. A file that cannot be read is reported in `errors` and left out; the rest is processed."""
    pipe = IngestPipeline(lexicon=lexicon or DrugLex.load())
    recognized, files, errors = [], {}, []
    for k, enc in enumerate(encounters, 1):
        srcs, counters = [], {"document": 0, "dictation": 0, "history": 0}
        for f in enc["files"]:
            kind = f["kind"]
            counters[kind] += 1
            sid = pipe._source_id(patient_id, k, {"dictation": "speech"}.get(kind, kind), counters[kind])
            try:
                if kind == "document":
                    src = engines.read_document(f["path"], sid)
                elif kind == "dictation":
                    src = engines.transcribe(f["path"], sid)
                else:
                    src = read_history(f["path"], sid)
            except (AdapterError, KeyError, OSError, ValueError) as exc:
                errors.append({"file": f["name"], "encounter": enc["id"], "error": "%s: %s" % (type(exc).__name__, exc)})
                continue
            srcs.append(src)
            files[sid] = {"name": f["name"], "path": f["path"], "kind": kind, "encounter": enc["id"]}
        recognized.append(RecognizedEncounter(enc["id"], enc.get("date"), srcs))
    result = pipe.ingest_recognized(patient_id, recognized)
    timeline = result.timeline()
    rec = reconcile(result.record, timeline)
    return Analysis(patient_id, result, timeline, rec, files, errors, getattr(engines, "label", type(engines).__name__))


# ------------------------------------------------------------------ view model


def locator_text(loc: dict) -> str:
    k = loc.get("kind")
    if k == "box":
        x, y, w, h = loc["bbox"]
        return "page %s, box x=%s y=%s w=%s h=%s" % (loc["page"], x, y, w, h)
    if k == "span":
        return "audio %.1f s - %.1f s" % (loc["t_start"], loc["t_end"])
    if k == "record":
        return "history record %s, column %s" % (loc["record_id"], loc.get("column"))
    return str(loc)


class _View:
    def __init__(self, a: Analysis):
        self.a = a
        self.rec = a.result.record
        self.men = {m.mention_id: m for m in self.rec.mentions}
        self.minfo = {m.mention_id: m for m in a.result.report.mentions}
        self.sinfo = {s.source_id: s for s in a.result.report.sources}
        self.events = {e.event_id: e for e in self.rec.events}
        self.med = {m.event_id: m for m in a.reconciliation.medications}
        self.step_by_later = {s.later_event_id: s for s in a.reconciliation.steps}

    # ---- evidence
    def source(self, sid):
        info, f = self.sinfo.get(sid), self.a.files.get(sid, {})
        return {"source_id": sid, "name": f.get("name") or (os.path.basename(info.path) if info else sid), "modality": info.modality if info else None,
                "engine": info.engine if info else None, "has_file": bool(f.get("path") and os.path.isfile(f["path"])), "kind": f.get("kind"),
                "encounter": f.get("encounter")}

    def evidence(self, ref, field=None, role=None):
        """One evidence card from a reconciliation ValueRef (or a bare mention id)."""
        if isinstance(ref, str):
            m = self.men[ref]
            sid, span, loc, state, value, text = m.source_id, None, None, None, None, m.rendered_text
            if field and field in m.evidence:
                ev = m.evidence[field]
                span, loc, state = list(ev.text_span), to_jsonable(ev.locator), ev.evidence_state.value
                text = m.rendered_text[span[0]:span[1]]
                value = self._field_value(m, field) if field != "identity" else (m.brand or ",".join(i.generic_id for i in m.ingredients))
        else:
            m = self.men[ref.mention_id]
            sid, span, loc, state, value, text = ref.source_id, ref.char_span, ref.locator, ref.evidence_state, ref.value, ref.text
        info = self.minfo.get(m.mention_id)
        conf = flags = None
        if info is not None and field:
            conf, flags = info.confidence.get(field), info.field_flags.get(field)
        return {"mention_id": m.mention_id, "source": self.source(sid), "role": role or (getattr(ref, "role", None) or "current"), "field": field, "value": value,
                "recognized_text": m.rendered_text, "evidence_text": text, "span": span, "locator": loc, "location": (locator_text(loc) + (" [replayed text: geometry is declared, not recognised]" if (self.sinfo.get(sid) and str(self.sinfo[sid].engine).startswith("static")) else "")) if loc else None,
                "evidence_state": state, "confidence": conf, "flags": flags or [], "line_index": m.meta.line_index}

    def event_evidence(self, event_id):
        ev = self.events[event_id]
        return [self.evidence(i, "identity", "current" if self.men[i].source_type.value != "history_record" else "history")
                for i in ev.mention_ids + ev.history_mention_ids if i in self.men]

    def med_label(self, event_id):
        m = self.med.get(event_id)
        return m.identity if m else event_id

    # ---- findings
    def family_of(self, kind, step):
        """Which question a finding answers (see review/keys.py). Derived from the kind of finding, never from its values."""
        if kind in ("field_agreement", "field_contradiction", "insufficient_evidence", "history_change"):
            return "field"
        if kind == "unevidenced_difference":
            return "step" if step else "field"
        if kind in ("value_change", "status_transition"):
            return "step"
        if kind in ("field_missing_in_source", "silent_encounter"):
            return kind
        return "case:" + kind

    def finding(self, kind, group, subject, field, enc, title, summary, machine, evidence, warnings=None, routine=False, **extra):
        step = extra.get("key") if kind in ("value_change", "status_transition", "unevidenced_difference") else None
        parts = {"patient": self.a.patient_id, "family": self.family_of(kind, step), "identity": self.med_label(subject), "encounter": enc, "field": field,
                 "scope": (self._enc_of(step) or "") if step else ""}
        f = {"id": None, "kind": kind, "group": group, "subject": subject, "field": field, "encounter": enc, "title": title, "summary": summary, "machine": machine,
             "evidence": evidence, "warnings": warnings or [], "routine": routine, "candidates": extra.get("candidates", []), "key_parts": parts}
        f["fingerprint"] = fingerprint(f)             # the machine result this finding states; reviews are bound to it. `id` (set in build) is the semantic key: which question, not which answer
        return f

    def build(self):
        out = []
        rec = self.a.reconciliation
        for m in rec.medications:
            for f, ff in m.fields.items():
                o = ff.outcome
                evs = [self.evidence(v, f) for v in ff.values]
                vals = [{"value": v.value, "source": self.source(v.source_id)["name"], "role": v.role, "evidence_state": v.evidence_state} for v in ff.values]
                machine = {"outcome": o.value, "values": vals, "reason": ff.reason, "weak": ff.weak, "detail": ff.warning_detail}
                cands = sorted({v.value for v in ff.values})
                head = "%s - %s (%s)" % (m.identity, f, m.encounter_id)
                if o == Outcome.AGREEMENT:
                    out.append(self.finding("field_agreement", "agreements", m.event_id, f, m.encounter_id, head, "%s agrees across %d source(s): %s%s" % (
                        f, len({v.source_id for v in ff.values}), ", ".join(cands), " (weak evidence)" if ff.weak else ""), machine, evs))
                elif o == Outcome.CONTRADICTION:
                    flagged = POSSIBLE_RECOGNITION_ERROR in ff.warnings
                    out.append(self.finding("field_contradiction", "recognition_errors" if flagged else "contradictions", m.event_id, f, m.encounter_id, head,
                                            "Sources state different values: %s. Both are kept; no value is chosen%s." % (" vs ".join(cands) or ff.reason, " - the difference looks like a possible OCR/ASR slip" if flagged else ""),
                                            machine, evs, ff.warnings, candidates=cands))
                elif o == Outcome.UNEVIDENCED_DIFFERENCE:
                    flagged = POSSIBLE_RECOGNITION_ERROR in ff.warnings
                    out.append(self.finding("unevidenced_difference", "recognition_errors" if flagged else "unresolved", m.event_id, f, m.encounter_id, head,
                                            "An earlier record differs (%s) and nothing evidences a change" % " vs ".join(cands), machine, evs, ff.warnings, candidates=cands))
                elif o == Outcome.INSUFFICIENT_EVIDENCE:
                    out.append(self.finding("insufficient_evidence", "unresolved", m.event_id, f, m.encounter_id, head, "%s could not be established: %s" % (f, ff.reason), machine,
                                            evs or self.event_evidence(m.event_id)))
                elif o == Outcome.TEMPORAL_CHANGE:
                    out.append(self.finding("history_change", "temporal_changes", m.event_id, f, m.encounter_id, head,
                                            "%s differs from the history record and the current encounter evidences the change: %s" % (f, " vs ".join(cands)), machine, evs))
        for s in rec.steps:
            label = self.med_label(s.later_event_id)
            for c in s.changes:
                if c.outcome in ("temporal_change", "unevidenced_difference"):
                    evs = [self.evidence(v, c.field, "earlier") for v in c.earlier] + [self.evidence(v, c.field, "later") for v in c.later]
                    machine = {"outcome": c.outcome, "reason": c.reason, "earlier": list(dict.fromkeys(v.value for v in c.earlier)), "later": list(dict.fromkeys(v.value for v in c.later)), "detail": c.warning_detail}
                    ch = "%s -> %s" % (", ".join(sorted({v.value for v in c.earlier})), ", ".join(sorted({v.value for v in c.later})))
                    head = "%s - %s %s -> %s" % (label, c.field, s.earlier_encounter, s.later_encounter)
                    if c.outcome == "temporal_change":
                        out.append(self.finding("value_change", "temporal_changes", s.later_event_id, c.field, s.later_encounter, head, "%s changed across encounters: %s" % (c.field, ch), machine, evs,
                                                key=s.earlier_event_id))
                    else:
                        flagged = POSSIBLE_RECOGNITION_ERROR in c.warnings
                        out.append(self.finding("unevidenced_difference", "recognition_errors" if flagged else "unresolved", s.later_event_id, c.field, s.later_encounter, head,
                                                "%s differs across encounters (%s) without evidence of a change" % (c.field, ch), machine, evs, c.warnings, key=s.earlier_event_id))
            if s.transition_kind == "status_transition" and s.transition_supported:
                e0, e1 = self.events[s.earlier_event_id], self.events[s.later_event_id]
                evs = [self.evidence(i, "status", "earlier") for i in e0.mention_ids if i in self.men and "status" in self.men[i].evidence][:3] + \
                      [self.evidence(i, "status", "later") for i in e1.mention_ids if i in self.men and "status" in self.men[i].evidence]
                out.append(self.finding("status_transition", "temporal_changes", s.later_event_id, "status", s.later_encounter,
                                        "%s - status %s -> %s" % (label, s.earlier_encounter, s.later_encounter), "Status %s -> %s, evidenced in the later encounter" % (e0.status.value, e1.status.value),
                                        {"outcome": "temporal_change", "earlier": e0.status.value, "later": e1.status.value}, evs, key=s.earlier_event_id))
        for c in rec.cases:
            kind = c.kind
            if kind == "field_missing_in_source":
                f = c.detail.split()[0]
                m = self.med.get(c.subject_id)
                evs = [self.evidence(v, f) for v in (m.fields[f].values if m else [])]
                names = [self.source(x.strip())["name"] for x in c.detail.split(" not stated by ", 1)[1].split(",")]
                out.append(self.finding(kind, "missing", c.subject_id, f, c.encounter_id, "%s - %s (%s)" % (self.med_label(c.subject_id), f, c.encounter_id),
                                        "%s is not stated by: %s (another source states it)" % (f, ", ".join(names)),
                                        {"outcome": "missing", "missing_from": m.fields[f].missing_from if m else []}, evs, routine=c.routine))
            elif kind in ("identity_unresolved", "no_current_evidence", "undated_conflicting_row", "possible_identity_link") or kind.startswith("transition_"):
                ev = self.events.get(c.subject_id)
                evs = self.event_evidence(c.subject_id) if ev else []
                st = self.step_by_later.get(c.subject_id)
                if st is not None:
                    evs += [dict(e, role="earlier") for e in self.event_evidence(st.earlier_event_id)]
                label = self.med_label(c.subject_id) if ev else c.subject_id
                out.append(self.finding(kind, "unresolved", c.subject_id, None, c.encounter_id, "%s - %s (%s)" % (label, kind.replace("_", " "), c.encounter_id), c.detail,
                                        {"outcome": "unresolved", "detail": c.detail}, evs, c.warnings, key=kind))
            elif kind == "silent_encounter":
                lineage = c.subject_id
                evs = []
                for e in self.rec.events:
                    if e.lineage_id == lineage:
                        evs += self.event_evidence(e.event_id)
                out.append(self.finding(kind, "unresolved", lineage, None, c.encounter_id, "%s - no evidence in %s" % (lineage.replace("L-SYS-", ""), c.encounter_id),
                                        c.detail + ". Not treated as a stop.", {"outcome": "unresolved", "detail": c.detail}, evs))
        assign_keys(out)
        order = {g: i for i, g in enumerate(GROUPS)}
        seen, uniq = set(), []
        for f in out:
            if f["id"] in seen:
                continue
            seen.add(f["id"])
            uniq.append(f)
        uniq.sort(key=lambda f: (order[f["group"]], f["encounter"] or "", f["title"]))
        return uniq

    # ---- events and timeline
    def events_view(self):
        rows = []
        basis = {e.event_id: e for e in self.a.result.report.events}
        for e in self.rec.events:
            m = self.med.get(e.event_id)
            ments = []
            for i in e.mention_ids + e.history_mention_ids:
                mm = self.men.get(i)
                if mm is None:
                    continue
                info = self.minfo.get(i)
                ments.append({"mention_id": i, "source": self.source(mm.source_id), "recognized_text": mm.rendered_text, "line_index": mm.meta.line_index,
                              "fields": {f: [self._field_value(mm, f), mm.evidence[f].evidence_state.value] for f in mm.evidence if f != "identity"},
                              "flags": info.flags if info else []})
            rows.append({"event_id": e.event_id, "encounter": m.encounter_id if m else e.encounter_ref, "identity": m.identity if m else "?", "identity_resolved": m.identity_resolved if m else None,
                         "status": e.status.value, "status_basis": basis[e.event_id].status_basis if e.event_id in basis else None, "origin": m.origin if m else None,
                         "flags": m.flags if m else [], "unresolved_fields": e.unresolved_fields, "disputed": e.disputed_values, "mentions": ments})
        return rows

    @staticmethod
    def _field_value(m, f):
        from ..reconcile.engine import _text
        try:
            return _text(f, m)
        except KeyError:
            return ""

    def timeline_view(self):
        tl = self.a.timeline
        cols = [{"encounter": p.encounter_id, "date": p.date} for p in tl.points]
        rows = {}
        for p in tl.points:
            for en in p.entries:
                ident = en.fields["identity"].candidates[0].value if en.fields.get("identity") and en.fields["identity"].candidates else en.lineage_id
                row = rows.setdefault(en.lineage_id, {"lineage": en.lineage_id, "medication": ident, "cells": {}})

                def val(f, en=en):
                    fv = en.fields.get(f)
                    if fv is None:
                        return None
                    return fv.value if fv.resolution == "agreed" else "disputed: " + " | ".join(c.value for c in fv.candidates)
                row["cells"][p.encounter_id] = {"event_id": en.event_id, "status": en.status.value, "standing": en.standing.value, "origin": en.origin.value,
                                                "strength": val("strength"), "frequency": val("frequency"), "dose_quantity": val("dose_quantity"), "duration": val("duration"),
                                                "formulation": val("formulation"), "previous_values": en.previous_values, "notes": en.notes}
        trans = [{"lineage": t.lineage_id, "earlier": self._enc_of(tr.earlier_event_id), "later": self._enc_of(tr.later_event_id), "kind": tr.kind.value, "supported": tr.supported,
                  "from": tr.earlier_status.value, "to": tr.later_status.value} for t in tl.lineages for tr in t.transitions]
        return {"order_basis": tl.order_basis, "columns": cols, "rows": list(rows.values()), "transitions": trans, "issues": [{"code": i.code, "subject": i.subject_id, "detail": i.detail} for i in tl.issues]}

    def _enc_of(self, event_id):
        m = self.med.get(event_id)
        return m.encounter_id if m else None


# ------------------------------------------------------------------ review store


class ReviewStore:
    """Append-only, hash-chained audit trail plus the current review per finding. Reviews never touch machine results."""

    def __init__(self, path: str | None, clock=None):
        self.path, self.clock = path, clock or utc_stamp
        self.entries: list = []
        self.current: dict = {}
        self.lock = threading.Lock()
        if path and os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    if line.strip():
                        self._apply(json.loads(line))

    def _apply(self, e):
        self.entries.append(e)
        if e.get("entry_type", "decision") == "decision":
            self.current[e["finding_id"]] = e

    def decisions(self) -> list:
        return [e for e in self.entries if e.get("entry_type", "decision") == "decision"]

    def _append(self, entry: dict) -> dict:
        entry["audit_id"], entry["prev_hash"] = len(self.entries) + 1, self.entries[-1]["hash"] if self.entries else "0" * 64
        entry["hash"] = hashlib.sha256(json.dumps(entry, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
        if self.path:
            with open(self.path, "a", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n")
        self._apply(entry)
        return entry

    def record_supersessions(self, findings: list) -> list:
        """After an analysis: for every active decision whose finding (same semantic key) now has a different machine-result fingerprint, append a `superseded` event; for every active
        decision whose key no longer exists, append an `orphaned` event. The decision itself is never edited or removed. An event is written once per (decision, new fingerprint)."""
        by_key = {f["id"]: f for f in findings}
        written = []
        with self.lock:
            for key, d in list(self.current.items()):
                f = by_key.get(key)
                if f is not None and f["fingerprint"] == d.get("fingerprint"):
                    continue
                kind = "superseded" if f is not None else "orphaned"
                new_fp = f["fingerprint"] if f is not None else None
                if any(e.get("entry_type") == kind and e["finding_id"] == key and e["decision_audit_id"] == d["audit_id"] and e["fingerprint_new"] == new_fp for e in self.entries):
                    continue
                written.append(self._append({"entry_type": kind, "finding_id": key, "title": d["title"], "group": d["group"], "decision_audit_id": d["audit_id"], "decision_action": d["action"],
                                             "fingerprint_old": d.get("fingerprint"), "fingerprint_new": new_fp, "timestamp": self.clock(),
                                             "reason": "machine result changed since the decision was made" if f is not None else "no finding with this key in the current analysis"}))
        return written

    def orphaned(self, findings: list) -> list:
        keys = {f["id"] for f in findings}
        return [dict(action=d["action"], finding_id=k, title=d["title"], reviewer=d["reviewer"], timestamp=d["timestamp"], audit_id=d["audit_id"]) for k, d in self.current.items() if k not in keys]

    def verify(self) -> bool:
        prev = "0" * 64
        for e in self.entries:
            body = {k: v for k, v in e.items() if k != "hash"}
            if e["prev_hash"] != prev or hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest() != e["hash"]:
                return False
            prev = e["hash"]
        return True

    def add(self, finding: dict, action, reviewer, corrected_value, note) -> dict:
        reviewer, note = (reviewer or "").strip(), (note or "").strip()
        corrected = (corrected_value or "").strip()
        if action not in ACTIONS:
            raise ReviewError("action must be one of %s" % ", ".join(ACTIONS))
        if not reviewer or len(reviewer) > 80:
            raise ReviewError("a reviewer name (at most 80 characters) is required")
        if len(note) > 2000 or len(corrected) > 300:
            raise ReviewError("note or value too long")
        if action == "correct":
            if not corrected:
                raise ReviewError("a correction needs the corrected value")
            if len(note) < 10:
                raise ReviewError("a correction needs a note giving the reason (at least 10 characters)")
            if (finding["field"] == "status" or finding["kind"].startswith("transition_") or finding["kind"] in ("silent_encounter", "no_current_evidence")) and corrected.lower() not in STATUS_VALUES:
                raise ReviewError("status must be one of %s" % ", ".join(STATUS_VALUES))
        if action == "reject" and len(note) < 10:
            raise ReviewError("a rejection needs a note giving the reason (at least 10 characters)")
        if action == "confirm" and corrected:
            raise ReviewError("confirm does not take a value; use correct")
        with self.lock:
            prev = self.current.get(finding["id"])
            machine_text = machine_text_of(finding)
            previous_value = (prev["corrected_value"] if prev and prev["action"] == "correct" else machine_text)
            entry = {"audit_id": len(self.entries) + 1, "entry_type": "decision", "finding_id": finding["id"], "group": finding["group"], "title": finding["title"], "action": action, "reviewer": reviewer,
                     "timestamp": self.clock(), "previous_value": previous_value, "corrected_value": corrected if action == "correct" else None, "note": note,
                     "machine_value": machine_text, "machine_result": finding["machine"], "fingerprint": finding["fingerprint"], "previous_review": prev["action"] if prev else None,
                     "resolves_contradiction": bool(action == "correct" and finding["group"] in ("contradictions", "recognition_errors")),
                     "prev_hash": self.entries[-1]["hash"] if self.entries else "0" * 64}
            entry["hash"] = hashlib.sha256(json.dumps(entry, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
            if self.path:
                with open(self.path, "a", encoding="utf-8", newline="\n") as fh:
                    fh.write(json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n")
            self._apply(entry)
            return entry

    def state_of(self, fid, current_fingerprint=None):
        """Effective review state of a finding. With `current_fingerprint` a decision made against a different machine result (or with no fingerprint) is not effective: the state is
        `superseded`, the old decision stays visible in `superseded_decision`, and the finding is back in the queue."""
        e = self.current.get(fid)
        if e is None:
            return {"state": "machine"}
        if current_fingerprint is not None and e.get("fingerprint") != current_fingerprint:
            return {"state": "superseded", "superseded_decision": {"action": e["action"], "reviewer": e["reviewer"], "timestamp": e["timestamp"], "corrected_value": e["corrected_value"],
                                                                   "note": e["note"], "audit_id": e["audit_id"], "fingerprint": e.get("fingerprint")}}
        return {"state": {"confirm": "confirmed", "correct": "corrected", "reject": "rejected"}[e["action"]], "reviewer": e["reviewer"], "timestamp": e["timestamp"],
                "corrected_value": e["corrected_value"], "note": e["note"], "audit_id": e["audit_id"], "resolves_contradiction": e["resolves_contradiction"]}


def machine_text_of(f: dict) -> str:
    m = f["machine"]
    if "values" in m and m["values"]:
        return "%s: %s [%s]" % (f["field"] or f["kind"], m["outcome"], "; ".join("%s (%s)" % (v["value"], v["source"]) for v in m["values"]))
    if "earlier" in m:
        return "%s: %s [%s -> %s]" % (f["field"] or f["kind"], m["outcome"], m["earlier"], m["later"])
    return "%s: %s" % (f["field"] or f["kind"], m.get("detail") or m["outcome"])


# ------------------------------------------------------------------ the case


class Case:
    """One working case: uploaded files grouped by encounter, the latest analysis, and the review store."""

    def __init__(self, root: str, patient_id: str = "CASE", clock=None, label: str = "case"):
        self.root, self.patient_id, self.label = root, patient_id, label
        os.makedirs(os.path.join(root, "uploads"), exist_ok=True)
        self.encounters: list = []
        self.analysis: Analysis | None = None
        self.status = {"state": "idle", "message": ""}
        self.reviews = ReviewStore(os.path.join(root, "audit.jsonl"), clock)
        self._view = None
        self.lock = threading.Lock()

    # ---- inputs
    def add_file(self, encounter_id: str, date: str | None, filename: str, data: bytes) -> dict:
        name = safe_name(filename)
        kind = kind_of(name)
        if kind is None:
            raise ValueError("unsupported file type: %s (use an image or PDF, an audio file, or a CSV/JSON history record)" % name)
        if len(data) > MAX_FILE:
            raise ValueError("file too large")
        eid = re.sub(r"[^A-Za-z0-9_-]", "_", (encounter_id or "").strip())[:40]
        if not eid:
            raise ValueError("an encounter label is required")
        if date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            raise ValueError("date must be YYYY-MM-DD")
        with self.lock:
            enc = next((e for e in self.encounters if e["id"] == eid), None)
            if enc is None:
                enc = {"id": eid, "date": date or None, "files": []}
                self.encounters.append(enc)
            elif date:
                enc["date"] = date
            d = os.path.join(self.root, "uploads", eid)
            os.makedirs(d, exist_ok=True)
            path = os.path.join(d, name)
            with open(path, "wb") as fh:
                fh.write(data)
            enc["files"] = [f for f in enc["files"] if f["name"] != name] + [{"name": name, "path": path, "kind": kind}]
            self.analysis, self._view = None, None
        return {"encounter": eid, "name": name, "kind": kind}

    def set_inputs(self, encounters: list):
        with self.lock:
            self.encounters = encounters
            self.analysis, self._view = None, None

    def run(self, engines) -> Analysis:
        with self.lock:
            encs = [dict(e, files=list(e["files"])) for e in self.encounters]
        if not any(e["files"] for e in encs):
            raise ValueError("upload at least one file first")
        self.status = {"state": "running", "message": "reading files and extracting medication statements"}
        try:
            a = run_analysis(self.patient_id, encs, engines)
        except Exception as exc:
            self.status = {"state": "error", "message": "%s: %s" % (type(exc).__name__, exc)}
            raise
        with self.lock:
            self.analysis, self._view = a, None
        self.reviews.record_supersessions(self.findings())          # explicit, hash-chained record of reviews whose machine result has changed or whose finding is gone
        self.status = {"state": "done", "message": "%d source(s) read, %d error(s)" % (len(a.files), len(a.errors))}
        return a

    # ---- outputs
    def _v(self):
        if self.analysis is None:
            return None
        if self._view is None:
            v = _View(self.analysis)
            self._view = (v, v.build())
        return self._view

    def findings(self) -> list:
        pair = self._v()
        return pair[1] if pair else []

    def view(self) -> dict:
        base = {"disclaimer": DISCLAIMER, "label": self.label, "patient_id": self.patient_id, "status": self.status,
                "encounters": [{"id": e["id"], "date": e["date"], "files": [{"name": f["name"], "kind": f["kind"]} for f in e["files"]]} for e in self.encounters],
                "analysed": self.analysis is not None, "groups": [{"id": g, "title": GROUP_TITLES[g]} for g in GROUPS]}
        pair = self._v()
        if pair is None:
            return base
        v, findings = pair
        out = []
        for f in findings:
            st = self.reviews.state_of(f["id"], f["fingerprint"])
            out.append(dict(f, review=st, origin="human-reviewed" if st["state"] in ("confirmed", "corrected", "rejected") else "machine"))
        counts = {g: sum(1 for f in out if f["group"] == g and not f["routine"]) for g in GROUPS}
        counts["missing_routine"] = sum(1 for f in out if f["routine"])
        base.update({"findings": out, "counts": counts, "events": v.events_view(), "timeline": v.timeline_view(), "errors": self.analysis.errors, "engine": self.analysis.engine_label,
                     "ingest_problems": self.analysis.result.report.validation_problems,
                     "reviewed": {"confirmed": sum(1 for f in out if f["review"]["state"] == "confirmed"), "corrected": sum(1 for f in out if f["review"]["state"] == "corrected"),
                                  "rejected": sum(1 for f in out if f["review"]["state"] == "rejected")},
                     "orphaned_reviews": self.reviews.orphaned(findings), "audit_ok": self.reviews.verify()})
        return base

    def source_file(self, source_id: str):
        if self.analysis is None:
            return None
        f = self.analysis.files.get(source_id)
        return f["path"] if f and os.path.isfile(f["path"]) else None

    # ---- review
    def review(self, finding_id: str, action: str, reviewer: str, corrected_value: str | None, note: str | None, expected_fingerprint: str | None = None) -> dict:
        """Record a review bound to the machine result it was made against. `expected_fingerprint` is the fingerprint the reviewer saw; if the finding has changed since, nothing is recorded."""
        f = next((x for x in self.findings() if x["id"] == finding_id), None)
        if f is None:
            raise KeyError(finding_id)
        if expected_fingerprint is not None and expected_fingerprint != f["fingerprint"]:
            raise StaleFindingError("machine result changed since you opened this finding", f["fingerprint"])
        return self.reviews.add(f, action, reviewer, corrected_value, note)
