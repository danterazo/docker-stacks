#!/usr/bin/env python3

import json
import tempfile
import unittest
from pathlib import Path

import enforce_tmm_no_thumbs


class EnforceTmmNoThumbsTests(unittest.TestCase):
    def test_movie_policy_removes_only_thumb_artwork(self):
        payload = {
            'scraperMetadataConfig': ['POSTER', 'THUMB', 'EXTRATHUMB'],
            'showArtworkTypes': ['POSTER', 'FANART', 'THUMB'],
            'thumbFilenames': ['FILENAME_LANDSCAPE'],
            'movieSetThumbFilenames': ['KODI_LANDSCAPE'],
            'imageExtraThumbs': True,
            'nfoFilenames': ['FILENAME_NFO'],
        }
        changes = enforce_tmm_no_thumbs.enforce_policy(
            payload=payload,
            entity='movies',
        )
        self.assertEqual(
            payload,
            {
                'scraperMetadataConfig': ['POSTER'],
                'showArtworkTypes': ['POSTER', 'FANART'],
                'thumbFilenames': [],
                'movieSetThumbFilenames': [],
                'imageExtraThumbs': False,
                'nfoFilenames': ['FILENAME_NFO'],
            },
        )
        self.assertIn('imageExtraThumbs', changes)

    def test_tv_policy_removes_only_thumb_artwork(self):
        payload = {
            'episodeScraperMetadataConfig': ['TITLE', 'THUMB'],
            'tvShowScraperMetadataConfig': [
                'POSTER',
                'THUMB',
                'SEASON_THUMB',
            ],
            'showEpisodeArtworkTypes': ['THUMB'],
            'showSeasonArtworkTypes': ['SEASON_POSTER', 'SEASON_THUMB'],
            'episodeThumbFilenames': ['FILENAME_THUMB'],
            'seasonThumbFilenames': ['SEASON_THUMB'],
            'seasonCheckArtwork': ['SEASON_POSTER', 'SEASON_THUMB'],
            'episodeCheckArtwork': ['THUMB'],
            'thumbFilenames': ['LANDSCAPE'],
            'nfoFilenames': ['TV_SHOW'],
        }
        enforce_tmm_no_thumbs.enforce_policy(
            payload=payload,
            entity='tvshows',
        )
        self.assertEqual(payload['episodeScraperMetadataConfig'], ['TITLE'])
        self.assertEqual(payload['tvShowScraperMetadataConfig'], ['POSTER'])
        self.assertEqual(payload['showEpisodeArtworkTypes'], [])
        self.assertEqual(payload['showSeasonArtworkTypes'], ['SEASON_POSTER'])
        self.assertEqual(payload['episodeThumbFilenames'], [])
        self.assertEqual(payload['seasonThumbFilenames'], [])
        self.assertEqual(payload['thumbFilenames'], [])
        self.assertEqual(payload['nfoFilenames'], ['TV_SHOW'])

    def test_update_file_repairs_atomically(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'movies.json'
            path.write_text(json.dumps({'thumbFilenames': ['FILENAME_THUMB']}))
            changes = enforce_tmm_no_thumbs.update_file(
                path=path,
                entity='movies',
                dry_run=False,
            )
            self.assertIn('thumbFilenames', changes)
            self.assertEqual(
                json.loads(path.read_text()),
                {'thumbFilenames': [], 'imageExtraThumbs': False},
            )

    def test_dry_run_does_not_write(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'tvShows.json'
            original = json.dumps(
                {'episodeScraperMetadataConfig': ['TITLE', 'THUMB']}
            )
            path.write_text(original)
            changes = enforce_tmm_no_thumbs.update_file(
                path=path,
                entity='tvshows',
                dry_run=True,
            )
            self.assertIn('episodeScraperMetadataConfig', changes)
            self.assertEqual(path.read_text(), original)


if __name__ == '__main__':
    unittest.main()
