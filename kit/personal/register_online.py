"""Register active personal Notebooks into the existing B4 pool config.

This is called by ``renew_personal.sh`` after ``verify_new.py`` has written a
fresh descriptor under ``<stage>/notebooks/``.  It validates every changed
descriptor with the coordinator's own ``slots_from`` before writing
``pool.json``, and keeps a hashed backup of the old config.
"""
import argparse
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory


def render(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode()


def load(file):
    return json.loads(file.read_bytes())


def write_private(file, content):
    try:
        with file.open('xb') as target:
            target.write(content)
    except FileExistsError:
        if file.read_bytes() != content:
            raise ValueError(f'file already exists with different content: {file}')


def plan(config, path, incoming, opened, allow_provisional):
    slots = config['slots']
    descriptor_dir = path.parent/'notebooks'
    files = {}
    changed = set()
    now = datetime.now(timezone.utc)

    def install(name, row, settings):
        content = render(row)
        digest = sha256(content).hexdigest()[:12]
        file = descriptor_dir/f'{name}-{digest}.json'
        files[file] = content
        slots[name] = {**settings, 'env': str(file)}
        changed.add(name)

    for file in sorted(incoming.glob('b4-*-2h.json')):
        name = file.stem.removesuffix('-2h')+'-online'
        row = load(file)
        started = datetime.fromisoformat(row['created_at'])
        expires = started+timedelta(minutes=row['ttl_minutes'])
        if expires <= now+timedelta(minutes=15):
            if name in opened:
                raise ValueError(f'{name} has less than 15 minutes remaining')
            print(name, 'skipped, less than 15 minutes remaining')
            continue
        prior = slots.get(name, {})
        settings = {**prior, 'account': row['account'],
                    'drain': False if name in opened or 'all' in opened else prior.get('drain', True)}
        install(name, row, settings)

    if not changed or not (opened-{'all'}).issubset(changed):
        raise ValueError('the requested personal slots must exist in the descriptor package')
    new_slots = set(changed)
    accounts = {slots[name]['account'] for name in new_slots}
    for name, item in slots.copy().items():
        if name in new_slots:
            continue
        file = Path(item['env']).expanduser()
        if not file.exists():
            continue
        row = load(file)
        if (row['account'] in accounts
                and not row.get('physical_device_id')
                and not row.get('stopped_at')):
            if not allow_provisional:
                raise ValueError(f'{name} needs an existing board ID or --provisional-long-id')
            row['physical_device_id'] = 'provisional-long-' + row['notebook_id']
            install(name, row, item)
    return files, changed, new_slots


def verify(kit, config, files, changed):
    sys.path.insert(0, str(kit/'pool'))
    from worker import Slot, slots_from
    if 'physical_device_id' not in Slot.__dataclass_fields__:
        raise ValueError('coordinator Slot must support physical_device_id')
    with TemporaryDirectory() as folder:
        preview = deepcopy(config)
        for name in changed:
            file = Path(preview['slots'][name]['env'])
            temporary = Path(folder)/file.name
            temporary.write_bytes(files[file])
            preview['slots'][name]['env'] = str(temporary)
        valid, invalid = slots_from(preview)
        if changed & invalid or changed-set(valid):
            raise ValueError(f'descriptors fail coordinator validation: {sorted(changed-set(valid))}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kit', type=Path, required=True)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--open', action='append', default=[])
    parser.add_argument('--provisional-long-id', action='store_true')
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    os.umask(0o077)
    path = args.config.expanduser().resolve()
    original = path.read_bytes()
    config = json.loads(original)
    stage = Path(os.environ.get("B4_PERSONAL_STAGE", Path(__file__).resolve().parent))
    incoming = stage / "notebooks"
    opened = set(args.open)
    files, changed, new_slots = plan(config, path, incoming, opened, args.provisional_long_id)
    verify(args.kit.expanduser().resolve(), config, files, changed)
    for name in sorted(new_slots):
        print(name, 'enabled' if not config['slots'][name]['drain'] else 'draining')
    if args.apply:
        if path.read_bytes() != original:
            raise RuntimeError('configuration changed during validation, run again')
        backup = path.with_name(path.name + '.before-online-' + sha256(original).hexdigest()[:12])
        write_private(backup, original)
        for file, data in files.items():
            file.parent.mkdir(mode=0o700, exist_ok=True)
            write_private(file, data)
        with NamedTemporaryFile(dir=path.parent, prefix=path.name+'.online-', delete=False) as next_file:
            temporary = Path(next_file.name)
            try:
                next_file.write(render(config))
                next_file.close()
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
        print('configuration updated, backup at', backup)
    else:
        print('validation passed, use --apply to write the configuration')


if __name__ == '__main__':
    main()
