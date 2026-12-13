from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from tests.fixtures.eof.generate_fhp_experiment import generate_hand_position_score, CASES
from rocksmith_cdlc_generator.eof_fhp_experiment import inspect_reference_anchors
from rocksmith_cdlc_generator.guitarpro_import import import_guitarpro
from rocksmith_cdlc_generator.hashing import sha256_file


def fixture(tmp_path,role):
    score=tmp_path/f"{role}.gp5"
    generate_hand_position_score(score,role)
    track=import_guitarpro(score,track_index=0,instrument=role).tracks[0]
    # Synthetic observation to exercise the comparison, NOT an EOF export.
    root=ET.Element("song")
    ET.SubElement(root,"arrangement").text=role.title()
    ET.SubElement(root,"tuning",{f"string{i}":"0" for i in range(6)})
    ET.SubElement(root,"capo").text="0"
    beats=ET.SubElement(root,"ebeats")
    for t in (0,.5,1,1.5,2):
        ET.SubElement(beats,"ebeat",{"time":str(t)})
    level=ET.SubElement(ET.SubElement(root,"levels"),"level",{"difficulty":"0"})
    notes=ET.SubElement(level,"notes")
    for n in track.notes:
        ET.SubElement(notes,"note",{"time":str(n.start_seconds),"sustain":str(n.duration_seconds),
            "string":str(n.string_index),"fret":str(n.fret)})
    anchors=ET.SubElement(level,"anchors")
    ET.SubElement(anchors,"anchor",{"time":"0","fret":"1","width":"4"})
    ET.SubElement(anchors,"anchor",{"time":"1","fret":"9","width":"4"})
    xml=tmp_path/"synthetic.xml"
    ET.ElementTree(root).write(xml)
    return score,xml,track


def inspect(score,xml,role):
    return inspect_reference_anchors(score,xml,role=role,track_index=0,
        reference_version="synthetic-not-EOF",reference_binary_sha256="a"*64)


@pytest.mark.parametrize("role",list(CASES))
def test_reference_experiment_keeps_provenance_and_reports_coverage(tmp_path,role):
    score,xml,track=fixture(tmp_path,role)
    before=(sha256_file(score),sha256_file(xml))
    r=inspect(score,xml,role)
    assert r["review_state"]=="manual-review-pending" and not r["authority"]
    assert (r["score_sha256"],r["xml_sha256"])==before
    assert len(r["events"])==len(track.notes) and r["ambiguous_event_count"]>0
    assert r["uncovered_event_count"]>0
    assert all(e["source_position_unchanged"] for e in r["events"])
    assert (sha256_file(score),sha256_file(xml))==before
    if role!="rhythm":
        assert any(n.slide_target_fret==12 for n in track.notes)


@pytest.mark.parametrize("fault",["pitch","time","missing","anchor"])
def test_bad_reference_fails(tmp_path,fault):
    score,xml,_=fixture(tmp_path,"lead")
    r=ET.parse(xml)
    level=r.find("levels/level")
    n=level.find("notes/note")
    if fault=="pitch": n.set("fret","1")
    elif fault=="time": n.set("time","0.05")
    elif fault=="missing": level.find("notes").remove(n)
    else: level.find("anchors").clear()
    r.write(xml)
    with pytest.raises(ValueError):
        inspect(score,xml,"lead")
