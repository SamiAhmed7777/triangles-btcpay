"""Synthetic node and Greenfield client. Only for the private Docker test network."""
import base64
import hashlib
import json
import secrets
import sys
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

state = Path('/tmp/state.json')
ledger = Path('/tmp/ledger.json')
block = 'ab' * 32


class Node(BaseHTTPRequestHandler):
    count = 0

    def log_message(self, *args):
        pass

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        method, args = req['method'], req['params']
        payments = json.loads(ledger.read_text()) if ledger.exists() else {}
        if method == 'getnewaddress':
            Node.count += 1
            result = 'TRITestOnly' + str(Node.count).zfill(23)
        elif method == 'getblockcount':
            result = 100
        elif method == 'getblockchaininfo':
            result = {'blocks': 100, 'connections': 0}
        elif method == 'validateaddress':
            result = {'isvalid': True}
        elif method == 'getaddresstxids':
            result = [k for k, v in payments.items() if v['address'] in args[0]['addresses']]
        elif method == 'getrawtransaction':
            p = payments[args[0]]
            result = {'txid': args[0], 'vout': [{'n': 0, 'value': p['value'],
                      'scriptPubKey': {'addresses': [p['address']]}}]}
            if p['confirmed']:
                result['blockhash'] = block
        elif method == 'getblock':
            result = {'height': 100, 'hash': block, 'tx': list(payments)}
        elif method == 'getblockhash':
            result = block
        else:
            print('Unexpected method', method, flush=True)
            self.send_error(400)
            return
        data = json.dumps({'id': req['id'], 'result': result, 'error': None}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if sys.argv[1] == 'node':
    HTTPServer(('0.0.0.0', 32413), Node).serve_forever()

user = 'fixture@example.com'
s = json.loads(state.read_text()) if state.exists() else {'password': secrets.token_urlsafe(24) + 'Aa1!'}


def api(path, body=None, method=None):
    headers = {'Content-Type': 'application/json'}
    if path != 'users':
        auth = base64.b64encode((user + ':' + s['password']).encode()).decode()
        headers['Authorization'] = 'Basic ' + auth
    req = urllib.request.Request('http://hosttri:8080/api/v1/' + path,
                                 None if body is None else json.dumps(body).encode(), headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return json.loads(r.read() or b'null')
    except urllib.error.HTTPError as e:
        print('HTTP', e.code, path, e.read()[:350].decode().replace(s['password'], '[hidden]'))
        raise


def create():
    inv = api(root + '/invoices', {'amount': '13.50', 'currency': 'USD'})
    path = root + '/invoices/' + inv['id']
    pm = api(path + '/payment-methods')
    tri = next(m for m in pm if m['paymentMethodId'] == 'TRI-CHAIN')
    assert tri['destination'].startswith('TRITestOnly')
    assert tri['paymentLink'].startswith('triangles:' + tri['destination'])
    assert float(tri['amount']) == 270, list(tri)
    print('TRI invoice and payment link verified:', tri['paymentLink'])
    return path, tri['destination']


def pay(path, addr):
    records = json.loads(ledger.read_text()) if ledger.exists() else {}
    key = hashlib.sha256(addr.encode()).hexdigest()
    for confirmed, status in [(False, 'Processing'), (True, 'Settled')]:
        records[key] = {'address': addr, 'value': 270, 'confirmed': confirmed}
        tmp = ledger.with_suffix('.tmp')
        tmp.write_text(json.dumps(records))
        tmp.replace(ledger)
        for _ in range(30):
            actual = api(path)['status']
            if actual == status:
                break
            time.sleep(2)
        assert actual == status, (actual, status)
        print('Invoice reached', actual, flush=True)


if sys.argv[1] == 'before':
    api('users', {'email': user, 'password': s['password'], 'isAdministrator': True})
    s['store'] = api('stores', {'name': 'Disposable TRI', 'defaultCurrency': 'USD'})['id']
    root = 'stores/' + s['store']
    api(root + '/payment-methods/TRI-CHAIN', {'enabled': True, 'config': {'invoiceSettledConfirmationThreshold': 1}}, 'PUT')
    s['path'], s['address'] = create()
    state.write_text(json.dumps(s))
else:
    root = 'stores/' + s['store']
    path = s['path']
    pm = next(x for x in api(path + '/payment-methods') if x['paymentMethodId'] == 'TRI-CHAIN')
    assert pm['destination'] == s['address']
    if sys.argv[1] == 'after':
        assert api(path)['status'] == 'New'
        pay(path, s['address'])
        s['new'], addr = create()
        assert addr != s['address']
        pay(s['new'], addr)
        state.write_text(json.dumps(s))
    else:
        for p in [path, s['new']]:
            assert api(p)['status'] == 'Settled'
            methods = api(p + '/payment-methods')
            assert len(next(x for x in methods if x['paymentMethodId'] == 'TRI-CHAIN')['payments']) == 1
        print('Both invoices stayed settled with one payment each after restart.')
