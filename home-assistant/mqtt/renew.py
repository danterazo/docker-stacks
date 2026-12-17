#!/usr/bin/env python3
"""Renew only the JetKVM MQTT certificate, without exporting DNS credentials."""
import json
import pathlib
import socket
import subprocess
import time
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent
NAME = '_acme-challenge.mqtt.samskeyti.net'


def run(command, timeout=60):
	result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
	if result.returncode:
		raise RuntimeError('certificate step failed: ' + command[0] + '; ' + result.stderr[-1500:])
	return result.stdout


def ha(mode):
	return json.loads(run(['pct', 'exec', '124', '--', 'docker', 'exec', '--user', '1000:1000', 'home-assistant', 'python', '-c', (ROOT / 'certificate.py').read_text(), mode], timeout=240))


def dns(mode, value=None):
	command = ['pct', 'exec', '203', '--', 'python3', '-c', (ROOT / 'dns.py').read_text(), mode]
	if value is not None:
		command.append(value)
	return json.loads(run(command))


def propagated(value):
	url = 'https://cloudflare-dns.com/dns-query?' + urllib.parse.urlencode({'name': NAME, 'type': 'TXT'})
	request = urllib.request.Request(url, headers={'Accept': 'application/dns-json'})
	with urllib.request.urlopen(request, timeout=20) as response:
		answer = json.load(response)
	return any(item.get('data', '').strip('"') == value for item in answer.get('Answer', []))


def main():
	assert socket.gethostname() == 'cerulean', 'wrong host'
	assert run(['pct', 'status', '124']).strip() == 'status: running'
	state = ha('check')
	print(json.dumps({'certificate': state}), flush=True)
	if not state['renew']:
		return
	dns('probe')
	plan = ha('begin')
	assert len(plan['challenges']) == 1 and plan['challenges'][0]['name'] == NAME
	value = plan['challenges'][0]['value']
	record = dns('create', value)['record_id']
	try:
		for attempt in range(18):
			if propagated(value):
				break
			time.sleep(10)
		else:
			raise RuntimeError('authoritative TXT propagation exceeded 3 minutes')
		print(json.dumps(ha('finish')), flush=True)
	finally:
		print(json.dumps(dns('delete', record)), flush=True)
	containers = run(['pct', 'exec', '124', '--', 'docker', 'ps', '--format', '{{.Names}}']).splitlines()
	if 'mqtt' in containers:
		run(['pct', 'exec', '124', '--', 'docker', 'kill', '--signal=HUP', 'mqtt'])
		print('reloaded only the MQTT broker certificate', flush=True)


if __name__ == '__main__':
	main()
