#!/usr/bin/env python3

import unittest

import tmm_native_update


class TmmNativeUpdateTests(unittest.TestCase):
    def test_movie_commands_are_new_only_after_update(self):
        self.assertEqual(
            tmm_native_update.build_commands(entity='movie'),
            [
                {'action': 'update'},
                {'action': 'scrape', 'scope': {'name': 'new'}},
                {'action': 'writeNfo', 'scope': {'name': 'new'}},
            ],
        )

    def test_tvshow_commands_are_new_only_after_update(self):
        self.assertEqual(
            tmm_native_update.build_commands(entity='tvshow'),
            [
                {'action': 'update'},
                {'action': 'scrape', 'scope': {'name': 'new'}},
                {'action': 'writeNfo', 'scope': {'name': 'new'}},
            ],
        )

    def test_selected_entities_expands_all_in_dependency_order(self):
        self.assertEqual(
            tmm_native_update.selected_entities(value='all'),
            ['movie', 'tvshow'],
        )

    def test_image_download_counts_as_busy(self):
        self.assertTrue(
            tmm_native_update.state_is_busy(
                state={'imageDownloadsRunning': True}
            )
        )

    def test_idle_state_is_not_busy(self):
        self.assertFalse(tmm_native_update.state_is_busy(state={}))

    def test_unknown_entity_is_rejected(self):
        with self.assertRaises(tmm_native_update.TmmMaintenanceError):
            tmm_native_update.build_commands(entity='music')


if __name__ == '__main__':
    unittest.main()