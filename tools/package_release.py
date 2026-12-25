"""Build a versioned, deterministic source bundle from verified public templates."""
import argparse
import gzip
import hashlib
import io
import os
from pathlib import Path
import re
import tarfile
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
RESERVED = re.compile(r'(?:con|prn|aux|nul|(?:com|lpt)[1-9¹²³]) *', re.IGNORECASE)


def portable_path(name, relative):
    return (bool(relative.parts) and not relative.is_absolute() and name == relative.as_posix()
            and not re.search(r'[<>:"\\|?*\x00-\x1f]', name)
            and not any(part.endswith((' ', '.')) or RESERVED.fullmatch(part.split('.')[0]) for part in relative.parts))


def public_files(root):
    source = root / 'checksums.sha256'
    if source.resolve() != source or not source.is_file():
        raise ValueError('Expected a regular manifest')
    manifest = source.read_bytes()
    seen = {'checksums.sha256'}
    yield 'checksums.sha256', manifest, 0o644
    for line in manifest.decode().splitlines():
        expected, name = line.split('  ', 1)
        relative = Path(name)
        forbidden = {'.git', '.harbor', '.harbor-accounts', 'webtop-data', 'native-data', 'backups', 'work', 'sing-box.json',
                     'compose.override.yaml', '.ssh', 'id_rsa', 'id_ed25519', 'tailscaled.state'}
        folded = name.casefold()
        if (folded in seen or not portable_path(name, relative)
                or forbidden.intersection(folded.split('/')) or folded.endswith(('.pem', '.key', '.log', '.tar', '.tar.gz', '.zip'))
                or any(part.startswith('.env') and part != '.env.example' for part in folded.split('/'))):
            raise ValueError('Duplicate, private or unsafe manifest entry')
        seen.add(folded)
        path = root / relative
        if path.resolve() != path or not path.is_file():
            raise ValueError('Expected a regular public file')
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError('Manifest mismatch')
        yield name, data, 0o755 if path.stat().st_mode & 0o111 else 0o644


def write_tar(root, prefix, archive):
    with archive.open('xb') as raw, gzip.GzipFile(filename='', mode='wb', fileobj=raw, mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode='w|') as bundle:
            for name, data, mode in public_files(root):
                entry = tarfile.TarInfo(prefix + '/' + name)
                entry.size = len(data)
                entry.mode = mode
                bundle.addfile(entry, io.BytesIO(data))


def write_zip(root, prefix, archive):
    with zipfile.ZipFile(archive, 'x') as bundle:
        for name, data, mode in public_files(root):
            entry = zipfile.ZipInfo(prefix + '/' + name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = (0o100000 | mode) << 16
            bundle.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED)


def build(root, version, output, windows_zip=False):
    if not re.fullmatch(r'v[0-9]+\.[0-9]+\.[0-9]+-alpha(?:\.[0-9]+)?', version):
        raise ValueError('Expected vMAJOR.MINOR.PATCH-alpha[.N]')
    prefix = 'agent-harbor-' + version
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as temp:
        archive = Path(temp) / (prefix + ('-windows.zip' if windows_zip else '.tar.gz'))
        if windows_zip:
            write_zip(root, prefix, archive)
        else:
            write_tar(root, prefix, archive)
        checksum = archive.with_name(archive.name + '.sha256')
        checksum.write_bytes((hashlib.sha256(archive.read_bytes()).hexdigest() + '  ' + archive.name + '\n').encode())
        os.link(archive, output / archive.name)
        try:
            os.link(checksum, output / checksum.name)
        except OSError:
            (output / archive.name).unlink()
            raise
    return output / archive.name


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('version')
    parser.add_argument('output', type=Path)
    parser.add_argument('--windows-zip', action='store_true')
    args = parser.parse_args()
    print(build(ROOT, args.version, args.output, args.windows_zip))
