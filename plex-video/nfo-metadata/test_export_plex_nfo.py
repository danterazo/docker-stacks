import base64
import json
import tempfile
import unittest
from unittest import mock
import xml.etree.ElementTree as ET
from io import BytesIO
from pathlib import Path

from PIL import Image

import export_plex_nfo


POSTER_URL = "https://example.com/poster.jpg"
FANART_URL = "https://example.com/fanart.jpg"
CLEARLOGO_URL = "https://example.com/clearlogo.png"
BANNER_URL = "https://example.com/banner.jpg"
SQUAREART_URL = "https://example.com/squareart.jpg"
SEASON_ONE_URL = "https://example.com/season-1.jpg"


def image_bytes(color):
    buffer = BytesIO()
    Image.new("RGB", (100, 150), color=color).save(buffer, format="PNG")
    return buffer.getvalue()


def resized_image_bytes(color, size):
    buffer = BytesIO()
    Image.new("RGB", size, color=color).save(buffer, format="JPEG", quality=80)
    return buffer.getvalue()


def transparent_logo_bytes(fill):
    image = Image.new("RGBA", (100, 50), (0, 0, 0, 0))
    for x in range(10, 90):
        for y in range(10, 40):
            if 20 <= x <= 80 or 20 <= y <= 30:
                image.putpixel((x, y), (*fill, 255))
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def alternate_transparent_logo_bytes(fill):
    image = Image.new("RGBA", (100, 50), (0, 0, 0, 0))
    for y in range(10, 40):
        for x in range(35, 65):
            if 12 <= (x - 50) ** 2 + (y - 25) ** 2 <= 225:
                image.putpixel((x, y), (*fill, 255))
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def show_fixture():
    return {
        "ratingKey": "100",
        "Location": [{"path": "/media/videos/anime/Sample Show"}],
        "slug": "sample-show",
        "showOrdering": "tvdbDvd",
        "title": "Sample & Show",
        "originalTitle": "サンプル",
        "year": 2026,
        "originallyAvailableAt": "2026-01-02",
        "summary": "A > B",
        "contentRating": "TV-14",
        "Guid": [
            {"id": "tvdb://42"},
            {"id": "tmdb://84"},
            {"id": "imdb://tt0042"},
        ],
        "Rating": [
            {"image": "imdb://image.rating", "value": 7.1, "type": "audience"},
            {
                "image": "themoviedb://image.rating",
                "value": 8.2,
                "type": "audience",
            },
        ],
        "audienceRating": 8.2,
        "audienceRatingImage": "themoviedb://image.rating",
        "Genre": [{"tag": "Anime"}],
        "Country": [{"tag": "Japan"}],
        "Role": [
            {
                "tag": "Actor One",
                "role": "Lead",
                "thumb": "https://example.invalid/actor.jpg",
            }
        ],
    }


def episode_fixture(media_path, *, season=1, episode=1):
    return {
        "ratingKey": f"{season}{episode}",
        "title": f"Episode {episode} & More",
        "originalTitle": f"オリジナル {episode}",
        "parentIndex": season,
        "index": episode,
        "originallyAvailableAt": "2026-01-02",
        "summary": "Plot < detail",
        "contentRating": "TV-14",
        "year": 2026,
        "duration": 1_449_000,
        "Guid": [{"id": f"tvdb://{season}{episode}"}],
        "Director": [{"tag": "Director"}],
        "Writer": [{"tag": "Writer"}],
        "Producer": [{"tag": "Producer"}],
        "Chapter": [
            {
                "index": 1,
                "tag": "Opening",
                "startTimeOffset": 0,
                "endTimeOffset": 60_000,
            }
        ],
        "Role": [
            {
                "tag": "Actor One",
                "role": "Lead",
                "thumb": "https://example.invalid/lead.jpg",
            }
        ],
        "Rating": [
            {"image": "imdb://image.rating", "value": 8.5, "type": "audience"},
            {
                "image": "themoviedb://image.rating",
                "value": 7.6,
                "type": "audience",
            },
        ],
        "audienceRating": 7.6,
        "audienceRatingImage": "themoviedb://image.rating",
        "Media": [
            {
                "Part": [
                    {
                        "file": media_path,
                        "duration": 1_449_000,
                        "Stream": [
                            {
                                "streamType": 1,
                                "codec": "hevc",
                                "width": 1920,
                                "height": 1080,
                                "bitDepth": 10,
                            },
                            {
                                "streamType": 2,
                                "codec": "aac",
                                "channels": 2,
                                "language": "English",
                                "languageCode": "eng",
                            },
                            {
                                "streamType": 3,
                                "codec": "ass",
                                "language": "English",
                                "languageCode": "eng",
                            },
                        ],
                    }
                ]
            }
        ],
    }


def movie_fixture(media_path):
    movie = episode_fixture(media_path)
    movie.update(
        {
            "ratingKey": "200",
            "title": "Sample Movie & More",
            "originalTitle": "映画",
            "titleSort": "Sample Movie, The",
            "year": 2025,
            "originallyAvailableAt": "2025-03-04",
            "tagline": "A sample tagline",
            "studio": "Sample Studio",
            "Collection": [{"tag": "Sample Collection"}],
            "Guid": [
                {"id": "tmdb://420"},
                {"id": "imdb://tt00420"},
            ],
        }
    )
    movie.pop("parentIndex")
    movie.pop("index")
    return movie


class PlexNfoExportTests(unittest.TestCase):
    def test_fetch_item_retries_transient_collector_failures(self):
        failed = export_plex_nfo.subprocess.CompletedProcess(
            args=["pct"],
            returncode=1,
            stdout=b"",
            stderr=b"temporary failure",
        )
        successful = export_plex_nfo.subprocess.CompletedProcess(
            args=["pct"],
            returncode=0,
            stdout=b'{"item":{"ratingKey":"100"},"episodes":[]}',
            stderr=b"",
        )
        with (
            mock.patch.object(
                export_plex_nfo.subprocess,
                "run",
                side_effect=[failed, successful],
            ) as run,
            mock.patch.object(export_plex_nfo.time, "sleep"),
            mock.patch.object(
                export_plex_nfo,
                "resolve_collected_artwork",
                return_value=({}, []),
            ),
        ):
            item, episodes, _artwork, _unresolved, images = (
                export_plex_nfo.fetch_item(
                    "100",
                    item_type="show",
                    ctid=108,
                    preferences="/tmp/preferences.xml",
                    plex_url="http://127.0.0.1:32400",
                    artwork_workers=1,
                    episode_workers=1,
                )
            )

        self.assertEqual(item["ratingKey"], "100")
        self.assertEqual(episodes, [])
        self.assertEqual(images, [])
        self.assertEqual(run.call_count, 2)

    def test_show_nfo_contains_metadata_ids_and_remote_poster(self):
        root = ET.fromstring(
            export_plex_nfo.build_show_nfo(
                show_fixture(),
                poster_url=POSTER_URL,
            )
        )

        self.assertEqual(root.findtext("title"), "Sample & Show")
        self.assertEqual(root.findtext("originaltitle"), "サンプル")
        self.assertEqual(root.findtext("plot"), "A > B")
        self.assertEqual(root.findtext("year"), "2026")
        unique_ids = {
            node.attrib["type"]: (node.text, node.attrib.get("default"))
            for node in root.findall("uniqueid")
        }
        self.assertEqual(unique_ids["tmdb"], ("84", "true"))
        self.assertEqual(unique_ids["tvdb"], ("42", None))
        self.assertEqual(root.findtext("actor/name"), "Actor One")
        poster = root.find("thumb")
        self.assertIsNotNone(poster)
        self.assertEqual(poster.attrib, {"aspect": "poster"})
        self.assertEqual(poster.text, POSTER_URL)

    def test_episode_nfo_preserves_season_and_episode_mapping(self):
        episode = episode_fixture("/media/videos/show/season/file.mkv", episode=7)
        root = ET.fromstring(export_plex_nfo.build_episode_nfo([episode]))

        self.assertEqual(root.findtext("season"), "1")
        self.assertEqual(root.findtext("episode"), "7")
        self.assertEqual(root.findtext("title"), "Episode 7 & More")
        self.assertEqual(root.findtext("mpaa"), "TV-14")
        self.assertEqual(root.findtext("year"), "2026")
        self.assertEqual(root.findtext("director"), "Director")
        self.assertEqual(root.findtext("credits"), "Writer")
        self.assertEqual(root.findtext("runtime"), "24")
        self.assertEqual(root.findtext("actor/role"), "Lead")
        self.assertEqual(root.findtext("actor/thumb"), "https://example.invalid/lead.jpg")
        self.assertEqual(
            root.findtext("fileinfo/streamdetails/video/codec"),
            "hevc",
        )
        self.assertEqual(
            len(root.findall("fileinfo/streamdetails/audio")),
            1,
        )
        self.assertEqual(
            len(root.findall("fileinfo/streamdetails/subtitle")),
            1,
        )

    def test_show_crew_preserves_native_credits_and_tmm_roles(self):
        show = show_fixture()
        show["Director"] = [{"tag": "Chief Director", "role": "Chief director"}]
        show["Writer"] = [{"tag": "Series Writer"}]
        show["Producer"] = [{"tag": "Series Producer"}]

        root = ET.fromstring(export_plex_nfo.build_show_nfo(show))

        self.assertEqual(root.findtext("director"), "Chief Director")
        self.assertEqual(root.findtext("credits"), "Series Writer")
        self.assertEqual(root.findtext("producer/name"), "Series Producer")
        self.assertEqual(root.findtext("producer/role"), "Producer")
        self.assertEqual(
            [
                (node.findtext("name"), node.findtext("role"))
                for node in root.findall("crew")
            ],
            [
                ("Chief Director", "Director"),
                ("Series Writer", "Writer"),
                ("Series Producer", "Producer"),
            ],
        )
        self.assertEqual(
            root.find("crew/role").get("subrole"),
            "Chief director",
        )
        self.assertEqual(len(root.findall("actor")), 1)

    def test_episode_crew_keeps_producers_out_of_cast(self):
        episode = episode_fixture("/media/videos/show/episode.mkv")

        root = ET.fromstring(export_plex_nfo.build_episode_nfo([episode]))

        self.assertEqual(
            [
                (node.findtext("name"), node.findtext("role"))
                for node in root.findall("crew")
            ],
            [("Director", "Director"), ("Writer", "Writer"), ("Producer", "Producer")],
        )
        self.assertEqual(root.findtext("director"), "Director")
        self.assertEqual(root.findtext("credits"), "Writer")
        self.assertEqual(root.findtext("producer/name"), "Producer")
        self.assertEqual(root.findtext("producer/role"), "Producer")
        self.assertEqual(len(root.findall("actor")), 1)

    def test_crew_defaults_to_type_for_tmm_display(self):
        for fields in ({}, {"role": None}, {"role": ""}, {"role": " \t"}):
            with self.subTest(fields=fields):
                episode = episode_fixture("/media/videos/show/episode.mkv")
                episode["Producer"] = [{"tag": "Producer", **fields}]

                root = ET.fromstring(export_plex_nfo.build_episode_nfo([episode]))
                role = root.find("crew[role='Producer']/role")

                self.assertEqual(role.get("subrole"), "Producer")

    def test_supplements_fill_gaps_without_replacing_plex_and_embed_provenance(self):
        show = show_fixture()
        show["Writer"] = [{"tag": "Plex Writer"}]
        source = "https://example.com/official-staff"
        supplements = {
            "show:100": {
                "external_ids": {"tvdb": "42", "tmdb": "84"},
                "crew": {
                    "Director": [
                        {
                            "name": "Chief Director",
                            "role": "Chief director",
                            "source": source,
                        }
                    ],
                    "Writer": [{"name": "Ignored Writer", "source": source}],
                    "Composer": [{"name": "Composer", "source": source}],
                },
                "artwork": {"banner": {"url": BANNER_URL, "source": source}},
            }
        }

        enriched, artwork = export_plex_nfo.apply_metadata_supplements(
            show, {}, item_type="show", supplements=supplements, selected_artwork={}
        )
        nfo = export_plex_nfo.build_show_nfo(enriched, artwork_urls=artwork)
        root = ET.fromstring(nfo)

        self.assertNotIn("Director", show)
        self.assertEqual(enriched["Writer"], show["Writer"])
        self.assertEqual(root.findtext("director"), "Chief Director")
        self.assertEqual(root.findtext("credits"), "Plex Writer")
        self.assertEqual(root.find("thumb[@aspect='banner']").text, BANNER_URL)
        self.assertEqual(
            [node.get("field") for node in root.findall("metadata_sources/source")],
            ["Director", "Composer", "banner"],
        )
        tag = export_plex_nfo.build_managed_matroska_tag(
            enriched,
            episode_fixture("/media/videos/show/episode.mkv"),
            nfo,
            b"<episodedetails />",
        )
        values = {
            node.findtext("Name"): node.findtext("String")
            for node in tag.findall("Simple")
        }
        self.assertEqual(values["PLEX_SHOW_NFO_XML"].encode(), nfo)
        self.assertEqual(
            json.loads(values["PLEX_METADATA_SUPPLEMENTS_JSON"]),
            enriched["_metadata_supplements"],
        )
        self.assertEqual(
            json.loads(values["PLEX_SHOW_CREW_JSON"]),
            export_plex_nfo.crew_members(enriched),
        )

        _enriched, artwork = export_plex_nfo.apply_metadata_supplements(
            show,
            {},
            item_type="show",
            supplements=supplements,
            selected_artwork={"banner": {"source": "/library/metadata/100/banner"}},
        )
        self.assertNotIn("banner", artwork)

    def test_supplements_reject_wrong_identity_and_unverified_sources(self):
        source = "https://example.com/staff"
        for expected_id, source_url in (
            ("different-show", source),
            ("42", "http://example.com/staff"),
        ):
            with self.subTest(expected_id=expected_id, source=source_url):
                supplement = {
                    "external_ids": {"tvdb": expected_id},
                    "crew": {"Director": [{"name": "Director", "source": source_url}]},
                }
                with self.assertRaises(ValueError):
                    export_plex_nfo.apply_metadata_supplements(
                        show_fixture(),
                        {},
                        item_type="show",
                        supplements={"show:100": supplement},
                        selected_artwork={},
                    )

    def test_later_exports_cannot_silently_discard_reviewed_supplements(self):
        show = show_fixture()
        enriched, _artwork = export_plex_nfo.apply_metadata_supplements(
            show,
            {},
            item_type="show",
            supplements={
                "show:100": {
                    "external_ids": {"tvdb": "42"},
                    "crew": {
                        "Director": [
                            {
                                "name": "Chief Director",
                                "source": "https://example.com/staff",
                            }
                        ]
                    },
                }
            },
            selected_artwork={},
        )
        episode = episode_fixture("/media/videos/show/episode.mkv")
        nfo = export_plex_nfo.build_show_nfo(enriched)
        tags = ET.Element("Tags")
        tags.append(
            export_plex_nfo.build_managed_matroska_tag(
                enriched, episode, nfo, b"<episodedetails />"
            )
        )

        with self.assertRaisesRegex(ValueError, "supplements"):
            export_plex_nfo.merge_matroska_tags(
                ET.tostring(tags), show, episode, nfo, b"<episodedetails />"
            )
        with self.assertRaisesRegex(ValueError, "supplements"):
            export_plex_nfo.require_supplement_configuration(show, ET.fromstring(nfo))

        cleared, _artwork = export_plex_nfo.apply_metadata_supplements(
            show,
            {},
            item_type="show",
            supplements={"show:100": {"external_ids": {"tvdb": "42"}}},
            selected_artwork={},
        )
        export_plex_nfo.merge_matroska_tags(
            ET.tostring(tags), cleared, episode, nfo, b"<episodedetails />"
        )

    def test_local_artwork_preserves_original_image_bytes_and_private_selection(self):
        poster = resized_image_bytes("red", (200, 300))
        logo = transparent_logo_bytes((20, 40, 60))
        payload = {
            "artwork": {
                "poster": {
                    "selected_base64": base64.b64encode(image_bytes("red")).decode()
                },
                "clearlogo": {"selected_base64": base64.b64encode(logo).decode()},
            },
            "seasons": [
                {
                    "metadata": {"index": 0},
                    "selected_base64": base64.b64encode(poster).decode(),
                }
            ],
        }
        artwork = {"poster": POSTER_URL}
        fetcher = mock.Mock(return_value=poster)

        images = export_plex_nfo.collect_local_artwork(
            payload, artwork, image_fetcher=fetcher
        )
        by_name = {image.filename: image for image in images}

        fetcher.assert_called_once_with(POSTER_URL)
        self.assertEqual(by_name["poster.jpg"].content, poster)
        self.assertEqual(by_name["clearlogo.png"].content, logo)
        self.assertEqual(by_name["clearlogo.png"].source, "plex-selected")
        self.assertEqual(by_name["season-specials-poster.jpg"].content, poster)
        self.assertEqual(artwork["poster"], POSTER_URL)
        self.assertEqual(artwork["clearlogo"], "clearlogo.png")
        self.assertEqual(artwork["season_posters"][0], "season-specials-poster.jpg")
        with Image.open(BytesIO(by_name["clearlogo.png"].content)) as image:
            self.assertEqual(image.mode, "RGBA")
            self.assertEqual(image.getpixel((0, 0))[3], 0)

    def test_local_artwork_preflight_apply_and_collision_preserve_media(self):
        content = resized_image_bytes("red", (200, 300))
        image = export_plex_nfo.artwork_image("poster", content, POSTER_URL)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            media = root / "episode.mkv"
            media.write_bytes(b"untouched media")
            before = media.stat()
            nfos = [
                export_plex_nfo.ExportTarget("show", root / "tvshow.nfo", b"show"),
                export_plex_nfo.ExportTarget(
                    "episode", root / "episode.nfo", b"episode"
                ),
            ]
            targets = export_plex_nfo.build_artwork_targets([image], nfos)
            self.assertEqual([target.path for target in targets], [root / "poster.jpg"])
            actions = export_plex_nfo.validate_targets(targets, overwrite=False)
            export_plex_nfo.write_targets(targets, actions, apply=False)
            self.assertEqual(actions[0]["action"], "would-create")
            self.assertFalse(targets[0].path.exists())

            actions = export_plex_nfo.validate_targets(targets, overwrite=False)
            export_plex_nfo.write_targets(targets, actions, apply=True)
            self.assertEqual(targets[0].path.read_bytes(), content)
            self.assertEqual(
                export_plex_nfo.validate_targets(targets, overwrite=False)[0]["action"],
                "unchanged",
            )
            (root / "poster.png").write_bytes(image_bytes("blue"))
            with self.assertRaises(FileExistsError):
                export_plex_nfo.build_artwork_targets([image], nfos)
            targets[0].path.write_bytes(b"curated image")
            with self.assertRaises(FileExistsError):
                export_plex_nfo.validate_targets(targets, overwrite=False)
            self.assertEqual(media.read_bytes(), b"untouched media")
            self.assertEqual(media.stat().st_mtime_ns, before.st_mtime_ns)

    def test_movie_local_artwork_uses_matching_stem_in_files_and_nfo(self):
        image = export_plex_nfo.artwork_image(
            "clearlogo", transparent_logo_bytes((20, 40, 60)), "plex-selected"
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            media = root / "movies" / "Sample Movie.mkv"
            media.parent.mkdir()
            media.write_bytes(b"media")
            movie = movie_fixture("/media/videos/movies/Sample Movie.mkv")
            nfos, _media = export_plex_nfo.build_movie_plan(
                movie,
                plex_prefix="/media/videos",
                filesystem_prefix=root,
                allowed_plex_root="/media/videos",
                artwork_urls={"clearlogo": image.filename},
            )
            targets = export_plex_nfo.build_artwork_targets([image], nfos)

            self.assertEqual(
                targets[0].path, media.with_name("Sample Movie-clearlogo.png")
            )
            self.assertEqual(
                ET.fromstring(nfos[0].content).find("thumb[@aspect='clearlogo']").text,
                "Sample Movie-clearlogo.png",
            )

    def test_movie_artwork_collision_treats_brackets_literally(self):
        image = export_plex_nfo.artwork_image(
            "poster", resized_image_bytes("red", (200, 300)), POSTER_URL
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            nfo = export_plex_nfo.ExportTarget(
                "movie", root / "Movie [2025].nfo", b"movie"
            )
            (root / "Movie [2025]-poster.png").write_bytes(image_bytes("blue"))

            with self.assertRaises(FileExistsError):
                export_plex_nfo.build_artwork_targets([image], [nfo])

    def test_episode_nfo_preserves_provider_and_personal_ratings(self):
        episode = episode_fixture("/media/videos/show/season/file.mkv")
        episode["userRating"] = 10
        root = ET.fromstring(export_plex_nfo.build_episode_nfo([episode]))

        ratings = {
            node.attrib["name"]: (
                node.findtext("value"),
                node.attrib.get("default"),
            )
            for node in root.findall("ratings/rating")
        }
        self.assertEqual(ratings["imdb"], ("8.5", None))
        self.assertEqual(ratings["tmdb"], ("7.6", "true"))
        self.assertEqual(root.findtext("userrating"), "10")

    def test_duplicate_rating_provider_has_one_exact_audience_default(self):
        movie = movie_fixture("/media/videos/anime-movies/Sample Movie.mkv")
        movie["Rating"] = [
            {"image": "imdb://image.rating", "value": 7.3, "type": "audience"},
            {
                "image": "rottentomatoes://image.rating.ripe",
                "value": 8.6,
                "type": "critic",
            },
            {
                "image": "rottentomatoes://image.rating.upright",
                "value": 7.8,
                "type": "audience",
            },
            {
                "image": "themoviedb://image.rating",
                "value": 6.9,
                "type": "audience",
            },
        ]
        movie["audienceRating"] = 7.8
        movie["audienceRatingImage"] = "rottentomatoes://image.rating.upright"

        root = ET.fromstring(export_plex_nfo.build_movie_nfo(movie))

        defaults = [
            (node.attrib["name"], node.findtext("value"))
            for node in root.findall("ratings/rating[@default='true']")
        ]
        self.assertEqual(defaults, [("rottentomatoes", "7.8")])
        self.assertEqual(len(root.findall("ratings/rating[@name='rottentomatoes']")), 2)
        self.assertEqual(root.findtext("rating"), "7.8")
        self.assertEqual(root.findtext("criticrating"), "8.6")

    def test_movie_nfo_preserves_metadata_and_fileinfo(self):
        movie = movie_fixture("/media/videos/anime-movies/Sample Movie.mkv")

        root = ET.fromstring(
            export_plex_nfo.build_movie_nfo(
                movie,
                artwork_urls={
                    "poster": POSTER_URL,
                    "fanart": FANART_URL,
                },
            )
        )

        self.assertEqual(root.tag, "movie")
        self.assertEqual(root.findtext("title"), "Sample Movie & More")
        self.assertEqual(root.findtext("originaltitle"), "映画")
        self.assertEqual(root.findtext("set"), "Sample Collection")
        self.assertEqual(root.findtext("director"), "Director")
        self.assertEqual(root.findtext("credits"), "Writer")
        self.assertEqual(root.findtext("producer/name"), "Producer")
        self.assertEqual(root.findtext("runtime"), "24")
        self.assertEqual(
            root.findtext("fileinfo/streamdetails/video/codec"),
            "hevc",
        )
        self.assertEqual(root.findtext("fanart/thumb"), FANART_URL)
        self.assertEqual(root.findtext("thumb"), POSTER_URL)

    def test_episode_nfo_omits_internal_thumbnail_url(self):
        episode = episode_fixture("/media/videos/show/season/file.mkv")
        episode["thumb"] = "/library/metadata/11/thumb/1"

        root = ET.fromstring(export_plex_nfo.build_episode_nfo([episode]))

        self.assertIsNone(root.find("thumb"))

    def test_episode_nfo_keeps_portable_thumbnail_url(self):
        episode = episode_fixture("/media/videos/show/season/file.mkv")
        episode["thumb"] = "https://example.invalid/episode.jpg"

        root = ET.fromstring(export_plex_nfo.build_episode_nfo([episode]))

        self.assertEqual(root.findtext("thumb"), episode["thumb"])

    def test_metadata_summary_reports_complete_episode_counts(self):
        show = show_fixture()
        episode = episode_fixture("/media/videos/show/season/file.mkv")
        episode["userRating"] = 10
        episode["thumb"] = "/library/metadata/11/thumb/1"

        result = export_plex_nfo.metadata_summary(show, [episode])

        self.assertEqual(result["show_actor_count"], 1)
        self.assertEqual(result["show_rating_count"], 2)
        self.assertEqual(result["episode_actor_count"], 1)
        self.assertEqual(result["episode_rating_count"], 2)
        self.assertEqual(result["episode_user_rating_count"], 1)
        self.assertEqual(result["episode_runtime_count"], 1)
        self.assertEqual(result["internal_episode_thumb_count"], 1)
        self.assertEqual(result["producer_count"], 1)
        self.assertEqual(result["chapter_count"], 1)
        self.assertEqual(
            result["stream_counts"],
            {"video": 1, "audio": 1, "subtitle": 1},
        )

    def test_show_nfo_contains_selected_artwork_urls_and_season_posters(self):
        root = ET.fromstring(
            export_plex_nfo.build_show_nfo(
                show_fixture(),
                artwork_urls={
                    "poster": POSTER_URL,
                    "fanart": FANART_URL,
                    "clearlogo": CLEARLOGO_URL,
                    "banner": BANNER_URL,
                    "squareart": SQUAREART_URL,
                    "season_posters": {1: SEASON_ONE_URL},
                },
            )
        )

        self.assertEqual(root.findtext("fanart/thumb"), FANART_URL)
        direct_art = {
            node.attrib["aspect"]: node.text
            for node in root.findall("thumb")
            if node.attrib.get("aspect") and node.attrib.get("type") != "season"
        }
        self.assertEqual(direct_art["poster"], POSTER_URL)
        self.assertEqual(direct_art["clearlogo"], CLEARLOGO_URL)
        self.assertEqual(direct_art["banner"], BANNER_URL)
        self.assertEqual(direct_art["squareart"], SQUAREART_URL)
        season_posters = [
            node
            for node in root.findall("thumb")
            if node.attrib.get("type") == "season"
        ]
        self.assertEqual(len(season_posters), 1)
        self.assertEqual(season_posters[0].attrib["season"], "1")
        self.assertEqual(season_posters[0].text, SEASON_ONE_URL)

    def test_plan_maps_two_seasons_and_preserves_poster_url(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = root / "anime" / "Sample Show" / "S1" / "Sample - s01e01.mkv"
            second = root / "anime" / "Sample Show" / "S2" / "Sample - s02e01.mkv"
            first.parent.mkdir(parents=True)
            second.parent.mkdir(parents=True)
            first.write_bytes(b"first")
            second.write_bytes(b"second")
            episodes = [
                episode_fixture(
                    "/media/videos/anime/Sample Show/S1/Sample - s01e01.mkv"
                ),
                episode_fixture(
                    "/media/videos/anime/Sample Show/S2/Sample - s02e01.mkv",
                    season=2,
                ),
            ]
            show_roots, targets, media = export_plex_nfo.build_plan(
                show_fixture(),
                episodes,
                plex_prefix="/media/videos",
                filesystem_prefix=str(root),
                allowed_plex_root="/media/videos/anime",
                poster_url=POSTER_URL,
            )

            self.assertEqual(show_roots, [root / "anime" / "Sample Show"])
            self.assertEqual(len(media), 2)
            self.assertEqual(
                {target.path.name for target in targets},
                {
                    "tvshow.nfo",
                    "Sample - s01e01.nfo",
                    "Sample - s02e01.nfo",
                },
            )
            show_nfo = ET.fromstring(
                next(target.content for target in targets if target.kind == "show")
            )
            self.assertEqual(show_nfo.findtext("thumb"), POSTER_URL)

    def test_plan_places_tvshow_nfo_at_series_root_for_one_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            episode_file = (
                root
                / "anime"
                / "Sample Show"
                / "S1"
                / "Sample - s01e01.mkv"
            )
            episode_file.parent.mkdir(parents=True)
            episode_file.write_bytes(b"episode")

            show_roots, targets, _media = export_plex_nfo.build_plan(
                show_fixture(),
                [
                    episode_fixture(
                        "/media/videos/anime/Sample Show/"
                        "S1/Sample - s01e01.mkv"
                    )
                ],
                plex_prefix="/media/videos",
                filesystem_prefix=str(root),
                allowed_plex_root="/media/videos/anime",
            )

            show_root = root / "anime" / "Sample Show"
            self.assertEqual(show_roots, [show_root])
            self.assertIn(
                show_root / "tvshow.nfo",
                [target.path for target in targets],
            )

    def test_plan_writes_show_nfo_to_every_plex_location(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            show = show_fixture()
            show["Location"].append(
                {"path": "/media/videos/anime/Sample Show Alternate"}
            )
            first_path = (
                "/media/videos/anime/Sample Show/"
                "S1/Sample - s01e01.mkv"
            )
            second_path = (
                "/media/videos/anime/Sample Show Alternate/"
                "S1/Sample - s01e02.mkv"
            )
            for plex_path in (first_path, second_path):
                local_path = export_plex_nfo.map_media_path(
                    plex_path,
                    plex_prefix="/media/videos",
                    filesystem_prefix=str(root),
                )
                local_path.parent.mkdir(parents=True, exist_ok=True)
                local_path.write_bytes(b"episode")

            show_roots, targets, _media = export_plex_nfo.build_plan(
                show,
                [
                    episode_fixture(first_path, episode=1),
                    episode_fixture(second_path, episode=2),
                ],
                plex_prefix="/media/videos",
                filesystem_prefix=str(root),
                allowed_plex_root="/media/videos/anime",
            )

            self.assertEqual(
                show_roots,
                [
                    root / "anime" / "Sample Show",
                    root / "anime" / "Sample Show Alternate",
                ],
            )
            self.assertEqual(
                {target.path for target in targets if target.kind == "show"},
                {path / "tvshow.nfo" for path in show_roots},
            )

    def test_plan_accepts_sidecar_only_legacy_extensions(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            media_path = (
                root
                / "anime"
                / "Sample Show"
                / "S1"
                / "Sample - s01e01.flv"
            )
            media_path.parent.mkdir(parents=True)
            media_path.write_bytes(b"episode")

            _show_roots, targets, _media = export_plex_nfo.build_plan(
                show_fixture(),
                [
                    episode_fixture(
                        "/media/videos/anime/Sample Show/"
                        "S1/Sample - s01e01.flv"
                    )
                ],
                plex_prefix="/media/videos",
                filesystem_prefix=str(root),
                allowed_plex_root="/media/videos/anime",
            )

            self.assertIn(
                media_path.with_suffix(".nfo"),
                [target.path for target in targets],
            )

    def test_plan_reports_missing_plex_parts_and_keeps_present_media(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            missing_path = (
                "/media/videos/anime/Sample Show/"
                "S1/Sample - s01e01.avi"
            )
            present_path = (
                "/media/videos/anime/Sample Show/"
                "S1/Sample - s01e01.mkv"
            )
            present_local = export_plex_nfo.map_media_path(
                present_path,
                plex_prefix="/media/videos",
                filesystem_prefix=str(root),
            )
            present_local.parent.mkdir(parents=True)
            present_local.write_bytes(b"present")
            episode = episode_fixture(missing_path)
            episode["Media"][0]["Part"].append({"file": present_path})
            missing = []

            _show_roots, targets, media = export_plex_nfo.build_plan(
                show_fixture(),
                [episode],
                plex_prefix="/media/videos",
                filesystem_prefix=str(root),
                allowed_plex_root="/media/videos/anime",
                missing_media=missing,
            )

            self.assertEqual(media, [present_local])
            self.assertEqual(len(missing), 1)
            self.assertEqual(missing[0]["plex_path"], missing_path)
            self.assertIn(
                present_local.with_suffix(".nfo"),
                [target.path for target in targets],
            )

    def test_plan_groups_multiple_versions_on_one_nfo_stem(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            show = show_fixture()
            episode = episode_fixture(
                "/media/videos/anime/Sample Show/"
                "S1/Sample - s01e01.mkv"
            )
            episode["Media"][0]["Part"].append(
                {
                    "file": (
                        "/media/videos/anime/Sample Show/"
                        "S1/Sample - s01e01.mp4"
                    )
                }
            )
            for part in episode["Media"][0]["Part"]:
                local_path = export_plex_nfo.map_media_path(
                    part["file"],
                    plex_prefix="/media/videos",
                    filesystem_prefix=str(root),
                )
                local_path.parent.mkdir(parents=True, exist_ok=True)
                local_path.write_bytes(b"episode")

            _show_roots, targets, media = export_plex_nfo.build_plan(
                show,
                [episode],
                plex_prefix="/media/videos",
                filesystem_prefix=str(root),
                allowed_plex_root="/media/videos/anime",
            )

            episode_targets = [
                target for target in targets if target.kind == "episode"
            ]
            self.assertEqual(len(media), 2)
            self.assertEqual(len(episode_targets), 1)
            self.assertEqual(len(episode_targets[0].content.split(b"<episodedetails>")), 2)

    def test_movie_plan_maps_matching_sidecar(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            movie_path = root / "movies" / "Sample Movie.mkv"
            movie_path.parent.mkdir(parents=True)
            movie_path.write_bytes(b"movie")

            targets, media = export_plex_nfo.build_movie_plan(
                movie_fixture("/media/videos/movies/Sample Movie.mkv"),
                plex_prefix="/media/videos",
                filesystem_prefix=str(root),
                allowed_plex_root="/media/videos",
            )

            self.assertEqual(media, [movie_path])
            self.assertEqual(
                [target.path for target in targets],
                [movie_path.with_suffix(".nfo")],
            )

    def test_plan_rejects_episode_outside_allowed_root(self):
        with (
            tempfile.TemporaryDirectory() as temporary,
            self.assertRaisesRegex(ValueError, "outside allowed Plex root"),
        ):
            export_plex_nfo.build_plan(
                show_fixture(),
                [episode_fixture("/media/videos/tv-shows/Other/show.mkv")],
                plex_prefix="/media/videos",
                filesystem_prefix=temporary,
                allowed_plex_root="/media/videos/anime",
            )

    def test_dry_run_does_not_write_and_apply_writes_outputs(self):
        with tempfile.TemporaryDirectory() as temporary:
            target_path = Path(temporary) / "tvshow.nfo"
            target = export_plex_nfo.ExportTarget(
                kind="show",
                path=target_path,
                content=b"<tvshow />\n",
            )
            actions = export_plex_nfo.validate_targets(
                [target],
                overwrite=False,
            )

            export_plex_nfo.write_targets([target], actions, apply=False)
            self.assertFalse(target_path.exists())
            self.assertEqual(actions[0]["action"], "would-create")

            actions = export_plex_nfo.validate_targets(
                [target],
                overwrite=False,
            )
            export_plex_nfo.write_targets([target], actions, apply=True)
            self.assertTrue(target_path.exists())
            self.assertEqual(actions[0]["action"], "written")
            self.assertEqual(target_path.read_bytes(), target.content)

            unchanged = export_plex_nfo.validate_targets(
                [target],
                overwrite=False,
            )
            self.assertEqual(unchanged[0]["action"], "unchanged")

    def test_different_existing_output_requires_overwrite(self):
        with tempfile.TemporaryDirectory() as temporary:
            target_path = Path(temporary) / "tvshow.nfo"
            target_path.write_bytes(b"old")
            target = export_plex_nfo.ExportTarget(
                kind="show",
                path=target_path,
                content=b"<tvshow />\n",
            )
            with self.assertRaises(FileExistsError):
                export_plex_nfo.validate_targets([target], overwrite=False)

    def test_resolve_poster_url_selects_visually_matching_candidate(self):
        selected = image_bytes("white")
        candidates = [
            {
                "key": "https://example.invalid/other.png",
                "provider": "fanarttv",
            },
            {
                "key": "https://example.invalid/selected.png",
                "provider": "tmdb",
            },
        ]

        def fetcher(url):
            if url.endswith("selected.png"):
                return selected
            return image_bytes("black")

        self.assertEqual(
            export_plex_nfo.resolve_poster_url(
                selected,
                candidates,
                workers=1,
                fetcher=fetcher,
            ),
            "https://example.invalid/selected.png",
        )

    def test_resolve_artwork_url_accepts_resized_visual_match(self):
        selected = image_bytes("white")
        candidate = resized_image_bytes("white", (200, 300))

        self.assertEqual(
            export_plex_nfo.resolve_artwork_url(
                selected,
                [
                    {
                        "key": "https://example.invalid/resized.jpg",
                        "provider": "tvdb",
                    }
                ],
                artwork_kind="background",
                workers=1,
                fetcher=lambda _url: candidate,
            ),
            "https://example.invalid/resized.jpg",
        )

    def test_resolve_artwork_url_compares_thumb_but_returns_source_url(self):
        selected = image_bytes("white")
        requested = []

        result = export_plex_nfo.resolve_artwork_url(
            selected,
            [
                {
                    "key": "https://example.invalid/original.jpg",
                    "thumb": "https://example.invalid/thumb.jpg",
                    "provider": "tmdb",
                }
            ],
            artwork_kind="poster",
            workers=1,
            fetcher=lambda url: (
                requested.append(url) or resized_image_bytes("white", (100, 150))
            ),
        )

        self.assertEqual(result, "https://example.invalid/original.jpg")
        self.assertEqual(requested, ["https://example.invalid/thumb.jpg"])

    def test_resolve_poster_url_prefers_tmdb_among_visual_matches(self):
        selected = image_bytes("white")
        candidates = [
            {
                "key": "https://example.invalid/imdb.png",
                "provider": "imdb",
            },
            {
                "key": "https://example.invalid/tmdb.png",
                "provider": "tmdb",
            },
        ]

        self.assertEqual(
            export_plex_nfo.resolve_poster_url(
                selected,
                candidates,
                workers=1,
                fetcher=lambda _url: selected,
            ),
            "https://example.invalid/tmdb.png",
        )

    def test_resolve_poster_url_rejects_unmatched_candidates(self):
        selected = Image.new("RGB", (100, 150), color="white")
        for offset in range(8):
            selected.putpixel((offset, offset), (offset * 20, 0, 0))
        selected_buffer = BytesIO()
        selected.save(selected_buffer, format="PNG")
        candidates = [{"key": "https://example.invalid/other.png"}]

        with self.assertRaisesRegex(RuntimeError, "visually matches"):
            export_plex_nfo.resolve_poster_url(
                selected_buffer.getvalue(),
                candidates,
                workers=1,
                fetcher=lambda _url: image_bytes("black"),
            )

    def test_resolve_artwork_url_rejects_different_logo_color(self):
        selected = transparent_logo_bytes((255, 255, 255))
        candidate = transparent_logo_bytes((0, 0, 0))

        with self.assertRaisesRegex(RuntimeError, "visually matches"):
            export_plex_nfo.resolve_artwork_url(
                selected,
                [{"key": "https://example.invalid/black-logo.png"}],
                artwork_kind="clear logo",
                workers=1,
                fetcher=lambda _url: candidate,
            )

    def test_resolve_artwork_url_rejects_different_transparent_shape(self):
        selected = transparent_logo_bytes((255, 255, 255))
        candidate = alternate_transparent_logo_bytes((255, 255, 255))

        with self.assertRaisesRegex(RuntimeError, "visually matches"):
            export_plex_nfo.resolve_artwork_url(
                selected,
                [{"key": "https://example.invalid/other-white-logo.png"}],
                artwork_kind="clear logo",
                workers=1,
                fetcher=lambda _url: candidate,
            )

    def test_resolve_tvdb_dvd_season_poster_uses_matching_url(self):
        selected = image_bytes("white")
        requested_pages = []

        def page_fetcher(url):
            requested_pages.append(url)
            return (
                '<img src="https://artworks.thetvdb.com/'
                'banners/v4/season/123/posters/season-poster.jpg">'
                '<img src="https://artworks.thetvdb.com/'
                'banners/v4/season/999/posters/other.jpg">'
            )

        result = export_plex_nfo.resolve_tvdb_season_poster(
            show_fixture(),
            {
                "index": 2,
                "Guid": [{"id": "tvdb://123"}],
            },
            selected,
            workers=1,
            page_fetcher=page_fetcher,
            image_fetcher=lambda _url: selected,
        )

        self.assertEqual(
            result,
            (
                "https://artworks.thetvdb.com/"
                "banners/v4/season/123/posters/season-poster.jpg"
            ),
        )
        self.assertEqual(
            requested_pages,
            ["https://thetvdb.com/series/sample-show/seasons/dvd/2"],
        )

    def test_resolve_collected_artwork_reports_unresolved_optional_types(self):
        selected = image_bytes("white")
        resolved, unresolved = export_plex_nfo.resolve_collected_artwork(
            show_fixture(),
            {
                "artwork": {
                    "poster": {
                        "selected_base64": base64.b64encode(selected).decode(),
                        "candidates": [
                            {
                                "key": "https://example.invalid/poster.png",
                                "provider": "tmdb",
                            }
                        ],
                    },
                    "clearlogo": {
                        "selected_base64": base64.b64encode(selected).decode(),
                        "candidates": [
                            {"key": "https://example.invalid/other-logo.png"}
                        ],
                    },
                },
                "seasons": [],
            },
            workers=1,
            image_fetcher=lambda url: (
                selected if url.endswith("poster.png") else image_bytes("black")
            ),
        )

        self.assertEqual(
            resolved["poster"],
            "https://example.invalid/poster.png",
        )
        self.assertEqual(
            [(item["scope"], item["kind"]) for item in unresolved],
            [("series", "clearlogo")],
        )

    def test_resolve_collected_artwork_reports_unmatched_poster(self):
        selected = image_bytes("white")
        resolved, unresolved = export_plex_nfo.resolve_collected_artwork(
            show_fixture(),
            {
                "artwork": {
                    "poster": {
                        "selected_base64": base64.b64encode(selected).decode(),
                        "candidates": [
                            {"key": "https://example.invalid/other.png"}
                        ],
                    },
                },
                "seasons": [],
            },
            workers=1,
            image_fetcher=lambda _url: image_bytes("black"),
        )

        self.assertEqual(resolved, {})
        self.assertEqual(
            [(item["scope"], item["kind"]) for item in unresolved],
            [("series", "poster")],
        )

    def test_resolve_collected_artwork_reports_stale_selected_reference(self):
        resolved, unresolved = export_plex_nfo.resolve_collected_artwork(
            show_fixture(),
            {
                "item_type": "show",
                "artwork": {
                    "poster": {
                        "source": "/library/metadata/100/thumb/404",
                        "selected_base64": "",
                        "candidates": [],
                    },
                },
                "seasons": [],
            },
        )

        self.assertEqual(resolved, {})
        self.assertEqual(
            [(item["scope"], item["kind"]) for item in unresolved],
            [("series", "poster")],
        )

    def test_public_poster_fetcher_rejects_non_https_url(self):
        with self.assertRaisesRegex(ValueError, "absolute HTTPS"):
            export_plex_nfo.fetch_public_image(
                "http://127.0.0.1:32400/library/metadata/100/thumb/1"
            )

    def test_matroska_plan_uses_existing_show_and_episode_nfo(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            media = root / "anime/Sample Show/S1/episode.mkv"
            media.parent.mkdir(parents=True)
            media.write_bytes(b"video")
            episode_nfo = b'''<?xml version="1.0"?>\n<episodedetails>\n  <title>Final TMM Episode</title>\n</episodedetails>\n'''
            show_nfo = b'''<?xml version="1.0"?>\n<tvshow>\n  <title>Final TMM Show</title>\n</tvshow>\n'''
            media.with_suffix(".nfo").write_bytes(episode_nfo)
            (root / "anime/Sample Show/tvshow.nfo").write_bytes(show_nfo)
            episode = episode_fixture(
                "/media/videos/anime/Sample Show/S1/episode.mkv"
            )

            with (
                mock.patch.object(
                    export_plex_nfo,
                    "extract_matroska_tags",
                    return_value=b"<Tags />\n",
                ),
                mock.patch.object(
                    export_plex_nfo,
                    "mkvmerge_inspect",
                    return_value={},
                ),
                mock.patch.object(
                    export_plex_nfo,
                    "matroska_title",
                    return_value=episode["title"],
                ),
            ):
                targets, unsupported = export_plex_nfo.plan_matroska_targets(
                    show_fixture(),
                    [episode],
                    plex_prefix="/media/videos",
                    filesystem_prefix=str(root),
                    artwork_urls={},
                    embed_existing_nfo=True,
                )

            self.assertEqual(unsupported, [])
            self.assertEqual(len(targets), 1)
            values = {
                simple.findtext("Name"): simple.findtext("String")
                for simple in ET.fromstring(targets[0].tags).findall(
                    "Tag/Simple"
                )
            }
            self.assertEqual(values["PLEX_SHOW_NFO_XML"].encode(), show_nfo)
            self.assertEqual(
                values["PLEX_EPISODE_NFO_XML"].encode(),
                episode_nfo,
            )

    def test_filter_episodes_by_exact_media_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            selected = root / "anime/Sample Show/S1"
            other = root / "anime/Sample Show/S2"
            selected.mkdir(parents=True)
            other.mkdir(parents=True)
            episodes = [
                episode_fixture(
                    "/media/videos/anime/Sample Show/S1/episode-1.mkv"
                ),
                episode_fixture(
                    "/media/videos/anime/Sample Show/S2/episode-2.mkv"
                ),
            ]

            filtered = export_plex_nfo.filter_episodes_by_media_directories(
                episodes,
                {selected.resolve()},
                plex_prefix="/media/videos",
                filesystem_prefix=str(root),
            )

            self.assertEqual(len(filtered), 1)
            self.assertEqual(
                export_plex_nfo.episode_parts(filtered[0]),
                ["/media/videos/anime/Sample Show/S1/episode-1.mkv"],
            )

    def test_resolve_media_directories_rejects_outside_root(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with self.assertRaisesRegex(ValueError, "outside"):
                export_plex_nfo.resolve_media_directories(
                    [str(root.parent)],
                    str(root),
                )

    def test_movie_matroska_plan_uses_existing_nfo(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            media = root / "movies/Sample Movie (2025).mkv"
            media.parent.mkdir(parents=True)
            media.write_bytes(b"video")
            movie_nfo = b'''<?xml version="1.0"?>\n<movie>\n  <title>Final TMM Movie</title>\n</movie>\n'''
            media.with_suffix(".nfo").write_bytes(movie_nfo)
            movie = movie_fixture(
                "/media/videos/movies/Sample Movie (2025).mkv"
            )

            with (
                mock.patch.object(
                    export_plex_nfo,
                    "extract_matroska_tags",
                    return_value=b"<Tags />\n",
                ),
                mock.patch.object(
                    export_plex_nfo,
                    "mkvmerge_inspect",
                    return_value={},
                ),
                mock.patch.object(
                    export_plex_nfo,
                    "matroska_title",
                    return_value=movie["title"],
                ),
            ):
                targets, unsupported = export_plex_nfo.plan_movie_matroska_targets(
                    movie,
                    plex_prefix="/media/videos",
                    filesystem_prefix=str(root),
                    artwork_urls={},
                    embed_existing_nfo=True,
                )

            self.assertEqual(unsupported, [])
            values = {
                simple.findtext("Name"): simple.findtext("String")
                for simple in ET.fromstring(targets[0].tags).findall(
                    "Tag/Simple"
                )
            }
            self.assertEqual(values["PLEX_MOVIE_NFO_XML"].encode(), movie_nfo)

    def test_matroska_tag_contains_explicit_fansub_group(self):
        tag = export_plex_nfo.build_managed_matroska_tag(
            show_fixture(),
            episode_fixture("/media/videos/anime/Sample Show/file.mkv"),
            export_plex_nfo.build_show_nfo(show_fixture()),
            export_plex_nfo.build_episode_nfo(
                [episode_fixture("/media/videos/anime/Sample Show/file.mkv")]
            ),
            fansub_group="ExampleSubs",
        )

        values = {
            simple.findtext("Name"): simple.findtext("String")
            for simple in tag.findall("Simple")
        }
        self.assertEqual(values["FANSUB_GROUP"], "ExampleSubs")

    def test_fansub_group_preserves_existing_before_neighbors(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "episode.mkv"
            existing = b'''<Tags><Tag><Simple><Name>PLEX_METADATA_SOURCE</Name><String>plex</String></Simple><Simple><Name>FANSUB_GROUP</Name><String>ExistingSubs</String></Simple></Tag></Tags>'''

            group, source = export_plex_nfo.resolve_fansub_group(
                local_path=path,
                existing_content=existing,
                explicit_group="OverrideSubs",
            )
            self.assertEqual((group, source), ("OverrideSubs", "explicit"))

            group, source = export_plex_nfo.resolve_fansub_group(
                local_path=path,
                existing_content=existing,
            )
            self.assertEqual((group, source), ("ExistingSubs", "existing"))

    def test_fansub_group_infers_only_unanimous_neighbors(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            target = directory / "new.mkv"
            target.write_bytes(b"new")
            one = directory / "one.mkv"
            two = directory / "two.mkv"
            one.write_bytes(b"one")
            two.write_bytes(b"two")
            tagged = b'''<Tags><Tag><Simple><Name>PLEX_METADATA_SOURCE</Name><String>plex</String></Simple><Simple><Name>FANSUB_GROUP</Name><String>ExampleSubs</String></Simple></Tag></Tags>'''

            with mock.patch.object(
                export_plex_nfo,
                "extract_matroska_tags",
                return_value=tagged,
            ):
                group, source = export_plex_nfo.resolve_fansub_group(
                    local_path=target,
                    existing_content=b"<Tags />",
                )

            self.assertEqual((group, source), ("ExampleSubs", "neighbor"))

    def test_fansub_group_can_prompt_in_interactive_run(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "new.mkv"
            target.write_bytes(b"new")
            with (
                mock.patch.object(
                    export_plex_nfo.sys.stdin,
                    "isatty",
                    return_value=True,
                ),
                mock.patch("builtins.input", return_value="PromptSubs"),
            ):
                group, source = export_plex_nfo.resolve_fansub_group(
                    local_path=target,
                    existing_content=b"<Tags />",
                    prompt=True,
                )

            self.assertEqual((group, source), ("PromptSubs", "prompt"))

    def test_fansub_group_refuses_ambiguous_neighbors(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            target = directory / "new.mkv"
            one = directory / "one.mkv"
            two = directory / "two.mkv"
            target.write_bytes(b"new")
            one.write_bytes(b"one")
            two.write_bytes(b"two")

            def tags(path):
                group = "FirstSubs" if path == one else "SecondSubs"
                return (
                    f"<Tags><Tag><Simple><Name>PLEX_METADATA_SOURCE</Name>"
                    f"<String>plex</String></Simple><Simple><Name>FANSUB_GROUP</Name>"
                    f"<String>{group}</String></Simple></Tag></Tags>"
                ).encode()

            with mock.patch.object(
                export_plex_nfo,
                "extract_matroska_tags",
                side_effect=tags,
            ):
                group, source = export_plex_nfo.resolve_fansub_group(
                    local_path=target,
                    existing_content=b"<Tags />",
                )

            self.assertEqual((group, source), (None, "ambiguous"))

    def test_existing_nfo_embedding_refuses_missing_sidecar(self):
        with tempfile.TemporaryDirectory() as temporary:
            missing = Path(temporary) / "missing.nfo"
            with self.assertRaisesRegex(FileNotFoundError, "missing.nfo"):
                export_plex_nfo.read_existing_nfo(missing, "movie")

    def test_matroska_snapshot_and_verification_refuse_changed_chapters(self):
        path = Path("/tmp/sample.mkv")
        before = {
            "identity": {},
            "streams": [],
            "chapters": "original-chapters",
            "attachments": [],
            "mode": 0o644,
            "uid": 1000,
            "gid": 1000,
        }
        after = dict(before, chapters="changed-chapters")
        target = mock.Mock(path=path, title="", tags=b"<Tags />\n")
        with (
            mock.patch.object(export_plex_nfo, "mkvmerge_inspect", return_value={}),
            mock.patch.object(export_plex_nfo, "media_snapshot", return_value=after),
            self.assertRaisesRegex(RuntimeError, "chapters changed"),
        ):
            export_plex_nfo.verify_matroska_target(target, before)

        inspection = {"chapters": [{"chapter_id": 1}]}
        with tempfile.NamedTemporaryFile() as temporary:
            media = Path(temporary.name)
            with (
                mock.patch.object(export_plex_nfo, "mkvmerge_inspect", return_value=inspection),
                mock.patch.object(export_plex_nfo, "stream_hash", return_value=[]),
                mock.patch.object(export_plex_nfo, "attachment_hashes", return_value=[]),
                mock.patch.object(
                    export_plex_nfo,
                    "chapter_hash",
                    return_value="original-chapters",
                ) as chapter_hash,
            ):
                snapshot = export_plex_nfo.media_snapshot(media)
        chapter_hash.assert_called_once_with(media, inspection)
        self.assertEqual(snapshot["chapters"], "original-chapters")

    def test_matroska_tags_preserve_existing_statistics_and_replace_managed_tag(self):
        existing = b"""<?xml version="1.0"?>
<Tags>
  <Tag>
    <Targets><TargetTypeValue>50</TargetTypeValue><TrackUID>4</TrackUID></Targets>
    <Simple><Name>BPS</Name><String>128000</String></Simple>
  </Tag>
  <Tag>
    <Targets><TrackUID>5</TrackUID></Targets>
  </Tag>
  <Tag>
    <Targets><TargetTypeValue>50</TargetTypeValue></Targets>
    <Simple><Name>PLEX_METADATA_SOURCE</Name><String>plex</String></Simple>
    <Simple><Name>TITLE</Name><String>Old title</String></Simple>
  </Tag>
</Tags>
"""
        show = show_fixture()
        episode = episode_fixture("/media/videos/anime/Sample Show/file.mkv")
        show_nfo = export_plex_nfo.build_show_nfo(show)
        episode_nfo = export_plex_nfo.build_episode_nfo([episode])

        merged = export_plex_nfo.merge_matroska_tags(
            existing,
            show,
            episode,
            show_nfo,
            episode_nfo,
        )
        root = ET.fromstring(merged)
        names = [node.text for node in root.findall("Tag/Simple/Name")]

        self.assertIn("BPS", names)
        self.assertNotIn("TrackUID>5", merged.decode("utf-8"))
        self.assertEqual(names.count("PLEX_METADATA_SOURCE"), 1)
        self.assertNotIn("Old title", merged.decode("utf-8"))
        self.assertIn("PLEX_EPISODE_NFO_XML", names)
        self.assertIn("PLEX_SHOW_NFO_XML", names)
        self.assertIn("PRODUCER", names)
        self.assertIn("PLEX_CHAPTERS_JSON", names)

        merged_again = export_plex_nfo.merge_matroska_tags(
            merged,
            show,
            episode,
            show_nfo,
            episode_nfo,
        )
        self.assertEqual(
            export_plex_nfo.matroska_tag_signature(root),
            export_plex_nfo.matroska_tag_signature(
                ET.fromstring(merged_again)
            ),
        )

    def test_matroska_multi_episode_tag_preserves_every_episode(self):
        show = show_fixture()
        episodes = [
            episode_fixture(
                "/media/videos/anime/Sample Show/episode.mkv",
                episode=1,
            ),
            episode_fixture(
                "/media/videos/anime/Sample Show/episode.mkv",
                episode=2,
            ),
        ]
        episode_nfo = export_plex_nfo.build_episode_nfo(episodes)
        tag = export_plex_nfo.build_managed_matroska_tag(
            show,
            episodes,
            export_plex_nfo.build_show_nfo(show),
            episode_nfo,
        )

        values = {
            simple.findtext("Name"): simple.findtext("String")
            for simple in tag.findall("Simple")
        }
        snapshots = json.loads(values["PLEX_EPISODES_JSON"])
        self.assertEqual(values["EPISODE_COUNT"], "2")
        self.assertNotIn("PLEX_EPISODE_RATING_KEY", values)
        self.assertEqual(
            [(item["season"], item["episode"]) for item in snapshots],
            [(1, 1), (1, 2)],
        )
        self.assertEqual(
            len(values["PLEX_EPISODE_NFO_XML"].encode().split(b"<episodedetails>"))
            - 1,
            2,
        )

    def test_matroska_movie_tag_contains_complete_movie_nfo(self):
        movie = movie_fixture("/media/videos/movies/Sample Movie.mkv")
        movie_nfo = export_plex_nfo.build_movie_nfo(movie)

        tag = export_plex_nfo.build_movie_matroska_tag(movie, movie_nfo)
        values = {
            simple.findtext("Name"): simple.findtext("String")
            for simple in tag.findall("Simple")
        }

        self.assertEqual(values["PLEX_MEDIA_KIND"], "movie")
        self.assertEqual(values["PLEX_MOVIE_RATING_KEY"], "200")
        self.assertEqual(values["TITLE"], "Sample Movie & More")
        self.assertIn("<movie>", values["PLEX_MOVIE_NFO_XML"])


if __name__ == "__main__":
    unittest.main()
