from rocksmith_cdlc_generator.project_creation_draft import clear_draft, load_draft, save_draft


def test_draft_round_trip_and_retry(tmp_path):
    path = tmp_path / "nested" / "draft.json"
    assert load_draft(path) == {}
    draft = {"artist": "Example", "title": "Test", "audio": "track.m4a",
             "score": "score.gp", "root": "projects"}
    save_draft(path, draft)
    assert load_draft(path) == draft
    draft["score"] = "replacement.musicxml"
    save_draft(path, draft)
    assert load_draft(path) == draft
    clear_draft(path)
    assert load_draft(path) == {}
    clear_draft(path)


def test_malformed_draft_and_unknown_fields(tmp_path):
    path = tmp_path / "draft.json"
    path.write_text("{broken", encoding="utf-8")
    assert load_draft(path) == {}
    path.write_text('{"artist": 42, "score": "test.gp", "unknown": "x"}', encoding="utf-8")
    assert load_draft(path) == {"score": "test.gp"}
    save_draft(path, {"title": "Example", "unrelated": "never saved"})
    assert load_draft(path) == {"title": "Example"}
