import pytest
from rocksmith_cdlc_generator import adaptive_library_charts as m
from rocksmith_cdlc_generator.psarc_import import PsarcImportError

def xml(capo=0):
    tuning=" ".join(f'string{i}="0"' for i in range(6))
    frets=" ".join(f'fret{i}="{f+capo if f>=0 else f}"' for i,f in enumerate((-1,3,2,0,1,0)))
    return f'<song><arrangement>Rhythm</arrangement><tuning {tuning}/><capo>{capo}</capo><ebeats><ebeat time="0.5"/><ebeat time="1.0"/><ebeat time="1.5"/></ebeats><chordTemplates><chordTemplate {frets}/></chordTemplates><levels><level difficulty="0"><notes><note time="2.0" string="5" fret="0" sustain="0"/></notes><chords><chord time="1.0" chordId="0" sustain="0.5"><chordNote string="1" fret="3" time="1.0" sustain="0.25"/></chord></chords></level></levels></song>'

def parse(tmp_path,text):
    path=tmp_path/"chart.xml"
    path.write_text(text,encoding="utf-8")
    return m.parse_library_chart(path,package_sha256="a"*64)

@pytest.mark.parametrize("capo",[0,2])
def test_native_times_and_pitch(tmp_path,capo):
    c=parse(tmp_path,xml(capo))
    assert c.role=="rhythm" and c.capo==capo and c.candidate_only
    assert c.beat_times==(0.5,1.0,1.5)
    assert c.notes[0].time==2.0 and c.notes[0].sustain==0
    chord=c.chords[0]
    assert chord.time==1.0 and chord.sustain==0.5
    assert [n.fret for n in chord.members]==[3,2,0,1,0]
    assert {n.midi%12 for n in chord.members}=={capo%12,(4+capo)%12,(7+capo)%12}
    assert chord.members[0].sustain==0.25 and chord.members[1].sustain==0.5

def test_missing_sustain(tmp_path):
    c=parse(tmp_path,xml().replace(' sustain="0.5"','').replace(' sustain="0.25"',''))
    assert c.chords[0].sustain is None
    assert all(n.sustain is None for n in c.chords[0].members)

@pytest.mark.parametrize("old,new",[('chordId="0"','chordId="3"'),('string="1" fret="3"','string="1" fret="2"'),('time="2.0"','time="nan"')])
def test_invalid_chart(tmp_path,old,new):
    with pytest.raises(PsarcImportError):
        parse(tmp_path,xml().replace(old,new))

def test_phrase_maximum(tmp_path):
    s=xml().replace("<levels>",'<phrases><phrase maxDifficulty="0"/><phrase maxDifficulty="2"/></phrases><phraseIterations><phraseIteration time="0" phraseId="0"/><phraseIteration time="2" phraseId="1"/></phraseIterations><levels>').replace("</levels>",'<level difficulty="2"><notes><note time="2.1" string="5" fret="4"/></notes></level></levels>')
    c=parse(tmp_path,s)
    assert c.difficulty_selection=="phrase_maximum"
    assert len(c.chords)==1 and c.notes[0].time==2.1

def test_multiple_levels_without_phrase_map_rejected(tmp_path):
    with pytest.raises(PsarcImportError):
        parse(tmp_path,xml().replace("</levels>",'<level difficulty="2"/></levels>'))

def test_private_bridge_boundary(tmp_path,monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace
    import json
    from rocksmith_cdlc_generator.adaptive_library import AdaptiveLibraryCandidate
    from rocksmith_cdlc_generator.local_psarc_workspace import sha256_file
    live=tmp_path/"live";live.mkdir()
    workspace=tmp_path/"private";workspace.mkdir()
    package=workspace/"song_p.psarc";package.write_bytes(b"PSAR synthetic")
    candidate=AdaptiveLibraryCandidate(source_sha256=sha256_file(package),private_copy=package,available_roles=("rhythm",))
    monkeypatch.setattr(m,"inspect_library_candidate",lambda *a,**k:candidate)
    monkeypatch.setattr(m,"_inspect_command",lambda *a:["bridge","inspect",str(package)])
    staging=[]
    def run(command,**kwargs):
        assert command[:3]==["bridge","charts",str(package)]
        folder=Path(command[-1]);staging.append(folder)
        assert folder.is_relative_to(workspace)
        chart=folder/"rhythm.xml";chart.write_text(xml(),encoding="utf-8")
        return SimpleNamespace(stdout=json.dumps({"chartXmlPaths":[str(chart)]}))
    monkeypatch.setattr(m.subprocess,"run",run)
    charts=m.read_library_charts(live/"song_p.psarc",workspace_root=workspace,rocksmith_root=live)
    assert len(charts)==1 and charts[0].role=="rhythm"
    assert not staging[0].exists()
    assert package.read_bytes()==b"PSAR synthetic"
    outside=live/"chart.xml";outside.write_text(xml(),encoding="utf-8")
    monkeypatch.setattr(m.subprocess,"run",lambda *a,**k:SimpleNamespace(stdout=json.dumps({"chartXmlPaths":[str(outside)]})))
    with pytest.raises(PsarcImportError):
        m._read_private_charts(candidate,workspace_root=workspace,rocksmith_root=live)


def test_sparse_template_uses_native_muted_default(tmp_path):
    c=parse(tmp_path,xml().replace('fret0="-1" ',''))
    assert [n.string for n in c.chords[0].members]==[1,2,3,4,5]


def test_zero_length_initial_phrase_has_no_events(tmp_path):
    s=xml().replace("<levels>",'<phrases><phrase maxDifficulty="0"/><phrase maxDifficulty="2"/></phrases><phraseIterations><phraseIteration time="0" phraseId="0"/><phraseIteration time="0" phraseId="1"/></phraseIterations><levels>').replace("</levels>",'<level difficulty="2"><notes><note time="2.1" string="5" fret="4"/></notes></level></levels>')
    c=parse(tmp_path,s)
    assert not c.chords and len(c.notes)==1 and c.notes[0].time==2.1


def test_ambiguous_duplicate_phrase_boundary_rejected(tmp_path):
    s=xml().replace("<levels>",'<phrases><phrase maxDifficulty="0"/><phrase maxDifficulty="2"/></phrases><phraseIterations><phraseIteration time="0" phraseId="0"/><phraseIteration time="1" phraseId="1"/><phraseIteration time="1" phraseId="0"/></phraseIterations><levels>').replace("</levels>",'<level difficulty="2"/></levels>')
    with pytest.raises(PsarcImportError,match="zero-length"):
        parse(tmp_path,s)


@pytest.mark.parametrize("capo",[0,2,4])
def test_pinned_decoder_absolute_chord_frets(tmp_path,capo):
    authored=parse(tmp_path,xml(capo))
    path=tmp_path/"decoded.xml"
    path.write_text(xml(capo).replace('string="1" fret="3"',f'string="1" fret="{3+capo}"'))
    decoded=m.parse_library_chart(path,package_sha256="a"*64,bridge_decoded=True)
    assert decoded.chords==authored.chords and decoded.notes==authored.notes
    if capo:
        with pytest.raises(PsarcImportError,match="disagrees"):
            m.parse_library_chart(path,package_sha256="a"*64)
        path.write_text(xml(capo))
        with pytest.raises(PsarcImportError,match="absolute template"):
            m.parse_library_chart(path,package_sha256="a"*64,bridge_decoded=True)
