import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from rocksmith_cdlc_generator import adaptive_native_backing as m
from rocksmith_cdlc_generator.adaptive_library import AdaptiveLibraryCandidate
from rocksmith_cdlc_generator.hashing import sha256_file

def fixture(tmp_path):
    source=tmp_path/"source"/"test_p.psarc";source.parent.mkdir();source.write_bytes(b"fixture")
    return AdaptiveLibraryCandidate(source_sha256=sha256_file(source),private_copy=source,available_roles=("rhythm",))

def test_native_backing_fixed_private_outputs(tmp_path,monkeypatch):
    c=fixture(tmp_path)
    monkeypatch.setattr(m,"_inspect_command",lambda *a:["bridge","inspect",str(c.private_copy)])
    def run(cmd,**kw):
        assert cmd[:3]==["bridge","backing",str(c.private_copy)] and cmd[-1]=="rhythm"
        d=Path(cmd[-2]); paths={}
        for key,name,payload in (("main","original.wem",b"RIFF0000WAVE"),
            ("preview","preview.wem",b"RIFF0000WAVE"),("cover","cover.dds",b"DDS "),
            ("chartXml","source.xml",b"<song/>")):
            p=d/name;p.write_bytes(payload);paths[key]=str(p)
        return SimpleNamespace(stdout=json.dumps(paths))
    monkeypatch.setattr(m.subprocess,"run",run)
    result=m.extract_native_backing(c,source_role="rhythm",destination=tmp_path/"out")
    assert Path(result["main"]).read_bytes()==b"RIFF0000WAVE"
    assert sha256_file(c.private_copy)==c.source_sha256
    with pytest.raises(ValueError,match="empty"):
        m.extract_native_backing(c,source_role="rhythm",destination=tmp_path/"out")

def test_native_backing_rejects_unavailable_role_and_escape(tmp_path,monkeypatch):
    c=fixture(tmp_path)
    with pytest.raises(ValueError,match="unavailable"):
        m.extract_native_backing(c,source_role="bass",destination=tmp_path/"out")
    monkeypatch.setattr(m,"_inspect_command",lambda *a:["bridge","inspect",str(c.private_copy)])
    monkeypatch.setattr(m.subprocess,"run",lambda *a,**k:
        SimpleNamespace(stdout=json.dumps({"main":str(c.private_copy)})))
    with pytest.raises(ValueError,match="unexpected"):
        m.extract_native_backing(c,source_role="rhythm",destination=tmp_path/"out")
