"""Capture reference XML anchor observations without granting chart authority."""
from __future__ import annotations

from bisect import bisect_right
from math import isfinite
from pathlib import Path
from xml.etree import ElementTree as ET

from .adaptive_library_charts import parse_library_chart
from .fretboard_candidate_inventory import build_fretboard_candidate_inventory
from .guitarpro_import import import_guitarpro, guitarpro_adapter_sha256, guitarpro_runtime_version
from .hashing import sha256_file


def inspect_reference_anchors(score: Path, xml: Path, *, role: str, track_index: int,
                              reference_version: str, reference_binary_sha256: str,
                              source_offset_seconds: float=0.0) -> dict:
    """Compare authored XML positions against the original score and inventory.

    Offset is a caller-declared *reference experiment* recording lead-in, not
    an inferred alignment. The report is always pending independent review.
    """
    if (not reference_version.strip() or len(reference_binary_sha256)!=64
            or any(c not in "0123456789abcdef" for c in reference_binary_sha256)
            or not isfinite(source_offset_seconds)):
        raise ValueError("explicit reference provenance required")
    source=import_guitarpro(score,track_index=track_index,instrument=role)
    digest=sha256_file(score)
    if source.provenance.source_sha256!=digest:
        raise ValueError("score changed during import")
    inventory=build_fretboard_candidate_inventory(source,source_track_index=track_index)
    track=next(t for t in source.tracks if t.source_track_index==track_index)
    chart=parse_library_chart(xml,package_sha256=digest)
    if chart.role!=role or tuple(inventory.tuning_midi)!=chart.tuning_midi or chart.capo!=0:
        raise ValueError("reference arrangement, tuning or capo differs")
    root=ET.parse(xml).getroot()
    levels=root.findall("levels/level")
    if len(levels)!=1:
        raise ValueError("reference experiment requires a single difficulty")
    anchors=[]
    for node in levels[0].findall("anchors/anchor"):
        time=float(node.attrib["time"])
        fret=int(node.attrib["fret"])
        width=float(node.attrib["width"])
        if (not isfinite(time) or time<0 or not isfinite(width)
                or not 1<=fret<=24 or not 1<=width<=24
                or (anchors and time<=anchors[-1]["time"])):
            raise ValueError("invalid reference anchor")
        anchors.append(dict(time=time,fret=fret,width=width))
    if not anchors:
        raise ValueError("no reference anchors observed")
    observed=sorted((*chart.notes,*(n for c in chart.chords for n in c.members)),
                    key=lambda n:(n.time,n.midi,n.string))
    expected=sorted(zip(track.notes,inventory.events),key=lambda v:(v[0].start_seconds,v[0].midi,v[0].string_index or 0))
    # Do not silently accept a partial chart or a pitch substitution.
    if len(expected)!=len(observed):
        raise ValueError("reference note count differs")
    rows=[]
    anchor_times=[a["time"] for a in anchors]
    for (n,options),other in zip(expected,observed):
        if abs(n.start_seconds+source_offset_seconds-other.time)>0.002 or n.midi!=other.midi:
            raise ValueError("reference attack or pitch differs")
        legal=any(c.string_index==other.string and c.fret==other.fret for c in options.candidates)
        if not legal:
            raise ValueError("reference position is not pitch-correct")
        i=bisect_right(anchor_times,other.time)-1
        a=anchors[i] if i>=0 else None
        covered=a is not None and (other.fret==0 or a["fret"]<=other.fret<a["fret"]+a["width"])
        rows.append(dict(source_event_index=options.event_index,time=other.time,midi=other.midi,
                         string=other.string,fret=other.fret,candidate_count=len(options.candidates),
                         anchor_index=i if i>=0 else None,covered=covered,
                         source_position_unchanged=(n.string_index,n.fret)==(other.string,other.fret),
                         source_techniques=n.techniques,reference_techniques=other.techniques,
                         source_duration_seconds=n.duration_seconds,reference_sustain_seconds=other.sustain))
    if sha256_file(score)!=digest or sha256_file(xml)!=chart.chart_sha256:
        raise ValueError("reference inputs changed during inspection")
    return dict(schema_version=1,review_state="manual-review-pending",authority=False,
                score_sha256=digest,xml_sha256=chart.chart_sha256,source_track_index=track_index,
                role=role,tuning_midi=inventory.tuning_midi,reference_version=reference_version,
                reference_binary_sha256=reference_binary_sha256,source_offset_seconds=source_offset_seconds,
                importer_version=guitarpro_runtime_version(),adapter_sha256=guitarpro_adapter_sha256(),
                anchors=anchors,events=rows,ambiguous_event_count=inventory.ambiguous_event_count,
                uncovered_event_count=sum(not r["covered"] for r in rows))


def main():
    import argparse,json
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("score",type=Path)
    parser.add_argument("xml",type=Path)
    parser.add_argument("--role",required=True,choices=("bass","lead","rhythm"))
    parser.add_argument("--track-index",type=int,default=0)
    parser.add_argument("--reference-exe",required=True,type=Path)
    parser.add_argument("--reference-version",required=True)
    parser.add_argument("--source-offset-seconds",type=float,default=0)
    args=parser.parse_args()
    print(json.dumps(inspect_reference_anchors(args.score,args.xml,role=args.role,
        track_index=args.track_index,reference_version=args.reference_version,
        reference_binary_sha256=sha256_file(args.reference_exe),
        source_offset_seconds=args.source_offset_seconds),indent=2))


if __name__=="__main__":
    main()
