import json
import struct
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from rocksmith_cdlc_generator import adaptive_native_export as m
from rocksmith_cdlc_generator.adaptive_library import AdaptiveLibraryCandidate
from rocksmith_cdlc_generator.hashing import sha256_file
from rocksmith_cdlc_generator.install_write_guard import GameInstallWriteError
from rocksmith_cdlc_generator.cli import build_parser
from tests.test_adaptive_library_charts import xml


def setup_source(tmp_path,monkeypatch,*,cents=0):
    live=tmp_path/"CustomGame";live.mkdir()
    source=live/"song_p.psarc";source.write_bytes(b"fixture package")
    def inspect(p,*,workspace_root,**kw):
        copy=workspace_root/"private_p.psarc"
        copy.write_bytes(p.read_bytes())
        return AdaptiveLibraryCandidate(source_sha256=sha256_file(p),private_copy=copy,
                                        available_roles=("rhythm",))
    def extract(candidate,*,destination,**kw):
        destination.mkdir()
        chart=destination/"source.xml"
        chart.write_text(xml().replace('<ebeat time="0.5"/>','<ebeat time="0.5" measure="0"/>')
                         .replace('</song>','<events><event time="0.5" code="TS:3/4"/></events></song>'))
        fmt=struct.pack("<HHIIHH",0xffff,2,44100,0,0,0)
        chunk=b"fmt "+struct.pack("<I",len(fmt))+fmt
        wav=b"RIFF"+struct.pack("<I",len(chunk)+4)+b"WAVE"+chunk
        audio=destination/"original.wem";audio.write_bytes(wav)
        preview=destination/"preview.wem";preview.write_bytes(wav)
        cover=destination/"cover.dds";cover.write_bytes(b"DDS synthetic")
        return dict(main=str(audio),preview=str(preview),cover=str(cover),chartXml=str(chart),
                    centOffset=cents,songLength=3.0,artist="Original Fixture",title="Fixture",album="Original",year=2020)
    monkeypatch.setattr(m,"inspect_library_candidate",inspect)
    monkeypatch.setattr(m,"extract_native_backing",extract)
    return source,live


@pytest.mark.parametrize("mode",["Cowboy chords","CAGED rhythm","Bass roots","Bass chord tones"])
def test_native_stage_preserves_source_and_assets(tmp_path,monkeypatch,mode):
    source,live=setup_source(tmp_path,monkeypatch)
    before=sha256_file(source)
    out=m.stage_native_variant(source,rocksmith_root=live,output_root=tmp_path/"out",source_role="rhythm",mode=mode)
    receipt=json.loads((out.parent/"adaptive_export.json").read_text())
    assert receipt["native_audio_reused"] and not receipt["package_ready"]
    assert len(receipt["assets"])==4 and all(sha256_file(out.parent/a["file"])==a["sha256"] for a in receipt["assets"])
    root=ET.parse(out.parent/receipt["xml"]).getroot()
    assert [n.get("time") for n in root.findall("ebeats/ebeat")]==["0.5","1.0","1.5"]
    assert root.find("ebeats/ebeat").get("measure")=="0"
    assert root.find("events/event").get("code")=="TS:3/4"
    assert sha256_file(source)==before


def test_native_stage_rejects_custom_install_and_nonzero_cent_offset(tmp_path,monkeypatch):
    source,live=setup_source(tmp_path,monkeypatch,cents=10)
    with pytest.raises(GameInstallWriteError):
        m.stage_native_variant(source,rocksmith_root=live,output_root=live/"dlc",source_role="rhythm",mode="Cowboy chords")
    with pytest.raises(ValueError,match="pitch offset"):
        m.stage_native_variant(source,rocksmith_root=live,output_root=tmp_path/"out",source_role="rhythm",mode="Cowboy chords")
    assert not (live/"dlc").exists() and not (tmp_path/"out").exists()


def test_native_stage_cli():
    args=build_parser().parse_args(["stage-adaptive-library","song_p.psarc","--rocksmith-root","live",
                                    "--output","private","--mode","Cowboy chords"])
    assert args.source_role=="rhythm" and args.output==Path("private")
