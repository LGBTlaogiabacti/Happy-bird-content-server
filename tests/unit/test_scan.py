"""Source validation: the game's own validator plus the server's file-layout rules."""
import json
import os

from conftest import bird, pipe
from hbcs.content import scan_source


def rec(scan, item_id):
    return next(i for i in scan.items if i['id'] == item_id)


def test_valid_bird_and_pipe(env):
    env.bird('bird_ok')
    env.pipe('pipe_ok')
    scan = scan_source(env.project)
    assert scan.ok and scan.summary()['publishable_valid'] == 2
    assert rec(scan, 'bird_ok')['name'] == 'Test Bird'


def test_invalid_json_is_reported_not_raised(env):
    env.put('items', 'birds', 'bird_bad', b'{not json')
    scan = scan_source(env.project)
    assert not scan.ok and 'invalid JSON' in rec(scan, 'bird_bad')['errors'][0]


def test_unknown_field_and_acquisition_are_rejected(env):
    env.put('items', 'birds', 'bird_x', bird('bird_x', acquisition={'type': 'free'}))
    assert not scan_source(env.project).ok


def test_underscore_comment_fields_are_allowed(env):
    env.put('items', 'birds', 'bird_c', bird('bird_c', _comment='hello'))
    assert scan_source(env.project).ok


def test_file_name_must_equal_id(env):
    env.put('items', 'birds', 'bird_a', bird('bird_b'))
    scan = scan_source(env.project)
    assert not scan.ok and 'id must equal' in rec(scan, 'bird_a')['errors'][0]


def test_category_must_match_folder(env):
    env.put('items', 'pipes', 'bird_in_pipes', bird('bird_in_pipes'))
    assert not scan_source(env.project).ok


def test_builtin_ids_are_rejected(env):
    env.put('items', 'birds', 'bird_sunset', bird('bird_sunset'))          # a real built-in id of Happy Bird v2.5.0
    scan = scan_source(env.project)
    assert not scan.ok and 'built-in' in rec(scan, 'bird_sunset')['errors'][0]


def test_duplicate_ids_across_items_and_drafts(env):
    env.bird('bird_dup')
    env.bird('bird_dup', area='drafts')
    scan = scan_source(env.project)
    assert not scan.ok and scan.duplicates[0]['id'] == 'bird_dup' and scan.duplicates[0]['blocking']


def test_invalid_draft_does_not_block_publishing(env):
    env.bird('bird_ok')
    env.put('drafts', 'birds', 'bird_draft', b'nope')
    scan = scan_source(env.project)
    assert scan.ok and scan.summary()['drafts'] == 1 and scan.summary()['drafts_valid'] == 0


def test_price_limits_and_free_items(env):
    env.put('items', 'birds', 'bird_free', bird('bird_free', price={'coins': 0}))
    env.put('items', 'birds', 'bird_rich', bird('bird_rich', price={'coins': 2000000}))
    env.put('items', 'birds', 'bird_cur', bird('bird_cur', price={'dollars': 5}))
    scan = scan_source(env.project)
    assert not any(rec(scan, i)['valid'] for i in ('bird_free', 'bird_rich', 'bird_cur'))


def test_unsupported_operation_and_colour_range(env):
    raw = bird('bird_op', render={'recipe': {'base': 'blue', 'ops': [{'op': 'exec', 'target': 'body'}]}})
    env.put('items', 'birds', 'bird_op', raw)
    raw = bird('bird_col', render={'recipe': {'base': 'blue', 'ops': [{'op': 'tint', 'color': [999, 0, 0]}]}})
    env.put('items', 'birds', 'bird_col', raw)
    scan = scan_source(env.project)
    assert not rec(scan, 'bird_op')['valid'] and not rec(scan, 'bird_col')['valid']


def test_oversized_file(env):
    env.put('items', 'birds', 'bird_big', bird('bird_big', description='x' * 100) + b' ' * 20000)
    scan = scan_source(env.project)
    assert not scan.ok and 'bytes' in rec(scan, 'bird_big')['errors'][0]


def test_executable_and_other_extensions_are_stray_files(env):
    base = os.path.join(env.root, 'content', 'items', 'birds')
    for name, data in (('evil.py', b'print(1)'), ('tool.exe', b'MZ\x90'), ('run.bat', b'echo'), ('x.ps1', b'#'), ('lib.dll', b'MZ'),
                       ('notes.txt', b'hi'), ('bird_img.png', b'\x89PNG')):
        with open(os.path.join(base, name), 'wb') as handle:
            handle.write(data)
    scan = scan_source(env.project)
    assert not scan.ok and len(scan.stray) == 7


def test_json_with_executable_magic_is_rejected(env):
    env.put('items', 'birds', 'bird_mz', b'MZ' + b'\x00' * 20)
    assert not scan_source(env.project).ok


def test_symlinks_and_nested_folders_are_rejected(env):
    base = os.path.join(env.root, 'content', 'items', 'birds')
    env.bird('bird_real')
    os.symlink(os.path.join(base, 'bird_real.json'), os.path.join(base, 'bird_link.json'))
    os.makedirs(os.path.join(base, 'sub'))
    scan = scan_source(env.project)
    assert not scan.ok and len(scan.stray) == 2


def test_unknown_top_level_folder(env):
    os.makedirs(os.path.join(env.root, 'content', 'items', 'hats'))
    assert not scan_source(env.project).ok


def test_version_field_is_refused(env):
    env.put('items', 'birds', 'bird_v', bird('bird_v', version=3))
    scan = scan_source(env.project)
    assert not scan.ok and 'version' in rec(scan, 'bird_v')['errors'][0]


def test_bad_id_characters(env):
    env.put('items', 'birds', 'Bird-Up', bird('Bird-Up'))
    assert not scan_source(env.project).ok


def test_bom_and_duplicate_keys(env):
    env.put('items', 'birds', 'bird_bom', b'\xef\xbb\xbf' + bird('bird_bom'))
    env.put('items', 'birds', 'bird_dk', b'{"id": "bird_dk", "id": "bird_dk"}')
    scan = scan_source(env.project)
    assert not rec(scan, 'bird_bom')['valid'] and not rec(scan, 'bird_dk')['valid']
