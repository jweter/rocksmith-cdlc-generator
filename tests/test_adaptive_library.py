import pytest
from types import SimpleNamespace

from rocksmith_cdlc_generator import adaptive_library as m


def test_private_copy_only_and_sanitized_evidence(tmp_path,monkeypatch):
    live=tmp_path/"game"
    live.mkdir()
    source=live/"private-song.psarc"
    source.write_bytes(b"synthetic package")
    workspace=tmp_path/"private"
    def inspect(path,*,bridge_path):
        assert path.is_relative_to(workspace) and not path.is_relative_to(live)
        assert path.read_bytes()==source.read_bytes()
        return SimpleNamespace(lead_sng=["private lead"],rhythm_sng=["private rhythm"],bass_sng=["private bass"])
    monkeypatch.setattr(m,"inspect_psarc_content",inspect)
    result=m.inspect_library_candidate(source,workspace_root=workspace,rocksmith_root=live)
    assert result.available_roles==("lead","rhythm","bass")
    assert not result.harmony_ready and result.review_required
    assert source.read_bytes()==b"synthetic package"
    evidence=m.library_candidate_evidence(result)
    assert "private-song" not in str(evidence) and "private lead" not in str(evidence)
    assert set(evidence)=={"source_sha256","available_roles","review_required","harmony_ready"}


def test_live_output_and_outside_source_rejected(tmp_path):
    live=tmp_path/"game"
    live.mkdir()
    source=live/"song.psarc"
    source.write_bytes(b"fixture")
    for workspace in (live,live/"out",tmp_path):
        with pytest.raises(ValueError,match="overlap"):
            m.inspect_library_candidate(source,workspace_root=workspace,rocksmith_root=live)
    outside=tmp_path/"other.psarc"
    outside.write_bytes(b"fixture")
    with pytest.raises(ValueError,match="inside"):
        m.inspect_library_candidate(outside,workspace_root=tmp_path/"private",rocksmith_root=live)


def test_changed_copy_rejected(tmp_path,monkeypatch):
    live=tmp_path/"game"
    live.mkdir()
    source=live/"song.psarc"
    source.write_bytes(b"fixture")
    def inspect(path,*,bridge_path):
        path.write_bytes(b"changed")
        return SimpleNamespace(lead_sng=[],rhythm_sng=[],bass_sng=[])
    monkeypatch.setattr(m,"inspect_psarc_content",inspect)
    with pytest.raises(ValueError,match="changed"):
        m.inspect_library_candidate(source,workspace_root=tmp_path/"private",rocksmith_root=live)
    assert source.read_bytes()==b"fixture"