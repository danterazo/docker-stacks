import assert from "node:assert/strict";
import test from "node:test";
import {
	checkRecord,
	difficulty,
	discordDestination,
	fetchMoneroNetworkDifficulty,
	formatDifficulty,
	formatRecordMessage,
	readBest,
	readMinerBest,
	readXmrBest,
	recordDetails,
	sendRecordNotification,
} from "./best-difficulty.mjs";

function fixture(initial = {}) {
	const state = structuredClone(initial);
	const notifications = [];
	const heartbeats = [];
	const miner = { name: "Antminer-S19K-Pro-Slim-A" };
	return {
		state,
		notifications,
		heartbeats,
		async check(value, overrides = {}) {
			return checkRecord({
				miner,
				state,
				persist: async () => {},
				summary: async () => ({ STATUS: [{ STATUS: "S" }], SUMMARY: [{ "Best Share": value }] }),
				notify: async (...args) => notifications.push(args),
				push: async (...args) => heartbeats.push(args),
				...overrides,
			});
		},
	};
}

test("initial observation establishes a silent baseline", async () => {
	const subject = fixture();
	await subject.check(100);
	assert.equal(subject.notifications.length, 0);
	assert.equal(subject.state["Antminer-S19K-Pro-Slim-A"].highest, "100");
	assert.equal(subject.heartbeats.length, 1);
});

test("only strictly higher records notify; lower values never reset the baseline", async () => {
	const subject = fixture();
	for (const value of [100, 100, 90, 110, 110, 20, 105, 120]) {
		await subject.check(value);
	}
	assert.deepEqual(
		subject.notifications.map((args) => args.slice(1, 3)),
		[
			["100", "110"],
			["110", "120"],
		],
	);
});

test("persisted baseline survives a restart without a duplicate announcement", async () => {
	const subject = fixture({ "Antminer-S19K-Pro-Slim-A": { highest: "200", notified: "200" } });
	await subject.check(200);
	await subject.check(150);
	assert.equal(subject.notifications.length, 0);
});

test("failed delivery remains pending and retries even if miner reports a lower value", async () => {
	const subject = fixture();
	await subject.check(100);
	await assert.rejects(
		subject.check(150, {
			notify: async () => {
				throw new Error("offline");
			},
		}),
	);
	assert.deepEqual(subject.state["Antminer-S19K-Pro-Slim-A"], { highest: "150", notified: "100", details: {} });
	await subject.check(10);
	assert.equal(subject.notifications.length, 1);
	assert.equal(subject.state["Antminer-S19K-Pro-Slim-A"].notified, "150");
});

test("API failure does not create a baseline, notification or heartbeat", async () => {
	const subject = fixture();
	await assert.rejects(
		subject.check(100, {
			summary: async () => {
				throw new Error("unreachable");
			},
		}),
	);
	assert.deepEqual(subject.state, {});
	assert.equal(subject.notifications.length, 0);
	assert.equal(subject.heartbeats.length, 0);
	assert.throws(() => readBest({ STATUS: [{ STATUS: "E" }] }));
	assert.throws(() => readBest({ STATUS: [{ STATUS: "S" }], SUMMARY: [{}] }));
});

test("invalid and imprecise numbers are rejected; integer strings retain precision", () => {
	for (const value of [null, undefined, true, -1, 0.1, Number.MAX_SAFE_INTEGER + 1, "1e10"]) {
		assert.throws(() => difficulty(value));
	}
	assert.equal(difficulty("12345678901234567890"), 12345678901234567890n);
});

test("state is persisted before Discord delivery", async () => {
	const subject = fixture();
	await subject.check(100);
	const order = [];
	await subject.check(110, {
		persist: async () => order.push("persist"),
		notify: async () => order.push("notify"),
	});
	assert.deepEqual(order, ["persist", "notify", "persist"]);
});

test("failed state writes do not advance the in-memory baseline or send records", async () => {
	const subject = fixture();
	const persist = async () => {
		throw new Error("disk full");
	};
	await assert.rejects(subject.check(100, { persist }));
	assert.deepEqual(subject.state, {});
	await subject.check(100);
	await assert.rejects(subject.check(150, { persist }));
	assert.equal(subject.state["Antminer-S19K-Pro-Slim-A"].highest, "100");
	assert.equal(subject.notifications.length, 0);
	await subject.check(150);
	assert.equal(subject.notifications.length, 1);
});

test("difficulty formatting uses mining units without confusing G and T", () => {
	assert.equal(formatDifficulty("6230000000"), "6.23G");
	assert.equal(formatDifficulty(526000000000), "526.00G");
	assert.equal(formatDifficulty(123456000000000), "123.46T");
	assert.equal(formatDifficulty(0), "0.00");
	assert.equal(formatDifficulty(undefined), "Unavailable");
	assert.equal(formatDifficulty(NaN), "Unavailable");
});

test("record messages match the reference layout with aligned identity fields", () => {
	const miner = { name: "Antminer-S19K-Pro-Slim-A", url: "http://192.168.60.10:8080/api" };
	const content = formatRecordMessage(miner, "1000000", "6230000000", {
		hostname: "Antminer-S19K-Pro-Slim-A",
		mac: "00:11:22:33:44:55",
		coin: "BCH",
		networkDifficulty: 526000000000,
	});
	assert.match(content, /New best difficulty found!/);
	assert.match(content, /Diff: \*\*6\.23G\*\* \(BCH Network: 526.00G\)/);
	assert.ok(content.includes("Hostname: Antminer-S19K-Pro-Slim-A\nIP:       192.168.60.10\nMAC:      00:11:22:33:44:55\nCoin:     BCH\n"));
	assert.ok(content.includes("Previous: 1.00M"));
});

test("unknown coin and network are not guessed and metadata cannot break the code block", () => {
	const miner = { name: "Miner", url: "http://192.168.60.20:8080/api" };
	const content = formatRecordMessage(miner, "100", "200", { hostname: "bad```\nhost" });
	assert.doesNotMatch(content, /\(network: Unavailable\)/);
	assert.match(content, /Coin:\s+Unknown/);
	assert.doesNotMatch(content, /Coin:\s+(BTC|BCH)/);
	assert.match(content, /BTC Network:\s+Unavailable/);
	assert.match(content, /BCH Network:\s+Unavailable/);
	assert.equal(content.match(/```/g).length, 2);
});

test("record coin follows matching per-pool best, not preferred or active pool", () => {
	const pools = {
		STATUS: [{ STATUS: "S" }],
		POOLS: [
			{ URL: "stratum+tcp://btc.samskeyti.net:3333", "Best Share": 50, "Stratum Active": true, Priority: 0 },
			{ URL: "stratum+tcp://bch.samskeyti.net:3333", "Best Share": 200, "Stratum Active": true, Priority: 2 },
		],
	};
	const mapping = { "btc.samskeyti.net": "BTC", "bch.samskeyti.net": "BCH" };
	const networks = { BTC: { difficulty: 1000 }, BCH: { difficulty: 500 } };
	const details = recordDetails("200", undefined, pools, mapping, networks, "now");
	assert.equal(details.coin, "BCH");
	assert.equal(details.poolHost, "bch.samskeyti.net");
	assert.equal(details.networkDifficulty, 500);
	assert.equal(recordDetails("999", undefined, pools, mapping, networks, "now").coin, undefined);
	pools.POOLS[0]["Best Share"] = 200;
	assert.equal(recordDetails("200", undefined, pools, mapping, networks, "now").coin, undefined);
});

test("unknown pool hosts and failed pool responses cannot acquire a guessed coin", () => {
	const pools = { STATUS: [{ STATUS: "S" }], POOLS: [{ URL: "stratum+tcp://unknown.example:3333", "Best Share": 200 }] };
	assert.equal(recordDetails("200", undefined, pools, {}, {}, "now").coin, undefined);
	pools.STATUS[0].STATUS = "E";
	assert.equal(recordDetails("200", undefined, pools, { "unknown.example": "BTC" }, {}, "now").coin, undefined);
});

test("a delivery retry preserves the record-time metadata instead of using a new pool", async () => {
	const subject = fixture();
	await subject.check(100);
	const details = { coin: "BTC", networkDifficulty: 123, networkTime: "original observation" };
	await assert.rejects(
		subject.check(200, {
			describe: async () => details,
			notify: async () => {
				throw new Error("offline");
			},
		}),
	);
	await subject.check(150, {
		describe: async () => {
			throw new Error("must not run");
		},
	});
	assert.deepEqual(subject.notifications[0][3], details);
});

test("optional metadata failure does not prevent record delivery", async () => {
	const subject = fixture();
	await subject.check(100);
	await subject.check(200, {
		describe: async () => {
			throw new Error("metadata unavailable");
		},
	});
	assert.equal(subject.notifications.length, 1);
	assert.deepEqual(subject.notifications[0][3], {});
});

test("compact miner display names do not rename persistent record keys", async () => {
	const miner = { name: "Antminer-S19K-Pro-Slim-A", displayName: "S19K Pro Slim A", url: "http://192.168.60.10:8080/api" };
	const content = formatRecordMessage(miner, "100", "200");
	assert.match(content, /Miner:\s+S19K Pro Slim A/);
	const state = {};
	await checkRecord({
		miner,
		state,
		persist: async () => {},
		summary: async () => ({ STATUS: [{ STATUS: "S" }], SUMMARY: [{ "Best Share": 200 }] }),
		notify: async () => {},
		push: async () => {},
	});
	assert.deepEqual(Object.keys(state), ["Antminer-S19K-Pro-Slim-A"]);
});

test("known network difficulties remain visible when the record coin is unknown", () => {
	const miner = { name: "Miner", url: "http://192.168.60.10:8080/api" };
	const content = formatRecordMessage(miner, "100", "200", {
		networks: { BTC: { difficulty: 1000000000000 }, BCH: { difficulty: 500000000000 } },
	});
	assert.match(content, /BTC Network:\s+1.00T/);
	assert.match(content, /BCH Network:\s+500.00G/);
	assert.match(content, /Coin:\s+Unknown/);
	assert.doesNotMatch(content, /Network:[^\n]*Unavailable/);
	assert.doesNotMatch(content, /\(network:/);
});

test("attributed record uses coin-first network label and per-coin lookup", () => {
	const miner = { name: "Miner", url: "http://192.168.60.10:8080/api" };
	const content = formatRecordMessage(miner, "100", "200", {
		coin: "BTC",
		networks: { BTC: { difficulty: 1000000000000 } },
	});
	assert.match(content, /\(BTC Network: 1.00T\)/);
	assert.doesNotMatch(content, /network: 1T BTC/);
});

test("each miner sends only to its own webhook and preserves Discord's configured identity", async () => {
	const environment = {
		LUXOS_DISCORD_WEBHOOK_A: "https://discord.com/api/webhooks/111/example-a",
		LUXOS_DISCORD_WEBHOOK_B: "https://discord.com/api/webhooks/222/example-b",
	};
	const calls = [];
	const send = async (url, options) => calls.push({ url: String(url), payload: JSON.parse(options.body) });
	for (const suffix of ["A", "B"]) {
		const miner = { name: `Miner ${suffix}`, url: "http://192.168.60.10:8080/api", discordWebhookEnv: `LUXOS_DISCORD_WEBHOOK_${suffix}` };
		await sendRecordNotification(miner, "100", "200", {}, { environment, send });
	}
	assert.equal(new URL(calls[0].url).pathname, "/api/webhooks/111/example-a");
	assert.equal(new URL(calls[1].url).pathname, "/api/webhooks/222/example-b");
	for (const call of calls) {
		assert.equal(new URL(call.url).searchParams.get("wait"), "true");
		assert.equal(Object.hasOwn(call.payload, "username"), false);
		assert.equal(Object.hasOwn(call.payload, "avatar_url"), false);
		assert.deepEqual(call.payload.allowed_mentions, { parse: [] });
	}
});

test("missing per-miner webhook cannot fall back to the old shared webhook", () => {
	const miner = { name: "Miner B", discordWebhookEnv: "LUXOS_DISCORD_WEBHOOK_B" };
	const environment = { LUXOS_DISCORD_WEBHOOK: "https://discord.com/api/webhooks/111/old-shared" };
	assert.throws(() => discordDestination(miner, environment), /Missing Discord webhook for Miner B/);
});

test("invalid webhook errors do not disclose credentials or accept other destinations", () => {
	const miner = { name: "Miner A", discordWebhookEnv: "LUXOS_DISCORD_WEBHOOK_A" };
	for (const value of [
		"secret-not-a-url",
		"http://discord.com/api/webhooks/111/secret",
		"https://discord.com.evil.example/api/webhooks/111/secret",
		"https://user:secret@discord.com/api/webhooks/111/secret",
	]) {
		assert.throws(
			() => discordDestination(miner, { LUXOS_DISCORD_WEBHOOK_A: value }),
			(error) => {
				assert.equal(error.message, "Invalid Discord webhook for Miner A");
				return true;
			},
		);
	}
});

test("XMRig uses the highest session best and rejects malformed summaries", () => {
	assert.equal(readXmrBest({ workers: [["kex-xmr-111", "192.168.30.111", 0, 1, 0, 0, 42, 0]] }, "kex-xmr-111"), 42n);
	assert.throws(() => readXmrBest({ kind: "proxy", workers: null }, "kex-xmr-111"));
	assert.throws(() => readXmrBest({ workers: [] }, "kex-xmr-111"));
});

test("miner protocol selects XMRig or LuxOS without changing persistent state keys", async () => {
	const xmrig = { name: "XMRig-Miner-111", type: "xmrig", workerName: "kex-xmr-111" };
	assert.equal(readMinerBest(xmrig, { workers: [["kex-xmr-111", "192.168.30.111", 0, 1, 0, 0, "12345678901234567890", 0]] }), 12345678901234567890n);
	assert.equal(readMinerBest({ type: "luxos" }, { STATUS: [{ STATUS: "S" }], SUMMARY: [{ "Best Share": 123 }] }), 123n);
	const state = {};
	await checkRecord({
		miner: xmrig,
		state,
		persist: async () => {},
		summary: async () => ({ kind: "miner", source: "miner", results: { best: [50] } }),
		notify: async () => {},
		push: async () => {},
	});
	assert.deepEqual(state, { "XMRig-Miner-111": { highest: "50", notified: "50" } });
});

test("XMRig zero is labeled as no accepted share", () => {
	const miner = { name: "XMRig-Miner-111", displayName: "XMRig Miner 111", url: "http://192.168.30.111:18091/1/summary" };
	const content = formatRecordMessage(miner, "0", "0", { coin: "XMR", poolHost: "xmr.samskeyti.net:3333", networkDifficulty: 704857103827 });
	assert.match(content, /Solo share status/);
	assert.match(content, /Status:\s+No accepted share yet/);
	assert.doesNotMatch(content, /New best difficulty found!/);
});

test("XMRig proxy zero accepted remains zero and worker IP mismatch does not matter", () => {
	const response = { workers: [["kex-xmr-111", "192.168.30.111", 0, 0, 0, 0, 50000, 0]] };
	assert.equal(readXmrBest(response, "kex-xmr-111"), 0n);
});

test("XMRig record headlines never label the difficulty source", () => {
	const miner = { name: "XMRig-Miner-111", displayName: "XMRig Miner 111", url: "http://192.168.30.114:18090/1/workers" };
	const content = formatRecordMessage(miner, "0", "50000", {
		coin: "XMR",
		synthetic: true,
		networkDifficulty: 699350270019,
		networkSource: "monerod",
		poolHost: "xmr.samskeyti.net:3333",
	});
	assert.match(content, /New best difficulty found!/);
	assert.doesNotMatch(content, /synthetic/i);
	assert.match(content, /XMR Network: 699.35G/);
	assert.doesNotMatch(content, /XMR Stats:/);
});

test("XMRig proxy fallback keeps heartbeats but never tracks records or notifies", async () => {
	const miner = { name: "XMRig-Miner-111", type: "xmrig", workerName: "kex-xmr-111" };
	const state = { "XMRig-Miner-111": { highest: "100000", notified: "100000" } };
	const persisted = [];
	const notifications = [];
	const heartbeats = [];
	const check = async (records) =>
		checkRecord({
			miner,
			state: records,
			persist: async (next) => persisted.push(next),
			summary: async () => ({ source: "proxy", workers: [["kex-xmr-111", "192.168.30.111", 0, 5, 0, 0, 250000, 0]] }),
			notify: async (...args) => notifications.push(args),
			push: async (...args) => heartbeats.push(args),
			describe: async () => {
				throw new Error("describe must not run for proxy fallback");
			},
		});
	await check(state);
	assert.deepEqual(state, { "XMRig-Miner-111": { highest: "100000", notified: "100000" } });
	assert.deepEqual(persisted, []);
	assert.equal(notifications.length, 0);
	assert.deepEqual(heartbeats, [[miner, "100000", "250000"]]);
	const empty = {};
	await check(empty);
	assert.deepEqual(empty, {});
	assert.deepEqual(heartbeats[1], [miner, "0", "250000"]);
});

test("XMRig proxy zero accepted remains zero", () => {
	const response = { workers: [["kex-xmr-111", "192.168.30.111", 0, 0, 0, 0, 50000, 0]] };
	assert.equal(readXmrBest(response, "kex-xmr-111"), 0n);
});

test("XMRig formatting supplies relevant metadata and omits inapplicable fields", () => {
	const miner = {
		name: "XMRig-Miner-111",
		type: "xmrig",
		displayName: "XMRig Miner 111",
		workerName: "kex-xmr-111",
		url: "http://192.168.30.114:18090/1/workers",
		minerUrl: "http://192.168.30.111:18091/1/summary",
		poolHost: "xmr.samskeyti.net:3333",
		customDifficulty: 50000,
	};
	const content = formatRecordMessage(miner, "0", "50000");
	assert.match(content, /Coin:\s+XMR/);
	assert.match(content, /Pool:\s+xmr\.samskeyti\.net:3333/);
	assert.match(content, /XMR Network: Unavailable/);
	assert.match(content, /As of:\s+202/);
	assert.doesNotMatch(content, /BTC Network|BCH Network|MAC:/);
});

test("precise XMRig session best wins over proxy quantization", () => {
	const minerBest = readXmrBest({ kind: "miner", results: { best: [265955, 158257, 70503] } }, "kex-xmr-111");
	const proxyBest = readXmrBest({ workers: [["kex-xmr-111", "192.168.30.111", 0, 3, 0, 0, 200000, 0]] }, "kex-xmr-111");
	assert.equal(minerBest, 265955n);
	assert.equal(proxyBest, 200000n);
	assert.ok(minerBest > proxyBest);
});

test("Monero network difficulty uses synchronized daemon wide difficulty", async () => {
	const get = async () => ({ json: async () => ({ status: "OK", synchronized: true, difficulty: 50000, wide_difficulty: "0xa2d4864043" }) });
	assert.equal(await fetchMoneroNetworkDifficulty("http://monerod/get_info", get), "699350270019");
	const content = formatRecordMessage({ name: "XMRig", type: "xmrig", workerName: "worker", url: "http://localhost/" }, "200000", "491880", {
		coin: "XMR",
		source: "miner",
		networkSource: "monerod",
		networkDifficulty: await fetchMoneroNetworkDifficulty("http://monerod/get_info", get),
	});
	assert.match(content, /New best difficulty found!/);
	assert.match(content, /Diff: \*\*491\.88K\*\* \(XMR Network: 699\.35G\)/);
	assert.doesNotMatch(content, /synthetic|XMR Stats/);
});

test("Monero network failures are unavailable, never proxy difficulty", async () => {
	const cases = [
		{ status: "BUSY", synchronized: true, difficulty: 50000 },
		{ status: "OK", synchronized: false, difficulty: 50000 },
		{ status: "OK", synchronized: true, difficulty: 50000, wide_difficulty: "invalid" },
		{ status: "OK", synchronized: true, difficulty: 0 },
		{ status: "OK", synchronized: true, difficulty: Number.MAX_SAFE_INTEGER + 1 },
	];
	for (const result of cases) {
		assert.equal(await fetchMoneroNetworkDifficulty("http://monerod/get_info", async () => ({ json: async () => result })), undefined);
	}
	assert.equal(
		await fetchMoneroNetworkDifficulty("http://monerod/get_info", async () => {
			throw new Error("offline");
		}),
		undefined,
	);
	assert.equal(await fetchMoneroNetworkDifficulty(undefined), undefined);
	assert.equal(
		await fetchMoneroNetworkDifficulty("http://monerod/get_info", async () => ({
			json: async () => ({ status: "OK", synchronized: true, difficulty: 699350270019 }),
		})),
		"699350270019",
	);
	const miner = { name: "XMRig", type: "xmrig", workerName: "worker", url: "http://localhost/", customDifficulty: 50000 };
	for (const details of [{ coin: "XMR" }, { coin: "XMR", networkDifficulty: 50000 }, { coin: "XMR", networkSource: "monerod" }]) {
		const content = formatRecordMessage(miner, "200000", "491880", details);
		assert.match(content, /Diff: \*\*491\.88K\*\* \(XMR Network: Unavailable\)/);
		assert.doesNotMatch(content, /XMR (Stats|Network): 50\.00K/);
	}
});
