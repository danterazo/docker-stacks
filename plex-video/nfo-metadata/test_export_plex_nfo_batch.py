import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import export_plex_nfo_batch


def inventory_item(*, rating_key="100", updated_at=1):
    return {
        "media_type": "show",
        "section_key": "1",
        "section_title": "Anime",
        "rating_key": rating_key,
        "title": "Sample Show",
        "original_title": None,
        "year": 2026,
        "added_at": 1,
        "updated_at": updated_at,
        "child_count": 1,
        "leaf_count": 12,
        "show_ordering": None,
    }


class PlexNfoBatchTests(unittest.TestCase):
    def test_inventory_fingerprint_changes_with_plex_metadata(self):
        first = inventory_item()
        changed = inventory_item(updated_at=2)

        self.assertNotEqual(
            export_plex_nfo_batch.inventory_fingerprint(first),
            export_plex_nfo_batch.inventory_fingerprint(changed),
        )

    def test_selection_excludes_protected_rating_key(self):
        inventory = {
            "items": [
                inventory_item(rating_key="100"),
                inventory_item(rating_key="9277"),
            ]
        }
        args = SimpleNamespace(
            section=None,
            rating_key=None,
            exclude_rating_key=["9277"],
            max_items=None,
        )

        selected = export_plex_nfo_batch.select_items(inventory, args)

        self.assertEqual([item["rating_key"] for item in selected], ["100"])

    def test_changed_only_skips_unchanged_verified_item(self):
        item = inventory_item()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            media = root / "episode.mkv"
            nfo = root / "episode.nfo"
            media.write_bytes(b"video")
            nfo.write_bytes(b"<episodedetails />")
            stat = media.stat()
            record = {
                "export_format_version": export_plex_nfo_batch.EXPORT_FORMAT_VERSION,
                "fingerprint": export_plex_nfo_batch.inventory_fingerprint(item),
                "status": "verified",
                "embed_matroska": False,
                "source_files": [
                    {
                        "path": str(media),
                        "size": stat.st_size,
                        "mtime_ns": stat.st_mtime_ns,
                    }
                ],
                "nfo_targets": [
                    {
                        "path": str(nfo),
                        "sha256": hashlib.sha256(nfo.read_bytes()).hexdigest(),
                    }
                ],
            }

            self.assertFalse(
                export_plex_nfo_batch.should_process(
                    record,
                    item,
                    embed_matroska=False,
                    changed_only=True,
                    mode="verify",
                )
            )

    def test_changed_only_reprocesses_changed_or_missing_files(self):
        item = inventory_item()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            media = root / "episode.mkv"
            nfo = root / "episode.nfo"
            media.write_bytes(b"video")
            nfo.write_bytes(b"<episodedetails />")
            stat = media.stat()
            record = {
                "export_format_version": export_plex_nfo_batch.EXPORT_FORMAT_VERSION,
                "fingerprint": export_plex_nfo_batch.inventory_fingerprint(item),
                "status": "applied",
                "embed_matroska": False,
                "source_files": [
                    {
                        "path": str(media),
                        "size": stat.st_size,
                        "mtime_ns": stat.st_mtime_ns,
                    }
                ],
                "nfo_targets": [
                    {
                        "path": str(nfo),
                        "sha256": hashlib.sha256(nfo.read_bytes()).hexdigest(),
                    }
                ],
            }

            nfo.unlink()
            self.assertTrue(
                export_plex_nfo_batch.should_process(
                    record,
                    item,
                    embed_matroska=False,
                    changed_only=True,
                    mode="plan",
                )
            )

            nfo.write_bytes(b"changed")
            media.write_bytes(b"new video")
            os.utime(media, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1))
            self.assertTrue(
                export_plex_nfo_batch.should_process(
                    record,
                    item,
                    embed_matroska=False,
                    changed_only=True,
                    mode="plan",
                )
            )

    def test_changed_only_reprocesses_when_embedding_phase_changes(self):
        item = inventory_item()
        record = {
            "export_format_version": export_plex_nfo_batch.EXPORT_FORMAT_VERSION,
            "fingerprint": export_plex_nfo_batch.inventory_fingerprint(item),
            "status": "applied",
            "embed_matroska": False,
            "source_files": [],
            "nfo_targets": [],
        }

        self.assertTrue(
            export_plex_nfo_batch.should_process(
                record,
                item,
                embed_matroska=True,
                changed_only=True,
                mode="plan",
            )
        )

    def test_changed_only_reprocesses_when_existing_nfo_mode_changes(self):
        item = inventory_item()
        record = {
            "export_format_version": export_plex_nfo_batch.EXPORT_FORMAT_VERSION,
            "fingerprint": export_plex_nfo_batch.inventory_fingerprint(item),
            "status": "verified",
            "embed_matroska": True,
            "embed_existing_nfo": False,
            "source_files": [],
            "nfo_targets": [],
        }

        self.assertTrue(
            export_plex_nfo_batch.should_process(
                record,
                item,
                embed_matroska=True,
                embed_existing_nfo=True,
                changed_only=True,
                mode="plan",
            )
        )

    def test_changed_only_reprocesses_when_fansub_group_changes(self):
        item = inventory_item()
        record = {
            "export_format_version": export_plex_nfo_batch.EXPORT_FORMAT_VERSION,
            "fingerprint": export_plex_nfo_batch.inventory_fingerprint(item),
            "status": "verified",
            "embed_matroska": True,
            "embed_existing_nfo": True,
            "fansub_group": "FirstSubs",
            "source_files": [],
            "nfo_targets": [],
        }

        self.assertTrue(
            export_plex_nfo_batch.should_process(
                record,
                item,
                embed_matroska=True,
                embed_existing_nfo=True,
                fansub_group="SecondSubs",
                changed_only=True,
                mode="plan",
            )
        )

    def test_changed_only_reprocesses_when_media_directories_change(self):
        item = inventory_item()
        record = {
            "export_format_version": export_plex_nfo_batch.EXPORT_FORMAT_VERSION,
            "fingerprint": export_plex_nfo_batch.inventory_fingerprint(item),
            "status": "verified",
            "embed_matroska": True,
            "embed_existing_nfo": True,
            "fansub_group": "ExampleSubs",
            "media_directories": ["/media/First"],
            "source_files": [],
            "nfo_targets": [],
        }

        self.assertTrue(
            export_plex_nfo_batch.should_process(
                record,
                item,
                embed_matroska=True,
                embed_existing_nfo=True,
                fansub_group="ExampleSubs",
                media_directories=["/media/Second"],
                changed_only=True,
                mode="plan",
            )
        )

    def test_changed_only_skips_complete_plan_but_not_apply(self):
        item = inventory_item()
        record = {
            "export_format_version": export_plex_nfo_batch.EXPORT_FORMAT_VERSION,
            "fingerprint": export_plex_nfo_batch.inventory_fingerprint(item),
            "status": "planned",
            "embed_matroska": False,
            "source_files": [],
            "nfo_targets": [
                {
                    "path": "/missing/offline-copy.nfo",
                    "sha256": "planned-output",
                }
            ],
        }

        self.assertFalse(
            export_plex_nfo_batch.should_process(
                record,
                item,
                embed_matroska=False,
                changed_only=True,
                mode="plan",
            )
        )
        self.assertTrue(
            export_plex_nfo_batch.should_process(
                record,
                item,
                embed_matroska=False,
                changed_only=True,
                mode="apply",
            )
        )

    def test_verify_report_requires_unchanged_targets(self):
        self.assertTrue(
            export_plex_nfo_batch.report_is_success(
                {
                    "actions": [{"action": "unchanged"}],
                    "matroska_actions": [{"action": "unchanged"}],
                },
                "verify",
            )
        )
        self.assertFalse(
            export_plex_nfo_batch.report_is_success(
                {
                    "actions": [{"action": "would-overwrite"}],
                    "matroska_actions": [],
                },
                "verify",
            )
        )

    def test_apply_report_requires_stream_verification(self):
        self.assertFalse(
            export_plex_nfo_batch.report_is_success(
                {
                    "actions": [{"action": "written"}],
                    "matroska_actions": [{"action": "embedded"}],
                },
                "apply",
            )
        )
        self.assertTrue(
            export_plex_nfo_batch.report_is_success(
                {
                    "actions": [{"action": "written"}],
                    "matroska_actions": [
                        {
                            "action": "embedded",
                            "stream_hash_verified": True,
                        }
                    ],
                },
                "apply",
            )
        )

    def test_manifest_round_trip_is_valid_json(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "manifest.json"
            payload = export_plex_nfo_batch.load_manifest(path)
            payload["items"]["show:1:100"] = {
                "inventory": inventory_item(),
                "status": "planned",
            }

            export_plex_nfo_batch.atomic_write_json(path, payload)

            self.assertEqual(
                json.loads(path.read_text(encoding="utf-8")),
                payload,
            )

    def test_changed_only_tracks_artwork_and_per_item_supplements(self):
        item = inventory_item()
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "poster.jpg"
            path.write_bytes(b"selected image")
            record = {
                "export_format_version": export_plex_nfo_batch.EXPORT_FORMAT_VERSION,
                "fingerprint": export_plex_nfo_batch.inventory_fingerprint(item),
                "status": "verified",
                "embed_matroska": False,
                "local_artwork": True,
                "supplement_fingerprint": "first",
                "artwork_targets": [
                    {
                        "path": str(path),
                        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    }
                ],
            }
            options = {
                "embed_matroska": False,
                "changed_only": True,
                "mode": "plan",
                "local_artwork": True,
                "metadata_supplement_fingerprint": "first",
            }
            self.assertFalse(
                export_plex_nfo_batch.should_process(record, item, **options)
            )
            for change in (
                {"local_artwork": False},
                {"metadata_supplement_fingerprint": "changed"},
            ):
                self.assertTrue(
                    export_plex_nfo_batch.should_process(
                        record, item, **(options | change)
                    )
                )
            path.unlink()
            self.assertTrue(
                export_plex_nfo_batch.should_process(record, item, **options)
            )

    def test_changed_only_reprocesses_pre_feature_export_records(self):
        item = inventory_item()
        record = {
            "fingerprint": export_plex_nfo_batch.inventory_fingerprint(item),
            "status": "verified",
            "embed_matroska": False,
        }
        self.assertTrue(
            export_plex_nfo_batch.should_process(
                record, item, embed_matroska=False, changed_only=True, mode="plan"
            )
        )

    def test_artwork_reports_require_hash_verification_and_unchanged_verify(self):
        report = {"actions": [], "artwork_actions": [{"action": "written"}]}
        self.assertFalse(export_plex_nfo_batch.report_is_success(report, "apply"))
        report["artwork_actions"][0]["hash_verified"] = True
        self.assertTrue(export_plex_nfo_batch.report_is_success(report, "apply"))
        self.assertFalse(export_plex_nfo_batch.report_is_success(report, "verify"))
        report["artwork_actions"][0]["action"] = "unchanged"
        self.assertTrue(export_plex_nfo_batch.report_is_success(report, "verify"))


if __name__ == "__main__":
    unittest.main()
