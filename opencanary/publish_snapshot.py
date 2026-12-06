"""Validate an archived mapper bundle and publish it with transactional integrity state."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from rdflib import Graph
from rdflib.compare import isomorphic

from map_jsonl import BuildError, build_candidate, strict_json


class PublishError(ValueError):
    pass


class UncertainPublication(PublishError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True)


def prepare_request(candidate, state):
    """Rebuild from archived raw bytes and the authoritative accepted server index."""
    candidate = Path(candidate).resolve()

    def read_file(relative):
        path = candidate / relative
        if path.is_symlink() or not path.is_file():
            raise PublishError('candidate requires regular bundle files')
        return path.read_bytes()

    manifest_bytes = read_file('manifest.json')
    manifest = strict_json(manifest_bytes)
    if not isinstance(manifest, dict) or not isinstance(manifest.get('streams'), list):
        raise PublishError('invalid candidate manifest')
    raw_files = {}
    for stream in manifest['streams']:
        if not isinstance(stream, dict):
            raise PublishError('invalid candidate stream')
        relative = stream.get('path')
        if not isinstance(relative, str):
            raise PublishError('invalid archived input path')
        path = Path(relative)
        if path.is_absolute() or '..' in path.parts or not path.parts or path.parts[0] != 'inputs':
            raise PublishError('candidate input is not an archived bundle file')
        if not (candidate / relative).resolve().is_relative_to(candidate / 'inputs'):
            raise PublishError('candidate input escapes bundle')
        raw_files[relative] = read_file(relative)
    # Capture bytes once. All validation and the request use this private staged
    # snapshot, never a second read of potentially edited candidate files.
    turtle = read_file('snapshot.ttl')
    index = strict_json(read_file('integrity.json'))
    report = strict_json(read_file('report.json'))
    if not isinstance(report, dict) or report.get('status') != 'candidate' or report.get('published') is not False:
        raise PublishError('invalid candidate report')
    files = {'snapshot.ttl': turtle, **raw_files}
    if not isinstance(report.get('files'), dict) or set(report['files']) != set(files):
        raise PublishError('candidate file inventory mismatch')
    for name, data in files.items():
        if hashlib.sha256(data).hexdigest() != report['files'][name]:
            raise PublishError('candidate artifact digest mismatch')
    with tempfile.TemporaryDirectory(prefix='honey-validate-') as temp:
        folder = Path(temp)
        staged = folder / 'staged'; staged.mkdir(mode=0o700)
        (staged / 'manifest.json').write_bytes(manifest_bytes)
        for name, data in raw_files.items():
            target = staged / name; target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data); target.chmod(0o600)
        baseline = None
        if state.get('revision', 0):
            baseline = folder / 'accepted.json'
            baseline.write_text(canonical(state['integrity']))
        regenerated = folder / 'regenerated'
        expected_report = build_candidate(staged / 'manifest.json', regenerated, baseline)
        expected_index = strict_json((regenerated / 'integrity.json').read_bytes())
        if index != expected_index:
            raise PublishError('candidate integrity index disagrees with raw inputs')
        for key in ['complete_lines', 'published_records', 'unpublished_records', 'incomplete_streams',
                    'incomplete_bytes', 'triples', 'diagnostic_count', 'diagnostics']:
            if report.get(key) != expected_report.get(key):
                raise PublishError('candidate report disagrees with raw inputs')
        try:
            if not isomorphic(Graph().parse(data=turtle, format='turtle'),
                              Graph().parse(regenerated / 'snapshot.ttl', format='turtle')):
                raise PublishError('candidate RDF disagrees with raw inputs')
        except PublishError:
            raise
        except Exception as error:
            raise PublishError('candidate RDF is invalid') from error
    asserted = turtle.decode('utf-8')
    integrity_json = canonical(index)
    inputs_json = canonical({name: digest for name, digest in report['files'].items() if name.startswith('inputs/')})
    schema = state['active_schema_sha256']
    candidate_id = hashlib.sha256(('snapshot-v1\n' + schema + '\n' + asserted + '\n' + integrity_json + '\n' + inputs_json).encode('utf-8')).hexdigest()
    return {'candidate_id': candidate_id, 'expected_revision': state['revision'], 'schema_sha256': schema,
            'asserted_turtle': asserted, 'integrity_json': integrity_json, 'inputs_json': inputs_json}


class Control:
    def __init__(self, url, token, timeout=120):
        address = urlsplit(url)
        if address.scheme not in {'http', 'https'} or not address.hostname or address.username or address.password or address.query or address.fragment:
            raise PublishError('invalid control URL')
        if not token or len(token) < 32:
            raise PublishError('control token must have at least 32 characters')
        self.url, self.token, self.timeout = url.rstrip('/'), token, timeout
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    def request(self, path, value=None):
        data = canonical(value).encode('utf-8') if value is not None else None
        req = Request(self.url + path, data=data, headers={'Authorization': 'Bearer ' + self.token,
                                                         'Content-Type': 'application/json', 'Accept': 'application/json'})
        with self.opener.open(req, timeout=self.timeout) as response:
            return json.load(response)

    def state(self):
        return self.request('/state')

    def publish(self, payload):
        try:
            accepted = self.request('/publish', payload)
            if accepted.get('candidate_id') != payload['candidate_id']:
                raise UncertainPublication('unexpected publication acknowledgement; inspect server state')
            return accepted
        except HTTPError as error:
            if error.code < 500:
                raise PublishError(f'publication rejected (HTTP {error.code}); rebuild against current accepted state') from error
            return self.reconcile(payload)
        except (URLError, TimeoutError, ConnectionError, json.JSONDecodeError):
            return self.reconcile(payload)

    def reconcile(self, payload):
        # A lost response is not a failed commit. The server may still be preparing
        # or committing after this lookup, so an old state cannot prove failure.
        try:
            state = self.state()
            if state.get('candidate_id') == payload['candidate_id']:
                return state
        except (OSError, ValueError):
            pass
        raise UncertainPublication('publication outcome not confirmed; inspect server state or retry the same candidate')


def publish_candidate(candidate, control):
    return control.publish(prepare_request(candidate, control.state()))


def build_and_publish(manifest, output, control):
    state = control.state()
    with tempfile.TemporaryDirectory(prefix='honey-baseline-') as temp:
        baseline = None
        if state.get('revision', 0):
            baseline = Path(temp) / 'accepted.json'
            baseline.write_text(canonical(state['integrity']))
        build_candidate(manifest, output, baseline)
    return control.publish(prepare_request(output, state))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--candidate', type=Path, help='Existing immutable candidate bundle')
    source.add_argument('--manifest', type=Path, help='Build and publish registered inputs in one command')
    parser.add_argument('--output', type=Path, help='New candidate directory when using --manifest')
    parser.add_argument('--control-url', required=True, help='Internal/loopback snapshot control service')
    args = parser.parse_args()
    if bool(args.manifest) != bool(args.output):
        parser.error('--manifest requires --output; --candidate does not accept --output')
    try:
        control = Control(args.control_url, os.environ.get('SNAPSHOT_TOKEN'))
        result = (build_and_publish(args.manifest, args.output, control) if args.manifest
                  else publish_candidate(args.candidate, control))
    except UncertainPublication as error:
        print(json.dumps({'status': 'uncertain', 'error': str(error)}), file=sys.stderr)
        return 3
    except (BuildError, PublishError, OSError, ValueError) as error:
        # No raw records, passwords or token values are printed.
        message = f'control request failed (HTTP {error.code})' if isinstance(error, HTTPError) else str(error)
        print(json.dumps({'status': 'failed', 'error': message}), file=sys.stderr)
        return 2
    print(json.dumps({key: result[key] for key in ['revision', 'candidate_id', 'asserted_triples', 'effective_triples']} | {'status': 'published'}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
