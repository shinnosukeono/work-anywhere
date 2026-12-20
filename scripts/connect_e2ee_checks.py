"""Independent client for the installed device and real HTTPS/WSS test relay."""
import base64
import http.client
import json
import os
import pty
import secrets
import subprocess
from urllib.parse import quote

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

INFO = b'Work Anywhere Connect/e2ee/v1'


def check_transport(test, device, env, program, cli, wait_online, project, sid, data):
    from test_connect import wait_for

    prefix = '/d/'+device+'/api/'
    secret_file = data/'device.json'

    def enable(*args):
        cli('stop')
        # A real tty is required. Keep the test secret out of the log and assertion output.
        master, slave = pty.openpty()
        try:
            subprocess.run([program, 'e2ee', *args], env=env, stdout=slave, timeout=10, check=True)
        finally:
            os.close(slave)
            os.close(master)
        credentials = json.loads(secret_file.read_bytes())
        test.assertFalse('key' in credentials)
        test.assertEqual(secret_file.stat().st_mode & 0o777, 0o600)
        cli('start')
        wait_online()
        return credentials['e2ee']

    def exchange(packet=b'', *, challenge=False, status=200, user='alice', stream=False):
        client = http.client.HTTPSConnection('127.0.0.1', test.port, context=test.context, timeout=10)
        client.request('POST', prefix+'e2ee'+('/challenge' if challenge else ''), packet, {
            'Cookie': test.cookies[user], 'Origin': test.origin, 'Content-Type': 'application/octet-stream'})
        response = client.getresponse()
        test.assertEqual(response.status, status)
        if status == 200:
            test.assertEqual(response.headers.get_content_type(), 'application/octet-stream')
            test.assertIsNone(response.getheader('Content-Disposition'))
        if stream:
            return client, response
        try:
            return response.read()
        finally:
            client.close()

    def envelope(path, payload=None, key=None):
        salt = exchange(challenge=True) + secrets.token_bytes(32)
        test.assertEqual(len(salt), 64)
        psk = base64.urlsafe_b64decode((key or secret)+'=')
        cipher = AESGCM(HKDF(hashes.SHA256(), 32, salt, INFO).derive(psk))
        meta = dict(method='POST' if payload else 'GET', target='/api/'+path)
        plain = json.dumps(meta).encode()+b'\n'+(json.dumps(payload).encode() if payload else b'')
        return cipher, salt+cipher.encrypt(bytes(12), plain, INFO+b'/request')

    def decrypt(cipher, data, status=200):
        result = cipher.decrypt((1).to_bytes(12,'big'), data, INFO+b'/response')
        header, body = result.split(b'\n', 1)
        test.assertEqual(json.loads(header)['status'], status)
        return body

    secret = enable()
    test.assertTrue(test.req('/api/devices')['devices'][0]['encrypted'])
    test.req(prefix+'codex/projects', status=403)
    test.req(prefix+'codex/projects/pin', {}, status=403)
    exchange(challenge=True, user='second', status=404)
    exchange(b'not ciphertext', status=502)
    _, forbidden = envelope('codex/relays')
    exchange(forbidden, status=502)
    _, packet = envelope('codex/projects')
    exchange(packet[:-1]+bytes([packet[-1]^1]), status=502)
    exchange(packet, status=502)  # Even a failed attempt consumes the challenge.

    cipher, packet = envelope('codex/projects')
    wire = exchange(packet)
    test.assertNotIn(sid.encode(), wire)
    test.assertNotIn(b'Existing session', wire)
    test.assertIn(sid.encode(), decrypt(cipher, wire))
    with test.assertRaises(InvalidTag):
        decrypt(cipher, wire[:-1]+bytes([wire[-1]^1]))

    target = 'codex/events?thread='+sid
    cipher, packet = envelope(target)
    client, response = exchange(packet, stream=True)
    try:
        for n, expected in enumerate((b'', b'event: ready\n', b'data: {}\n', b'\n'), 1):
            frame = response.read(int.from_bytes(response.read(4), 'big'))
            kind = b'/open' if n == 1 else b'/line'
            test.assertNotIn(b'event: ready', frame)
            test.assertEqual(cipher.decrypt(n.to_bytes(12, 'big'), frame, INFO+kind), expected)
            with test.assertRaises(InvalidTag):
                cipher.decrypt((n+1).to_bytes(12, 'big'), frame, INFO+kind)
    finally:
        response.close()
        client.close()

    filename = 'private-报告.pdf'
    pdf = b'%PDF-1.4\nconfidential document\n%%EOF\n'
    (project/filename).write_bytes(pdf)
    cipher, packet = envelope('codex/threads/'+sid+'/pdf?path='+quote(filename))
    test.assertNotIn(b'private-', packet)
    wire = exchange(packet)
    test.assertNotIn(b'confidential document', wire)
    test.assertEqual(decrypt(cipher, wire), pdf)

    received = data.parents[2]/'received'
    cipher, packet = envelope('codex/threads/'+sid+'/turns',
                              dict(text='private request', confirmed=True, permission='ask'))
    test.assertNotIn(b'private request', packet)
    decrypt(cipher, exchange(packet), status=202)
    exchange(packet, status=502)
    wait_for(lambda: received.exists() and received.stat().st_size)
    test.assertIn('private request', received.read_text())
    _, stale = envelope('codex/projects')
    test.shutdown()
    test.launch()
    wait_online()
    exchange(stale, status=502)
    exchange(packet, status=502)
    test.assertEqual(len(received.read_text().splitlines()), 1)

    old, secret = secret, enable('--rotate')
    test.assertFalse(old == secret)
    _, stale = envelope('codex/projects', key=old)
    exchange(stale, status=502)
    cipher, packet = envelope('codex/projects')
    test.assertIn(sid.encode(), decrypt(cipher, exchange(packet)))
    for location in (test.path, data/'service.log', data.parents[2]/'output'):
        for token in (secret, old):
            test.assertFalse(token.encode() in location.read_bytes())
    test.req('/api/devices/revoke', dict(device=device))
    exchange(packet, status=404)
