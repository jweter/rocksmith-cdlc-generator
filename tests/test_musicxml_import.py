from __future__ import annotations

from pathlib import Path
from zipfile import ZipFile

import pytest

from rocksmith_cdlc_generator.musicxml_import import import_musicxml, import_project_musicxml
from rocksmith_cdlc_generator.source_import import ImportedSource, SourceTrustClass


BASS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <part-list>
    <score-part id="P1"><part-name>Drums</part-name><midi-instrument id="P1-I1"><midi-program>1</midi-program></midi-instrument></score-part>
    <score-part id="P2"><part-name>Electric Bass</part-name><midi-instrument id="P2-I1"><midi-program>34</midi-program></midi-instrument></score-part>
  </part-list>
  <part id="P1">
    <measure number="1"><attributes><divisions>4</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes><note><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration></note></measure>
  </part>
  <part id="P2">
    <measure number="1">
      <attributes>
        <divisions>4</divisions><time><beats>4</beats><beat-type>4</beat-type></time>
        <staff-details>
          <staff-tuning line="1"><tuning-step>E</tuning-step><tuning-octave>1</tuning-octave></staff-tuning>
          <staff-tuning line="2"><tuning-step>A</tuning-step><tuning-octave>1</tuning-octave></staff-tuning>
          <staff-tuning line="3"><tuning-step>D</tuning-step><tuning-octave>2</tuning-octave></staff-tuning>
          <staff-tuning line="4"><tuning-step>G</tuning-step><tuning-octave>2</tuning-octave></staff-tuning>
        </staff-details>
      </attributes>
      <direction><sound tempo="120"/></direction>
      <note>
        <pitch><step>G</step><octave>1</octave></pitch><duration>4</duration>
        <notations><technical><string>4</string><fret>3</fret><hammer-on type="start">H</hammer-on></technical></notations>
      </note>
      <note><pitch><step>A</step><octave>1</octave></pitch><duration>4</duration><tie type="start"/><notations><technical><string>3</string><fret>0</fret></technical></notations></note>
      <direction><sound tempo="60"/></direction>
      <note><pitch><step>B</step><octave>1</octave></pitch><duration>4</duration><notations><technical><string>3</string><fret>2</fret></technical></notations></note>
    </measure>
  </part>
</score-partwise>
"""


GUITAR_XML = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <part-list>
    <score-part id="P1"><part-name>Rhythm Guitar</part-name><midi-instrument id="P1-I1"><midi-program>28</midi-program></midi-instrument></score-part>
    <score-part id="P2"><part-name>Lead Guitar</part-name><midi-instrument id="P2-I1"><midi-program>30</midi-program></midi-instrument></score-part>
  </part-list>
  <part id="P1">
    <measure number="1">
      <attributes><divisions>4</divisions><staff-details>
        <staff-tuning line="1"><tuning-step>E</tuning-step><tuning-octave>2</tuning-octave></staff-tuning>
        <staff-tuning line="2"><tuning-step>A</tuning-step><tuning-octave>2</tuning-octave></staff-tuning>
        <staff-tuning line="3"><tuning-step>D</tuning-step><tuning-octave>3</tuning-octave></staff-tuning>
        <staff-tuning line="4"><tuning-step>G</tuning-step><tuning-octave>3</tuning-octave></staff-tuning>
        <staff-tuning line="5"><tuning-step>B</tuning-step><tuning-octave>3</tuning-octave></staff-tuning>
        <staff-tuning line="6"><tuning-step>E</tuning-step><tuning-octave>4</tuning-octave></staff-tuning>
      </staff-details></attributes>
      <direction><sound tempo="120"/></direction>
      <note><pitch><step>G</step><octave>2</octave></pitch><duration>4</duration><notations><technical><string>6</string><fret>3</fret></technical></notations></note>
      <note><chord/><pitch><step>C</step><octave>3</octave></pitch><duration>4</duration><notations><technical><string>5</string><fret>3</fret></technical></notations></note>
      <note><chord/><pitch><step>G</step><octave>3</octave></pitch><duration>4</duration><notations><technical><string>4</string><fret>5</fret></technical></notations></note>
    </measure>
  </part>
  <part id="P2">
    <measure number="1">
      <attributes><divisions>4</divisions><staff-details>
        <staff-tuning line="1"><tuning-step>E</tuning-step><tuning-octave>2</tuning-octave></staff-tuning>
        <staff-tuning line="2"><tuning-step>A</tuning-step><tuning-octave>2</tuning-octave></staff-tuning>
        <staff-tuning line="3"><tuning-step>D</tuning-step><tuning-octave>3</tuning-octave></staff-tuning>
        <staff-tuning line="4"><tuning-step>G</tuning-step><tuning-octave>3</tuning-octave></staff-tuning>
        <staff-tuning line="5"><tuning-step>B</tuning-step><tuning-octave>3</tuning-octave></staff-tuning>
        <staff-tuning line="6"><tuning-step>E</tuning-step><tuning-octave>4</tuning-octave></staff-tuning>
      </staff-details></attributes>
      <direction><sound tempo="120"/></direction>
      <note><pitch><step>E</step><octave>4</octave></pitch><duration>4</duration><notations><technical><string>1</string><fret>0</fret><bend><bend-alter>1</bend-alter></bend></technical></notations></note>
    </measure>
  </part>
</score-partwise>
"""


def test_import_musicxml_selects_bass_and_preserves_tab_and_tempo(tmp_path: Path) -> None:
    path = tmp_path / "song.musicxml"
    path.write_text(BASS_XML, encoding="utf-8")
    imported = import_musicxml(path)
    track = imported.tracks[0]
    assert track.instrument == "bass"
    assert track.name == "Electric Bass"
    assert track.tuning_midi == [28, 33, 38, 43]
    assert track.program_numbers == [34]
    assert [note.midi for note in track.notes] == [31, 33, 35]
    assert [(note.string_index, note.fret) for note in track.notes] == [(0, 3), (1, 0), (1, 2)]
    assert "hammer_on" in track.notes[0].techniques
    assert "tie_start" in track.notes[1].techniques
    assert all(note.trust_class == SourceTrustClass.symbolic_unverified for note in track.notes)
    assert [round(note.start_seconds, 3) for note in track.notes] == [0.0, 0.5, 1.0]
    assert [round(note.duration_seconds, 3) for note in track.notes] == [0.5, 0.5, 1.0]
    assert [event.bpm for event in imported.tempo_events] == [120.0, 60.0]
    assert imported.time_signatures[0].numerator == 4
    assert imported.time_signatures[0].denominator == 4


def test_musicxml_selects_lead_and_rhythm_and_preserves_chord_onsets(tmp_path: Path) -> None:
    path = tmp_path / "guitars.musicxml"
    path.write_text(GUITAR_XML, encoding="utf-8")

    rhythm = import_musicxml(path, instrument="rhythm").tracks[0]
    lead = import_musicxml(path, instrument="lead").tracks[0]

    assert rhythm.instrument == "rhythm"
    assert rhythm.name == "Rhythm Guitar"
    assert rhythm.tuning_midi == [40, 45, 50, 55, 59, 64]
    assert [(note.string_index, note.fret) for note in rhythm.notes] == [(0, 3), (1, 3), (2, 5)]
    assert len({note.start_seconds for note in rhythm.notes}) == 1

    assert lead.instrument == "lead"
    assert lead.name == "Lead Guitar"
    assert lead.notes[0].string_index == 5
    assert lead.notes[0].fret == 0
    assert "bend" in lead.notes[0].techniques


def test_musicxml_part_selection_refuses_ambiguous_bass_parts(tmp_path: Path) -> None:
    xml = """<score-partwise version="4.0"><part-list>
    <score-part id="P1"><part-name>Bass A</part-name><midi-instrument id="a"><midi-program>34</midi-program></midi-instrument></score-part>
    <score-part id="P2"><part-name>Bass B</part-name><midi-instrument id="b"><midi-program>34</midi-program></midi-instrument></score-part>
    </part-list>
    <part id="P1"><measure number="1"><attributes><divisions>1</divisions></attributes><note><pitch><step>E</step><octave>1</octave></pitch><duration>1</duration></note></measure></part>
    <part id="P2"><measure number="1"><attributes><divisions>1</divisions></attributes><note><pitch><step>A</step><octave>1</octave></pitch><duration>1</duration></note></measure></part>
    </score-partwise>"""
    path = tmp_path / "ambiguous.xml"
    path.write_text(xml, encoding="utf-8")
    with pytest.raises(ValueError, match="ambiguous"):
        import_musicxml(path)
    imported = import_musicxml(path, part_index=1)
    assert imported.tracks[0].source_track_index == 1


def test_import_project_musicxml_writes_neutral_artifact(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    path = tmp_path / "song.musicxml"
    path.write_text(BASS_XML, encoding="utf-8")
    output = import_project_musicxml(project, path)
    loaded = ImportedSource.read_json(output)
    assert output.parent == project / "sources" / "imported"
    assert output.name.startswith("song-")
    assert loaded.provenance.source_type == "musicxml"
    assert loaded.provenance.source_filename == "song.musicxml"
    assert len(loaded.provenance.source_sha256) == 64
    assert loaded.tracks[0].notes[0].fret == 3


def test_import_project_musicxml_names_guitar_artifact_by_role(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    path = tmp_path / "guitars.musicxml"
    path.write_text(GUITAR_XML, encoding="utf-8")
    output = import_project_musicxml(project, path, instrument="lead")
    assert "-lead-" in output.name
    assert ImportedSource.read_json(output).tracks[0].instrument == "lead"


def test_import_compressed_mxl(tmp_path: Path) -> None:
    path = tmp_path / "song.mxl"
    container = """<?xml version="1.0"?><container><rootfiles><rootfile full-path="score.musicxml"/></rootfiles></container>"""
    with ZipFile(path, "w") as archive:
        archive.writestr("META-INF/container.xml", container)
        archive.writestr("score.musicxml", BASS_XML)
    imported = import_musicxml(path)
    assert imported.provenance.source_filename == "song.mxl"
    assert imported.tracks[0].tuning_midi == [28, 33, 38, 43]


def test_missing_tempo_is_explicit_warning(tmp_path: Path) -> None:
    path = tmp_path / "no-tempo.xml"
    path.write_text(BASS_XML.replace('<direction><sound tempo="120"/></direction>', "").replace('<direction><sound tempo="60"/></direction>', ""), encoding="utf-8")
    imported = import_musicxml(path)
    assert any("assumes 120 BPM" in warning for warning in imported.warnings)
    assert imported.tempo_events[0].bpm == 120.0


def test_repeats_are_flagged_not_silently_expanded(tmp_path: Path) -> None:
    xml = BASS_XML.replace('<measure number="1">', '<measure number="1"><barline location="left"><repeat direction="forward"/></barline>', 2)
    path = tmp_path / "repeat.musicxml"
    path.write_text(xml, encoding="utf-8")
    imported = import_musicxml(path)
    assert any("repeat structures" in warning for warning in imported.warnings)


TWO_STAFF_BASS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <part-list>
    <score-part id="P1"><part-name>Electric Bass</part-name><midi-instrument id="P1-I1"><midi-program>34</midi-program></midi-instrument></score-part>
  </part-list>
  <part id="P1">
    <measure number="1">
      <attributes>
        <divisions>4</divisions><time><beats>4</beats><beat-type>4</beat-type></time><staves>2</staves>
        <staff-details number="2">
          <staff-tuning line="1"><tuning-step>E</tuning-step><tuning-octave>1</tuning-octave></staff-tuning>
          <staff-tuning line="2"><tuning-step>A</tuning-step><tuning-octave>1</tuning-octave></staff-tuning>
          <staff-tuning line="3"><tuning-step>D</tuning-step><tuning-octave>2</tuning-octave></staff-tuning>
          <staff-tuning line="4"><tuning-step>G</tuning-step><tuning-octave>2</tuning-octave></staff-tuning>
        </staff-details>
      </attributes>
      <direction><sound tempo="120"/></direction>
      <note><pitch><step>A</step><octave>1</octave></pitch><duration>2</duration><staff>1</staff></note>
      <note><pitch><step>B</step><octave>1</octave></pitch><duration>2</duration><staff>1</staff></note>
      <backup><duration>4</duration></backup>
      <note>
        <pitch><step>A</step><octave>1</octave></pitch><duration>2</duration><staff>2</staff>
        <notations><technical><string>3</string><fret>0</fret></technical></notations>
      </note>
      <note>
        <pitch><step>B</step><octave>1</octave></pitch><duration>2</duration><staff>2</staff>
        <notations><technical><string>3</string><fret>2</fret></technical></notations>
      </note>
    </measure>
  </part>
</score-partwise>
"""


def test_notation_and_tablature_staves_do_not_double_every_note(tmp_path: Path) -> None:
    path = tmp_path / "two_staff.musicxml"
    path.write_text(TWO_STAFF_BASS_XML, encoding="utf-8")
    source = import_musicxml(path)
    notes = source.tracks[0].notes
    assert len(notes) == 2
    assert [(n.midi, n.string_index, n.fret) for n in notes] == [(33, 1, 0), (35, 1, 2)]
    assert any("duplicating tablature-staff notes were dropped" in w for w in source.warnings)


def test_notes_without_a_tablature_twin_are_kept(tmp_path: Path) -> None:
    xml = TWO_STAFF_BASS_XML.replace(
        "<backup><duration>4</duration></backup>",
        "<note><pitch><step>E</step><octave>2</octave></pitch><duration>1</duration><staff>1</staff></note>"
        "<backup><duration>5</duration></backup>",
    )
    path = tmp_path / "two_staff_extra.musicxml"
    path.write_text(xml, encoding="utf-8")
    notes = import_musicxml(path).tracks[0].notes
    assert sorted(n.midi for n in notes) == [33, 35, 40]


def test_a_notation_only_articulation_is_kept_on_the_tablature_twin(tmp_path: Path) -> None:
    xml = TWO_STAFF_BASS_XML.replace(
        "<duration>2</duration><staff>1</staff></note>\n      <note><pitch><step>B</step>",
        "<duration>2</duration><staff>1</staff><notations><articulations><staccato/></articulations></notations></note>\n      <note><pitch><step>B</step>",
        1,
    )
    assert "<staccato/>" in xml
    path = tmp_path / "two_staff_staccato.musicxml"
    path.write_text(xml, encoding="utf-8")
    first, second = import_musicxml(path).tracks[0].notes
    assert (first.midi, first.string_index, first.fret) == (33, 1, 0)
    assert "staccato" in first.techniques
    assert "staccato" not in second.techniques


def _bass_part(measures: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <part-list><score-part id="P1"><part-name>Electric Bass</part-name><midi-instrument id="P1-I1"><midi-program>34</midi-program></midi-instrument></score-part></part-list>
  <part id="P1">{measures}</part>
</score-partwise>
"""


def _note(step: str, duration: int) -> str:
    return f"<note><pitch><step>{step}</step><octave>2</octave></pitch><duration>{duration}</duration></note>"


FOUR_BARS_STATED_ONCE = _bass_part(
    '<measure number="1"><attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>'
    '<direction><sound tempo="120"/></direction>'
    + _note("E", 2) + _note("G", 2) + "</measure>"
    + '<measure number="2">' + _note("A", 1) + _note("B", 1) + _note("C", 2) + "</measure>"
    + '<measure number="3">' + _note("D", 4) + "</measure>"
    + '<measure number="4">' + _note("E", 4) + "</measure>"
)


def test_a_meter_stated_once_still_yields_one_bar_start_per_measure(tmp_path: Path) -> None:
    path = tmp_path / "four_bars.musicxml"
    path.write_text(FOUR_BARS_STATED_ONCE, encoding="utf-8")
    imported = import_musicxml(path)
    # 120 BPM, 4/4 => a bar is exactly 2.0 s; four bars must be four bar starts, not one.
    assert [round(item.time_seconds, 3) for item in imported.time_signatures] == [0.0, 2.0, 4.0, 6.0]
    assert {(item.numerator, item.denominator) for item in imported.time_signatures} == {(4, 4)}


def test_every_imported_note_carries_its_bar_and_beat(tmp_path: Path) -> None:
    path = tmp_path / "four_bars.musicxml"
    path.write_text(FOUR_BARS_STATED_ONCE, encoding="utf-8")
    notes = import_musicxml(path).tracks[0].notes
    assert [(note.measure, note.beat) for note in notes] == [
        (1, 1.0),
        (1, 3.0),
        (2, 1.0),
        (2, 2.0),
        (2, 3.0),
        (3, 1.0),
        (4, 1.0),
    ]


def test_a_mid_song_meter_change_is_followed_in_bars_and_beat_units(tmp_path: Path) -> None:
    xml = _bass_part(
        '<measure number="1"><attributes><divisions>2</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>'
        '<direction><sound tempo="120"/></direction>'
        + _note("E", 8) + "</measure>"
        + '<measure number="2"><attributes><time><beats>6</beats><beat-type>8</beat-type></time></attributes>'
        + _note("A", 2) + _note("B", 2) + _note("C", 2) + "</measure>"
        + '<measure number="3">' + _note("D", 6) + "</measure>"
    )
    path = tmp_path / "meter_change.musicxml"
    path.write_text(xml, encoding="utf-8")
    imported = import_musicxml(path)
    assert [(item.numerator, item.denominator) for item in imported.time_signatures] == [
        (4, 4),
        (6, 8),
        (6, 8),
    ]
    # In 6/8 the beat unit is the eighth note, so a quarter-note step is two beats.
    assert [(note.measure, note.beat) for note in imported.tracks[0].notes] == [
        (1, 1.0),
        (2, 1.0),
        (2, 3.0),
        (2, 5.0),
        (3, 1.0),
    ]


def test_bar_numbers_survive_dropping_notation_duplicates(tmp_path: Path) -> None:
    path = tmp_path / "two_staff.musicxml"
    path.write_text(TWO_STAFF_BASS_XML, encoding="utf-8")
    notes = import_musicxml(path).tracks[0].notes
    assert notes and all(note.measure == 1 and note.beat is not None for note in notes)


def test_mixed_meter_and_tempo_units_preserve_three_role_clock(tmp_path: Path) -> None:
    # Original three-part fixture, with a distinct entrance in each role.
    # Quarter=120, then dotted-quarter=80, then eighth=180 (quarter=90).
    parts = []
    part_list = []
    for index, (name, octave, entrance) in enumerate(
        [("Bass", 2, 0), ("Lead Guitar", 4, 1), ("Rhythm Guitar", 3, 2)]
    ):
        part_id = f"P{index + 1}"
        part_list.append(f'<score-part id="{part_id}"><part-name>{name}</part-name></score-part>')
        rest = f"<note><rest/><duration>{entrance * 4}</duration></note>" if entrance else ""
        note = f"<pitch><step>E</step><octave>{octave}</octave></pitch>"
        parts.append(f'''<part id="{part_id}">
          <measure number="1"><attributes><divisions>4</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>
            <direction><sound tempo="120"/></direction>{rest}
            <note>{note}<duration>{16 - entrance * 4}</duration></note></measure>
          <measure number="2"><attributes><time><beats>7</beats><beat-type>8</beat-type></time></attributes>
            <direction><direction-type><metronome><beat-unit>quarter</beat-unit><beat-unit-dot/><per-minute>80</per-minute></metronome></direction-type></direction>
            <note><rest/><duration>6</duration></note><note>{note}<duration>8</duration></note></measure>
          <measure number="3"><attributes><time><beats>5</beats><beat-type>4</beat-type></time></attributes>
            <direction><direction-type><metronome><beat-unit>eighth</beat-unit><per-minute>180</per-minute></metronome></direction-type></direction>
            <note>{note}<duration>20</duration></note></measure></part>''')
    path = tmp_path / "mixed.musicxml"
    path.write_text("<score-partwise><part-list>" + "".join(part_list) + "</part-list>" + "".join(parts) + "</score-partwise>", encoding="utf-8")
    for index, role in enumerate(("bass", "lead", "rhythm")):
        source = import_musicxml(path, part_index=index, instrument=role)
        assert [event.bpm for event in source.tempo_events] == pytest.approx([120, 120, 90])
        assert [event.time_seconds for event in source.tempo_events] == pytest.approx([0, 2, 3.75])
        assert [(e.numerator, e.denominator) for e in source.time_signatures] == [(4, 4), (7, 8), (5, 4)]
        assert [e.time_seconds for e in source.time_signatures] == pytest.approx([0, 2, 3.75])
        notes = source.tracks[0].notes
        assert [n.start_seconds for n in notes] == pytest.approx([index * 0.5, 2.75, 3.75])
        assert [n.duration_seconds for n in notes] == pytest.approx([2 - index * 0.5, 1, 10 / 3])
        assert [(n.measure, n.beat) for n in notes] == [(1, index + 1), (2, 4), (3, 1)]


@pytest.mark.parametrize(
    "unit,dots,rate,sound,expected",
    [("half", 0, 60, "", 120), ("quarter", 2, 80, "", 140),
     ("eighth", 0, 180, '<sound tempo="135"/>', 135)],
)
def test_metronome_normalizes_units_but_prefers_sound_tempo(
    tmp_path: Path, unit: str, dots: int, rate: int, sound: str, expected: int
) -> None:
    path = tmp_path / "tempo.musicxml"
    direction = (f'<direction><direction-type><metronome><beat-unit>{unit}</beat-unit>'
                 + '<beat-unit-dot/>' * dots + f'<per-minute>{rate}</per-minute>'
                 + f'</metronome></direction-type>{sound}</direction>')
    path.write_text(BASS_XML.replace('<direction><sound tempo="120"/></direction>', direction), encoding="utf-8")
    source = import_musicxml(path)
    assert source.tempo_events[0].bpm == pytest.approx(expected)
    assert source.tracks[0].notes[1].start_seconds == pytest.approx(60 / expected)


@pytest.mark.parametrize("unit,rate", [("unknown", "80"), ("quarter", "nan"), ("quarter", "0")])
def test_invalid_numeric_metronome_does_not_invent_tempo(tmp_path: Path, unit: str, rate: str) -> None:
    path = tmp_path / "invalid.musicxml"
    direction = (f'<direction><direction-type><metronome><beat-unit>{unit}</beat-unit>'
                 f'<per-minute>{rate}</per-minute></metronome></direction-type></direction>')
    path.write_text(BASS_XML.replace('<direction><sound tempo="120"/></direction>', direction), encoding="utf-8")
    with pytest.raises(ValueError, match="MusicXML metronome"):
        import_musicxml(path)
