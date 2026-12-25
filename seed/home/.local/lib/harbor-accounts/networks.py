"""Private environment profiles. Only the existing workspace proxy can be probed."""
import base64
import fcntl
import http.client
import ipaddress
import json
import re
import secrets
import ssl

from accounts import private_file, write_private


MODES = {'direct': 'Direct', 'shadowsocks': 'Shadowsocks 2022'}


class NetworkError(ValueError):
    pass


def public_address(value):
    try:
        address = ipaddress.IPv4Address(value)
    except ValueError:
        raise NetworkError('Use a public IPv4 address.') from None
    if not address.is_global or address.is_multicast or address.is_reserved or str(address).startswith('192.0.0.'):
        raise NetworkError('Use a public IPv4 address.')
    return str(address)


def port(value):
    if not re.fullmatch('[0-9]{1,5}', value) or not 1 <= int(value) <= 65535:
        raise NetworkError('Use a TCP port from 1 to 65535.')
    return str(int(value))


def profile(name, mode, dns, dns_port, expected='', server='', server_port='', key=''):
    name = name.strip()
    if not name.isprintable() or not 1 <= len(name) <= 40 or mode not in MODES:
        raise NetworkError('Choose a network type and a name of 1–40 characters.')
    record = dict(name=name, mode=mode, dns=public_address(dns), dns_port=port(dns_port),
                  expected=public_address(expected) if expected else '')
    if mode == 'shadowsocks':
        try:
            if len(base64.b64decode(key, validate=True)) != 16:
                raise ValueError
        except ValueError:
            raise NetworkError('The SS-2022 key must encode 16 bytes in Base64.') from None
        server_port = port(server_port)
        if server_port == '53':
            raise NetworkError('Port 53 is reserved for DNS.')
        record.update(server=public_address(server), server_port=server_port, key=key)
    elif server or server_port or key:
        raise NetworkError('Direct does not use a proxy.')
    return record


class Networks:
    def __init__(self, root):
        self.path = root / 'networks.json'

    def _read(self):
        try:
            with private_file(self.path) as source:
                state = json.load(source)
        except FileNotFoundError:
            return {'version': 1, 'preferred': None, 'profiles': {}}
        records = state['profiles']
        if state['version'] != 1 or (state['preferred'] is not None and state['preferred'] not in records):
            raise NetworkError('Invalid network store.')
        for identity, record in records.items():
            if not re.fullmatch('[a-f0-9]{32}', identity) or profile(**record) != record:
                raise NetworkError('Invalid network record.')
        return state

    def describe(self):
        state = self._read()
        return {'preferred': state['preferred'], 'profiles': {
            identity: {field: value for field, value in record.items() if field != 'key'}
            for identity, record in state['profiles'].items()}}

    def selected_egress(self):
        state = self._read()
        if not state['preferred']:
            raise NetworkError('Select a preferred environment exit first.')
        record = state['profiles'][state['preferred']]
        return {'EGRESS_MODE': record['mode'], 'DNS_UPSTREAM_IP': record['dns'],
                'DNS_UPSTREAM_PORT': record['dns_port'], 'EXPECTED_EGRESS_IP': record['expected'],
                'EGRESS_SERVER_IP': record.get('server', ''), 'EGRESS_SERVER_PORT': record.get('server_port', '28443'),
                'SS_PASSWORD': record.get('key', '')}

    def change(self, action, identity=None, **fields):
        with private_file(self.path.with_suffix('.lock'), create=True) as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            state = self._read()
            records = state['profiles']
            if identity is not None and identity not in records:
                raise NetworkError('Profile no longer exists.')
            if action == 'save':
                if identity and fields.get('mode') == 'shadowsocks' and not fields.get('key'):
                    fields['key'] = records[identity].get('key', '')
                record = profile(**fields)
                if any(other != identity and saved['name'].casefold() == record['name'].casefold()
                       for other, saved in records.items()):
                    raise NetworkError('This network name is already in use.')
                identity = identity or secrets.token_hex(16)
                records[identity] = record
            elif action == 'prefer':
                state['preferred'] = identity
            elif action == 'remove' and identity:
                if state['preferred'] == identity:
                    raise NetworkError('Clear the preferred profile before removing it.')
                del records[identity]
            else:
                raise NetworkError('Unknown operation.')
            write_private(self.path, json.dumps(state))
            return identity


def probe(expected):
    connection = http.client.HTTPSConnection('127.0.0.1', 2080, timeout=10, context=ssl.create_default_context())
    try:
        connection.set_tunnel('api.ipify.org', 443)
        connection.request('GET', '/')
        response = connection.getresponse()
        if response.status != 200:
            raise NetworkError('No test result.')
        address = public_address(response.read(64).decode('ascii').strip())
        return address, not expected or address == expected
    finally:
        connection.close()
