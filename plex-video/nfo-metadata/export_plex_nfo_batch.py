#!/usr/bin/env python3
"""Plan and resume full Plex Video NFO exports as offline copies."""

import argparse
import datetime
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import textwrap
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from export_plex_nfo import (
    EXPORT_FORMAT_VERSION,
    load_supplements,
    supplement_fingerprint,
)


COLLECT_PLEX_INVENTORY_SCRIPT = r"""
import json
import sys
import urllib.request
import xml.etree.ElementTree as ET

preferences, plex_url = sys.argv[1:]
token = ET.parse(preferences).getroot().attrib["PlexOnlineToken"]
base = plex_url.rstrip("/")
headers = {"Accept": "application/json", "X-Plex-Token": token}


def get_json(path):
    request = urllib.request.Request(base + path, headers=headers)
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.load(response)["MediaContainer"]


items = []
sections = get_json("/library/sections").get("Directory", [])
for section in sections:
    section_type = section.get("type")
    if section_type not in {"show", "movie"}:
        continue
    plex_type = "2" if section_type == "show" else "1"
    rows = get_json(
        f"/library/sections/{section['key']}/all?type={plex_type}"
    ).get("Metadata", [])
    for item in rows:
        items.append(
            {
                "media_type": section_type,
                "section_key": str(section["key"]),
                "section_title": section["title"],
                "rating_key": str(item["ratingKey"]),
                "title": item.get("title"),
                "original_title": item.get("originalTitle"),
                "year": item.get("year"),
                "added_at": item.get("addedAt"),
                "updated_at": item.get("updatedAt"),
                "child_count": item.get("childCount"),
                "leaf_count": item.get("leafCount"),
                "show_ordering": item.get("showOrdering"),
            }
        )
print(
    json.dumps(
        {
            "sections": [
                {
                    "key": str(section["key"]),
                    "title": section["title"],
                    "type": section["type"],
                    "agent": section.get("agent"),
                    "scanner": section.get("scanner"),
                }
                for section in sections
            ],
            "items": items,
        }
    )
)
"""


def utc_now():
    return datetime.datetime.now(datetime.UTC).isoformat()


def atomic_write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            prefix=f".{path.name}.",
            suffix=".tmp",
            dir=path.parent,
            delete=False,
        ) as handle:
            temporary = Path(handle.name)
            handle.write(
                (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode(
                    "utf-8"
                )
            )
            handle.flush()
            os.fsync(handle.fileno())
        temporary.chmod(0o644)
        os.replace(temporary, path)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()


def load_manifest(path):
    if not path.exists():
        return {
            "schema": 1,
            "purpose": "offline-copy",
            "plex_source_of_truth": True,
            "items": {},
            "retired_items": {},
        }
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema") != 1:
        raise ValueError(f"Unsupported manifest schema: {payload.get('schema')}")
    return payload


def inventory_fingerprint(item):
    encoded = json.dumps(
        item,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def inventory_key(item):
    return (
        f"{item['media_type']}:{item['section_key']}:{item['rating_key']}"
    )


def fetch_inventory(*, ctid, preferences, plex_url):
    result = subprocess.run(
        [
            "pct",
            "exec",
            str(ctid),
            "--",
            "python3",
            "-",
            preferences,
            plex_url,
        ],
        input=textwrap.dedent(COLLECT_PLEX_INVENTORY_SCRIPT).encode(),
        check=True,
        capture_output=True,
    )
    return json.loads(result.stdout)


def file_matches(entry):
    path = Path(entry["path"])
    try:
        stat = path.stat()
    except FileNotFoundError:
        return False
    return (
        stat.st_size == int(entry["size"])
        and stat.st_mtime_ns == int(entry["mtime_ns"])
    )


def nfo_matches(entry):
    path = Path(entry["path"])
    if not path.is_file():
        return False
    return hashlib.sha256(path.read_bytes()).hexdigest() == entry["sha256"]


def should_process(
    record,
    item,
    *,
    embed_matroska,
    embed_existing_nfo=False,
    fansub_group=None,
    media_directories=None,
    changed_only,
    mode,
    local_artwork=False,
    metadata_supplement_fingerprint=None,
):
    if not changed_only or not record:
        return True
    if record.get("export_format_version") != EXPORT_FORMAT_VERSION:
        return True
    if record.get("fingerprint") != inventory_fingerprint(item):
        return True
    if record.get("embed_matroska") != embed_matroska:
        return True
    if record.get("embed_existing_nfo", False) != embed_existing_nfo:
        return True
    if record.get("fansub_group") != fansub_group:
        return True
    if record.get("media_directories", []) != sorted(media_directories or []):
        return True
    if record.get("local_artwork", False) != local_artwork:
        return True
    if record.get("supplement_fingerprint") != metadata_supplement_fingerprint:
        return True
    if record.get("status") not in {"applied", "verified", "planned"}:
        return True
    if not all(file_matches(entry) for entry in record.get("source_files", [])):
        return True
    if record["status"] == "planned":
        return mode == "apply"
    return not all(
        nfo_matches(entry)
        for entry in record.get("nfo_targets", []) + record.get("artwork_targets", [])
    )


def report_is_success(report, mode):
    artwork_actions = report.get("artwork_actions", [])
    actions = report.get("actions", []) + artwork_actions
    matroska_actions = report.get("matroska_actions", [])
    if mode == "verify":
        if any(action.get("action") != "unchanged" for action in actions):
            return False
        return all(action.get("action") == "unchanged" for action in matroska_actions)
    if mode == "apply":
        return (
            all(action.get("action") in {"written", "unchanged"} for action in actions)
            and all(action.get("hash_verified") is True for action in artwork_actions)
            and all(
                action.get("action") in {"embedded", "unchanged"}
                and (
                    action.get("action") != "embedded"
                    or action.get("stream_hash_verified") is True
                )
                for action in matroska_actions
            )
        )
    return all(
        action.get("action") in {"unchanged", "would-create", "would-overwrite"}
        for action in actions
    ) and all(
        action.get("action") in {"unchanged", "would-embed", "would-overwrite"}
        for action in matroska_actions
    )


def compact_record(
    item,
    mode,
    report,
    report_path,
    embed_matroska,
    embed_existing_nfo=False,
    fansub_group=None,
    media_directories=None,
):
    nfo_actions = report.get("actions", [])
    matroska_actions = report.get("matroska_actions", [])
    if mode == "verify":
        status = "verified"
    elif mode == "apply":
        status = "applied"
    else:
        status = "planned"
    return {
        "export_format_version": report.get("export_format_version"),
        "inventory": item,
        "fingerprint": inventory_fingerprint(item),
        "status": status,
        "last_mode": mode,
        "last_run_at": utc_now(),
        "embed_matroska": embed_matroska,
        "embed_existing_nfo": embed_existing_nfo,
        "fansub_group": fansub_group,
        "media_directories": sorted(media_directories or []),
        "local_artwork": report.get("local_artwork", False),
        "supplement_fingerprint": report.get("supplement_fingerprint"),
        "artwork_targets": report.get("artwork_targets", []),
        "artwork_action_counts": count_actions(report.get("artwork_actions", [])),
        "report_file": str(report_path),
        "source_files": report.get("source_files", []),
        "nfo_targets": report.get("nfo_targets_manifest", []),
        "nfo_action_counts": count_actions(nfo_actions),
        "matroska_action_counts": count_actions(matroska_actions),
        "nfo_target_count": report.get("nfo_targets", 0),
        "matroska_target_count": report.get("matroska_targets", 0),
        "matroska_unsupported": report.get("matroska_unsupported", []),
        "missing_media": report.get("missing_media", []),
        "unresolved_artwork": report.get("unresolved_artwork", []),
    }


def count_actions(actions):
    result = {}
    for action in actions:
        name = action.get("action", "unknown")
        result[name] = result.get(name, 0) + 1
    return result


def exporter_command(args, item):
    command = [
        sys.executable,
        str(args.exporter),
        f"--{item['media_type']}-rating-key",
        item["rating_key"],
        "--allowed-plex-root",
        args.allowed_plex_root,
        "--plex-prefix",
        args.plex_prefix,
        "--filesystem-prefix",
        args.filesystem_prefix,
        "--preferences",
        args.preferences,
        "--plex-url",
        args.plex_url,
        "--pct-ctid",
        str(args.pct_ctid),
        "--episode-workers",
        str(args.episode_workers),
        "--artwork-workers",
        str(args.artwork_workers),
        "--embed-workers",
        str(args.embed_workers),
    ]
    if args.overwrite:
        command.append("--overwrite")
    if args.embed_matroska:
        command.append("--embed-matroska")
    if args.embed_existing_nfo:
        command.append("--embed-existing-nfo")
    if args.fansub_group:
        command.extend(["--fansub-group", args.fansub_group])
    for media_directory in args.media_directory or []:
        command.extend(["--media-directory", media_directory])
    if args.local_artwork:
        command.append("--local-artwork")
    if args.overwrite_artwork:
        command.append("--overwrite-artwork")
    if args.supplements is not None:
        command.extend(["--supplements", str(args.supplements)])
    if args.mode == "apply":
        command.append("--apply")
    return command


def run_item(args, item, report_directory):
    command = exporter_command(args, item)
    try:
        result = subprocess.run(
            command,
            check=True,
            capture_output=True,
            text=True,
        )
        report = json.loads(result.stdout)
        if not report_is_success(report, args.mode):
            raise ValueError(
                "export report contains actions inconsistent with the "
                f"{args.mode} mode"
            )
        report_path = report_directory / (
            f"{item['media_type']}-{item['section_key']}-"
            f"{item['rating_key']}.json"
        )
        atomic_write_json(report_path, report)
        return {
            "item": item,
            "record": compact_record(
                item,
                args.mode,
                report,
                report_path,
                args.embed_matroska,
                args.embed_existing_nfo,
                args.fansub_group,
                args.media_directory,
            ),
            "error": None,
        }
    except Exception as exc:
        error = str(exc)
        if isinstance(exc, subprocess.CalledProcessError):
            error = (exc.stderr or exc.stdout or str(exc)).strip()
        return {
            "item": item,
            "record": {
                "inventory": item,
                "fingerprint": inventory_fingerprint(item),
                "status": "failed",
                "last_mode": args.mode,
                "last_run_at": utc_now(),
                "embed_matroska": args.embed_matroska,
                "embed_existing_nfo": args.embed_existing_nfo,
                "fansub_group": args.fansub_group,
                "media_directories": sorted(args.media_directory or []),
                "error": error,
            },
            "error": error,
        }


def select_items(inventory, args):
    sections = set(args.section or [])
    rating_keys = set(args.rating_key or [])
    excluded_rating_keys = set(args.exclude_rating_key or [])
    result = []
    for item in inventory.get("items", []):
        if sections and item["section_title"] not in sections:
            continue
        if rating_keys and item["rating_key"] not in rating_keys:
            continue
        if item["rating_key"] in excluded_rating_keys:
            continue
        result.append(item)
    result.sort(
        key=lambda row: (
            row["section_title"],
            row["title"],
            row["rating_key"],
        )
    )
    if args.max_items:
        result = result[: args.max_items]
    return result


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--mode", choices=("plan", "apply", "verify"), default="plan")
    parser.add_argument("--inventory-only", action="store_true")
    parser.add_argument("--section", action="append")
    parser.add_argument("--rating-key", action="append")
    parser.add_argument("--exclude-rating-key", action="append")
    parser.add_argument("--max-items", type=int)
    parser.add_argument("--changed-only", action="store_true")
    parser.add_argument("--retry-failed", action="store_true")
    parser.add_argument("--fail-fast", action="store_true")
    parser.add_argument("--checkpoint-every", type=int, default=25)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--embed-matroska", action="store_true")
    parser.add_argument("--embed-existing-nfo", action="store_true")
    parser.add_argument("--fansub-group")
    parser.add_argument("--media-directory", action="append")
    parser.add_argument("--local-artwork", action="store_true")
    parser.add_argument("--overwrite-artwork", action="store_true")
    parser.add_argument("--supplements", type=Path)
    parser.add_argument("--plex-url", default="http://127.0.0.1:32400")
    parser.add_argument(
        "--preferences",
        default=(
            "/docker/plex-video/data/plex/"
            "Library/Application Support/Plex Media Server/Preferences.xml"
        ),
    )
    parser.add_argument("--pct-ctid", type=int, default=108)
    parser.add_argument("--allowed-plex-root", default="/media/videos")
    parser.add_argument("--plex-prefix", default="/media/videos")
    parser.add_argument("--filesystem-prefix", default="/tank/media/videos")
    parser.add_argument("--episode-workers", type=int, default=4)
    parser.add_argument("--artwork-workers", type=int, default=4)
    parser.add_argument("--embed-workers", type=int, default=2)
    parser.add_argument(
        "--exporter",
        type=Path,
        default=Path(__file__).with_name("export_plex_nfo.py"),
    )
    parser.add_argument("--report-directory", type=Path)
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers must be positive")
    if args.checkpoint_every < 1:
        parser.error("--checkpoint-every must be positive")
    if args.mode == "apply" and not args.overwrite:
        parser.error("--mode apply requires explicit --overwrite")
    if args.overwrite_artwork and not args.local_artwork:
        parser.error("--overwrite-artwork requires --local-artwork")
    if args.embed_existing_nfo and not args.embed_matroska:
        parser.error("--embed-existing-nfo requires --embed-matroska")
    if args.embed_existing_nfo and (args.local_artwork or args.overwrite_artwork):
        parser.error("--embed-existing-nfo does not permit artwork writes")
    if args.fansub_group and not args.embed_matroska:
        parser.error("--fansub-group requires --embed-matroska")
    if args.media_directory and not args.embed_matroska:
        parser.error("--media-directory requires --embed-matroska")
    if not args.exporter.is_file():
        parser.error(f"--exporter does not exist: {args.exporter}")
    return args


def main():
    args = parse_args()
    supplements = load_supplements(args.supplements)
    manifest = load_manifest(args.manifest)
    inventory = fetch_inventory(
        ctid=args.pct_ctid,
        preferences=args.preferences,
        plex_url=args.plex_url,
    )
    selected = select_items(inventory, args)
    if args.retry_failed:
        selected = [
            item
            for item in selected
            if manifest["items"].get(inventory_key(item), {}).get("status")
            == "failed"
        ]
    now = utc_now()
    manifest["last_inventory_at"] = now
    manifest["sections"] = inventory.get("sections", [])
    manifest["last_inventory_count"] = len(inventory.get("items", []))
    discovered = {
        inventory_key(item): {
            "fingerprint": inventory_fingerprint(item),
            "inventory": item,
            "seen_at": now,
        }
        for item in selected
    }
    if args.inventory_only:
        manifest["latest_inventory"] = discovered
        atomic_write_json(args.manifest, manifest)
        print(
            json.dumps(
                {
                    "inventory_only": True,
                    "manifest": str(args.manifest),
                    "sections": len(inventory.get("sections", [])),
                    "selected_items": len(selected),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    report_directory = args.report_directory or args.manifest.with_name(
        args.manifest.stem + ".reports"
    )
    report_directory.mkdir(parents=True, exist_ok=True)
    pending = []
    skipped = []
    for item in selected:
        key = inventory_key(item)
        existing = manifest["items"].get(key)
        if should_process(
            existing,
            item,
            embed_matroska=args.embed_matroska,
            embed_existing_nfo=args.embed_existing_nfo,
            fansub_group=args.fansub_group,
            media_directories=args.media_directory,
            changed_only=args.changed_only and args.mode != "verify",
            mode=args.mode,
            local_artwork=args.local_artwork,
            metadata_supplement_fingerprint=supplement_fingerprint(
                supplements.get(f"{item['media_type']}:{item['rating_key']}")
            ),
        ):
            pending.append(item)
        else:
            skipped.append(key)

    summary = {
        "mode": args.mode,
        "embed_matroska": args.embed_matroska,
        "embed_existing_nfo": args.embed_existing_nfo,
        "fansub_group": args.fansub_group,
        "media_directories": sorted(args.media_directory or []),
        "local_artwork": args.local_artwork,
        "excluded_rating_keys": args.exclude_rating_key or [],
        "selected": len(selected),
        "pending": len(pending),
        "skipped": len(skipped),
        "completed": 0,
        "failed": 0,
        "retired_not_deleted": 0,
    }
    errors = []
    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        futures = [
            (item, executor.submit(run_item, args, item, report_directory))
            for item in pending
        ]
        for item, future in futures:
            outcome = future.result()
            key = inventory_key(item)
            manifest["items"][key] = outcome["record"]
            if outcome["error"]:
                summary["failed"] += 1
                errors.append(
                    {
                        "item": key,
                        "title": item["title"],
                        "error": outcome["error"],
                    }
                )
                if args.fail_fast:
                    for _remaining, remaining_future in futures:
                        remaining_future.cancel()
                    break
            else:
                summary["completed"] += 1
            if (
                summary["completed"] + summary["failed"]
            ) % args.checkpoint_every == 0:
                manifest["last_run"] = summary
                atomic_write_json(args.manifest, manifest)

    current_keys = {inventory_key(item) for item in inventory.get("items", [])}
    for key, record in manifest["items"].items():
        if key not in current_keys:
            retired = dict(record)
            retired["missing_from_latest_inventory"] = now
            retired["sidecars_retained"] = True
            manifest["retired_items"][key] = retired
            summary["retired_not_deleted"] += 1
    manifest["last_run"] = summary
    atomic_write_json(args.manifest, manifest)
    summary["manifest"] = str(args.manifest)
    summary["report_directory"] = str(report_directory)
    summary["errors"] = errors
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
