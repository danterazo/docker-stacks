#!/usr/bin/env python3
"""Confine existing DNS credentials to their current Caddy guest."""
import json
import pathlib
import sys
import urllib.parse
import urllib.request

HOST = '_acme-challenge.mqtt.samskeyti.net'


def main():
	credentials = pathlib.Path('/docker/caddy/.secrets')
	token = None
	for line in credentials.read_text().splitlines():
		key, separator, value = line.partition('=')
		if separator and key.strip() == 'CLOUDFLARE_API_TOKEN':
			token = value.strip().strip('\"\'')
			break
	assert token, 'existing DNS token missing'

	def request(method, path, body=None):
		data = None if body is None else json.dumps(body).encode()
		req = urllib.request.Request('https://api.cloudflare.com/client/v4/' + path, data=data, method=method)
		req.add_header('Authorization', 'Bearer ' + token)
		req.add_header('Content-Type', 'application/json')
		with urllib.request.urlopen(req, timeout=30) as response:
			result = json.load(response)
		assert result['success'], 'DNS API rejected request'
		return result['result']

	zones = request('GET', 'zones?name=samskeyti.net')
	assert len(zones) == 1 and zones[0]['name'] == 'samskeyti.net'
	zone = zones[0]['id']
	mode = sys.argv[1]
	records = request('GET', 'zones/' + zone + '/dns_records?' + urllib.parse.urlencode({'type': 'TXT', 'name': HOST}))
	if mode == 'probe':
		print(json.dumps({'zone_access': True, 'existing_challenges': len(records)}))
	elif mode == 'create':
		value = sys.argv[2]
		assert len(value) == 43 and all(c.isalnum() or c in '-_' for c in value)
		assert not records, 'existing challenge present; refusing overlap'
		record = request('POST', 'zones/' + zone + '/dns_records', {'type': 'TXT', 'name': HOST, 'content': value, 'ttl': 60})
		print(json.dumps({'record_id': record['id']}))
	elif mode == 'delete':
		record_id = sys.argv[2]
		assert len(record_id) == 32 and all(c in '0123456789abcdef' for c in record_id)
		assert len(records) == 1 and records[0]['id'] == record_id and records[0]['name'] == HOST
		request('DELETE', 'zones/' + zone + '/dns_records/' + record_id)
		print(json.dumps({'challenge_removed': True}))
	else:
		raise ValueError('unsupported mode')


if __name__ == '__main__':
	main()
