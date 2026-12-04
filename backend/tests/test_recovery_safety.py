import asyncio
from unittest.mock import AsyncMock
import pytest
from services import recovery


def test_locked_content_requires_decision():
    s = {'script': {'owner_locked': True}, 'media': {'final': 'x', 'quality': {'blocking': ['fact_check']}}}
    assert recovery.plan(s)['action'] is None


def test_exhausted_content_does_not_loop():
    s = {'improvements': [{}, {}], 'media': {'final': 'x', 'quality': {'blocking': ['no_sermon_padding']}}}
    assert recovery.plan(s)['action'] is None


def test_preflight_has_recovery_route():
    assert recovery.plan({'media': {'preflight': {'ok': False}}})['action'] == 'produce'


def test_declared_stage_is_restored_without_removing_existing():
    s = {'characters': [{'id': 'king', 'name': 'King', 'description': 'Male, 35 years old, black hair, red silk'}],
         'age_states': {'king_old': [0]}, 'script': {'chunks': [{'visual': 'Old king', 'cast': ['king_old']}]}}
    assert recovery.restore_stage_characters(s) == ['king_old']
    assert recovery.restore_stage_characters(s) == []
    assert len(s['characters']) == 2


def test_assembly_rejects_missing_and_ignores_temporary_clips(tmp_path, monkeypatch):
    import pipeline
    monkeypatch.setattr(pipeline, 'MEDIA_ROOT', tmp_path)
    folder = tmp_path / 'clips' / 's'; folder.mkdir(parents=True)
    (folder / '00.mp4').write_bytes(b'x'); (folder / '00.voice.mp4').write_bytes(b'x')
    assert pipeline._included_clips('s', [{}, {'excluded': True}]) == [folder / '00.mp4']
    with pytest.raises(RuntimeError, match='missing'):
        pipeline._included_clips('s', [{}, {}])


def test_checker_exception_blocks_review(monkeypatch):
    import pipeline
    from services import video_qc, quality_record
    story = {'_id': 's', 'status': 'in_review', 'script': {}, 'media': {'final': 'x'}}
    monkeypatch.setattr(pipeline, '_load_story', AsyncMock(return_value=story))
    monkeypatch.setattr(video_qc, 'run', AsyncMock(side_effect=RuntimeError('ffmpeg failed')))
    monkeypatch.setattr(quality_record, 'record', AsyncMock())
    update = AsyncMock()
    from types import SimpleNamespace
    monkeypatch.setattr(pipeline, 'db', SimpleNamespace(stories=SimpleNamespace(update_one=update)))
    monkeypatch.setenv('GEMINI_PAID_STILL_REPAIR', '0')
    result = asyncio.run(pipeline.quality_gate('s', allow_repair=False))
    assert result['ok'] is False
    assert result['blocking'] == ['verification_error']
    assert update.call_args.args[1]['$set']['status'] == 'needs_rework'


def test_story_mutations_exclude_other_requests_and_release(tmp_path, monkeypatch):
    from services.story_lock import mutation_lock, StoryBusy
    monkeypatch.setenv('STORAGE_DIR', str(tmp_path))
    with mutation_lock('same'):
        with pytest.raises(StoryBusy):
            with mutation_lock('same'):
                pass
        with mutation_lock('different'):
            pass
    with mutation_lock('same'):
        pass
