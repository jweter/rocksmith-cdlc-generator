"""Original, reproducible GP5 experiments for EOF hand-position observation."""
from pathlib import Path

import guitarpro
from guitarpro import models

# Guitar Pro string numbering is high to low.
CASES={
    "lead": [
        [(1,0)],[(2,5)],[(2,5)],[(1,0)],[(2,12)],[(1,0)],[(2,10)],[(2,12)]
    ],
    "rhythm": [
        [(1,0),(2,1),(3,0),(4,2),(5,3)],
        [(1,0),(2,1),(3,0),(4,2),(5,3)],
        [(2,8),(3,9),(4,10)],
        [(1,0)],[(2,8),(3,9),(4,10)],
        [(2,5),(3,5),(4,7),(5,8)],
        [(2,5),(3,5),(4,7),(5,8)],[(1,0)]
    ],
    "bass": [
        [(1,0)],[(2,5)],[(2,5)],[(1,0)],[(2,12)],[(4,0)],[(2,10)],[(2,12)]
    ],
}


def generate_hand_position_score(destination: Path, role: str) -> None:
    cases=CASES[role]
    song=models.Song(title=f"Original FHP experiment {role}",tempo=120)
    track=song.tracks[0]
    track.name=role.title()
    track.channel.instrument=33 if role=="bass" else 25
    pitches=(43,38,33,28) if role=="bass" else (64,59,55,50,45,40)
    track.strings=[models.GuitarString(i+1,p) for i,p in enumerate(pitches)]
    voice=track.measures[0].voices[0]
    voice.beats=[]
    for i,shape in enumerate(cases):
        beat=models.Beat(voice,duration=models.Duration(value=8),
                         start=960+480*i,status=models.BeatStatus.normal)
        for string,fret in shape:
            effect=models.NoteEffect()
            if role in ("lead","bass") and i==6:
                effect.slides=[models.SlideType.legatoSlideTo]
            beat.notes.append(models.Note(beat,string=string,value=fret,
                                          type=models.NoteType.normal,effect=effect))
        voice.beats.append(beat)
    guitarpro.write(song,destination,version=(5,1,0))


def main():
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination",type=Path)
    args=parser.parse_args()
    from rocksmith_cdlc_generator.install_write_guard import assert_not_in_game_install
    assert_not_in_game_install(args.destination)
    args.destination.mkdir(parents=True,exist_ok=True)
    for role in CASES:
        path=args.destination/f"original-fhp-{role}.gp5"
        if path.exists():
            raise FileExistsError(path)
        generate_hand_position_score(path,role)


if __name__=="__main__":
    main()
