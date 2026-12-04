"""Recovery routing shared by the UI and the background sweeper."""

def plan(story):
    media = story.get('media') or {}
    quality = media.get('quality') or {}
    script = story.get('script') or {}
    blocking = set(quality.get('blocking') or [])
    locked = script.get('owner_locked') or script.get('imported_verbatim')
    if (media.get('preflight') or {}).get('ok') is False and not media.get('final'):
        return {'action': 'produce', 'reason': 'Rebuild and validate the cast before rendering', 'automatic': True}
    content = blocking & {'fact_check', 'no_sermon_padding', 'no_repeated_narration', 'respectful_language', 'viral_score'}
    if content:
        if not locked and len(story.get('improvements') or []) < 2:
            return {'action': 'improve', 'reason': 'Correct content: ' + ', '.join(sorted(content)), 'automatic': True}
        return {'action': None, 'reason': 'Edit the affected script scenes in the director, then render and verify: ' + ', '.join(sorted(content)), 'automatic': False}
    if media.get('final'):
        return {'action': 'recover', 'reason': 'Recheck the current video, repair failing scenes and verify the rebuilt final', 'automatic': True}
    return {'action': 'produce', 'reason': 'Resume rendering from completed scenes', 'automatic': True}


def restore_stage_characters(story):
    """Restore declared stage records only when their base and stage resolve exactly."""
    from services import life_stages
    chars = story.get('characters') or []
    by = {c['id']: c for c in chars}
    chunks = (story.get('script') or {}).get('chunks') or []
    restored = []
    for vid, scenes in (story.get('age_states') or {}).items():
        if vid in by:
            continue
        base_id = next((x for x in sorted(by, key=len, reverse=True) if vid.startswith(x + '_')), None)
        if not base_id:
            continue
        stage = vid[len(base_id) + 1:]
        if stage.split('_')[0] not in life_stages.STAGES:
            continue
        texts = [str(chunks[i].get('visual') or '') for i in scenes if isinstance(i, int) and 0 <= i < len(chunks)]
        variant = life_stages.variant(by[base_id], stage, chars, texts)
        if variant.get('id') != vid:
            continue
        chars.append(variant)
        by[vid] = variant
        restored.append(vid)
    story['characters'] = chars
    return restored
