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
                {'action': 'downloadMissingArtwork', 'scope': {'name': 'new'}},
                {'action': 'writeNfo', 'scope': {'name': 'new'}},
            ],
        )

    def test_tvshow_commands_are_new_only_after_update(self):
        self.assertEqual(
            tmm_native_update.build_commands(entity='tvshow'),
            [
                {'action': 'update'},
                {'action': 'scrape', 'scope': {'name': 'new'}},
                {'action': 'downloadMissingArtwork', 'scope': {'name': 'new'}},
                {'action': 'writeNfo', 'scope': {'name': 'new'}},
            ],
        )

    def test_targeted_nfo_refresh_never_scrapes(self):
        commands = tmm_native_update.build_commands(
            entity='tvshow',
            operation='nfo',
            target_path='/media/videos/anime/Example Show',
        )
        self.assertEqual(
            commands,
            [
                {
                    'action': 'reloadMediaInfo',
                    'scope': {
                        'name': 'path',
                        'args': ['/media/videos/anime/Example Show'],
                    },
                },
                {
                    'action': 'downloadMissingArtwork',
                    'scope': {
                        'name': 'path',
                        'args': ['/media/videos/anime/Example Show'],
                    },
                },
                {
                    'action': 'writeNfo',
                    'scope': {
                        'name': 'path',
                        'args': ['/media/videos/anime/Example Show'],
                    },
                },
            ],
        )
        self.assertNotIn('scrape', [command['action'] for command in commands])

    def test_relative_target_is_normalized_below_videos(self):
        path = tmm_native_update.normalize_target_path(
            path='anime/Example Show'
        )
        self.assertEqual(path, '/media/videos/anime/Example Show')
        self.assertEqual(tmm_native_update.entity_for_path(path=path), 'tvshow')

    def test_target_cannot_escape_videos(self):
        with self.assertRaises(tmm_native_update.TmmMaintenanceError):
            tmm_native_update.normalize_target_path(path='/tank/downloads')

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

    def test_busy_state_includes_queued_work(self):
        self.assertTrue(
            tmm_native_update.state_is_busy(
                state={'queuedMainTasks': 1}
            )
        )


    def test_unknown_entity_is_rejected(self):
        with self.assertRaises(tmm_native_update.TmmMaintenanceError):
            tmm_native_update.build_commands(entity='music')


if __name__ == '__main__':
    unittest.main()