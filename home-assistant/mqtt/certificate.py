#!/usr/bin/env python3
"""Issue the MQTT-only certificate using the existing HA ACME dependencies."""
import datetime
import json
import os
import pathlib
import sys

import josepy
from acme import challenges, client, crypto_util, messages
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

ROOT = pathlib.Path('/config/mqtt-tls')
BROKER = ROOT / 'broker'
HOST = 'mqtt.samskeyti.net'
DIRECTORY = 'https://acme-v02.api.letsencrypt.org/directory'


def key_file(name):
	path = (BROKER if name == 'server.key' else ROOT) / name
	if not path.exists():
		key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
		data = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
		fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
		with os.fdopen(fd, 'wb') as stream:
			stream.write(data)
	return serialization.load_pem_private_key(path.read_bytes(), password=None)


def connection():
	key = josepy.JWKRSA(key=key_file('account.key'))
	net = client.ClientNetwork(key=key, user_agent='homelab-jetkvm-mqtt-certificate/1', timeout=30)
	directory = messages.Directory.from_json(net.get(DIRECTORY).json())
	acme = client.ClientV2(directory=directory, net=net)
	registration = ROOT / 'registration.json'
	if registration.exists():
		net.account = messages.RegistrationResource.from_json(json.loads(registration.read_text()))
	else:
		account = acme.new_account(messages.NewRegistration.from_data(email='admin.s91sr@samskeyti.net', terms_of_service_agreed=True))
		registration.write_text(json.dumps(account.to_json()))
		os.chmod(registration, 0o600)
	return acme


def main():
	ROOT.mkdir(mode=0o700, exist_ok=True)
	BROKER.mkdir(mode=0o700, exist_ok=True)
	mode = sys.argv[1]
	if mode == 'check':
		path = BROKER / 'fullchain.pem'
		if not path.exists():
			print(json.dumps({'renew': True, 'exists': False}))
			return
		cert = x509.load_pem_x509_certificate(path.read_bytes())
		days = (cert.not_valid_after_utc - datetime.datetime.now(datetime.timezone.utc)).total_seconds() / 86400
		print(json.dumps({'renew': days < 30, 'days': round(days, 2), 'expires': cert.not_valid_after_utc.isoformat()}))
		return
	acme = connection()
	if mode == 'begin':
		key = key_file('server.key')
		pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
		csr = crypto_util.make_csr(pem, [HOST])
		order = acme.new_order(csr)
		(ROOT / 'order.json').write_text(json.dumps(order.to_json()))
		items = []
		for auth in order.authorizations:
			challenge = next(c for c in auth.body.challenges if isinstance(c.chall, challenges.DNS01))
			items.append({'name': challenge.validation_domain_name(HOST), 'value': challenge.validation(acme.net.key)})
		print(json.dumps({'challenges': items}))
	elif mode == 'finish':
		order = messages.OrderResource.from_json(json.loads((ROOT / 'order.json').read_text()))
		for auth in order.authorizations:
			challenge = next(c for c in auth.body.challenges if isinstance(c.chall, challenges.DNS01))
			acme.answer_challenge(challenge, challenge.response(acme.net.key))
		deadline = datetime.datetime.now() + datetime.timedelta(seconds=180)
		order = acme.poll_and_finalize(order, deadline=deadline)
		cert = x509.load_pem_x509_certificate(order.fullchain_pem.encode())
		assert HOST in cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
		staged = BROKER / 'fullchain.pem.new'
		staged.write_text(order.fullchain_pem)
		staged.replace(BROKER / 'fullchain.pem')
		print(json.dumps({'issued': HOST, 'expires': cert.not_valid_after_utc.isoformat()}))
	else:
		raise ValueError('unsupported mode')


if __name__ == '__main__':
	main()
