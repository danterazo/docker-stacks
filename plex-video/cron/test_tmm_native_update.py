#!/usr/bin/env python3

import http.client
import unittest
from unittest import mock
import urllib.error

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
                {
                    'action': 'downloadTheme',
                    'scope': {'name': 'new'},
                    'args': {'onlyMissing': True},
                },
                {'action': 'writeNfo', 'scope': {'name': 'new'}},
            ],
        )

    def test_movie_sync_does_not_download_themes(self):
        self.assertNotIn(
            'downloadTheme',
            [
                command['action']
                for command in tmm_native_update.build_commands(
                    entity='movie'
                )
            ],
        )

    def test_targeted_tvshow_update_downloads_only_missing_theme(self):
        commands = tmm_native_update.build_commands(
            entity='tvshow',
            operation='update',
            target_path='/media/videos/tv-shows/Example Show',
        )
        self.assertIn(
            {
                'action': 'downloadTheme',
                'scope': {
                    'name': 'path',
                    'args': ['/media/videos/tv-shows/Example Show'],
                },
                'args': {'onlyMissing': True},
            },
            commands,
        )

    def test_scan_log_event_is_reported_as_update(self):
        self.assertEqual(
            tmm_native_update.parse_tmm_log_event(
                'INFO - Starting "update data sources" on datasource: '
                '/media/videos/anime'
            ),
            {'kind': 'scan', 'path': '/media/videos/anime'},
        )

    def test_fresh_scrape_log_event_names_item_and_provider(self):
        self.assertEqual(
            tmm_native_update.parse_tmm_log_event(
                "INFO - Scraping episode 'Pilot' (S1 E1) with 'tmdb'"
            ),
            {
                'kind': 'fresh',
                'item': "episode 'Pilot' (S1 E1)",
                'provider': 'tmdb',
            },
        )

    def test_human_download_output_uses_blue(self):
        self.assertEqual(
            tmm_native_update.format_human_line(
                label='DOWNLOAD',
                message='artwork requested for 2 TV shows',
                use_color=True,
            ),
            (
                '\033[34m[DOWNLOAD] artwork requested for 2 TV shows'
                '\033[0m'
            ),
        )

    def test_download_library_name_is_capitalized_and_orange(self):
        self.assertEqual(
            tmm_native_update.display_tmm_entity(entity='TV shows'),
            'TV Shows',
        )
        self.assertEqual(
            tmm_native_update.format_human_line(
                label='DOWNLOAD',
                message='artwork requested for 2 TV Shows',
                use_color=True,
                orange_text='TV Shows',
            ),
            (
                '\033[34m[DOWNLOAD] artwork requested for 2 '
                '\033[38;2;255;158;100mTV Shows\033[34m\033[0m'
            ),
        )

    def test_human_update_output_uses_yellow(self):
        self.assertEqual(
            tmm_native_update.format_human_line(
                label='UPDATE',
                message='scanning /media/videos/anime',
                use_color=True,
            ),
            '\033[33m[UPDATE] scanning /media/videos/anime\033[0m',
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


    def test_thumbnail_policy_accepts_disabled_artwork(self):
        tmm_native_update.validate_no_thumb_artwork(
            movies={
                'scraperMetadataConfig': ['POSTER', 'FANART'],
                'showArtworkTypes': ['POSTER', 'FANART'],
                'thumbFilenames': [],
                'movieSetThumbFilenames': [],
                'imageExtraThumbs': False,
            },
            tv_shows={
                'episodeScraperMetadataConfig': ['TITLE'],
                'tvShowScraperMetadataConfig': ['POSTER'],
                'showEpisodeArtworkTypes': [],
                'showSeasonArtworkTypes': ['SEASON_POSTER'],
                'episodeThumbFilenames': [],
                'seasonThumbFilenames': [],
                'thumbFilenames': [],
            },
        )

    def test_thumbnail_policy_rejects_enabled_artwork(self):
        with self.assertRaisesRegex(
            tmm_native_update.TmmMaintenanceError,
            'TV episode scraper metadata',
        ):
            tmm_native_update.validate_no_thumb_artwork(
                movies={},
                tv_shows={'episodeScraperMetadataConfig': ['THUMB']},
            )

    def test_request_retries_transient_disconnect(self):
        client = tmm_native_update.TmmClient(
            connection=tmm_native_update.TmmConnection(
                base_url='http://127.0.0.1:7878/api',
                api_key='test-key',
                connectors={'movie': 'PLEX', 'tvshow': 'PLEX'},
            )
        )
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = b'{"message":"OK","data":{}}'
        with mock.patch.object(
            tmm_native_update.urllib.request,
            'urlopen',
            side_effect=[http.client.RemoteDisconnected('closed'), response],
        ) as urlopen, mock.patch.object(tmm_native_update.time, 'sleep') as sleep:
            self.assertEqual(client.request(endpoint='system'), {'message': 'OK', 'data': {}})
        self.assertEqual(urlopen.call_count, 2)
        sleep.assert_called_once_with(5)

    def test_request_does_not_retry_http_error(self):
        client = tmm_native_update.TmmClient(
            connection=tmm_native_update.TmmConnection(
                base_url='http://127.0.0.1:7878/api',
                api_key='test-key',
                connectors={'movie': 'PLEX', 'tvshow': 'PLEX'},
            )
        )
        error = urllib.error.HTTPError(
            url='http://127.0.0.1:7878/api/system',
            code=500,
            msg='server error',
            hdrs=None,
            fp=mock.MagicMock(read=lambda: b'failed'),
        )
        with mock.patch.object(
            tmm_native_update.urllib.request,
            'urlopen',
            side_effect=error,
        ) as urlopen:
            with self.assertRaisesRegex(
                tmm_native_update.TmmMaintenanceError,
                'HTTP 500',
            ):
                client.request(endpoint='system')
        self.assertEqual(urlopen.call_count, 1)

    def test_request_stops_after_three_transient_failures(self):
        client = tmm_native_update.TmmClient(
            connection=tmm_native_update.TmmConnection(
                base_url='http://127.0.0.1:7878/api',
                api_key='test-key',
                connectors={'movie': 'PLEX', 'tvshow': 'PLEX'},
            )
        )
        with mock.patch.object(
            tmm_native_update.urllib.request,
            'urlopen',
            side_effect=ConnectionResetError('reset'),
        ) as urlopen, mock.patch.object(tmm_native_update.time, 'sleep') as sleep:
            with self.assertRaisesRegex(
                tmm_native_update.TmmMaintenanceError,
                'after 3 attempts',
            ):
                client.request(endpoint='system')
        self.assertEqual(urlopen.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    def test_unknown_entity_is_rejected(self):
        with self.assertRaises(tmm_native_update.TmmMaintenanceError):
            tmm_native_update.build_commands(entity='music')


if __name__ == '__main__':
    unittest.main()
